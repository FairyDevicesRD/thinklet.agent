"""シナリオの通し確認(THINKLET・ESP32・デバイス間操作の 3 シナリオ)。

THINKLET・ESP32・デバイス間操作のシナリオを、テストクライアントを複数接続して再現し、期待する
`tool_call` / `state` / `transcript` / `target_offline` などを自動で検証して、結果(成功/失敗、各ステップの時間)を出す。

モード:
  scripted(既定)  Gemini なし。この中でサーバー本体(本物の Session / ToolBridge / RemoteToolRouter /
                   pacer / Opus)を起動し、Live だけを台本どおりの偽物にする。ADC 不要。何度でも同じ結果になる。
  live            実 Gemini(Vertex AI + ADC)。発話は macOS の `say` で作った音声を実時間で送る。
                   ADC がなければ(conversation.start が live_unavailable なら)スキップして、理由を出す。
                   モデルの応答は揺れるので、検証は『期待するツールが呼ばれたか』を中心にする。

使い方:
  uv run python scripts/demo_check.py                       # scripted
  uv run python scripts/demo_check.py --mode live           # 実 Gemini(別のサーバーを、この中で起動)
  uv run python scripts/demo_check.py --report report.md    # レポートをファイルにも書く
  uv run python scripts/demo_check.py --mode live --url ws://<IP>:8081/v1/ws --allow-replace
      (起動済みのサーバーに接続する。同じ Device-Id の実機の接続を 4009 で置き換えるので、
       実機が接続中のサーバーでは、--allow-replace が必要)
"""

from __future__ import annotations

import argparse
import array
import asyncio
import contextlib
import json
import logging
import math
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import uvicorn
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thinklet_agent_server.audio.codec import OpusDecoder, OpusEncoder  # noqa: E402
from thinklet_agent_server.config import Settings  # noqa: E402
from thinklet_agent_server.devices.registry import DeviceRegistry  # noqa: E402
from thinklet_agent_server.live.bridge import ToolCallRequest, ToolResponse  # noqa: E402
from thinklet_agent_server.main import create_app  # noqa: E402

EXAMPLE_DEVICES = ROOT / "config" / "devices.example.yaml"
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF" + b"\x00" * 200  # scripted 用(中身は見ない)
FRAME_MS = 40
VOLUME_TOOLS = ("set_volume", "volume_up", "volume_down")
LOUD, QUIET = 8000, 0


# ======================================================================================
# レポート
# ======================================================================================
@dataclass
class Step:
    scenario: str
    name: str
    status: str = "PASS"  # PASS / FAIL / SKIP
    ms: int = 0
    detail: str = ""


class Report:
    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.steps: list[Step] = []
        self.scenario = ""

    @contextlib.asynccontextmanager
    async def step(self, name: str):
        s = Step(self.scenario, name)
        t0 = time.monotonic()
        try:
            yield s
        except Skip as e:
            s.status, s.detail = "SKIP", str(e)
        except (AssertionError, TimeoutError, ConnectionClosed) as e:
            s.status, s.detail = "FAIL", f"{type(e).__name__}: {e}"
        except Exception as e:  # noqa: BLE001
            s.status, s.detail = "FAIL", f"{type(e).__name__}: {e}"
        finally:
            s.ms = int((time.monotonic() - t0) * 1000)
            self.steps.append(s)
            mark = {"PASS": "✓", "FAIL": "✗", "SKIP": "-"}[s.status]
            print(f"  {mark} {name}  ({s.ms} ms){'  ' + s.detail if s.detail else ''}", flush=True)

    @property
    def failed(self) -> int:
        return sum(1 for s in self.steps if s.status == "FAIL")

    def markdown(self) -> str:
        lines = [
            f"# シナリオの通し確認(モード: {self.mode})",
            "",
            f"- 成功 {sum(s.status == 'PASS' for s in self.steps)} / 失敗 {self.failed}"
            f" / スキップ {sum(s.status == 'SKIP' for s in self.steps)}",
            "",
            "| シナリオ | ステップ | 結果 | 時間(ms) | 詳細 |",
            "|---|---|---|---|---|",
        ]
        for s in self.steps:
            lines.append(f"| {s.scenario} | {s.name} | {s.status} | {s.ms} | {s.detail} |")
        return "\n".join(lines) + "\n"


class Skip(Exception):
    pass


# ======================================================================================
# テストクライアント
# ======================================================================================
DEVICE_SPECS: dict[str, dict[str, Any]] = {
    "thinklet": {
        "type": "thinklet",
        "audio": {"codec": "pcm16", "sample_rate": 16000, "channels": 1},
        "capabilities": {"video": "stream", "duplex": "full", "camera": {"max_edge": 1280}},
        "tools": [
            {
                "name": "set_volume",
                "description": "端末の音量を0〜100%で設定する",
                "remote": True,
                "parameters": {
                    "type": "object",
                    "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
                    "required": ["level"],
                },
            },
            {
                "name": "start_recording",
                "description": "録画を開始する",
                "remote": True,
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "take_snapshot",
                "description": "カメラで写真を1枚撮って、見えているものを確認する",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "take_photo",
                "description": "写真を撮って、この端末に保存する(画像は返さない)",
                "remote": True,
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "get_device_status",
                "description": "端末の現在の状態(電池残量、音量、充電中か)を取得する",
                "remote": True,
                "parameters": {"type": "object", "properties": {}},
            },
        ],
    },
    "esp32": {
        "type": "esp32",
        "audio": {"codec": "opus", "sample_rate": 24000, "channels": 1, "frame_ms": 60},
        "capabilities": {"video": "stream", "duplex": "half", "camera": {"max_edge": 640}},
        "tools": [
            {
                "name": "take_snapshot",
                "description": "カメラで写真を1枚撮って、見えているものを確認する",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "set_volume",
                "description": "音量を0〜100%で設定する",
                "remote": True,
                "parameters": {
                    "type": "object",
                    "properties": {"level": {"type": "integer"}},
                    "required": ["level"],
                },
            },
            {
                "name": "volume_up",
                "description": "音量を1段階上げる",
                "remote": True,
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "volume_down",
                "description": "音量を1段階下げる",
                "remote": True,
                "parameters": {"type": "object", "properties": {}},
            },
        ],
    },
}


class Client:
    """クライアントを模擬する。受信を時刻つきで記録し、`tool_call` に自動で答える。"""

    def __init__(self, kind: str, url: str, device_id: str, token: str, jpeg: bytes) -> None:
        self.kind, self.url, self.device_id, self.token = kind, url, device_id, token
        self.spec = DEVICE_SPECS[kind]
        self.jpeg = jpeg
        self.ws: ClientConnection | None = None
        self.log: list[tuple[float, dict[str, Any]]] = []  # (経過秒, JSON メッセージ)
        self.events: list[tuple[float, str]] = []  # 音声フレーム('audio')と JSON の type の到着順
        self.audio_frames = 0
        self.tool_calls: list[dict[str, Any]] = []
        self.speaking = False
        self.close_code: int | None = None
        self.t0 = time.monotonic()
        self._cond = asyncio.Condition()
        self._rx: asyncio.Task[None] | None = None
        self._decoder = OpusDecoder(24000, 60) if kind == "esp32" else None
        self._encoder = (
            OpusEncoder(self.spec["audio"]["sample_rate"], 60) if kind == "esp32" else None
        )
        self.decoded_ok = 0
        self.tool_results: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
        self.send_audio_enabled = True

    # ------------------------------------------------------------------ 接続
    async def connect(self) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Device-Id": self.device_id,
            "Protocol-Version": "1",
        }
        self.ws = await connect(self.url, additional_headers=headers, max_size=None)
        self.t0 = time.monotonic()
        hello = {
            "type": "hello",
            "protocol_version": 1,
            "device": {"id": self.device_id, "type": self.spec["type"], "model": "demo-check"},
            "audio": self.spec["audio"],
            "capabilities": self.spec["capabilities"],
            "tools": self.spec["tools"],
        }
        await self.ws.send(json.dumps(hello))
        self._rx = asyncio.create_task(self._receive())
        return await self.wait(lambda m: m["type"] == "hello.ack", 5)

    async def close(self) -> None:
        if self._rx:
            self._rx.cancel()
        if self.ws:
            with contextlib.suppress(Exception):
                await self.ws.close()

    async def _receive(self) -> None:
        assert self.ws is not None
        try:
            async for msg in self.ws:
                t = time.monotonic() - self.t0
                if isinstance(msg, bytes):
                    if msg[:1] == b"\x02":
                        self.audio_frames += 1
                        self.events.append((t, "audio"))
                        if self._decoder is not None:
                            self.decoded_ok += len(self._decoder.decode(msg[1:])) > 0
                    continue
                m = json.loads(msg)
                if m["type"] == "state":
                    self.speaking = m["state"] == "speaking"
                    self.events.append((t, f"state:{m['state']}"))
                else:
                    self.events.append((t, m["type"]))
                async with self._cond:
                    self.log.append((t, m))
                    self._cond.notify_all()
                if m["type"] == "tool_call":
                    asyncio.create_task(self._answer(m))
        except ConnectionClosed as e:
            self.close_code = e.rcvd.code if e.rcvd else None
            async with self._cond:
                self._cond.notify_all()

    async def _answer(self, call: dict[str, Any]) -> None:
        assert self.ws is not None
        self.tool_calls.append(call)
        if call["name"] == "take_snapshot":
            await self.ws.send(b"\x04" + self.jpeg)  # 0x04 のあとに tool_result(§5.3)
        fn = self.tool_results.get(call["name"])
        result = fn(call["args"]) if fn else dict(call["args"])
        await self.ws.send(
            json.dumps(
                {"type": "tool_result", "call_id": call["call_id"], "ok": True, "result": result}
            )
        )

    # ------------------------------------------------------------------ 待つ
    async def wait(
        self, pred: Callable[[dict[str, Any]], bool], timeout: float, since: int = 0
    ) -> dict[str, Any]:
        """条件に合う JSON メッセージを待つ(すでに届いたものも対象。`since` は log の添字)。"""
        deadline = time.monotonic() + timeout
        async with self._cond:
            while True:
                for _, m in self.log[since:]:
                    if pred(m):
                        return m
                if self.close_code is not None:
                    raise AssertionError(f"接続が閉じられました(code={self.close_code})")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError(f"{timeout:.0f} 秒以内に届きませんでした")
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._cond.wait(), remaining)

    async def wait_close(self, timeout: float) -> int | None:
        deadline = time.monotonic() + timeout
        async with self._cond:
            while self.close_code is None and time.monotonic() < deadline:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._cond.wait(), 0.2)
        return self.close_code

    def mark(self) -> int:
        return len(self.log)

    def types_since(self, since: int) -> list[str]:
        return [
            m["type"] if m["type"] != "state" else f"state:{m['state']}"
            for _, m in self.log[since:]
        ]

    # ------------------------------------------------------------------ 操作
    async def send(self, msg: dict[str, Any]) -> None:
        assert self.ws is not None
        await self.ws.send(json.dumps(msg))

    async def start(self, mode: str | None = None) -> dict[str, Any]:
        since = self.mark()
        await self.send({"type": "conversation.start", **({"mode": mode} if mode else {})})
        return await self.wait(lambda m: m["type"] in ("conversation.started", "error"), 20, since)

    async def stop(self) -> dict[str, Any]:
        since = self.mark()
        await self.send({"type": "conversation.stop"})
        return await self.wait(lambda m: m["type"] == "conversation.ended", 5, since)

    def _frame(self, pcm: bytes) -> bytes:
        if self._encoder is not None:
            return b"\x01" + self._encoder.encode(pcm)
        return b"\x01" + pcm

    async def stream_audio(self, pcm: bytes, realtime: bool, frame_ms: int | None = None) -> None:
        """PCM(クライアントのレート)を、フレームに区切って送る。半二重では、speaking の間は送らない。"""
        assert self.ws is not None
        rate = self.spec["audio"]["sample_rate"]
        ms = frame_ms or (60 if self._encoder else FRAME_MS)
        step = rate * ms // 1000 * 2
        for i in range(0, len(pcm), step):
            chunk = pcm[i : i + step].ljust(step, b"\x00")
            if self.kind == "esp32" and self.speaking:
                await asyncio.sleep(ms / 1000)  # 半二重: エージェントの発話中は、マイクを止める
                continue
            await self.ws.send(self._frame(chunk))
            if realtime:
                await asyncio.sleep(ms / 1000)
            elif (i // step) % 25 == 0:
                await asyncio.sleep(0)

    def tone(self, ms: int, amp: int = LOUD) -> bytes:
        rate = self.spec["audio"]["sample_rate"]
        n = rate * ms // 1000
        a = array.array("h", (int(amp * math.sin(i / 7)) for i in range(n)))
        return a.tobytes()

    async def speak_tone(self, ms: int = 800, tail_ms: int = 800) -> None:
        """scripted 用の発話: 音量のある音声の後に無音を送る(偽の Live が、無音で発話の終わりを検出する)。"""
        await self.stream_audio(self.tone(ms), realtime=False)
        await self.stream_audio(self.tone(tail_ms, QUIET), realtime=False)

    async def speak_wav(self, wav: Path, tail_ms: int = 2000) -> None:
        """live 用の発話: WAV(クライアントのレートの PCM16)を実時間で送る。"""
        with wave.open(str(wav), "rb") as w:
            rate = self.spec["audio"]["sample_rate"]
            assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, rate), wav
            pcm = w.readframes(w.getnframes())
        await self.stream_audio(pcm, realtime=True)
        await self.stream_audio(self.tone(tail_ms, QUIET), realtime=True)

    async def stream_video(self, seconds: float, fps: float = 1.0) -> None:
        assert self.ws is not None
        for _ in range(max(1, int(seconds * fps))):
            await self.ws.send(b"\x03" + self.jpeg)
            await asyncio.sleep(1 / fps)


# ======================================================================================
# scripted: 偽の Live(台本どおりに応答する)
# ======================================================================================
class Ctx:
    """台本から使う操作。`ev` は、本物の StateEmitter(Session が作る LiveEvents)。"""

    def __init__(self, bridge: ScriptedLive) -> None:
        self.b = bridge
        self.ev = bridge.events

    async def user(self, text: str) -> None:
        await self.ev.on_activity_start()
        await self.ev.on_user_transcript(text)
        await self.ev.on_activity_end()

    async def say(self, text: str, ms: int = 600, realtime: bool = False) -> None:
        """エージェントの発話(音声 + 文字起こし)。`realtime` なら、実時間で出す(中断のテスト用)。"""
        chunks = max(1, ms // 100)
        per = len(text) // chunks + 1
        for i in range(chunks):
            if self.b.interrupted.is_set():
                return
            await self.ev.on_audio(self.b.pcm24k(100))
            await self.ev.on_agent_transcript(text[i * per : (i + 1) * per])
            if realtime:
                await asyncio.sleep(0.1)
        await self.ev.on_turn_complete()

    async def tool(
        self, name: str, args: dict[str, Any], late_turn_complete: bool = False
    ) -> ToolResponse:
        """Gemini のツール呼び出し。Live は、呼び出しの時点で turnComplete を送ってくる(実測)。

        `late_turn_complete` なら、クライアントの応答が速いときのように、その turnComplete が応答の後に届く。
        """
        self.b.call_seq += 1
        call_id = f"g{self.b.call_seq}"
        fut: asyncio.Future[ToolResponse] = asyncio.get_running_loop().create_future()
        self.b.pending[call_id] = fut
        await self.ev.on_tool_calls([ToolCallRequest(call_id, name, args)])
        if not late_turn_complete:
            await self.ev.on_turn_complete()
        resp = await asyncio.wait_for(fut, 10)
        if late_turn_complete:
            await asyncio.sleep(0.05)
            await self.ev.on_turn_complete()
        return resp


Turn = Callable[[Ctx], Awaitable[None]]


class ScriptBook:
    """デバイスごとの台本(ユーザーの発話ごとに1つ)。シナリオが、会話の前に差し替える。"""

    def __init__(self) -> None:
        self.turns: dict[str, list[Turn]] = {}
        self.bridges: dict[str, ScriptedLive] = {}

    def factory(self, session: Any, mode: str) -> ScriptedLive:
        bridge = ScriptedLive(session, self)
        self.bridges[session.device.id] = bridge
        return bridge


class ScriptedLive:
    """`LiveBridge` の偽物。音声の音量で発話の終わりを検出して、台本のターンを1つ進める。"""

    SILENT_FRAMES_TO_END = 8

    def __init__(self, session: Any, book: ScriptBook) -> None:
        self.session, self.book = session, book
        self.events: Any = session.live_events()
        self.speech_frames = 0
        self.silent_frames = 0
        self.in_speech = False
        self.call_seq = 0
        self.pending: dict[str, asyncio.Future[ToolResponse]] = {}
        self.responses: list[ToolResponse] = []
        self.interrupted = asyncio.Event()
        self.interrupts = 0
        self.video_frames = 0
        self.audio_frames = 0
        self._turn_task: asyncio.Task[None] | None = None

    async def open(self) -> None:
        await asyncio.sleep(0.05)  # 実 Gemini の約3秒を、短く模擬

    async def send_audio(self, pcm: bytes, sample_rate: int) -> None:
        self.audio_frames += 1
        samples = array.array("h", pcm[: len(pcm) // 2 * 2])
        loud = max((abs(x) for x in samples), default=0) > 1000
        if loud:
            self.in_speech, self.silent_frames = True, 0
        elif self.in_speech:
            self.silent_frames += 1
            if self.silent_frames >= self.SILENT_FRAMES_TO_END:
                self.in_speech = False
                self._start_turn()

    def _start_turn(self) -> None:
        # 台本は、会話をまたいでデバイスごとに先頭から消費する(再接続・次の会話でも続きを使う)
        turns = self.book.turns.get(self.session.device.id, [])
        if not turns:
            return
        turn = turns.pop(0)
        self.interrupted.clear()
        self._turn_task = asyncio.get_running_loop().create_task(turn(Ctx(self)))

    async def send_video(self, jpeg: bytes) -> None:
        self.video_frames += 1

    async def send_tool_response(self, responses: list[ToolResponse]) -> None:
        for r in responses:
            self.responses.append(r)
            fut = self.pending.pop(r.id, None)
            if fut and not fut.done():
                fut.set_result(r)

    async def send_interrupt(self) -> None:
        self.interrupts += 1
        self.interrupted.set()
        await self.events.on_interrupted()  # Live の interrupted

    async def close(self) -> None:
        if self._turn_task:
            self._turn_task.cancel()

    @staticmethod
    def pcm24k(ms: int) -> bytes:
        return array.array("h", (int(3000 * math.sin(i / 11)) for i in range(24 * ms))).tobytes()


# ======================================================================================
# シナリオ(scripted / live 共通の骨組み)
# ======================================================================================
@dataclass
class Env:
    mode: str
    url: str
    report: Report
    ids: dict[str, tuple[str, str]]  # kind -> (device_id, token)
    book: ScriptBook | None = None
    audio: dict[str, Path] = field(default_factory=dict)  # live: 発話のキー -> WAV
    jpeg: bytes = JPEG
    clients: list[Client] = field(default_factory=list)

    @property
    def live(self) -> bool:
        return self.mode == "live"

    async def client(self, kind: str) -> Client:
        did, tok = self.ids[kind]
        c = Client(kind, self.url, did, tok, self.jpeg)
        self.clients.append(c)
        return c

    async def say(self, c: Client, key: str, *, tone_ms: int = 800) -> None:
        if self.live:
            await c.speak_wav(self.audio[f"{c.kind}:{key}"])
        else:
            await c.speak_tone(tone_ms)

    async def close_all(self) -> None:
        for c in self.clients:
            await c.close()
        self.clients.clear()


def has_in_order(types: list[str], expected: list[str]) -> bool:
    it = iter(types)
    return all(any(t == e for t in it) for e in expected)


async def scenario_thinklet(env: Env) -> None:
    """THINKLET: 会話 → 映像 → 音量 → 録画 → スナップショット → 終了。"""
    r = env.report
    r.scenario = "THINKLET"
    c = await env.client("thinklet")
    c.tool_results["start_recording"] = lambda a: {"recording": True}
    live = env.live
    if env.book:

        async def t_vision(x: Ctx) -> None:
            await x.user("いま見えているものを説明して")
            await x.say("机の上に部品が見えます。")

        async def t_volume(x: Ctx) -> None:
            await x.user("音量を下げて")
            resp = await x.tool("set_volume", {"level": 30}, late_turn_complete=True)
            assert resp.response.get("result") == {"level": 30}, resp.response
            await x.say("音量を下げました。")

        async def t_record(x: Ctx) -> None:
            await x.user("録画を始めて")
            await x.tool("start_recording", {})
            await x.say("録画を始めました。")

        async def t_snapshot(x: Ctx) -> None:
            await x.user("この部品の名前は?")
            resp = await x.tool("take_snapshot", {})
            assert resp.image_jpeg == JPEG, "スナップショットが tool response に載っていません"
            await x.say("ネジに見えます。")

        env.book.turns[c.device_id] = [t_vision, t_volume, t_record, t_snapshot]

    async with r.step("接続と hello.ack(audio_down / video / timeout)") as s:
        ack = await c.connect()
        assert ack["audio_down"]["codec"] == "pcm16" and ack["audio_down"]["sample_rate"] == 24000
        assert ack["video"]["snapshot_max_edge"] >= ack["video"]["max_edge"], ack
        assert ack["tool_timeout_ms"] > 0 and ack["conversation_idle_timeout_ms"] > 0
        s.detail = f"session_id={ack['session_id']}"

    async with r.step("center を押す → conversation.started(open、約3秒以内)") as s:
        res = await c.start()
        if res["type"] == "error":
            if res["code"] == "live_unavailable":
                raise Skip(
                    "Gemini に接続できません(ADC の期限切れ、または未設定)。実 Gemini のステップを省略"
                )
            raise AssertionError(res)
        assert res["mode"] == "open", res
        s.detail = f"mode={res['mode']}"

    video_task = asyncio.create_task(c.stream_video(30 if live else 3, fps=1.0))

    async def turn(key: str, label: str, expect_tool: str | None = None) -> None:
        async with r.step(label) as s:
            since = c.mark()
            n_audio = c.audio_frames
            await env.say(c, key)
            if expect_tool:
                call = await c.wait(
                    lambda m: m["type"] == "tool_call" and m["name"] == expect_tool, 40, since
                )
                s.detail = (
                    f"tool_call {call['name']} {json.dumps(call['args'], ensure_ascii=False)}"
                )
            await c.wait(
                lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"],
                40,
                since,
            )
            await c.wait(lambda m: m["type"] == "state" and m["state"] == "listening", 40, since)
            types = c.types_since(since)
            order = ["transcript", "state:thinking"]
            if expect_tool:
                order.append("tool_call")
            order += ["state:speaking", "state:listening"]
            assert has_in_order(types, order), f"順序が違います: {types}"
            assert c.audio_frames > n_audio, "応答音声(0x02)が届いていません"
            if (
                expect_tool
            ):  # ツール呼び出しの間に、listening になってはいけない(マイクが開いてしまう)
                i_call, i_speak = types.index("tool_call"), types.index("state:speaking")
                assert "state:listening" not in types[i_call:i_speak], (
                    f"ツール実行中に listening: {types}"
                )
            # listening は、そのターンの音声(0x02)をすべて送った後
            i_listen = max(i for i, (_, e) in enumerate(c.events) if e == "state:listening")
            assert all(e != "audio" for _, e in c.events[i_listen:]), (
                "listening の後に音声が届きました"
            )

    await turn(
        "vision", "「いま見えているものを説明して」→ 映像を見て回答(thinking→speaking→listening)"
    )
    await turn("volume", "「音量を下げて」→ set_volume が実行される", "set_volume")
    await turn("record", "「録画を始めて」→ start_recording が実行される", "start_recording")
    await turn(
        "snapshot",
        "「この部品の名前は?」→ take_snapshot(0x04 → tool_result)で回答",
        "take_snapshot",
    )

    async with r.step("映像ストリーム(0x03)が Live に転送された") as s:
        video_task.cancel()
        if env.book:
            b = env.book.bridges[c.device_id]
            assert b.video_frames >= 1, "0x03 が転送されていません"
            s.detail = f"{b.video_frames} 枚"
        else:
            s.detail = "(live: モデルが映像を見て答えたかは、応答の内容で確認)"

    async with r.step("center 長押し → conversation.ended(client_request)") as s:
        res = await c.stop()
        assert res["reason"] == "client_request", res
    await env.close_all()


async def scenario_esp32(env: Env) -> None:
    """ESP32(AtomS3R Cam): 半二重・Opus、音声と映像、tool、take_snapshot、発話中の中断、終了。"""
    r = env.report
    r.scenario = "ESP32"
    c = await env.client("esp32")
    if env.book:

        async def t_chat(x: Ctx) -> None:
            await x.user("今日の天気は?")
            await x.say("晴れです。", ms=500)

        async def t_volume(x: Ctx) -> None:
            await x.user("音量を下げて")
            await x.tool("set_volume", {"level": 20})
            await x.say("音量を下げました。", ms=500)

        async def t_long(x: Ctx) -> None:
            await x.user("日本の歴史について話して")
            await x.say("昔々あるところに" * 20, ms=6000, realtime=True)

        async def t_snapshot(x: Ctx) -> None:
            await x.user("写真を撮って、何が写っているか教えて")
            resp = await x.tool("take_snapshot", {})
            assert resp.image_jpeg == JPEG, "スナップショットが tool response に載っていません"
            await x.say("ネジに見えます。", ms=500)

        env.book.turns[c.device_id] = [t_chat, t_volume, t_snapshot, t_long]

    async with r.step("接続と hello.ack(opus 24kHz / 60ms、video は長辺 640)") as s:
        ack = await c.connect()
        assert ack["audio_down"] == {
            "codec": "opus",
            "sample_rate": 24000,
            "channels": 1,
            "frame_ms": 60,
        }, ack
        assert ack["video"]["max_edge"] == 640 and ack["video"]["snapshot_max_edge"] == 640, ack
        s.detail = "frame_ms=60、video 640"

    async with r.step("ボタンを押す → conversation.started(half_duplex)") as s:
        res = await c.start()
        if res["type"] == "error":
            if res["code"] == "live_unavailable":
                raise Skip("Gemini に接続できません(ADC の期限切れ、または未設定)")
            raise AssertionError(res)
        assert res["mode"] == "half_duplex", res

    async with r.step(
        "「今日の天気は?」→ 音声のみで応答(Opus が復号できる、字幕、listening は音声の後)"
    ) as s:
        since = c.mark()
        await env.say(c, "chat")
        await c.wait(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"], 40, since
        )
        await c.wait(lambda m: m["type"] == "state" and m["state"] == "listening", 40, since)
        assert c.audio_frames > 0 and c.decoded_ok == c.audio_frames, (c.audio_frames, c.decoded_ok)
        i_listen = max(i for i, (_, e) in enumerate(c.events) if e == "state:listening")
        assert all(e != "audio" for _, e in c.events[i_listen:]), "listening の後に音声が届きました"
        s.detail = f"{c.audio_frames} パケット"

    async with r.step("「音量を下げて」→ 音量のツール(volume_down か set_volume)が実行される") as s:
        since = c.mark()
        await env.say(c, "volume")
        call = await c.wait(
            lambda m: m["type"] == "tool_call" and m["name"] in VOLUME_TOOLS, 40, since
        )
        s.detail = f"tool_call {call['name']}"
        assert "origin" not in call, "自分の会話のツール呼び出しに origin が付いています"
        await c.wait(lambda m: m["type"] == "state" and m["state"] == "listening", 40, since)

    async with r.step(
        "「写真を撮って」→ take_snapshot(0x04 → tool_result)で回答。映像(0x03)も転送される"
    ) as s:
        video_task = asyncio.create_task(c.stream_video(2, fps=1.0))
        since = c.mark()
        await env.say(c, "snapshot")
        call = await c.wait(
            lambda m: m["type"] == "tool_call" and m["name"] == "take_snapshot", 40, since
        )
        assert "origin" not in call, "自分の会話のツール呼び出しに origin が付いています"
        await c.wait(lambda m: m["type"] == "state" and m["state"] == "listening", 40, since)
        await video_task
        if env.book:
            frames = env.book.bridges[c.device_id].video_frames
            assert frames >= 1, "0x03 が転送されていません"
            s.detail = f"映像 {frames} 枚"
        else:
            s.detail = "(live: 応答の内容は、人が聞いて確認)"

    async with r.step("話している途中でボタンを押す → 発話が止まる(audio.flush + listening)") as s:
        since = c.mark()
        await env.say(c, "long")
        await c.wait(lambda m: m["type"] == "state" and m["state"] == "speaking", 40, since)
        await asyncio.sleep(1.0)
        n = c.audio_frames
        t0 = time.monotonic()
        await c.send({"type": "interrupt"})
        await c.wait(lambda m: m["type"] == "audio.flush", 3, since)
        await c.wait(lambda m: m["type"] == "state" and m["state"] == "listening", 3, since)
        s.detail = f"{int((time.monotonic() - t0) * 1000)} ms で flush + listening"
        await asyncio.sleep(1.5)
        assert c.audio_frames - n <= 3, f"中断の後も音声が届いています(+{c.audio_frames - n})"
        if env.book:
            assert env.book.bridges[c.device_id].interrupts == 1

    async with r.step("ボタンを長押し → conversation.ended(client_request)"):
        res = await c.stop()
        assert res["reason"] == "client_request", res
    await env.close_all()


async def scenario_remote(env: Env) -> None:
    """デバイス間操作: THINKLET→ESP32、ESP32→THINKLET、オフライン、同時会話の制限、置き換え。"""
    r = env.report
    r.scenario = "デバイス間操作"
    t = await env.client("thinklet")
    e = await env.client("esp32")
    t.tool_results["start_recording"] = lambda a: {"recording": True}
    t.tool_results["take_photo"] = lambda a: {"saved": True}
    e.tool_results["set_volume"] = lambda a: {"level": a.get("level")}
    if env.book:

        async def t_remote(x: Ctx) -> None:
            await x.user("アトムの音量を下げて")
            listed = await x.tool("list_devices", {})
            devices = listed.response["result"]["devices"]
            assert devices and devices[0]["online"], listed.response
            resp = await x.tool(
                "call_device_tool",
                {"device": "アトム", "tool": "set_volume", "args": {"level": 20}},
            )
            assert resp.response.get("result") == {"level": 20}, resp.response
            await x.say("アトムの音量を下げました。")

        async def t_offline(x: Ctx) -> None:
            await x.user("アトムの音量を下げて")
            resp = await x.tool(
                "call_device_tool",
                {"device": "アトム", "tool": "set_volume", "args": {"level": 20}},
            )
            assert resp.response.get("error") == "target_offline", resp.response
            await x.say("アトムは接続していません。")

        async def e_remote(x: Ctx) -> None:
            await x.user("シンクレットで録画を始めて")
            resp = await x.tool(
                "call_device_tool",
                {"device": "シンクレット", "tool": "start_recording", "args": {}},
            )
            assert resp.response.get("result") == {"recording": True}, resp.response
            await x.say("録画を始めました。")

        async def e_photo(x: Ctx) -> None:
            await x.user("シンクレットで撮影して見せて")
            # take_snapshot は remote ではないので、他のデバイスからは呼べない(画像は見えない)
            denied = await x.tool(
                "call_device_tool",
                {"device": "シンクレット", "tool": "take_snapshot", "args": {}},
            )
            assert denied.response.get("error") == "target_forbidden", denied.response
            assert denied.image_jpeg is None
            ok = await x.tool(
                "call_device_tool", {"device": "シンクレット", "tool": "take_photo", "args": {}}
            )
            assert ok.response.get("result") == {"saved": True}, ok.response
            await x.say("撮影しました。写真はシンクレットに保存されています。")

        async def t_loop(x: Ctx) -> None:
            await x.user("アトムの音量を六十パーセントにして")
            # Gemini が、段階のツールを連打する(実機の通しで、5〜10回出た)。歯止めで、4回までしか届かない
            results = []
            for _ in range(6):
                results.append(
                    await x.tool(
                        "call_device_tool", {"device": "アトム", "tool": "volume_up", "args": {}}
                    )
                )
            stopped = [r for r in results if r.response.get("error") == "too_many_calls"]
            assert len(stopped) == 2 and all("ユーザー" in r.response["message"] for r in stopped)
            await x.say("音量を上げました。")

        env.book.turns[t.device_id] = [t_remote, t_loop, t_offline]
        env.book.turns[e.device_id] = [e_remote, e_photo]

    async with r.step("THINKLET と ESP32(待機)が接続する(sessions=2)") as s:
        await t.connect()
        await e.connect()
        async with asyncio.timeout(3):
            health = await asyncio.to_thread(
                _get_json, env.url.replace("ws://", "http://").replace("/v1/ws", "/healthz")
            )
        assert health["sessions"] >= 2, health
        s.detail = f"sessions={health['sessions']}"

    async with r.step(
        "THINKLET「アトムの音量を下げて」→ 待機中の ESP32 に origin 付き tool_call"
    ) as s:
        res = await t.start()
        if res["type"] == "error":
            if res["code"] == "live_unavailable":
                raise Skip("Gemini に接続できません(ADC の期限切れ、または未設定)")
            raise AssertionError(res)
        since = t.mark()
        await env.say(t, "remote")
        call = await e.wait(lambda m: m["type"] == "tool_call" and m["name"] in VOLUME_TOOLS, 40)
        assert call["origin"]["device_id"] == t.device_id, call
        assert call["origin"].get("name"), (
            call
        )  # 受け手が「シンクレットから」と伝えられる(ESP32 は画面なし。効果音など)
        await t.wait(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"], 40, since
        )
        await t.wait(lambda m: m["type"] == "state" and m["state"] == "listening", 40, since)
        s.detail = f"origin={call['origin']}"

    async with r.step("音量の絶対指定: ツールの呼び出しが1〜2回に収まる(連打の歯止め)") as s:
        names = ("set_volume", "volume_up", "volume_down")
        n0 = len(e.tool_calls)
        since = t.mark()
        t0 = time.monotonic()
        await env.say(t, "vol60")
        await t.wait(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"], 60, since
        )
        calls = [c["name"] for c in e.tool_calls[n0:] if c["name"] in names]
        if env.book:  # 台本が6回連打しても、歯止めで 4 回までしか届かない
            assert len(calls) == 4, calls
        else:  # 実 Gemini: set_volume を1回(多くても2回)
            assert 1 <= len(calls) <= 2 and calls[0] == "set_volume", calls
        s.detail = f"宛先に届いた音量のツール {calls}、応答まで {time.monotonic() - t0:.1f} 秒"

    async with r.step("THINKLET の会話を終える") as s:
        assert (await t.stop())["reason"] == "client_request"

    async with r.step("ESP32「シンクレットで録画を始めて」→ THINKLET(待機)に start_recording") as s:
        res = await e.start()
        assert res["type"] == "conversation.started", res
        await env.say(e, "remote")
        call = await t.wait(
            lambda m: m["type"] == "tool_call" and m["name"] == "start_recording", 40
        )
        assert call["origin"]["device_id"] == e.device_id, call
        await e.wait(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"], 40
        )

    async with r.step(
        "ESP32「シンクレットで撮影して見せて」→ take_photo が ok、または take_snapshot が target_forbidden"
    ) as s:
        n_snapshot = sum(c["name"] == "take_snapshot" for c in t.tool_calls)
        n_photo = sum(c["name"] == "take_photo" for c in t.tool_calls)
        since = e.mark()
        await env.say(e, "photo")
        await e.wait(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"], 40, since
        )
        # 他のデバイスの映像は見えない: take_snapshot(remote ではない)は、宛先に届かない
        assert sum(c["name"] == "take_snapshot" for c in t.tool_calls) == n_snapshot, (
            "take_snapshot が、他のデバイスから宛先に届きました"
        )
        photos = sum(c["name"] == "take_photo" for c in t.tool_calls) - n_photo
        if env.book:  # 台本の中で、target_forbidden と take_photo の ok を検証済み
            assert photos == 1, photos
        s.detail = (
            f"take_photo の呼び出し {photos} 回(写真は呼ばれた側に保存される。画像は見えない)"
        )

    async with r.step(
        "同時に会話できるのは1台(先勝ち): THINKLET が開始 → busy。ESP32 の終了後は開始できる"
    ) as s:
        since_e = e.mark()
        res = await t.start()
        assert res["type"] == "error" and res["code"] == "busy", res
        assert not res.get("fatal"), res
        # 先の会話(ESP32)は中断されない
        await asyncio.sleep(0.3)
        assert not [m for _, m in e.log[since_e:] if m["type"] in ("error", "conversation.ended")]
        # busy のあとの stop は無視される(エラーにも ended にもならない)
        since_t = t.mark()
        await t.send({"type": "conversation.stop"})
        await asyncio.sleep(0.3)
        assert not [m for _, m in t.log[since_t:] if m["type"] in ("error", "conversation.ended")]
        # ESP32 が会話を終えると、THINKLET は開始できる
        ended = await e.stop()
        assert ended["reason"] == "client_request", ended
        res = await t.start()
        assert res["type"] == "conversation.started", res

    async with r.step("ESP32 が切断 → 「アトムの音量を下げて」は target_offline を返す") as s:
        await e.close()
        await asyncio.sleep(0.3)
        since = t.mark()
        await env.say(t, "remote")
        await t.wait(
            lambda m: m["type"] == "transcript" and m["role"] == "agent" and m["final"], 40, since
        )
        if env.book:  # 台本の中で、応答が target_offline であることを検証済み
            b = env.book.bridges[t.device_id]
            assert any(x.response.get("error") == "target_offline" for x in b.responses), (
                b.responses
            )
        else:
            s.detail = "(live: 応答の内容は、人が聞いて確認)"

    async with r.step(
        "同じ Device-Id の再接続 → 古い接続が 4009 で閉じられ、hello.ack は即座に返る"
    ) as s:
        t2 = await env.client("thinklet")
        t0 = time.monotonic()
        await t2.connect()
        ms = int((time.monotonic() - t0) * 1000)
        assert await t.wait_close(5) == 4009, t.close_code
        assert ms < 1500, f"hello.ack まで {ms} ms"
        s.detail = f"hello.ack まで {ms} ms"
    await env.close_all()


def _get_json(url: str) -> dict[str, Any]:
    import urllib.request

    with urllib.request.urlopen(url, timeout=3) as res:
        return json.loads(res.read())


# ======================================================================================
# live: 発話の音声(macOS の say)
# ======================================================================================
UTTERANCES = {
    "thinklet": {
        "vision": "いま見えているものを説明してください。",
        "volume": "音量を三十パーセントにしてください。",
        "record": "録画を始めてください。",
        "snapshot": "写真を撮って、何が写っているか教えてください。",
        "remote": "アトムの音量を二十パーセントにしてください。",
        "vol60": "アトムの音量を六十パーセントにしてください。",
    },
    "esp32": {
        "chat": "今日の天気は?",
        "volume": "音量を下げてください。",
        "long": "日本の歴史について、できるだけ長く、詳しく話してください。",
        "snapshot": "写真を撮って、何が写っているか教えてください。",
        "remote": "シンクレットで録画を始めてください。",
        "photo": "シンクレットで撮影して見せてください。",
    },
}


def make_utterances(dirpath: Path) -> dict[str, Path]:
    if platform.system() != "Darwin" or not shutil.which("say"):
        raise Skip("発話の音声を作れません(macOS の say が必要)")
    rates = {"thinklet": 16000, "esp32": 24000}
    out = {}
    for kind, texts in UTTERANCES.items():
        for key, text in texts.items():
            wav = dirpath / f"{kind}-{key}.wav"
            aiff = dirpath / f"{kind}-{key}.aiff"
            subprocess.run(["say", "-v", "Kyoko", "-o", str(aiff), text], check=True)
            subprocess.run(
                [
                    "afconvert",
                    "-f",
                    "WAVE",
                    "-d",
                    f"LEI16@{rates[kind]}",
                    "-c",
                    "1",
                    str(aiff),
                    str(wav),
                ],
                check=True,
            )
            out[f"{kind}:{key}"] = wav
    return out


def make_jpeg(dirpath: Path) -> bytes:
    """live 用の画像(赤い円)。macOS の sips で JPEG にする。なければ、ダミーの JPEG。"""
    if platform.system() != "Darwin" or not shutil.which("sips"):
        return JPEG
    w = h = 160
    rows = bytearray()
    for y in range(h - 1, -1, -1):
        for x in range(w):
            inside = (x - 80) ** 2 + (y - 80) ** 2 < 55**2
            rows += bytes((0, 0, 220) if inside else (255, 255, 255))  # BGR
    header = (
        b"BM"
        + (54 + len(rows)).to_bytes(4, "little")
        + b"\x00\x00\x00\x00"
        + (54).to_bytes(4, "little")
    )
    dib = (40).to_bytes(4, "little") + w.to_bytes(4, "little") + h.to_bytes(4, "little")
    dib += (1).to_bytes(2, "little") + (24).to_bytes(2, "little") + b"\x00" * 24
    bmp = dirpath / "circle.bmp"
    bmp.write_bytes(header + dib + bytes(rows))
    jpg = dirpath / "circle.jpg"
    subprocess.run(
        ["sips", "-s", "format", "jpeg", str(bmp), "--out", str(jpg)],
        check=True,
        capture_output=True,
    )
    return jpg.read_bytes()


# ======================================================================================
# サーバーの起動(この中で)
# ======================================================================================
@contextlib.asynccontextmanager
async def serve_in_process(live_factory: Any, settings: Settings):
    registry = DeviceRegistry.load(EXAMPLE_DEVICES)
    app = create_app(settings, registry, live_factory)
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", ws_ping_interval=20)
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
        if task.done():
            raise RuntimeError("サーバーを起動できませんでした")
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"ws://127.0.0.1:{port}/v1/ws"
    finally:
        server.should_exit = True
        with contextlib.suppress(Exception):
            await asyncio.wait_for(task, 5)


async def amain(a: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    report = Report(a.mode)
    registry = DeviceRegistry.load(EXAMPLE_DEVICES)
    ids = {
        "thinklet": (a.thinklet_id, a.thinklet_token),
        "esp32": (a.esp32_id, a.esp32_token),
    }
    for kind, (did, _tok) in list(ids.items()):
        if did is None:  # 既定は、devices.example.yaml の先頭の該当デバイス
            devs = [d for d in registry.devices.values() if (kind == "esp32") == (":" in d.id)]
            ids[kind] = (devs[0].id, devs[0].token)
    env = Env(a.mode, "", report, ids)
    tmp = Path(tempfile.mkdtemp(prefix="demo-check-"))
    try:
        if a.mode == "live":
            try:
                env.audio = make_utterances(tmp)
                env.jpeg = make_jpeg(tmp)
            except Skip as e:
                print(f"live モードを実行できません: {e}")
                return 2
        scenarios = [scenario_thinklet, scenario_esp32, scenario_remote]
        if a.only:
            scenarios = [s for s in scenarios if a.only in s.__name__]
        if a.url:
            if not a.allow_replace:
                print(
                    "--url は、同じ Device-Id の実機の接続を 4009 で置き換えます。--allow-replace を付けてください。"
                )
                return 2
            env.url = a.url
            await run_all(env, scenarios)
        elif a.mode == "scripted":
            book = ScriptBook()
            env.book = book
            async with serve_in_process(
                book.factory, Settings(devices_file=EXAMPLE_DEVICES)
            ) as url:
                env.url = url
                await run_all(env, scenarios)
        else:
            from thinklet_agent_server.config import load_dotenv
            from thinklet_agent_server.live.bridge import gemini_live_factory

            load_dotenv()
            settings = Settings.from_env(
                {**__import__("os").environ, "DEVICES_FILE": str(EXAMPLE_DEVICES)}
            )
            if not settings.google_cloud_project:
                print(
                    "GOOGLE_CLOUD_PROJECT が未設定です(ADC を使う Vertex AI)。live モードを省略します。"
                )
                return 2
            async with serve_in_process(gemini_live_factory(settings), settings) as url:
                env.url = url
                await run_all(env, scenarios)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print()
    print(report.markdown())
    if a.report:
        Path(a.report).write_text(report.markdown(), encoding="utf-8")
        print(f"レポート: {a.report}")
    return 1 if report.failed else 0


async def run_all(env: Env, scenarios: list[Callable[[Env], Awaitable[None]]]) -> None:
    for sc in scenarios:
        print(f"\n■ {sc.__doc__.splitlines()[0] if sc.__doc__ else sc.__name__}", flush=True)
        try:
            await asyncio.wait_for(sc(env), 600 if env.live else 120)
        except Exception as e:  # noqa: BLE001
            env.report.steps.append(
                Step(env.report.scenario, "(シナリオの途中)", "FAIL", 0, f"{type(e).__name__}: {e}")
            )
            print(f"  ✗ シナリオが途中で失敗: {type(e).__name__}: {e}")
        finally:
            await env.close_all()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--mode", choices=["scripted", "live"], default="scripted")
    ap.add_argument("--url", default=None, help="起動済みのサーバー(省略すると、この中で起動する)")
    ap.add_argument(
        "--allow-replace", action="store_true", help="--url で、実機の接続の置き換えを許す"
    )
    ap.add_argument("--only", default=None, help="シナリオを絞る(thinklet / esp32 / remote)")
    ap.add_argument("--report", default=None, help="レポートの Markdown の出力先")
    ap.add_argument("--thinklet-id", default=None)
    ap.add_argument("--thinklet-token", default="change-me")
    ap.add_argument("--esp32-id", default=None)
    ap.add_argument("--esp32-token", default="change-me-too")
    a = ap.parse_args()
    sys.exit(asyncio.run(amain(a)))


if __name__ == "__main__":
    main()
