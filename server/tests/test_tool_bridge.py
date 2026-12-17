"""ToolBridge(tool_call / tool_result、タイムアウト、take_snapshot)。"""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient
from google.genai import types

from tests.helpers import example, headers, make_app
from tests.test_live_bridge import (
    FakeLiveSession,
    ScriptedFactory,
    bridge_for,
    sc,
)
from tests.test_server_session import wait_for
from thinklet_agent_server.live.bridge import ToolCallRequest, ToolResponse
from thinklet_agent_server.session.tool_bridge import ToolBridge


class FakeSession:
    tag = "t"

    def __init__(self, timeout_ms: int = 1000) -> None:
        self.settings = SimpleNamespace(tool_timeout_ms=timeout_ms)
        self.out: list[dict] = []

    async def send(self, msg) -> None:
        self.out.append(msg)

    async def send_error(self, code, message, fatal=False) -> None:
        self.out.append({"type": "error", "code": code})


async def settle() -> None:
    await asyncio.sleep(0.01)


# ------------------------------------------------------------------ ToolBridge 単体
async def test_call_sends_tool_call_and_returns_result():
    s = FakeSession()
    tb = ToolBridge(s)
    task = asyncio.create_task(tb.call("set_volume", {"level": 30}))
    await settle()
    assert s.out[0] == {
        "type": "tool_call",
        "call_id": "c-1",
        "name": "set_volume",
        "args": {"level": 30},
    }
    tb.on_tool_result("c-1", True, {"level": 30}, None)
    out = await task
    assert (out.ok, out.result) == (True, {"level": 30})
    assert tb.pending_count == 0


async def test_failed_result_and_origin():
    s = FakeSession()
    tb = ToolBridge(s)
    origin = {"device_id": "thinklet-001", "name": "シンクレット"}
    task = asyncio.create_task(tb.call("set_volume", {}, origin=origin))
    await settle()
    assert s.out[0]["origin"] == origin
    tb.on_tool_result("c-1", False, None, "camera busy")
    out = await task
    assert (out.ok, out.error) == (False, "camera busy")


async def test_timeout_sends_error_and_fails():
    s = FakeSession(timeout_ms=50)
    out = await ToolBridge(s).call("slow", {})
    assert (out.ok, out.error) == (False, "tool_timeout")
    assert s.out[-1] == {"type": "error", "code": "tool_timeout"}


async def test_call_ids_are_unique_and_results_match_by_id():
    s = FakeSession()
    tb = ToolBridge(s)
    t1 = asyncio.create_task(tb.call("a", {}))
    t2 = asyncio.create_task(tb.call("b", {}))
    await settle()
    assert [m["call_id"] for m in s.out] == ["c-1", "c-2"]
    tb.on_tool_result("c-2", True, "B", None)  # 順序が入れ替わってもよい
    tb.on_tool_result("c-1", True, "A", None)
    assert (await t1).result == "A"
    assert (await t2).result == "B"


async def test_unknown_or_late_result_is_ignored():
    tb = ToolBridge(FakeSession())
    tb.on_tool_result("c-99", True, None, None)  # 例外にならない
    s = FakeSession(timeout_ms=20)
    tb2 = ToolBridge(s)
    await tb2.call("x", {})
    tb2.on_tool_result("c-1", True, None, None)  # タイムアウト後の結果


async def test_snapshot_attaches_to_pending_take_snapshot_only():
    s = FakeSession()
    tb = ToolBridge(s)
    assert tb.on_snapshot(b"jpg") is False  # 保留中の呼び出しがない
    task = asyncio.create_task(tb.call("take_snapshot", {}))
    await settle()
    assert tb.on_snapshot(b"\xff\xd8jpeg") is True
    tb.on_tool_result("c-1", True, {"ok": 1}, None)
    out = await task
    assert out.snapshot == b"\xff\xd8jpeg"


async def test_snapshot_not_attached_to_other_tools():
    tb = ToolBridge(FakeSession())
    task = asyncio.create_task(tb.call("set_volume", {}))
    await settle()
    assert tb.on_snapshot(b"jpg") is False
    tb.on_tool_result("c-1", True, None, None)
    assert (await task).snapshot is None


# ------------------------------------------------------------------ Gemini ↔ クライアント(結合)
def tool_factory(name: str = "set_volume", args: dict | None = None) -> ScriptedFactory:
    async def script(ev):
        await ev.on_activity_start()
        await ev.on_activity_end()
        await ev.on_tool_calls([ToolCallRequest("g1", name, args or {"level": 30})])
        await ev.on_turn_complete()  # Live は、ツール呼び出しの時点で turnComplete を送る

    return ScriptedFactory(script)


def run_session(factory, steps, **settings):
    with TestClient(make_app(factory, **settings)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json()["type"] == "conversation.started"
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            steps(ws)


def test_tool_call_is_relayed_and_result_goes_back_to_gemini():
    factory = tool_factory()

    def steps(ws):
        assert ws.receive_json() == {"type": "state", "state": "thinking"}
        call = ws.receive_json()
        assert call == {
            "type": "tool_call",
            "call_id": "c-1",
            "name": "set_volume",
            "args": {"level": 30},
        }
        ws.send_json({"type": "tool_result", "call_id": "c-1", "ok": True, "result": {"level": 30}})
        import time

        end = time.monotonic() + 2
        while not factory.bridge.tool_responses and time.monotonic() < end:
            time.sleep(0.01)

    run_session(factory, steps)
    (r,) = factory.bridge.tool_responses[0]
    assert (r.id, r.name, r.response, r.image_jpeg) == (
        "g1",
        "set_volume",
        {"result": {"level": 30}},
        None,
    )


def test_failed_tool_result_returns_error_to_gemini():
    factory = tool_factory()

    def steps(ws):
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "tool_result", "call_id": "c-1", "ok": False, "error": "camera busy"})
        import time

        end = time.monotonic() + 2
        while not factory.bridge.tool_responses and time.monotonic() < end:
            time.sleep(0.01)

    run_session(factory, steps)
    assert factory.bridge.tool_responses[0][0].response == {"error": "camera busy"}


def test_tool_timeout_notifies_client_and_gemini():
    factory = tool_factory()
    seen = {}

    def steps(ws):
        ws.receive_json()  # thinking
        ws.receive_json()  # tool_call
        seen["err"] = ws.receive_json()
        import time

        end = time.monotonic() + 2
        while not factory.bridge.tool_responses and time.monotonic() < end:
            time.sleep(0.01)

    run_session(factory, steps, tool_timeout_ms=100)
    assert seen["err"]["code"] == "tool_timeout"
    assert factory.bridge.tool_responses[0][0].response == {"error": "tool_timeout"}


def test_snapshot_goes_into_tool_response_parts():
    factory = tool_factory("take_snapshot", {})

    def steps(ws):
        ws.receive_json()
        ws.receive_json()
        ws.send_bytes(b"\x04" + b"\xff\xd8JPEG")  # 0x04 のあとに tool_result
        ws.send_json({"type": "tool_result", "call_id": "c-1", "ok": True, "result": {}})
        import time

        end = time.monotonic() + 2
        while not factory.bridge.tool_responses and time.monotonic() < end:
            time.sleep(0.01)

    run_session(factory, steps)
    (r,) = factory.bridge.tool_responses[0]
    assert r.image_jpeg == b"\xff\xd8JPEG"
    assert r.response == {"result": {}}


def test_snapshot_missing_returns_error_to_gemini():
    factory = tool_factory("take_snapshot", {})

    def steps(ws):
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "tool_result", "call_id": "c-1", "ok": True, "result": {}})
        import time

        end = time.monotonic() + 2
        while not factory.bridge.tool_responses and time.monotonic() < end:
            time.sleep(0.01)

    run_session(factory, steps)
    (r,) = factory.bridge.tool_responses[0]
    assert r.image_jpeg is None
    assert "error" in r.response


def test_snapshot_frame_after_result_is_not_used_for_it():
    # 0x04 が tool_result の後に届いても、その呼び出しには使われない(順序の規則)
    factory = tool_factory("take_snapshot", {})

    def steps(ws):
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"type": "tool_result", "call_id": "c-1", "ok": True, "result": {}})
        ws.send_bytes(b"\x04" + b"late")
        import time

        end = time.monotonic() + 2
        while not factory.bridge.tool_responses and time.monotonic() < end:
            time.sleep(0.01)

    run_session(factory, steps)
    assert factory.bridge.tool_responses[0][0].image_jpeg is None


def test_bridge_sends_function_response_with_image_part():
    fake = FakeLiveSession([])
    b, _, _, _ = bridge_for(fake)

    async def go():
        await b.open()
        await b.send_tool_response(
            [
                ToolResponse("g1", "take_snapshot", {"result": {}}, b"jpg"),
                ToolResponse("g2", "set_volume", {"error": "x"}),
            ]
        )
        await b.close()

    asyncio.run(go())
    (frs,) = fake.tool_responses
    assert frs[0].id == "g1"
    part = frs[0].parts[0].inline_data
    assert (part.mime_type, part.data) == ("image/jpeg", b"jpg")
    assert frs[1].parts is None and frs[1].response == {"error": "x"}


def test_bridge_dispatches_tool_calls_and_cancellations():
    msgs = [
        types.LiveServerMessage(
            tool_call=types.LiveServerToolCall(
                function_calls=[types.FunctionCall(id="g1", name="set_volume", args={"level": 5})]
            )
        ),
        types.LiveServerMessage(
            tool_call_cancellation=types.LiveServerToolCallCancellation(ids=["g1"])
        ),
        sc(turn_complete=True),
    ]
    fake = FakeLiveSession([msgs])
    b, events, _, _ = bridge_for(fake)

    async def go():
        await b.open()
        await asyncio.sleep(0.1)
        await b.close()

    asyncio.run(go())
    assert events.log[0] == ("on_tool_calls", [ToolCallRequest("g1", "set_volume", {"level": 5})])
    assert events.log[1] == ("on_tool_cancellation", ["g1"])


# ------------------------------------------------------------------ 同じツールの連打の歯止め
def test_repeated_same_tool_calls_are_stopped_before_reaching_the_device():
    from thinklet_agent_server.session import session as session_mod  # noqa: F401

    async def script(ev):
        for i in range(7):  # Gemini が、volume_down を続けて呼ぶ(実機の通しで、10回出た)
            await ev.on_tool_calls([ToolCallRequest(f"g{i}", "volume_down", {})])
            await asyncio.sleep(0.02)

    factory = ScriptedFactory(script)
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            ws.receive_json()
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            reached = 0
            while reached < 4:  # 届くのは、4回まで
                m = ws.receive()
                if m.get("text") and '"tool_call"' in m["text"]:
                    reached += 1
                    call = json.loads(m["text"])
                    done = {"type": "tool_result", "call_id": call["call_id"], "ok": True}
                    ws.send_json({**done, "result": {}})
            wait_for(lambda: len(factory.bridge.tool_responses) == 7)  # 残りは、すぐ止められる
    assert reached == 4  # TOOL_REPEAT_LIMIT(5回目以降は、デバイスに届かない)
    responses = [r.response for (r,) in factory.bridge.tool_responses]
    assert sum(1 for r in responses if r.get("error") == "too_many_calls") == 3
    assert all("ユーザー" in r["message"] for r in responses if "error" in r)


def _bare_session():
    from types import SimpleNamespace

    from thinklet_agent_server.session.session import Session

    s = Session.__new__(Session)
    s.device = SimpleNamespace(id="t")
    s.id = "s-test"
    return s


def test_repeat_guard_counts_per_tool_and_per_remote_target(monkeypatch):
    from thinklet_agent_server.session.session import Conversation

    s = _bare_session()
    conv = Conversation("open")
    other = ToolCallRequest("x", "set_volume", {"level": 1})
    for _ in range(4):
        assert s._tool_repeat_exceeded(conv, ToolCallRequest("a", "volume_down", {})) is False
    assert s._tool_repeat_exceeded(conv, ToolCallRequest("a", "volume_down", {})) is True
    assert s._tool_repeat_exceeded(conv, other) is False  # 別のツールは数えない
    for _ in range(4):
        call = ToolCallRequest(
            "b", "call_device_tool", {"device": "アトム", "tool": "volume_up", "args": {}}
        )
        assert s._tool_repeat_exceeded(conv, call) is False
    other_target = ToolCallRequest(
        "c", "call_device_tool", {"device": "シンクレット", "tool": "volume_up", "args": {}}
    )
    assert s._tool_repeat_exceeded(conv, other_target) is False  # 宛先ごとに数える


def test_repeat_guard_window_expires(monkeypatch):
    from thinklet_agent_server.session import session as session_mod
    from thinklet_agent_server.session.session import Conversation

    monkeypatch.setattr(session_mod, "TOOL_REPEAT_WINDOW_S", 0.05)
    s = _bare_session()
    conv = Conversation("open")
    call = ToolCallRequest("a", "volume_up", {})
    assert [s._tool_repeat_exceeded(conv, call) for _ in range(5)] == [False] * 4 + [True]
    time.sleep(0.08)
    assert s._tool_repeat_exceeded(conv, call) is False  # 窓が過ぎたら、また呼べる


async def test_snapshot_after_tool_result_is_not_attached_to_completed_call():
    tb = ToolBridge(FakeSession())
    task = asyncio.create_task(tb.call("take_snapshot", {}))
    await settle()
    tb.on_tool_result("c-1", True, {"ok": 1}, None)  # 結果が先に届いた(待つ側はまだ再開していない)
    assert tb.on_snapshot(b"\xff\xd8jpeg") is False  # 画像は結果より前でなければならない
    assert (await task).snapshot is None
