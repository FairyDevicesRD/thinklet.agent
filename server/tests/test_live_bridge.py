"""GeminiLiveBridge(Gemini はモック)と、Live の通知 → クライアントへのメッセージ。"""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from google.genai import types

from tests.helpers import THINKLET, example, headers, make_app
from tests.test_server_session import wait_for
from thinklet_agent_server.live.bridge import (
    GeminiLiveBridge,
    LiveUnavailableError,
    SessionLimitError,
)
from thinklet_agent_server.live.config_builder import build_live_config
from thinklet_agent_server.protocol.messages import ToolDecl
from thinklet_agent_server.session.state_emitter import strip_japanese_spaces


def sc(**kw) -> types.LiveServerMessage:
    return types.LiveServerMessage(server_content=types.LiveServerContent(**kw))


def audio_msg(data: bytes) -> types.LiveServerMessage:
    part = types.Part(inline_data=types.Blob(data=data, mime_type="audio/pcm;rate=24000"))
    return sc(model_turn=types.Content(parts=[part]))


def activity(kind: types.VoiceActivityType) -> types.LiveServerMessage:
    return types.LiveServerMessage(voice_activity=types.VoiceActivity(voice_activity_type=kind))


class FakeLiveSession:
    def __init__(self, turns: list[list[types.LiveServerMessage]]) -> None:
        self.turns = list(turns)
        self.sent: list[types.Blob] = []
        self.tool_responses: list = []

    async def send_realtime_input(self, audio: types.Blob | None = None, video=None) -> None:
        self.sent.append(audio if audio is not None else video)

    async def send_tool_response(self, function_responses) -> None:
        self.tool_responses.append(function_responses)

    async def receive(self):
        if not self.turns:
            await asyncio.sleep(3600)
        for m in self.turns.pop(0):
            yield m


class FakeConnect:
    def __init__(self, session: FakeLiveSession | None, error: Exception | None = None) -> None:
        self.session, self.error, self.exited = session, error, False

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self.session

    async def __aexit__(self, *exc) -> None:
        self.exited = True


class FakeClient:
    def __init__(self, connect: FakeConnect) -> None:
        self.connect_obj = connect
        self.calls: list[dict] = []
        self.aio = self
        self.live = self

    def connect(self, model: str, config) -> FakeConnect:
        self.calls.append({"model": model, "config": config})
        return self.connect_obj


class Events:
    def __init__(self) -> None:
        self.log: list[tuple] = []
        self.busy = False

    def is_busy(self) -> bool:
        return self.busy

    def __getattr__(self, name: str):
        async def record(*args):
            self.log.append((name, *args))

        return record


def bridge_for(session: FakeLiveSession | None, error: Exception | None = None):
    connect = FakeConnect(session, error)
    events = Events()
    client = FakeClient(connect)
    cfg = build_live_config("ペルソナ", [])
    return GeminiLiveBridge(client, "test-model", cfg, events, "t"), events, connect, client


# ------------------------------------------------------------------ config
def test_config_enables_transcription_compression_resumption_and_tools():
    tools = [
        ToolDecl(name="set_volume", description="音量", parameters={"type": "object"}),
        ToolDecl(name="ping"),
    ]
    cfg = build_live_config("あなたは助手です。", tools, resumption_handle="h1")
    assert cfg.response_modalities == ["AUDIO"]
    assert cfg.input_audio_transcription is not None
    assert cfg.output_audio_transcription is not None
    assert cfg.context_window_compression.sliding_window is not None
    assert cfg.session_resumption.handle == "h1"
    assert "あなたは助手です。" in cfg.system_instruction
    names = [d.name for d in cfg.tools[0].function_declarations]
    assert names == ["set_volume", "ping"]


def test_config_without_tools_has_no_tools():
    assert build_live_config("", []).tools is None


# ------------------------------------------------------------------ bridge
async def test_open_failure_raises_live_unavailable():
    b, _, _, _ = bridge_for(None, error=RuntimeError("403 permission"))
    with pytest.raises(LiveUnavailableError):
        await b.open()


async def test_send_audio_keeps_client_rate():
    fake = FakeLiveSession([])
    b, _, _, _ = bridge_for(fake)
    await b.open()
    await b.send_audio(b"\x01\x02", 24000)
    await b.close()
    assert fake.sent[0].mime_type == "audio/pcm;rate=24000"
    assert fake.sent[0].data == b"\x01\x02"


async def test_receive_dispatches_events_in_order_and_close_exits_context():
    fake = FakeLiveSession(
        [
            [
                activity(types.VoiceActivityType.ACTIVITY_START),
                sc(input_transcription=types.Transcription(text="こんにちは")),
                activity(types.VoiceActivityType.ACTIVITY_END),
                audio_msg(b"\x00\x01"),
                sc(output_transcription=types.Transcription(text="はい")),
                sc(output_transcription=types.Transcription(text="")),
                sc(interrupted=True),
                sc(turn_complete=True),
            ]
        ]
    )
    b, events, connect, client = bridge_for(fake)
    await b.open()
    await asyncio.sleep(0.2)
    await b.close()
    await b.close()  # 冪等
    assert [e[0] for e in events.log] == [
        "on_activity_start",
        "on_user_transcript",
        "on_activity_end",
        "on_audio",
        "on_agent_transcript",
        "on_interrupted",
        "on_turn_complete",
    ]
    assert client.calls[0]["model"] == "test-model"
    assert connect.exited


async def test_receive_error_reports_closed():
    class Boom(FakeLiveSession):
        async def receive(self):
            raise ConnectionError("1011")
            yield

    b, events, _, _ = bridge_for(Boom([]))
    await b.open()
    await asyncio.sleep(0.2)
    assert events.log[0][0] == "on_closed"
    assert isinstance(events.log[0][1], SessionLimitError)  # 再開ハンドルがなく、復帰できない
    await b.close()


# ------------------------------------------------------------------ transcript
def test_strip_japanese_spaces():
    assert strip_japanese_spaces("日本 の 歴史 について") == "日本の歴史について"
    assert strip_japanese_spaces("Hello world です") == "Hello world です"
    assert strip_japanese_spaces("音量を 30 にして") == "音量を 30 にして"


class ScriptedFactory:
    """Session に渡された events に、決まった通知を流す LiveBridge を返す。"""

    def __init__(self, script) -> None:
        self.script = script
        self.bridge = None

    def __call__(self, session, mode):
        events = session.live_events()
        script = self.script

        class B:
            audio: list = []
            tool_responses: list = []
            interrupts = 0
            video: list = []

            async def open(self) -> None:
                pass

            async def send_audio(self, pcm, rate) -> None:
                B.audio.append((pcm, rate))
                await script(events)

            async def send_tool_response(self, responses) -> None:
                B.tool_responses.append(responses)

            async def send_interrupt(self) -> None:
                B.interrupts += 1

            async def send_video(self, jpeg) -> None:
                B.video.append(jpeg)

            async def close(self) -> None:
                pass

        self.bridge = B
        return B()


def test_session_forwards_audio_and_builds_cumulative_transcripts():
    async def script(ev):
        await ev.on_activity_start()
        await ev.on_user_transcript("日本 の 歴史")
        await ev.on_activity_end()
        await ev.on_audio(b"\x05\x06")
        await ev.on_agent_transcript("は、")
        await ev.on_agent_transcript("長い")
        await ev.on_turn_complete()

    factory = ScriptedFactory(script)
    with TestClient(make_app(factory)) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            assert ws.receive_json()["type"] == "conversation.started"
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            msgs = []
            while not (msgs and msgs[-1] == {"type": "state", "state": "listening"}):
                m = ws.receive()
                msgs.append(m["bytes"] if m.get("bytes") is not None else json.loads(m["text"]))
            # 送出キュー(state と音声)の順序と、transcript の順序を、それぞれ確認する
            queue = [
                x["state"] if isinstance(x, dict) else "audio"
                for x in msgs
                if not isinstance(x, dict) or x["type"] == "state"
            ]
            assert queue == ["thinking", "speaking", "audio", "listening"]
            user = next(x for x in msgs if isinstance(x, dict) and x.get("role") == "user")
            assert user == {
                "type": "transcript",
                "turn_id": 1,
                "role": "user",
                "text": "日本の歴史",
                "final": True,
            }
            a = [x for x in msgs if isinstance(x, dict) and x.get("role") == "agent"]
            assert [(x["text"], x["final"], x["turn_id"]) for x in a] == [
                ("は、", False, 1),
                ("は、長い", False, 1),
                ("は、長い", True, 1),
            ]
            # listening は、音声(端数も)より後
            assert msgs.index({"type": "state", "state": "listening"}) > max(
                i for i, x in enumerate(msgs) if isinstance(x, bytes)
            )
    assert factory.bridge.audio == [(b"\x00\x00" * 640, 16000)]


def test_live_closed_error_ends_conversation_with_error():
    async def script(ev):
        await ev.on_closed(ConnectionError("1011"))

    with TestClient(make_app(ScriptedFactory(script))) as c:
        with c.websocket_connect("/v1/ws", headers=headers()) as ws:
            ws.send_json(example("hello-thinklet"))
            ws.receive_json()
            ws.send_json({"type": "conversation.start"})
            ws.receive_json()
            ws.send_bytes(b"\x01" + b"\x00\x00" * 640)
            assert ws.receive_json()["code"] == "live_unavailable"
            assert ws.receive_json() == {"type": "conversation.ended", "reason": "error"}
            manager = c.app.state.manager
            wait_for(lambda: not manager.sessions[THINKLET].in_conversation)


async def test_send_video_sends_jpeg_blob():
    fake = FakeLiveSession([])
    b, _, _, _ = bridge_for(fake)
    await b.open()
    await b.send_video(b"\xff\xd8jpeg")
    await b.close()
    assert (fake.sent[0].mime_type, fake.sent[0].data) == ("image/jpeg", b"\xff\xd8jpeg")


def test_snapshot_rule_is_added_only_when_the_tool_is_declared():
    with_tool = build_live_config("p", [ToolDecl(name="take_snapshot")]).system_instruction
    without = build_live_config("p", [ToolDecl(name="set_volume")]).system_instruction
    assert "take_snapshot" in with_tool and "take_snapshot" not in without


def test_status_rule_is_added_only_when_the_status_tool_is_declared():
    with_tool = build_live_config("p", [ToolDecl(name="get_device_status")]).system_instruction
    without = build_live_config("p", [ToolDecl(name="set_volume")]).system_instruction
    assert "get_device_status" in with_tool and "電池残量" in with_tool
    assert "get_device_status" not in without


def test_volume_rule_is_added_for_volume_tools_and_for_grouped_devices():
    own = build_live_config("p", [ToolDecl(name="volume_up")]).system_instruction
    assert "set_volume を1回だけ" in own and "続けて何度も呼ばない" in own
    grouped = build_live_config("p", [], remote=True).system_instruction  # 他のデバイスの音量
    assert "set_volume を1回だけ" in grouped
    plain = build_live_config("p", [ToolDecl(name="take_snapshot")]).system_instruction
    assert "set_volume" not in plain


def test_group_peers_are_listed_in_the_prompt_to_skip_list_devices():
    peers = [
        {
            "device": "アトム",
            "aliases": ["エーテス"],
            "online": True,
            "tools": [
                {
                    "name": "set_volume",
                    "description": "音量",
                    "parameters": {"properties": {"level": {}}},
                }
            ],
        },
        {"device": "オフライン", "aliases": [], "online": False, "tools": []},
    ]
    text = build_live_config("p", [], remote=True, peers=peers).system_instruction
    assert "アトム(別名: エーテス): set_volume(level)" in text
    assert "オフライン" not in text  # 接続していないデバイスは載せない
    assert "list_devices を呼ばずに" in text
    assert "アトム(別名" not in build_live_config("p", [], remote=True).system_instruction


def test_voice_is_set_only_when_configured():
    cfg = build_live_config("p", [], voice="Aoede")
    assert cfg.speech_config.voice_config.prebuilt_voice_config.voice_name == "Aoede"
    assert build_live_config("p", []).speech_config is None  # 未設定は、モデルの既定の声


def test_voice_comes_from_the_environment():
    from thinklet_agent_server.config import Settings

    assert Settings.from_env({"GEMINI_LIVE_VOICE": "Kore"}).gemini_live_voice == "Kore"
    assert Settings.from_env({}).gemini_live_voice is None
    assert Settings.from_env({"GEMINI_LIVE_VOICE": ""}).gemini_live_voice is None


def test_speaking_style_is_bright_and_polite_and_keeps_the_short_rule():
    text = build_live_config("p", []).system_instruction
    assert "明るく、はきはきと、親しみのある丁寧語で話す" in text
    assert "短く、作業の邪魔にならない口調" in text  # 既存の指示は、維持する


def test_photo_rule_only_when_take_photo_is_declared():
    both = build_live_config(
        "p", [ToolDecl(name="take_snapshot"), ToolDecl(name="take_photo", image=True)]
    ).system_instruction
    assert "take_photo を呼ぶ" in both and "take_snapshot" in both
    snap = build_live_config("p", [ToolDecl(name="take_snapshot")]).system_instruction
    assert "take_photo" not in snap
