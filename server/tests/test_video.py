"""映像ストリーム(0x03)とスナップショット(0x04)の受け付け。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import (
    ESP32,
    THINKLET,
    RecordingFactory,
    esp32_no_video_hello,
    example,
    headers,
    make_app,
)
from tests.test_server_session import wait_for
from thinklet_agent_server.session import session as session_mod

JPEG = b"\xff\xd8\xff\xe0JFIF" + b"\x00" * 100


def run(device, factory, steps, hello=None):
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers(device)) as ws:
            ws.send_json(
                hello or example("hello-thinklet" if device == THINKLET else "hello-esp32")
            )
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json()["type"] == "conversation.started"
            steps(ws, c.app.state.manager.sessions[device])


def test_stream_frames_are_forwarded_to_live_in_order():
    factory = RecordingFactory()

    def steps(ws, session):
        for i in range(3):
            ws.send_bytes(b"\x03" + JPEG + bytes([i]))
        wait_for(lambda: factory.bridges[0].video and factory.bridges[0].video[-1][-1] == 2)

    run(THINKLET, factory, steps)
    last_bytes = [v[-1] for v in factory.bridges[0].video]
    assert last_bytes == sorted(last_bytes) and last_bytes[-1] == 2  # 順序は保たれ、最新が届く


def test_video_backlog_keeps_only_the_latest_frame():
    class Slow(RecordingFactory):
        def __call__(self, session, mode):
            import asyncio

            b = super().__call__(session, mode)
            original = b.send_video

            async def slow(jpeg):
                await asyncio.sleep(0.2)  # Live への送信が遅い
                await original(jpeg)

            b.send_video = slow
            return b

    factory = Slow()

    def steps(ws, session):
        for i in range(30):  # 30 枚を一気に送る
            ws.send_bytes(b"\x03" + JPEG + bytes([i]))
        wait_for(lambda: factory.bridges[0].video and factory.bridges[0].video[-1][-1] == 29)
        assert len(factory.bridges[0].video) <= 5  # 積み上げず、古いものは捨てる
        assert session.dropped_frames >= 25

    run(THINKLET, factory, steps)


def test_media_frames_before_hello_are_dropped_without_error():
    with TestClient(make_app(RecordingFactory())) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_bytes(b"\x04" + JPEG)  # hello の前
            ws.send_json(example("hello-thinklet"))
            assert ws.receive_json()["type"] == "hello.ack"


def test_stream_frames_are_dropped_when_client_declared_no_video():
    factory = RecordingFactory()

    def steps(ws, session):
        ws.send_bytes(b"\x03" + JPEG)
        wait_for(lambda: session.dropped_frames == 1)
        assert factory.bridges[0].video == []

    run(ESP32, factory, steps, hello=esp32_no_video_hello())


def test_stream_frames_are_dropped_when_client_declared_snapshot_only():
    factory = RecordingFactory()
    hello = example("hello-thinklet")
    hello["capabilities"]["video"] = "snapshot"

    def steps(ws, session):
        ws.send_bytes(b"\x03" + JPEG)
        wait_for(lambda: session.dropped_frames == 1)
        assert factory.bridges[0].video == []

    run(THINKLET, factory, steps, hello)


def test_non_jpeg_and_oversized_frames_are_dropped(monkeypatch):
    monkeypatch.setattr(session_mod, "MAX_VIDEO_FRAME_BYTES", 1000)
    factory = RecordingFactory()

    def steps(ws, session):
        ws.send_bytes(b"\x03" + b"not a jpeg")
        ws.send_bytes(b"\x03" + JPEG + b"\x00" * 2000)
        ws.send_bytes(b"\x03" + JPEG)  # これだけが通る
        wait_for(lambda: len(factory.bridges[0].video) == 1)
        assert session.dropped_frames == 2

    run(THINKLET, factory, steps)


def test_invalid_snapshot_is_not_attached_to_the_tool_call():
    from tests.test_live_bridge import ScriptedFactory
    from thinklet_agent_server.live.bridge import ToolCallRequest

    async def script(ev):
        await ev.on_tool_calls([ToolCallRequest("g1", "take_snapshot", {})])

    factory = ScriptedFactory(script)

    def steps(ws, session):
        call = None
        while call is None:
            m = ws.receive()
            if m.get("text") and '"tool_call"' in m["text"]:
                import json

                call = json.loads(m["text"])
        ws.send_bytes(b"\x04" + b"not a jpeg")
        ws.send_json({"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}})
        wait_for(lambda: factory.bridge.tool_responses)

    # ScriptedFactory は send_audio で script を走らせるので、音声を1つ送る
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            ws.receive_json()
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            steps(ws, None)
    (r,) = factory.bridge.tool_responses[0]
    assert r.image_jpeg is None and "error" in r.response
