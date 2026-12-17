"""ESP32(AtomS3R Cam)の映像の受け入れ: hello.ack の video、0x03 の転送、自分の take_snapshot。

サーバーに ESP32 専用の処理はなく、`capabilities.video` の宣言に従うことを確認する。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import ESP32, RecordingFactory, esp32_no_video_hello, example, make_app
from tests.test_live_bridge import ScriptedFactory
from tests.test_remote import calls_script, next_tool_call
from tests.test_server_session import connect, schema_for, wait_for
from thinklet_agent_server.live.bridge import ToolCallRequest

JPEG = b"\xff\xd8\xff\xe0camera"


def camera_hello(video: str = "stream") -> dict:
    """AtomS3R Cam の hello(カメラあり。センサーは長辺 640 まで)。"""
    hello = example("hello-esp32")
    hello["capabilities"]["video"] = video
    return hello


def open_esp32(client: TestClient, hello: dict):
    cm = client.websocket_connect(
        "/v1/ws",
        headers={
            "Authorization": "Bearer change-me-too",
            "Device-Id": ESP32,
            "Protocol-Version": "1",
        },
    )
    ws = cm.__enter__()
    ws.send_json(hello)
    return cm, ws, ws.receive_json()


def test_hello_ack_has_video_limits_for_the_camera_esp32():
    with TestClient(make_app(RecordingFactory())) as c:
        cm, ws, ack = open_esp32(c, camera_hello())
        try:
            schema_for("hello.ack").validate(ack)
            assert ack["video"] == {
                "fps": 1,
                "max_edge": 640,
                "snapshot_max_edge": 640,
                "jpeg_quality": 70,
            }
            # 上限は、カメラの最大(640)以下なので、クライアントはそのまま送れる
            assert ack["video"]["max_edge"] <= 640 and ack["video"]["snapshot_max_edge"] <= 640
        finally:
            cm.__exit__(None, None, None)


def test_video_stream_frames_from_esp32_reach_gemini():
    f = RecordingFactory()
    with TestClient(make_app(f)) as c:
        cm, ws, _ = open_esp32(c, camera_hello())
        try:
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json()["type"] == "conversation.started"
            ws.send_bytes(b"\x03" + JPEG)
            wait_for(lambda: f.bridges[0].video == [JPEG])
        finally:
            cm.__exit__(None, None, None)


def test_video_frames_are_dropped_when_esp32_declares_no_video():
    f = RecordingFactory()
    with TestClient(make_app(f)) as c, connect(c, ESP32, hello=False) as ws:
        ws.send_json(esp32_no_video_hello())
        schema_for("hello.ack").validate(ws.receive_json())
        ws.send_json({"type": "conversation.start"})
        assert ws.receive_json()["type"] == "conversation.started"
        ws.send_bytes(b"\x03" + JPEG)
        wait_for(lambda: c.app.state.manager.sessions[ESP32].dropped_frames == 1)
        assert f.bridges[0].video == []


def test_esp32_own_take_snapshot_returns_the_image_to_gemini():
    # ESP32 の会話で Gemini が take_snapshot を呼ぶ: tool_call → 0x04 → tool_result(画像つきの応答)
    factory = ScriptedFactory(calls_script(ToolCallRequest("s1", "take_snapshot", {})))
    with TestClient(make_app(factory)) as c:
        cm, ws, _ = open_esp32(c, camera_hello("snapshot"))
        try:
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json()["type"] == "conversation.started"
            ws.send_bytes(b"\x01" + b"\x00" * 1920)  # ScriptedFactory は音声を受けて台本を走らせる
            call = next_tool_call(ws)
            assert call["name"] == "take_snapshot" and "origin" not in call
            ws.send_bytes(b"\x04" + JPEG)  # 0x04 のあとに tool_result(protocol §5.3)
            ws.send_json(
                {"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {}}
            )
            wait_for(lambda: factory.bridge.tool_responses)
            (r,) = factory.bridge.tool_responses[0]
            assert r.name == "take_snapshot" and r.image_jpeg == JPEG
        finally:
            cm.__exit__(None, None, None)
