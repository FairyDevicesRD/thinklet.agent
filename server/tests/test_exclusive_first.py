"""先勝ち(exclusive_policy: first)の排他制御(protocol/01-protocol.md §7.3)。

会話の登録は `Session.conversation` の有無だけで決まる。どの終了経路でも、グループが締め出されない
ことを確認する。
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.helpers import (
    ESP32,
    THINKLET,
    RecordingFactory,
    make_app,
    registry_with_policy,
)
from tests.test_server_session import connect, schema_for, wait_for

START = {"type": "conversation.start"}
BUSY = {"code": "busy", "fatal": False}


def start_ok(ws) -> None:
    ws.send_json(START)
    assert ws.receive_json()["type"] == "conversation.started"


def expect_busy(ws) -> None:
    ws.send_json(START)
    err = ws.receive_json()
    schema_for("error").validate(err)
    assert {k: err[k] for k in ("code", "fatal")} == BUSY
    assert err["type"] == "error"


def app(factory=None, policy: str | None = None, **settings):
    registry = registry_with_policy(policy) if policy else None
    return TestClient(make_app(factory or RecordingFactory(), registry, **settings))


def session_of(c: TestClient, device: str):
    return c.app.state.manager.sessions[device]


# ------------------------------------------------------------------ 基本
def test_default_policy_is_first():
    with app() as c, connect(c) as a, connect(c, ESP32) as b:
        start_ok(a)
        expect_busy(b)


def test_second_device_gets_busy_and_first_is_unaffected():
    f = RecordingFactory()
    with app(f, "first") as c, connect(c) as a, connect(c, ESP32) as b:
        start_ok(a)
        expect_busy(b)
        assert len(f.bridges) == 1  # 2 台目のために Live を開いていない
        assert not f.bridges[0].closed
        assert session_of(c, THINKLET).in_conversation
        assert not session_of(c, ESP32).in_conversation
        # busy のあとの stop は無視される(冪等。エラーも ended も返らない)
        b.send_json({"type": "conversation.stop"})
        b.send_json({"type": "interrupt"})
        wait_for(lambda: not session_of(c, ESP32).starting)
        # 1 台目はそのまま会話を続けられる(中断されていない)
        a.send_json({"type": "conversation.stop"})
        assert a.receive_json() == {"type": "conversation.ended", "reason": "client_request"}


def test_connection_stays_and_second_can_retry_after_first_stops():
    with app(policy="first") as c, connect(c) as a, connect(c, ESP32) as b:
        start_ok(a)
        expect_busy(b)
        a.send_json({"type": "conversation.stop"})
        assert a.receive_json()["reason"] == "client_request"
        start_ok(b)  # 同じ接続で、そのまま開始できる


def test_latest_policy_still_preempts():
    f = RecordingFactory()
    with app(f, "latest") as c, connect(c) as a, connect(c, ESP32) as b:
        start_ok(a)
        b.send_json(START)
        assert a.receive_json() == {"type": "conversation.ended", "reason": "preempted"}
        assert b.receive_json()["type"] == "conversation.started"


def test_same_device_start_while_in_conversation_is_ignored_not_busy():
    with app(policy="first") as c, connect(c) as a:
        start_ok(a)
        a.send_json(START)  # 自分自身の会話中(既存の規則: 無視)
        a.send_json({"type": "conversation.stop"})
        assert a.receive_json() == {"type": "conversation.ended", "reason": "client_request"}


# ------------------------------------------------------------------ 競合
def test_near_simultaneous_starts_only_one_wins():
    for _ in range(5):
        with app(policy="first") as c, connect(c) as a, connect(c, ESP32) as b:
            a.send_json(START)
            b.send_json(START)
            ra, rb = a.receive_json(), b.receive_json()
            kinds = sorted([ra["type"], rb["type"]])
            assert kinds == ["conversation.started", "error"], (ra, rb)
            loser = ra if ra["type"] == "error" else rb
            assert loser["code"] == "busy"
            in_conv = [session_of(c, d).in_conversation for d in (THINKLET, ESP32)]
            assert sorted(in_conv) == [False, True]


# ------------------------------------------------------------------ 解放の経路
def test_released_by_client_stop():
    with app(policy="first") as c, connect(c) as a, connect(c, ESP32) as b:
        start_ok(a)
        a.send_json({"type": "conversation.stop"})
        a.receive_json()
        start_ok(b)


def test_released_by_idle_timeout():
    with app(policy="first", conversation_idle_timeout_ms=150) as c:
        with connect(c) as a, connect(c, ESP32) as b:
            start_ok(a)
            assert a.receive_json() == {"type": "conversation.ended", "reason": "idle_timeout"}
            start_ok(b)


def test_released_by_server_side_error_end():
    with app(policy="first") as c, connect(c) as a, connect(c, ESP32) as b:
        start_ok(a)
        loop = c.portal.call(asyncio.get_running_loop)
        asyncio.run_coroutine_threadsafe(session_of(c, THINKLET).end_conversation("error"), loop)
        assert a.receive_json() == {"type": "conversation.ended", "reason": "error"}
        start_ok(b)


def test_released_when_live_cannot_be_established():
    f = RecordingFactory()
    f.fail_next = True
    with app(f, "first") as c, connect(c) as a, connect(c, ESP32) as b:
        a.send_json(START)
        err = a.receive_json()
        assert err["code"] == "live_unavailable"
        # started を送らずに失敗した A は、グループを塞がない
        start_ok(b)


def test_released_by_disconnect():
    with app(policy="first") as c, connect(c, ESP32) as b:
        with connect(c) as a:
            start_ok(a)
            expect_busy(b)
        wait_for(lambda: THINKLET not in c.app.state.manager.sessions)
        start_ok(b)


def test_released_by_reconnect_with_same_device_id():
    with app(policy="first") as c, connect(c, ESP32) as b:
        with connect(c) as old:
            start_ok(old)
            expect_busy(b)
            with connect(c) as new:  # 同じ Device-Id の再接続: 古い接続は 4009 で閉じる
                with pytest.raises(WebSocketDisconnect) as e:
                    old.receive_json()
                assert e.value.code == 4009
                # 古い会話は、グループを塞がない
                assert not session_of(c, THINKLET).in_conversation
                start_ok(b)
                # 再接続した側は、いま B が会話中なので busy
                expect_busy(new)


# ------------------------------------------------------------------ 対象外のグループ
def test_ungrouped_or_non_exclusive_groups_are_unchanged():
    from tests.helpers import devices_data
    from thinklet_agent_server.devices.registry import DeviceRegistry

    data = devices_data()
    data["groups"]["demo"]["exclusive_conversation"] = False
    data["groups"]["demo"]["exclusive_policy"] = "first"  # 排他でなければ効かない
    with TestClient(make_app(RecordingFactory(), DeviceRegistry.from_dict(data))) as c:
        with connect(c) as a, connect(c, ESP32) as b:
            start_ok(a)
            start_ok(b)  # 同時に会話してよい

    data = devices_data()
    for d in data["devices"]:
        d.pop("group", None)
    with TestClient(make_app(RecordingFactory(), DeviceRegistry.from_dict(data))) as c:
        with connect(c) as a, connect(c, ESP32) as b:
            start_ok(a)
            start_ok(b)


# ------------------------------------------------------------------ 設定
def test_registry_policy_parsing():
    from thinklet_agent_server.devices.registry import DeviceConfigError, DeviceRegistry

    def reg(g):
        return DeviceRegistry.from_dict({"groups": {"g": g}, "devices": []})

    assert reg({"exclusive_conversation": True}).exclusive_policy("g") == "first"
    assert (
        reg({"exclusive_conversation": True, "exclusive_policy": "latest"}).exclusive_policy("g")
        == "latest"
    )
    assert reg({"exclusive_policy": "latest"}).exclusive_policy("g") is None  # 排他でない
    assert reg({}).exclusive_policy("g") is None
    assert reg({}).exclusive_policy(None) is None
    with pytest.raises(DeviceConfigError):
        reg({"exclusive_conversation": True, "exclusive_policy": "oldest"})


# ------------------------------------------------------------------ start 直後の stop
def test_stop_processed_before_registration_does_not_leave_a_conversation():
    # conversation.start の直後に conversation.stop が(登録より先に)処理されても、会話が残らない
    with app(policy="first", conversation_idle_timeout_ms=60_000) as c:
        with connect(c) as a, connect(c, ESP32) as b:
            session = session_of(c, THINKLET)

            async def start_then_stop():
                await session.handle_text('{"type": "conversation.start"}')
                await session.handle_text('{"type": "conversation.stop"}')  # 登録タスクより先

            c.portal.call(start_then_stop)
            wait_for(lambda: not session.starting)
            assert not session.in_conversation
            # stop への確認応答は返る(started は届かない)
            assert a.receive_json() == {"type": "conversation.ended", "reason": "client_request"}
            # 会話が残っていなければ、他のデバイスは開始できる
            start_ok(b)
