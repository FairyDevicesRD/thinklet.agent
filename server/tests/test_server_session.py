"""認証、hello / hello.ack、conversation.* の骨組み(Gemini なし)。"""

from __future__ import annotations

import json
import time
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from starlette.testclient import WebSocketDenialResponse
from starlette.websockets import WebSocketDisconnect

from tests.helpers import (
    ESP32,
    PROTOCOL,
    THINKLET,
    RecordingFactory,
    esp32_no_video_hello,
    example,
    headers,
    make_app,
    registry_with_policy,
)


def schema_for(type_: str) -> Draft202012Validator:
    return Draft202012Validator(
        json.loads((PROTOCOL / "schemas" / f"{type_}.schema.json").read_text("utf-8"))
    )


@pytest.fixture
def factory() -> RecordingFactory:
    return RecordingFactory()


@pytest.fixture
def client(factory):
    with TestClient(make_app(factory)) as c:
        yield c


@contextmanager
def connect(client: TestClient, device: str = THINKLET, hello: bool = True, **kw):
    with client.websocket_connect("/v1/ws", headers=headers(device, **kw)) as ws:
        if hello:
            ws.send_json(example("hello-thinklet" if device == THINKLET else "hello-esp32"))
            ack = ws.receive_json()
            schema_for("hello.ack").validate(ack)
        yield ws


def wait_for(cond, timeout: float = 2.0) -> None:
    end = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < end, "条件が満たされませんでした"
        time.sleep(0.01)


# ------------------------------------------------------------------ 認証
@pytest.mark.parametrize(
    "h",
    [
        {},
        {"Device-Id": THINKLET},
        {"Device-Id": THINKLET, "Authorization": "Bearer wrong"},
        {"Device-Id": THINKLET, "Authorization": "change-me"},  # Bearer なし
        {"Device-Id": "unknown", "Authorization": "Bearer change-me"},
        # トークンだけ合っていても、別の ID は名乗れない
        {"Device-Id": ESP32, "Authorization": "Bearer change-me"},
    ],
)
def test_auth_failure_is_http_401(client, h):
    with pytest.raises(WebSocketDenialResponse) as e:
        with client.websocket_connect("/v1/ws", headers={**h, "Protocol-Version": "1"}):
            pass
    assert e.value.status_code == 401


def test_protocol_version_mismatch_closes_4002(client):
    with client.websocket_connect("/v1/ws", headers=headers(**{"Protocol-Version": "2"})) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 4002


# ------------------------------------------------------------------ hello
def test_hello_ack_thinklet(client):
    with client.websocket_connect("/v1/ws", headers=headers()) as ws:
        ws.send_json(example("hello-thinklet"))
        ack = ws.receive_json()
    schema_for("hello.ack").validate(ack)
    assert ack["audio_down"] == {"codec": "pcm16", "sample_rate": 24000, "channels": 1}
    assert ack["video"] == {
        "fps": 1,
        "max_edge": 640,
        "snapshot_max_edge": 1280,
        "jpeg_quality": 70,
    }
    assert ack["tool_timeout_ms"] == 15000
    assert ack["session_id"].startswith("s-")


def test_hello_ack_esp32_has_no_video_and_echoes_frame_ms(client):
    with client.websocket_connect("/v1/ws", headers=headers(ESP32)) as ws:
        ws.send_json(esp32_no_video_hello())
        ack = ws.receive_json()
    schema_for("hello.ack").validate(ack)
    assert ack["audio_down"] == {
        "codec": "opus",
        "sample_rate": 24000,
        "channels": 1,
        "frame_ms": 60,
    }
    assert "video" not in ack


def assert_fatal(ws, code: str) -> None:
    err = ws.receive_json()
    schema_for("error").validate(err)
    assert (err["code"], err["fatal"]) == (code, True)
    with pytest.raises(WebSocketDisconnect):
        ws.receive_json()


def test_hello_device_id_mismatch_is_fatal_bad_request(client):
    with client.websocket_connect("/v1/ws", headers=headers()) as ws:
        ws.send_json({**example("hello-thinklet"), "device": {"id": "someone-else"}})
        assert_fatal(ws, "bad_request")


def test_first_message_must_be_hello(client):
    with client.websocket_connect("/v1/ws", headers=headers()) as ws:
        ws.send_json({"type": "conversation.start"})
        assert_fatal(ws, "bad_request")


@pytest.mark.parametrize(
    "patch",
    [
        {"audio": {"codec": "pcm16", "sample_rate": 48000, "channels": 1}},
        {"audio": {"codec": "opus", "sample_rate": 24000, "channels": 1}},  # frame_ms なし
        {"audio": {"codec": "aac", "sample_rate": 24000, "channels": 1}},
    ],
)
def test_unsupported_audio_is_fatal(client, patch):
    with client.websocket_connect("/v1/ws", headers=headers()) as ws:
        ws.send_json({**example("hello-thinklet"), **patch})
        assert_fatal(ws, "unsupported")


# ------------------------------------------------------------------ 会話
def test_conversation_start_stop(client, factory):
    with connect(client) as ws:
        ws.send_json({"type": "conversation.start"})
        started = ws.receive_json()
        schema_for("conversation.started").validate(started)
        assert started["mode"] == "open"  # duplex: full
        assert factory.bridges[0].opened
        ws.send_json({"type": "conversation.stop"})
        ended = ws.receive_json()
        schema_for("conversation.ended").validate(ended)
        assert ended["reason"] == "client_request"
        wait_for(lambda: factory.bridges[0].closed)


def test_mode_defaults_from_duplex_and_can_be_overridden(client):
    with connect(client, ESP32) as ws:
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["mode"] == "half_duplex"
        ws.send_json({"type": "conversation.stop"})
        ws.receive_json()
        ws.send_json({"type": "conversation.start", "mode": "open"})
        assert ws.receive_json()["mode"] == "open"


def test_push_to_talk_is_rejected_as_bad_request(client, factory):
    with connect(client) as ws:
        ws.send_json({"type": "conversation.start", "mode": "push_to_talk"})
        err = ws.receive_json()
        assert (err["code"], err["fatal"]) == ("bad_request", False)
        assert factory.bridges == []


def test_start_while_in_conversation_is_ignored(client, factory):
    with connect(client) as ws:
        ws.send_json({"type": "conversation.start"})
        ws.receive_json()
        ws.send_json({"type": "conversation.start"})
        ws.send_json({"type": "conversation.stop"})
        assert ws.receive_json()["type"] == "conversation.ended"  # 2回目の started はない
        assert len(factory.bridges) == 1


def test_stop_outside_conversation_is_ignored(client):
    with connect(client) as ws:
        ws.send_json({"type": "conversation.stop"})
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["type"] == "conversation.started"  # ended は届かない


def test_live_failure_sends_error_and_allows_retry(client, factory):
    factory.fail_next = True
    with connect(client) as ws:
        ws.send_json({"type": "conversation.start"})
        err = ws.receive_json()
        schema_for("error").validate(err)
        assert (err["code"], err["fatal"]) == ("live_unavailable", False)
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["type"] == "conversation.started"


def test_media_frames_before_started_are_dropped(client):
    manager = client.app.state.manager
    with connect(client) as ws:
        session = manager.sessions[THINKLET]
        ws.send_bytes(b"\x01" + b"\x00" * 640)  # 会話外
        ws.send_bytes(b"\x03" + b"\xff\xd8")
        wait_for(lambda: session.dropped_frames == 2)


def test_idle_timeout_ends_conversation():
    with TestClient(make_app(conversation_idle_timeout_ms=100)) as c, connect(c) as ws:
        ws.send_json({"type": "conversation.start"})
        ws.receive_json()
        ended = ws.receive_json()
        assert ended == {"type": "conversation.ended", "reason": "idle_timeout"}


def test_unknown_type_and_bad_json_do_not_break_the_connection(client):
    with connect(client) as ws:
        ws.send_json({"type": "future.message"})
        ws.send_text("not json")
        err = ws.receive_json()
        assert (err["code"], err["fatal"]) == ("bad_request", False)
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["type"] == "conversation.started"


def test_disconnect_closes_live_bridge_and_unregisters(client, factory):
    manager = client.app.state.manager
    with connect(client) as ws:
        ws.send_json({"type": "conversation.start"})
        ws.receive_json()
    wait_for(lambda: factory.bridges[0].closed)
    wait_for(lambda: THINKLET not in manager.sessions)


# ------------------------------------------------------------------ 重複接続・グループ
def test_duplicate_connection_replaces_old_with_4009(client):
    manager = client.app.state.manager
    with connect(client) as old:
        first = manager.sessions[THINKLET]
        with connect(client):
            with pytest.raises(WebSocketDisconnect) as e:
                old.receive_json()
            assert e.value.code == 4009
            assert manager.sessions[THINKLET] is not first
        # 古い接続の後始末が、新しい接続の登録を消さない
        wait_for(lambda: THINKLET not in manager.sessions)


def test_exclusive_group_preempts_earlier_conversation_with_latest_policy(factory):
    with (
        TestClient(make_app(factory, registry_with_policy("latest"))) as client,
        connect(client) as a,
        connect(client, ESP32) as b,
    ):
        a.send_json({"type": "conversation.start"})
        assert a.receive_json()["type"] == "conversation.started"
        b.send_json({"type": "conversation.start"})
        assert a.receive_json() == {"type": "conversation.ended", "reason": "preempted"}
        assert b.receive_json()["type"] == "conversation.started"
        wait_for(lambda: factory.bridges[0].closed)
        # 中断された側の stop は無視される(冪等)
        a.send_json({"type": "conversation.stop"})
        a.send_json({"type": "conversation.start"})
        assert a.receive_json()["type"] == "conversation.started"
        assert b.receive_json() == {"type": "conversation.ended", "reason": "preempted"}


# ------------------------------------------------------------------ 追加の確認
def test_factory_exception_sends_live_unavailable_and_allows_retry():
    calls = []

    def factory(session, mode):
        calls.append(mode)
        if len(calls) == 1:
            raise ValueError(
                "unknown schema key"
            )  # 例: hello.tools の JSON Schema を Gemini が受けない
        return RecordingFactory()(session, mode)

    with TestClient(make_app(factory)) as c, connect(c) as ws:
        ws.send_json({"type": "conversation.start"})
        err = ws.receive_json()
        assert (err["code"], err["fatal"]) == ("live_unavailable", False)
        wait_for(lambda: not c.app.state.manager.sessions[THINKLET].starting)
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["type"] == "conversation.started"


def test_snapshot_frame_in_standby_reaches_pending_tool_call():
    # 他のデバイスからの take_snapshot: 対象は会話していない(Standby)
    import asyncio

    with TestClient(make_app(RecordingFactory())) as c, connect(c) as ws:
        session = c.app.state.manager.sessions[THINKLET]
        loop = c.portal.call(asyncio.get_running_loop) if hasattr(c, "portal") else None
        assert loop is not None
        fut = asyncio.run_coroutine_threadsafe(session.tools.call("take_snapshot", {}), loop)
        call = ws.receive_json()
        assert call["name"] == "take_snapshot"
        ws.send_bytes(b"\x04" + b"\xff\xd8JPEG")
        ws.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        out = fut.result(timeout=3)
        assert out.ok and out.snapshot == b"\xff\xd8JPEG"


def test_fatal_error_closes_with_1008_like_the_mock(client):
    with client.websocket_connect("/v1/ws", headers=headers()) as ws:
        ws.send_json({"type": "conversation.start"})
        ws.receive_json()
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
    assert e.value.code == 1008


def test_second_start_while_starting_is_ignored():
    import asyncio

    class Slow:
        def __init__(self):
            self.opened = 0

        def __call__(self, session, mode):
            outer = self

            class B(RecordingFactory):
                pass

            class Bridge:
                async def open(self):
                    outer.opened += 1
                    await asyncio.sleep(0.2)

                async def send_audio(self, *a): ...
                async def send_tool_response(self, *a): ...
                async def send_interrupt(self): ...
                async def close(self): ...

            return Bridge()

    slow = Slow()
    with TestClient(make_app(slow)) as c, connect(c) as ws:
        ws.send_json({"type": "conversation.start"})
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["type"] == "conversation.started"
        ws.send_json({"type": "conversation.stop"})
        assert ws.receive_json()["type"] == "conversation.ended"
        assert slow.opened == 1


def test_default_mode_from_device_config_is_used_for_half_duplex_clients():
    from dataclasses import replace

    app = make_app(RecordingFactory())
    reg = app.state.registry
    reg.devices[ESP32] = replace(reg.devices[ESP32], default_mode="open")
    with TestClient(app) as c, connect(c, ESP32) as ws:
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["mode"] == "open"


def test_disconnect_code_is_logged(client, caplog):
    import logging

    caplog.set_level(logging.INFO, logger="thinklet_agent_server.main")
    with connect(client):
        pass
    wait_for(lambda: any("WebSocket 切断 code=" in r.getMessage() for r in caplog.records))


async def test_replacing_a_vanished_connection_does_not_delay_the_new_one():
    """ESP32 は、クローズなしで消える。古い接続の close(ハンドシェイクが最大10秒)を待たない。"""
    import asyncio
    from types import SimpleNamespace

    from tests.helpers import make_app
    from thinklet_agent_server.session.manager import SessionManager
    from thinklet_agent_server.session.session import Session

    manager = make_app().state.manager
    closed = []

    class HangingTransport:
        async def close(self, code, reason=""):
            await asyncio.sleep(5)  # 相手が消えていて、クローズの応答が来ない
            closed.append(code)

        async def send_text(self, data): ...

        async def send_bytes(self, data): ...

    settings = SimpleNamespace(tool_timeout_ms=1000, conversation_idle_timeout_ms=1000)
    dev = manager.registry.devices[ESP32]
    old = Session(HangingTransport(), dev, manager, settings, lambda s, m: None)
    new = Session(HangingTransport(), dev, manager, settings, lambda s, m: None)
    await manager.register(old)
    started = time.monotonic()
    await manager.register(new)  # すぐ戻る
    assert time.monotonic() - started < 0.5
    assert manager.sessions[ESP32] is new
    for t in list(manager._background):
        t.cancel()
    assert isinstance(manager, SessionManager)
