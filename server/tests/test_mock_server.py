"""モックサーバー(scripts/mock_server.py)が、プロトコルの規則どおりに応答することを確認する。"""

import asyncio
import contextlib
import importlib.util
import json
import logging
import math
import struct
import sys
from pathlib import Path

import httpx
import pytest
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from tests.helpers import devices_file_with_policy, esp32_no_video_hello

ROOT = Path(__file__).resolve().parents[1]

# 音声アセットは、リポジトリに含めない(macOS の say で生成する)。なければ、このモジュールは省略する
pytestmark = pytest.mark.skipif(
    not (ROOT / "scripts" / "mock_assets" / "manifest.json").is_file(),
    reason="先に scripts/make_mock_assets.py を実行(macOS の say と ffmpeg が必要)",
)
PROTOCOL = ROOT.parent / "protocol"

_spec = importlib.util.spec_from_file_location("mock_server", ROOT / "scripts" / "mock_server.py")
mock_server = importlib.util.module_from_spec(_spec)
sys.modules["mock_server"] = mock_server  # dataclass が、モジュールを引くため
_spec.loader.exec_module(mock_server)

THINKLET = "thinklet-001"
ESP32 = "aa:bb:cc:dd:ee:ff"
TOKENS = {THINKLET: "change-me", ESP32: "change-me-too"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def example(name: str) -> dict:
    return json.loads(
        (PROTOCOL / "examples" / "valid" / f"{name}.json").read_text(encoding="utf-8")
    )


def pcm_frame(loud: bool, ms: int = 40, rate: int = 16000) -> bytes:
    n = rate * ms // 1000
    amp = 4000 if loud else 10
    return b"".join(struct.pack("<h", int(amp * math.sin(i / 8))) for i in range(n))


class Client:
    """受信メッセージを、順序つきで記録するテスト用クライアント。"""

    def __init__(self, ws):
        self.ws = ws
        self.log: list[tuple[str, object]] = []
        self.closed: ConnectionClosed | None = None
        self._cond = asyncio.Condition()
        self._task = asyncio.create_task(self._reader())

    async def _reader(self):
        try:
            async for m in self.ws:
                self.log.append(("bin", m) if isinstance(m, bytes) else ("json", json.loads(m)))
                async with self._cond:
                    self._cond.notify_all()
        except ConnectionClosed as e:
            self.closed = e
        finally:
            async with self._cond:
                self._cond.notify_all()

    def jsons(self, type_: str | None = None) -> list[dict]:
        return [m for k, m in self.log if k == "json" and (type_ is None or m["type"] == type_)]

    def index(self, pred) -> int:
        for i, (k, m) in enumerate(self.log):
            if k == "json" and pred(m):
                return i
        raise AssertionError("該当するメッセージがありません")

    def audio_frames(self) -> int:
        return sum(1 for k, m in self.log if k == "bin" and m[0] == 0x02)

    async def wait(self, pred, timeout: float = 5.0):
        async with asyncio.timeout(timeout):
            async with self._cond:
                await self._cond.wait_for(lambda: pred(self))

    async def wait_json(self, type_: str, timeout: float = 5.0, **match) -> dict:
        def found(c: "Client"):
            return any(all(m.get(k) == v for k, v in match.items()) for m in c.jsons(type_))

        await self.wait(found, timeout)
        return next(m for m in self.jsons(type_) if all(m.get(k) == v for k, v in match.items()))

    async def send(self, msg: dict):
        await self.ws.send(json.dumps(msg))

    async def send_frame(self, kind: int, payload: bytes):
        await self.ws.send(bytes([kind]) + payload)

    async def no_message_for(self, seconds: float) -> bool:
        n = len(self.log)
        await asyncio.sleep(seconds)
        return len(self.log) == n


@contextlib.asynccontextmanager
async def running(**overrides):
    cfg = mock_server.Config(
        host="127.0.0.1",
        port=0,
        devices_file=ROOT / "config" / "devices.example.yaml",  # ローカル非依存
        speed=40.0,
        trigger="timer",
        utterance_ms=300,
        live_delay_ms=20,
        scenario="plain",
    )
    for k, v in overrides.items():
        setattr(cfg, k, v)
    async with mock_server.serve_mock(cfg) as (mock, ws_server):
        port = ws_server.sockets[0].getsockname()[1]
        yield mock, port


@contextlib.asynccontextmanager
async def client(port: int, device: str = THINKLET, hello: str | None = "auto", **headers):
    h = {"Authorization": f"Bearer {TOKENS[device]}", "Device-Id": device, "Protocol-Version": "1"}
    h.update(headers)
    async with connect(f"ws://127.0.0.1:{port}/v1/ws", additional_headers=h) as ws:
        c = Client(ws)
        if hello:
            await c.send(example("hello-thinklet" if device == THINKLET else "hello-esp32"))
            await c.wait_json("hello.ack")
        try:
            yield c
        finally:
            c._task.cancel()


async def start_conversation(c: Client, mode: str | None = None) -> dict:
    await c.send({"type": "conversation.start", **({"mode": mode} if mode else {})})
    return await c.wait_json("conversation.started")


async def say(
    c: Client, ms: int = 480, loud: bool = True, kind: int = 0x01, device: str = THINKLET
):
    """ユーザーの発話(音声フレーム)を送る。無音を足して、発話の終わりを伝える。"""
    if device == THINKLET:
        frames = [pcm_frame(loud)] * (ms // 40) + [pcm_frame(False)] * 20
    else:
        frames = [b"\x01" * 180] * (ms // 60 + 1)  # opus(60ms)。モックは中身を見ない
    for f in frames:
        await c.send_frame(kind, f)


@pytest.fixture(autouse=True)
def no_schema_errors(caplog):
    """モックが送るメッセージが、スキーマに合わなかったときのエラーログがないこと。"""
    caplog.set_level(logging.INFO, logger="mock")
    yield
    bad = [r.message for r in caplog.records if r.levelno >= logging.ERROR]
    assert not bad, bad


# ======================================================================================
# 接続・認証・hello
# ======================================================================================
async def test_auth_failure_is_http_401():
    async with running() as (_, port):
        for headers in (
            {"Authorization": "Bearer wrong", "Device-Id": THINKLET},
            {"Device-Id": THINKLET},
        ):
            with pytest.raises(InvalidStatus) as e:
                async with connect(f"ws://127.0.0.1:{port}/v1/ws", additional_headers=headers):
                    pass
            assert e.value.response.status_code == 401


async def test_hello_ack_thinklet_has_video_and_pcm():
    async with running() as (_, port), client(port, hello=None) as c:
        await c.send(example("hello-thinklet"))
        ack = await c.wait_json("hello.ack")
        assert ack["audio_down"] == {"codec": "pcm16", "sample_rate": 24000, "channels": 1}
        assert ack["video"]["snapshot_max_edge"] == 1280


async def test_hello_ack_esp32_has_opus_and_no_video():
    async with running() as (_, port), client(port, ESP32, hello=None) as c:
        await c.send(esp32_no_video_hello())
        ack = await c.wait_json("hello.ack")
        assert ack["audio_down"] == {
            "codec": "opus",
            "sample_rate": 24000,
            "channels": 1,
            "frame_ms": 60,
        }
        assert "video" not in ack


async def test_hello_device_id_mismatch_is_fatal():
    async with running() as (_, port), client(port, hello=None) as c:
        hello = example("hello-thinklet")
        hello["device"]["id"] = "someone-else"
        await c.send(hello)
        err = await c.wait_json("error")
        assert err["code"] == "bad_request" and err["fatal"] is True


async def test_protocol_version_mismatch_closes_4002():
    async with running() as (_, port), client(port, hello=None, **{"Protocol-Version": "2"}) as c:
        await c.wait(lambda c: c.closed is not None)
        assert c.closed.rcvd.code == 4002


async def test_same_device_id_replaces_old_connection_4009():
    async with running() as (_, port), client(port) as first, client(port) as second:
        await first.wait(lambda c: c.closed is not None)
        assert first.closed.rcvd.code == 4009
        assert second.closed is None


# ======================================================================================
# 会話の流れ
# ======================================================================================
async def test_audio_before_started_is_dropped():
    async with running(live_delay_ms=1000, speed=10.0) as (mock, port), client(port) as c:
        await c.send({"type": "conversation.start"})
        await say(c)  # started より前に送る(プロトコル違反)
        await c.wait_json("conversation.started")
        assert mock.sessions[THINKLET].stats["dropped_before_started"] > 0
        assert c.audio_frames() == 0  # それに対する応答は始まらない
        assert not c.jsons("transcript")


async def test_plain_turn_follows_state_rules_and_ordering():
    async with running() as (_, port), client(port) as c:
        started = await start_conversation(c)
        assert started["mode"] == "open"  # hello の capabilities.duplex: full から決まる
        await say(c)
        await c.wait_json("state", state="listening")
        # ユーザーの transcript → thinking → speaking → 音声 → agent の final → listening
        i_user = c.index(lambda m: m["type"] == "transcript" and m["role"] == "user")
        i_think = c.index(lambda m: m["type"] == "state" and m["state"] == "thinking")
        i_speak = c.index(lambda m: m["type"] == "state" and m["state"] == "speaking")
        i_final = c.index(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"]
        )
        i_listen = c.index(lambda m: m["type"] == "state" and m["state"] == "listening")
        assert i_user < i_think < i_speak < i_final < i_listen
        # すべての音声(0x02)が、speaking の後、listening の前に届く
        audio_idx = [i for i, (k, m) in enumerate(c.log) if k == "bin" and m[0] == 0x02]
        assert audio_idx and i_speak < audio_idx[0] and audio_idx[-1] < i_listen
        # transcript(agent)は累積。user の turn_id と同じ
        agent = [m for m in c.jsons("transcript") if m["role"] == "agent"]
        assert all(b["text"].startswith(a["text"]) for a, b in zip(agent, agent[1:], strict=False))
        assert {m["turn_id"] for m in c.jsons("transcript")} == {1}
        # pcm16 の下りは 24kHz の 40ms(1920 バイト)
        assert len(c.log[audio_idx[0]][1]) == 1 + 1920


async def test_energy_trigger_detects_speech_end_by_silence():
    async with running(trigger="energy") as (_, port), client(port) as c:
        await start_conversation(c)
        for _ in range(5):  # 無音だけでは、ターンは始まらない
            await c.send_frame(0x01, pcm_frame(False))
        assert await c.no_message_for(0.2)
        await say(c, ms=480)
        await c.wait_json("state", state="listening")


async def test_esp32_opus_half_duplex_audio_is_opus_packets():
    async with running() as (_, port), client(port, ESP32) as c:
        started = await start_conversation(c)
        assert started["mode"] == "half_duplex"
        await say(c, device=ESP32)
        await c.wait_json("state", state="listening")
        frames = [m[1:] for k, m in c.log if k == "bin" and m[0] == 0x02]
        assert frames and all(100 <= len(f) <= 260 for f in frames)  # 24 kbps・60ms ≒ 180 バイト


async def test_half_duplex_violation_is_detected():
    async with running(scenario="long") as (mock, port), client(port, ESP32) as c:
        await start_conversation(c)
        await say(c, device=ESP32)
        await c.wait_json("state", state="speaking")
        await c.send_frame(0x01, b"\x01" * 180)  # 半二重で、speaking 中に送ってはいけない
        await c.send_frame(0x01, b"\x01" * 180)
        await asyncio.sleep(0.1)
        assert mock.sessions[ESP32].stats["half_duplex_violations"] >= 1


# ======================================================================================
# ツール
# ======================================================================================
async def test_tool_turn_stays_thinking_until_tool_result():
    async with running(scenario="tool") as (_, port), client(port) as c:
        await start_conversation(c)
        await say(c)
        call = await c.wait_json("tool_call")
        assert call["name"] == "set_volume" and call["args"] == {"level": 30}
        assert "origin" not in call
        assert await c.no_message_for(0.2)  # tool_result まで、speaking にも listening にもならない
        assert c.audio_frames() == 0
        assert not c.jsons("state")[1:] and c.jsons("state")[0]["state"] == "thinking"
        await c.send(
            {"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": {"level": 30}}
        )
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert final["text"] == "音量を三十パーセントにしました。"


async def test_tool_failure_and_timeout_use_failure_reply():
    async with running(scenario="tool") as (_, port), client(port) as c:
        await start_conversation(c)
        await say(c)
        call = await c.wait_json("tool_call")
        await c.send(
            {"type": "tool_result", "call_id": call["call_id"], "ok": False, "error": "busy"}
        )
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert final["text"] == "すみません、操作に失敗しました。"
    async with running(scenario="tool", tool_timeout_ms=200) as (_, port), client(port) as c:
        await start_conversation(c)
        await say(c)
        err = await c.wait_json("error")
        assert err["code"] == "tool_timeout" and err["fatal"] is False
        await c.wait_json("state", state="listening")


async def test_esp32_camera_gets_video_limits_and_can_take_a_snapshot():
    # AtomS3R Cam(映像あり): hello.ack に video が載り、take_snapshot のシナリオが動く
    from tests.test_esp32_video import camera_hello

    async with (
        running(scenario="snapshot") as (_, port),
        client(port, ESP32, hello=None) as c,
    ):
        await c.send(camera_hello())
        ack = await c.wait_json("hello.ack")
        assert (ack["video"]["max_edge"], ack["video"]["snapshot_max_edge"]) == (640, 640)
        await start_conversation(c)
        await c.send_frame(0x03, JPEG)  # 映像ストリーム
        await say(c, device=ESP32)
        call = await c.wait_json("tool_call")
        assert call["name"] == "take_snapshot"
        await c.send_frame(0x04, JPEG)
        await c.send({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert "写真を確認しました" in final["text"]


async def test_snapshot_requires_0x04_before_tool_result(caplog):
    async with running(scenario="snapshot") as (_, port), client(port) as c:
        await start_conversation(c)
        await say(c)
        call = await c.wait_json("tool_call")
        assert call["name"] == "take_snapshot"
        await c.send_frame(0x04, JPEG)  # スナップショットを先に送り、その後に tool_result
        await c.send({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert "写真を確認しました" in final["text"]
    # 0x04 を送らずに tool_result(ok)を返すと、プロトコル違反として失敗の応答になる
    async with running(scenario="snapshot") as (_, port), client(port) as c:
        await start_conversation(c)
        await say(c)
        call = await c.wait_json("tool_call")
        await c.send({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert final["text"] == "すみません、操作に失敗しました。"
    assert any("0x04" in r.message for r in caplog.records)
    caplog.clear()  # 意図したエラーログなので、autouse の検査から外す


async def test_photo_scenario_calls_the_image_tool_and_needs_0x04(caplog):
    # rev4: hello-esp32 の take_photo(image: true)。take_snapshot と同じく、0x04 が先
    async with running(scenario="photo") as (_, port), client(port, ESP32) as c:
        await start_conversation(c)
        await say(c, device=ESP32)
        call = await c.wait_json("tool_call")
        assert call["name"] == "take_photo"
        await c.send_frame(0x04, JPEG)
        await c.send({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert "失敗" not in final["text"]
    async with running(scenario="photo") as (_, port), client(port, ESP32) as c:
        await start_conversation(c)
        await say(c, device=ESP32)
        call = await c.wait_json("tool_call")
        await c.send({"type": "tool_result", "call_id": call["call_id"], "ok": True})
        await c.wait_json("state", state="listening")
        final = [m for m in c.jsons("transcript") if m["role"] == "agent" and m["final"]][0]
        assert final["text"] == "すみません、操作に失敗しました。"
    caplog.clear()  # 意図したエラーログ


async def test_photo_scenario_falls_back_to_plain_without_image_tool():
    async with running(scenario="photo") as (_, port), client(port) as c:  # THINKLET は宣言なし
        await start_conversation(c)
        await say(c)
        await c.wait_json("state", state="listening")
        assert not c.jsons("tool_call")


# ======================================================================================
# 割り込み・終了・タイムアウト・preempted
# ======================================================================================
async def test_interrupt_flushes_and_returns_to_listening():
    async with running(scenario="long", speed=10.0) as (_, port), client(port) as c:
        await start_conversation(c)
        await say(c)
        # agent の transcript が1件届くまで話させてから、割り込む
        await c.wait(lambda c: any(m["role"] == "agent" for m in c.jsons("transcript")), timeout=10)
        await c.send({"type": "interrupt"})
        await c.wait_json("audio.flush")
        await c.wait_json("state", state="listening")
        assert c.index(lambda m: m["type"] == "audio.flush") < c.index(
            lambda m: m["type"] == "state" and m["state"] == "listening"
        )
        n = c.audio_frames()
        await asyncio.sleep(0.3)
        assert c.audio_frames() == n  # 以降、音声は届かない
        # 割り込まれたターンの agent の transcript は final になる
        assert [m for m in c.jsons("transcript") if m["role"] == "agent"][-1]["final"] is True


async def test_open_mode_barge_in_by_energy():
    async with (
        running(trigger="energy", scenario="long", speed=4.0) as (_, port),
        client(port) as c,
    ):
        await start_conversation(c)
        await say(c)
        await c.wait(lambda c: c.audio_frames() >= 3)
        for _ in range(10):  # エージェントの発話中に、ユーザーが話す(open モード)
            await c.send_frame(0x01, pcm_frame(True))
        await c.wait_json("audio.flush")
        await c.wait_json("state", state="listening")


async def test_stop_is_confirmed_and_idempotent():
    async with running() as (_, port), client(port) as c:
        await start_conversation(c)
        await c.send({"type": "conversation.stop"})
        ended = await c.wait_json("conversation.ended")
        assert ended["reason"] == "client_request"
        await c.send({"type": "conversation.stop"})  # 会話中でないときの stop は無視する
        assert await c.no_message_for(0.2)


async def test_idle_timeout_ends_conversation():
    async with (
        running(trigger="admin", idle_timeout_ms=300, speed=10.0) as (_, port),
        client(port) as c,
    ):
        await start_conversation(c)
        ended = await c.wait_json("conversation.ended")
        assert ended["reason"] == "idle_timeout"


async def test_preempted_when_other_device_in_same_group_starts_with_latest_policy(tmp_path):
    devices = devices_file_with_policy(tmp_path, "latest")
    async with (
        running(trigger="admin", devices_file=devices) as (_, port),
        client(port) as a,
        client(port, ESP32) as b,
    ):
        await start_conversation(a)
        await start_conversation(b)
        ended = await a.wait_json("conversation.ended")
        assert ended["reason"] == "preempted"
        await a.send({"type": "conversation.stop"})  # 中断された後の stop は無視される
        assert await a.no_message_for(0.2)
        assert not b.jsons("conversation.ended")


async def test_busy_when_other_device_in_same_group_is_in_conversation_by_default():
    async with running(trigger="admin") as (_, port), client(port) as a, client(port, ESP32) as b:
        await start_conversation(a)
        await b.send({"type": "conversation.start"})
        err = await b.wait_json("error")
        assert (err["code"], err["fatal"]) == ("busy", False)
        assert not b.jsons("conversation.started")
        await b.send({"type": "conversation.stop"})  # busy のあとの stop は無視される
        assert await b.no_message_for(0.2)
        assert not a.jsons("conversation.ended")  # 先の会話は影響を受けない
        await a.send({"type": "conversation.stop"})
        await a.wait_json("conversation.ended")
        await start_conversation(b)  # 先の会話が終わったら開始できる


# ======================================================================================
# 管理用 HTTP(デバイス間操作の確認など)
# ======================================================================================
async def test_admin_tool_call_to_standby_device_with_origin():
    async with running() as (_, port), client(port, ESP32) as c:

        async def device_side():
            call = await c.wait_json("tool_call")
            assert call["origin"] == {"device_id": THINKLET, "name": "シンクレット"}
            await c.send(
                {
                    "type": "tool_result",
                    "call_id": call["call_id"],
                    "ok": True,
                    "result": {"level": 20},
                }
            )

        task = asyncio.create_task(device_side())
        async with httpx.AsyncClient() as h:  # 待機中(会話していない)のデバイスにも届く
            res = await h.get(
                f"http://127.0.0.1:{port}/admin/tool_call",
                params={
                    "device": ESP32,
                    "name": "set_volume",
                    "args": '{"level": 20}',
                    "origin": THINKLET,
                    "origin_name": "シンクレット",
                },
            )
        await task
        assert res.status_code == 200 and res.json()["result"] == {"level": 20}


async def test_admin_send_validates_against_schema():
    async with running() as (_, port), client(port) as c, httpx.AsyncClient() as h:
        url = f"http://127.0.0.1:{port}/admin/send"
        bad = await h.get(
            url, params={"device": THINKLET, "json": '{"type": "state", "state": "standby"}'}
        )
        assert bad.status_code == 400
        ok = await h.get(
            url, params={"device": THINKLET, "json": json.dumps(example("error-nonfatal"))}
        )
        assert ok.status_code == 200
        assert (await c.wait_json("error"))["code"] == "live_unavailable"
        missing = await h.get(url, params={"device": "nobody", "json": "{}"})
        assert missing.status_code == 404


async def test_admin_sessions_and_healthz():
    async with running() as (_, port), client(port), httpx.AsyncClient() as h:
        health = (await h.get(f"http://127.0.0.1:{port}/healthz")).json()
        assert health["mock"] is True and health["sessions"] == 1
        sessions = (await h.get(f"http://127.0.0.1:{port}/admin/sessions")).json()
        assert sessions[0]["device_id"] == THINKLET and "set_volume" in sessions[0]["tools"]
