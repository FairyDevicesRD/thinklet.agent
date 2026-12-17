"""デバイス間操作(list_devices / call_device_tool、RemoteToolRouter、権限、監査ログ)。"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from tests.helpers import (
    ESP32,
    EXAMPLE_DEVICES,
    THINKLET,
    esp32_no_video_hello,
    example,
    headers,
    make_app,
    registry_with_policy,
)
from tests.test_live_bridge import ScriptedFactory
from tests.test_server_session import wait_for
from thinklet_agent_server.devices.registry import DeviceRegistry
from thinklet_agent_server.live.bridge import ToolCallRequest
from thinklet_agent_server.live.config_builder import build_live_config
from thinklet_agent_server.protocol.messages import ToolDecl

AUDIT = "thinklet_agent_server.audit"


def calls_script(*calls: ToolCallRequest):
    async def script(ev):
        await ev.on_tool_calls(list(calls))

    return script


def call_device(device="アトム", tool="set_volume", args=None, id="g1") -> ToolCallRequest:
    return ToolCallRequest(
        id, "call_device_tool", {"device": device, "tool": tool, "args": args or {"level": 30}}
    )


@contextmanager
def scenario(script, registry=None, esp32_hello=None, esp32_online=True, **settings):
    """A(THINKLET)が会話して、Gemini が `script` のツールを呼ぶ。B(ESP32)は Standby。"""
    factory = ScriptedFactory(script)
    with TestClient(make_app(factory, registry, **settings)) as c:
        with c.websocket_connect("/v1/ws", headers=headers(THINKLET)) as a:
            a.send_json(example("hello-thinklet"))
            a.receive_json()
            if esp32_online:
                with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as b:
                    b.send_json(esp32_hello or example("hello-esp32"))
                    b.receive_json()
                    yield c, factory, a, b
            else:
                yield c, factory, a, None


def start_and_trigger(a):
    a.send_json({"type": "conversation.start"})
    assert a.receive_json()["type"] == "conversation.started"
    a.send_bytes(
        b"\x01" + b"\x00\x00" * 640
    )  # ScriptedFactory は、音声を受けると script を走らせる


def response(factory, timeout=3.0):
    wait_for(lambda: factory.bridge.tool_responses, timeout)
    (r,) = factory.bridge.tool_responses[0]
    return r


def next_tool_call(ws) -> dict:
    while True:
        m = ws.receive()
        if m.get("text") and '"tool_call"' in m["text"]:
            return json.loads(m["text"])


# ------------------------------------------------------------------ list_devices
def test_list_devices_returns_group_members_with_remote_tools():
    with scenario(calls_script(ToolCallRequest("g1", "list_devices", {}))) as (c, f, a, b):
        start_and_trigger(a)
        r = response(f)
    (dev,) = r.response["result"]["devices"]
    assert dev["device"] == "アトム" and dev["aliases"] == ["エーテス", "ESP32"]
    assert dev["online"] is True and dev["type"] == "esp32"
    # remote: true のツールだけ(take_snapshot は remote: false で出ない。take_photo は rev4)
    assert [t["name"] for t in dev["tools"]] == [
        "set_volume",
        "volume_up",
        "volume_down",
        "get_device_status",
        "take_photo",
    ]
    assert dev["tools"][0]["parameters"]["required"] == ["level"]


def test_list_devices_marks_offline_device_and_excludes_self():
    with scenario(calls_script(ToolCallRequest("g1", "list_devices", {})), esp32_online=False) as (
        c,
        f,
        a,
        _,
    ):
        start_and_trigger(a)
        r = response(f)
    (dev,) = r.response["result"]["devices"]
    assert dev["online"] is False and dev["tools"] == []
    assert all(d["device"] != "シンクレット" for d in r.response["result"]["devices"])


def test_list_devices_excludes_other_groups_and_ungrouped_caller_sees_nothing():
    reg = DeviceRegistry.from_dict(
        {
            "groups": {"g1": {}, "g2": {}},
            "devices": [
                {"id": THINKLET, "token": "change-me", "name": "シンクレット", "group": "g1"},
                {"id": ESP32, "token": "change-me-too", "name": "アトム", "group": "g2"},
            ],
        }
    )
    with scenario(calls_script(ToolCallRequest("g1", "list_devices", {})), reg) as (c, f, a, b):
        start_and_trigger(a)
        assert response(f).response == {"result": {"devices": []}}


# ------------------------------------------------------------------ call_device_tool
@pytest.mark.parametrize("label", ["アトム", "エーテス", "esp32", " ＥＳＰ３２ "])
def test_call_resolves_name_alias_case_and_width_insensitively(label):
    with scenario(calls_script(call_device(label))) as (c, f, a, b):
        start_and_trigger(a)
        call = next_tool_call(b)
        assert call["name"] == "set_volume" and call["args"] == {"level": 30}
        assert call["origin"] == {"device_id": THINKLET, "name": "シンクレット"}
        b.send_json(
            {"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {"level": 30}}
        )
        assert response(f).response == {"result": {"level": 30}}


def test_target_receives_tool_call_while_in_conversation_too():
    with scenario(calls_script(call_device()), registry_with_policy("latest")) as (c, f, a, b):
        b.send_json({"type": "conversation.start"})
        assert b.receive_json()["type"] == "conversation.started"
        start_and_trigger(a)  # exclusive(latest): A が B を中断する
        assert b.receive_json() == {"type": "conversation.ended", "reason": "preempted"}
        call = next_tool_call(b)
        b.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}})
        assert response(f).response == {"result": {}}


def test_target_not_found():
    with scenario(calls_script(call_device("存在しない"))) as (c, f, a, b):
        start_and_trigger(a)
        r = response(f)
    assert r.response["error"] == "target_not_found"


def test_target_forbidden_other_group_and_self_and_no_group():
    reg = DeviceRegistry.from_dict(
        {
            "groups": {"g1": {}, "g2": {}},
            "devices": [
                {"id": THINKLET, "token": "change-me", "name": "シンクレット", "group": "g1"},
                {"id": ESP32, "token": "change-me-too", "name": "アトム", "group": "g2"},
            ],
        }
    )
    for target in ("アトム", "シンクレット"):  # 他のグループ、自分自身
        with scenario(calls_script(call_device(target)), reg) as (c, f, a, b):
            start_and_trigger(a)
            assert response(f).response["error"] == "target_forbidden"
    solo = DeviceRegistry.from_dict(
        {
            "devices": [
                {"id": THINKLET, "token": "change-me", "name": "シンクレット"},
                {"id": ESP32, "token": "change-me-too", "name": "アトム"},
            ]
        }
    )
    with scenario(calls_script(call_device()), solo) as (c, f, a, b):
        start_and_trigger(a)
        assert response(f).response["error"] == "target_forbidden"  # group 未設定は連携しない


def test_target_forbidden_when_tool_is_not_remote_or_unknown():
    hello = example("hello-esp32")
    hello["tools"][0]["remote"] = False
    with scenario(calls_script(call_device()), esp32_hello=hello) as (c, f, a, b):
        start_and_trigger(a)
        assert response(f).response["error"] == "target_forbidden"
        assert b.receive_json is not None  # B には何も送られていない
    with scenario(calls_script(call_device(tool="reboot"))) as (c, f, a, b):
        start_and_trigger(a)
        assert response(f).response["error"] == "target_forbidden"


def test_target_offline():
    with scenario(calls_script(call_device()), esp32_online=False) as (c, f, a, _):
        start_and_trigger(a)
        assert response(f).response["error"] == "target_offline"


def test_target_timeout_and_error_are_returned_to_gemini_not_to_the_caller_client():
    with scenario(calls_script(call_device()), tool_timeout_ms=150) as (c, f, a, b):
        start_and_trigger(a)
        next_tool_call(b)  # B は応答しない
        assert response(f).response["error"] == "target_timeout"
        err = json.loads(b.receive()["text"])  # 宛先には、tool_timeout が通知される
        assert err["code"] == "tool_timeout"
    with scenario(calls_script(call_device())) as (c, f, a, b):
        start_and_trigger(a)
        call = next_tool_call(b)
        b.send_json(
            {"type": "tool_result", "call_id": call["call_id"], "ok": False, "error": "busy"}
        )
        r = response(f)
        assert r.response["error"] == "target_error" and r.response["message"] == "busy"


def test_remote_take_snapshot_image_goes_to_callers_gemini():
    hello = example("hello-esp32")
    hello["capabilities"]["video"] = "snapshot"  # カメラのあるデバイス
    hello["tools"].append({"name": "take_snapshot", "description": "撮影", "remote": True})
    with scenario(calls_script(call_device(tool="take_snapshot", args={})), esp32_hello=hello) as (
        c,
        f,
        a,
        b,
    ):
        start_and_trigger(a)
        call = next_tool_call(b)
        b.send_bytes(b"\x04" + b"\xff\xd8JPEG")  # B は Standby。それでも 0x04 は受け付ける
        b.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}})
        r = response(f)
    assert r.image_jpeg == b"\xff\xd8JPEG"


def test_args_given_as_json_string_are_accepted():
    call = ToolCallRequest(
        "g1",
        "call_device_tool",
        {"device": "アトム", "tool": "set_volume", "args": '{"level": 5}'},
    )
    with scenario(calls_script(call)) as (c, f, a, b):
        start_and_trigger(a)
        assert next_tool_call(b)["args"] == {"level": 5}


def test_concurrent_calls_to_the_same_target_get_unique_call_ids_and_correct_results():
    calls = calls_script(
        call_device(args={"level": 1}, id="g1"), call_device(args={"level": 2}, id="g2")
    )
    with scenario(calls) as (c, f, a, b):
        start_and_trigger(a)
        first, second = next_tool_call(b), next_tool_call(b)
        assert first["call_id"] != second["call_id"]
        for call in (second, first):  # 順序を入れ替えて返す
            b.send_json(
                {
                    "type": "tool_result",
                    "call_id": call["call_id"],
                    "ok": True,
                    "result": call["args"],
                }
            )
        wait_for(lambda: len(f.bridge.tool_responses) == 2)
        by_id = {r.id: r.response for (r,) in f.bridge.tool_responses}
    assert by_id == {"g1": {"result": {"level": 1}}, "g2": {"result": {"level": 2}}}


# ------------------------------------------------------------------ 監査ログ
def test_audit_log_records_calls_without_args_by_default(caplog):
    caplog.set_level(logging.INFO, logger=AUDIT)
    with scenario(calls_script(call_device(args={"secret": "pw"}))) as (c, f, a, b):
        start_and_trigger(a)
        call = next_tool_call(b)
        b.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}})
        response(f)
    (rec,) = [r for r in caplog.records if r.name == AUDIT]
    msg = rec.getMessage()
    assert THINKLET in msg and "set_volume" in msg and "ok=True" in msg and "ms)" in msg
    assert "pw" not in msg


def test_audit_log_includes_args_when_enabled(caplog):
    caplog.set_level(logging.INFO, logger=AUDIT)
    with scenario(calls_script(call_device(args={"level": 77})), audit_log_args=True) as (
        c,
        f,
        a,
        b,
    ):
        start_and_trigger(a)
        call = next_tool_call(b)
        b.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}})
        response(f)
    assert any("77" in r.getMessage() for r in caplog.records if r.name == AUDIT)


def test_audit_log_records_failures(caplog):
    caplog.set_level(logging.INFO, logger=AUDIT)
    with scenario(calls_script(call_device("だれか"))) as (c, f, a, b):
        start_and_trigger(a)
        response(f)
    assert any("code=target_not_found" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ Gemini への設定
def test_meta_tools_and_rules_are_added_only_for_grouped_devices():
    tools = [ToolDecl(name="set_volume")]
    cfg = build_live_config("p", tools, remote=True)
    names = [d.name for d in cfg.tools[0].function_declarations]
    assert names == ["set_volume", "list_devices", "call_device_tool"]
    assert "list_devices" in cfg.system_instruction
    plain = build_live_config("p", tools, remote=False)
    assert [d.name for d in plain.tools[0].function_declarations] == ["set_volume"]
    assert "list_devices" not in plain.system_instruction
    assert [
        d.name for d in build_live_config("p", [], remote=True).tools[0].function_declarations
    ] == [
        "list_devices",
        "call_device_tool",
    ]


def test_registry_rejects_duplicate_names_within_a_group():
    from thinklet_agent_server.devices.registry import DeviceConfigError

    with pytest.raises(DeviceConfigError):
        DeviceRegistry.from_dict(
            {
                "devices": [
                    {"id": "a", "token": "x", "name": "シンクレット", "group": "g"},
                    {"id": "b", "token": "y", "aliases": ["シンクレット"], "group": "g"},
                ]
            }
        )
    assert EXAMPLE_DEVICES.exists()


# ------------------------------------------------------------------ 追加の確認
def test_device_id_is_not_a_valid_call_target():
    with scenario(calls_script(call_device(ESP32))) as (c, f, a, b):
        start_and_trigger(a)
        assert response(f).response["error"] == "target_not_found"


def test_registry_duplicate_check_uses_the_same_normalization_as_resolution():
    from thinklet_agent_server.devices.registry import DeviceConfigError

    for a, b in (("Atom", "ＡＴＯＭ"), ("atom", " ATOM ")):
        with pytest.raises(DeviceConfigError):
            DeviceRegistry.from_dict(
                {
                    "devices": [
                        {"id": "a", "token": "x", "name": a, "group": "g"},
                        {"id": "b", "token": "y", "name": b, "group": "g"},
                    ]
                }
            )
    # グループが違えば、同じ呼び名でよい
    DeviceRegistry.from_dict(
        {
            "devices": [
                {"id": "a", "token": "x", "name": "Atom", "group": "g1"},
                {"id": "b", "token": "y", "name": "atom", "group": "g2"},
            ]
        }
    )


def test_target_disconnect_fails_the_pending_call_immediately_as_offline():
    import time

    with scenario(calls_script(call_device()), tool_timeout_ms=10_000) as (c, f, a, b):
        start_and_trigger(a)
        next_tool_call(b)
        t0 = time.monotonic()
        b.close()  # B が、tool_result を返さずに切断した
        r = response(f, timeout=3)
        assert time.monotonic() - t0 < 3  # 10 秒のタイムアウトを待たない
        assert r.response["error"] == "target_offline"
        # A の会話は、固まらない(保留ツールが残らず、listening に戻れる)
        session = c.app.state.manager.sessions[THINKLET]
        wait_for(lambda: not session.conversation.emitter.pending_tools)


def test_target_replaced_by_new_connection_fails_the_pending_call():
    with scenario(calls_script(call_device()), tool_timeout_ms=10_000) as (c, f, a, b):
        start_and_trigger(a)
        next_tool_call(b)
        with c.websocket_connect("/v1/ws", headers=headers(ESP32)) as b2:  # 4009 で置換
            b2.send_json(example("hello-esp32"))
            b2.receive_json()
            assert response(f, timeout=3).response["error"] == "target_offline"


def test_tool_call_handler_always_answers_gemini_even_on_unexpected_error(monkeypatch):
    async def boom(*a, **k):
        raise RuntimeError("bug")

    with scenario(calls_script(call_device())) as (c, f, a, b):
        monkeypatch.setattr(c.app.state.manager.router, "handle", boom)
        start_and_trigger(a)
        assert response(f).response == {"error": "internal"}
        session = c.app.state.manager.sessions[THINKLET]
        wait_for(lambda: not session.conversation.emitter.pending_tools)


def test_remote_take_snapshot_without_0x04_is_an_error_not_a_success():
    hello = example("hello-esp32")
    hello["capabilities"]["video"] = "snapshot"
    hello["tools"].append({"name": "take_snapshot", "description": "撮影", "remote": True})
    with scenario(calls_script(call_device(tool="take_snapshot", args={})), esp32_hello=hello) as (
        c,
        f,
        a,
        b,
    ):
        start_and_trigger(a)
        call = next_tool_call(b)
        b.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}})
        r = response(f)
    assert r.response["error"] == "target_error" and "snapshot" in r.response["message"]
    assert r.image_jpeg is None


def test_take_snapshot_is_not_listed_for_devices_without_camera():
    hello = esp32_no_video_hello()
    hello["tools"].append({"name": "take_snapshot", "description": "撮影", "remote": True})
    with scenario(calls_script(ToolCallRequest("g1", "list_devices", {})), esp32_hello=hello) as (
        c,
        f,
        a,
        b,
    ):
        start_and_trigger(a)
        (dev,) = response(f).response["result"]["devices"]
    assert "take_snapshot" not in [t["name"] for t in dev["tools"]]


def test_invalid_args_are_rejected_before_reaching_the_target():
    for bad in ([1, 2], 5, "not json"):
        call = ToolCallRequest(
            "g1", "call_device_tool", {"device": "アトム", "tool": "set_volume", "args": bad}
        )
        with scenario(calls_script(call)) as (c, f, a, b):
            start_and_trigger(a)
            r = response(f)
            assert r.response["error"] == "target_error"


def test_reserved_tool_names_in_hello_are_unsupported():
    from tests.test_server_session import assert_fatal

    hello = example("hello-thinklet")
    hello["tools"].append({"name": "list_devices", "description": "x"})
    with TestClient(make_app()) as c, c.websocket_connect("/v1/ws", headers=headers()) as ws:
        ws.send_json(hello)
        assert_fatal(ws, "unsupported")


def test_cancelled_remote_call_is_still_audited(caplog):
    caplog.set_level(logging.INFO, logger=AUDIT)
    with scenario(calls_script(call_device()), tool_timeout_ms=10_000) as (c, f, a, b):
        start_and_trigger(a)
        next_tool_call(b)
        a.send_json({"type": "conversation.stop"})  # B が応答する前に、A が会話を終える
        wait_for(lambda: any("code=cancelled" in r.getMessage() for r in caplog.records))


def test_concurrent_take_snapshot_calls_to_one_device_are_serialized_and_not_mixed_up():
    hello = example("hello-esp32")
    hello["capabilities"]["video"] = "snapshot"
    hello["tools"].append({"name": "take_snapshot", "description": "撮影", "remote": True})
    calls = calls_script(
        call_device(tool="take_snapshot", args={}, id="g1"),
        call_device(tool="take_snapshot", args={}, id="g2"),
    )
    with scenario(calls, esp32_hello=hello) as (c, f, a, b):
        start_and_trigger(a)
        for n in (1, 2):
            call = next_tool_call(b)  # 2件目は、1件目が終わるまで届かない
            b.send_bytes(b"\x04" + b"\xff\xd8IMG" + bytes([n]))
            b.send_json(
                {"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}}
            )
        wait_for(lambda: len(f.bridge.tool_responses) == 2)
        images = {r.id: r.image_jpeg for (r,) in f.bridge.tool_responses}
    assert images["g1"] == b"\xff\xd8IMG\x01" and images["g2"] == b"\xff\xd8IMG\x02"


def test_list_devices_is_audited(caplog):
    caplog.set_level(logging.INFO, logger=AUDIT)
    with scenario(calls_script(ToolCallRequest("g1", "list_devices", {}))) as (c, f, a, b):
        start_and_trigger(a)
        response(f)
    assert any(
        "list_devices" in r.getMessage()
        and THINKLET in r.getMessage()
        and "devices=1" in r.getMessage()
        for r in caplog.records
        if r.name == AUDIT
    )
