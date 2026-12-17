#!/usr/bin/env python
"""モックサーバー: Gemini なしで、プロトコル(protocol/01-protocol.md)どおりに応答する。

THINKLET(thinklet.app.agent)と ESP32(thinklet.agent.esp32)が、サーバーの本体の完成を待たずに、
並行して開発できるようにするためのもの。**認証(ADC)も、Gemini も使わない。**

できること
  - `/v1/ws` の WebSocket。接続時の認証(Device-Id と token の組)、hello / hello.ack、conversation.*
  - 会話のシミュレーション: ユーザーの発話の終わりを検出して(下記の trigger)、
    transcript(user)→ state(thinking)→ [tool_call → tool_result] → state(speaking)→ 0x02(音声)
    + transcript(agent、累積)→ state(listening)の順に、プロトコルの規則(§3.4)で返す
  - 音声: 事前に作ったアセット(scripts/mock_assets/)を返す。pcm16 は24kHz、opus はクライアントが宣言した frame_ms
  - 割り込み(interrupt → audio.flush → state: listening)、conversation.stop の冪等性、idle_timeout、
    同じグループの会話の preempted、半二重の違反(speaking 中の 0x01)の検出
  - 管理用の HTTP(同じポート。下記)で、任意のメッセージの送信や、待機中のデバイスへの tool_call(origin 付き)を試せる

ユーザーの発話の終わり(--trigger)
  auto    pcm16 は energy(音量で検出)、opus は timer(--utterance-ms 分の音声が届いたら)
  energy  pcm16 のみ。音量の閾値で、発話の開始と終了(無音 700ms)を検出する(実機のマイクに近い)
  timer   音声フレームが --utterance-ms 分届くたびに、発話が終わったとみなす
  admin   自動では始めない。/admin/turn で始める(idle_timeout などのテスト用)

管理用 HTTP(認証なし。ローカルの開発用)
  GET  /healthz
  GET  /admin/sessions
  GET  /admin/turn?device=<id>&scenario=plain|tool|snapshot|long|photo
       (photo は、image: true のツール(take_photo)を持つデバイスだけ。cycle には入らない)
  GET  /admin/send?device=<id>&json=<URLエンコードした JSON のメッセージ>
  GET  /admin/tool_call?device=<id>&name=<tool>&args=<JSON>&origin=<呼び出し元のdevice_id>[&origin_name=<呼び名>]
       待機中のデバイスにも tool_call を送り、tool_result を待って返す(デバイス間操作の確認用)

起動
  uv run python scripts/mock_server.py --port 8080
  (config/devices.yaml があれば、それを使う。なければ config/devices.example.yaml)
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import struct
import sys
import time
import uuid
import wave
from array import array
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import yaml
from jsonschema import Draft202012Validator
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT.parent / "protocol"
ASSETS = Path(__file__).resolve().parent / "mock_assets"

log = logging.getLogger("mock")

OUT_RATE = 24000
PCM_CHUNK_MS = 40
KIND_AUDIO_UP, KIND_AUDIO_DOWN, KIND_VIDEO, KIND_SNAPSHOT = 0x01, 0x02, 0x03, 0x04
VIDEO_LOG_EVERY = 10  # 映像(0x03)は、1枚目と、この枚数ごとにログに出す(スナップショットは毎回)

ENERGY_RMS_THRESHOLD = 300  # int16 の RMS。実機のノイズフロアより高く、発話より低い値
ENERGY_MIN_SPEECH_MS = 300
ENERGY_END_SILENCE_MS = 700

USER_TEXT = {
    "plain": "こんにちは",
    "tool": "音量を三十パーセントに下げて",
    "snapshot": "いま見えているものを教えて",
    "long": "日本の歴史について、詳しく話して",
    "photo": "写真を撮って",
}
SCENARIO_ORDER = ["plain", "tool", "snapshot", "long"]
EXTRA_SCENARIOS = ["photo"]  # cycle には入れない(admin と --scenario で指定したときだけ)


# ======================================================================================
# 設定とアセット
# ======================================================================================
@dataclass
class Config:
    host: str = "0.0.0.0"
    port: int = 8080
    devices_file: Path | None = None
    speed: float = 1.0
    trigger: str = "auto"
    utterance_ms: int = 3000
    scenario: str = "cycle"
    live_delay_ms: int = 300
    idle_timeout_ms: int = 120_000
    tool_timeout_ms: int = 15_000
    no_auth: bool = False


def load_devices(path: Path | None) -> tuple[dict[str, dict], dict[str, dict]]:
    candidates = (
        [path]
        if path
        else [ROOT / "config" / "devices.yaml", ROOT / "config" / "devices.example.yaml"]
    )
    for p in candidates:
        if p and p.exists():
            data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
            log.info("デバイス設定: %s", p)
            return {str(d["id"]): d for d in data.get("devices", [])}, data.get("groups", {}) or {}
    raise SystemExit(
        "devices.yaml が見つかりません(config/devices.example.yaml をコピーしてください)"
    )


ASSETS_MISSING_MESSAGE = (
    "モックの音声アセットがありません({path})。先に `uv run python scripts/make_mock_assets.py` を"
    "実行してください(macOS の say と ffmpeg が必要。約10秒。docs/mock-server.md)。"
)


class Assets:
    def __init__(self) -> None:
        manifest = ASSETS / "manifest.json"
        if not manifest.is_file():
            raise SystemExit(ASSETS_MISSING_MESSAGE.format(path=ASSETS))
        self.manifest: dict[str, dict] = json.loads(manifest.read_text(encoding="utf-8"))
        self._pcm: dict[str, list[bytes]] = {}
        self._opus: dict[tuple[str, int], list[bytes]] = {}

    def text(self, name: str) -> str:
        return self.manifest[name]["text"]

    def ms(self, name: str) -> int:
        return self.manifest[name]["ms"]

    def pcm_chunks(self, name: str) -> list[bytes]:
        if name not in self._pcm:
            with wave.open(str(ASSETS / f"{name}.wav"), "rb") as w:
                data = w.readframes(w.getnframes())
            step = OUT_RATE * PCM_CHUNK_MS // 1000 * 2
            self._pcm[name] = [data[i : i + step] for i in range(0, len(data), step)]
        return self._pcm[name]

    def opus_packets(self, name: str, frame_ms: int) -> list[bytes]:
        key = (name, frame_ms)
        if key not in self._opus:
            raw = (ASSETS / f"{name}.opus{frame_ms}.pkts").read_bytes()
            pkts, i = [], 0
            while i < len(raw):
                (n,) = struct.unpack(">H", raw[i : i + 2])
                pkts.append(raw[i + 2 : i + 2 + n])
                i += 2 + n
            self._opus[key] = pkts
        return self._opus[key]


class Schemas:
    def __init__(self) -> None:
        self.by_type: dict[str, Draft202012Validator] = {}
        for p in sorted((PROTOCOL / "schemas").glob("*.schema.json")):
            s = json.loads(p.read_text(encoding="utf-8"))
            self.by_type[s["properties"]["type"]["const"]] = Draft202012Validator(s)

    def errors(self, msg: Any) -> list[str]:
        if not isinstance(msg, dict) or "type" not in msg:
            return ["type がありません"]
        v = self.by_type.get(msg["type"])
        if v is None:
            return [f"未知の type: {msg['type']}"]
        return [e.message for e in v.iter_errors(msg)]


def rms_int16le(pcm: bytes) -> float:
    n = len(pcm) // 2
    if n == 0:
        return 0.0
    a = array("h")
    a.frombytes(pcm[: n * 2])
    if sys.byteorder == "big":
        a.byteswap()
    return (sum(x * x for x in a) / n) ** 0.5


def cumulative_fragments(text: str) -> list[str]:
    """「、」「。」の区切りで、累積した全文の列にする(transcript の text は累積。§3.2)。"""
    parts, cur = [], ""
    for ch in text:
        cur += ch
        if ch in "、。":
            parts.append(cur)
    if cur and (not parts or parts[-1] != cur):
        parts.append(cur)
    return parts


# ======================================================================================
# セッション(1接続)
# ======================================================================================
class Session:
    def __init__(
        self, server: MockServer, ws: ServerConnection, device_id: str, device_cfg: dict
    ) -> None:
        self.server, self.ws, self.device_id, self.cfg = server, ws, device_id, device_cfg
        self.id = "s-" + uuid.uuid4().hex[:8]
        self.hello: dict | None = None
        self.in_conversation = False  # グループ内の「会話中」として登録済み
        self.started = False  # conversation.started を送った(この後から 0x01 / 0x03 を受け付ける)
        self.starting = False  # conversation.start を受けて、started を送るまで
        self.start_task: asyncio.Task | None = None
        self.mode: str | None = None
        self.state: str | None = None
        self.turn_id = 0
        self.turn_task: asyncio.Task | None = None
        self.speaking = False
        self.agent_text = ""
        self.pending: dict[str, asyncio.Future] = {}
        self.snapshots: list[bytes] = []
        self.last_activity = time.monotonic()
        self.idle_task: asyncio.Task | None = None
        self._scenario_i = 0
        self._forced: str | None = None
        # 発話の検出
        self._speech_ms = 0.0
        self._silence_ms = 0.0
        self._speech_active = False
        self._timer_ms = 0.0
        # 統計(/admin/sessions)
        self.stats = {
            "audio_up_frames": 0,
            "video_frames": 0,
            "snapshot_frames": 0,
            "dropped_before_started": 0,
            "half_duplex_violations": 0,
            "turns": 0,
        }

    # ---------------------------------------------------------------- 送信
    def tag(self) -> str:
        return f"{self.device_id}/{self.id}"

    async def send(self, msg: dict) -> None:
        errs = self.server.schemas.errors(msg)
        if errs:
            log.error(
                "[%s] モックが送ろうとしたメッセージがスキーマに合いません: %s %s",
                self.tag(),
                msg,
                errs,
            )
        if msg["type"] == "state":
            self.state = msg["state"]
        log.info("[%s] → %s", self.tag(), json.dumps(msg, ensure_ascii=False)[:200])
        with contextlib.suppress(ConnectionClosed):
            await self.ws.send(json.dumps(msg, ensure_ascii=False))

    async def sleep(self, sec: float) -> None:
        await asyncio.sleep(max(0.0, sec / self.server.cfg.speed))

    # ---------------------------------------------------------------- 受信ループ
    async def run(self) -> None:
        try:
            async for raw in self.ws:
                if isinstance(raw, bytes):
                    await self.on_binary(raw)
                else:
                    await self.on_text(raw)
        except ConnectionClosed:
            pass
        finally:
            await self.cleanup()

    async def cleanup(self) -> None:
        self.in_conversation = self.started = False
        for t in (self.turn_task, self.idle_task, self.start_task):
            if t:
                t.cancel()
        for f in self.pending.values():
            if not f.done():
                f.cancel()
        if self.server.sessions.get(self.device_id) is self:
            del self.server.sessions[self.device_id]
        log.info("[%s] 切断", self.tag())

    async def on_text(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            return await self.error("bad_request", "JSON として解釈できません", fatal=True)
        errs = self.server.schemas.errors(msg)
        log.info("[%s] ← %s", self.tag(), raw[:200])
        if errs:
            log.warning("[%s] スキーマに合わないメッセージ: %s", self.tag(), errs)
            if msg.get("type") in self.server.schemas.by_type:
                return await self.error("bad_request", "; ".join(errs)[:200], fatal=False)
        t = msg.get("type")
        if self.hello is None:
            if t != "hello":
                return await self.error("bad_request", "最初のメッセージは hello です", fatal=True)
            return await self.on_hello(msg)
        handler = {
            "conversation.start": self.on_start,
            "conversation.stop": self.on_stop,
            "interrupt": self.on_interrupt,
            "tool_result": self.on_tool_result,
        }.get(t)
        if handler:
            await handler(msg)
        else:
            log.warning("[%s] 未知の type(無視): %s", self.tag(), t)

    async def error(self, code: str, message: str, fatal: bool = False) -> None:
        await self.send({"type": "error", "code": code, "message": message, "fatal": fatal})
        if fatal:
            await self.ws.close(1008, message[:100])

    # ---------------------------------------------------------------- hello
    async def on_hello(self, msg: dict) -> None:
        if msg["device"]["id"] != self.device_id:
            return await self.error(
                "bad_request", "hello.device.id が Device-Id ヘッダと一致しません", fatal=True
            )
        self.hello = msg
        audio, caps = msg["audio"], msg["capabilities"]
        ack: dict[str, Any] = {
            "type": "hello.ack",
            "session_id": self.id,
            "audio_down": {"codec": audio["codec"], "sample_rate": OUT_RATE, "channels": 1},
            "tool_timeout_ms": self.server.cfg.tool_timeout_ms,
            "conversation_idle_timeout_ms": self.server.cfg.idle_timeout_ms,
        }
        if audio["codec"] == "opus":
            ack["audio_down"]["frame_ms"] = audio["frame_ms"]
        if caps["video"] != "none":
            v = self.cfg.get("video") or {}
            ack["video"] = {
                "fps": v.get("fps", 1),
                "max_edge": v.get("max_edge", 640),
                "snapshot_max_edge": v.get("snapshot_max_edge", 1280),
                "jpeg_quality": v.get("jpeg_quality", 70),
            }
        await self.send(ack)

    # ---------------------------------------------------------------- 会話
    async def on_start(self, msg: dict) -> None:
        if self.in_conversation or self.starting:
            return log.info("[%s] 会話中の conversation.start は無視します", self.tag())
        assert self.hello
        mode = msg.get("mode") or (
            "open" if self.hello["capabilities"]["duplex"] == "full" else "half_duplex"
        )
        # Live セッションの確立を待つ間も、受信ループは動かす(started の前に届いた音声・映像は破棄するため)
        self.starting = True
        self.start_task = asyncio.create_task(self._do_start(mode))

    async def _do_start(self, mode: str) -> None:
        try:
            if not await self.server.begin_conversation(self):
                # 同じグループで別のデバイスが会話中(先勝ち)。conversation.started は送らない
                await self.error("busy", "Another device in the group is in a conversation")
                return
            await self.sleep(
                self.server.cfg.live_delay_ms / 1000
            )  # Live セッション確立の待ち時間を模擬する
            if not self.in_conversation:
                return
            self.mode = mode
            self._reset_detection()
            self.touch()
            self.idle_task = asyncio.create_task(self.idle_watch())
            await self.send({"type": "conversation.started", "mode": mode})
            self.started = True
            self.state = "listening"  # conversation.started の直後が listening(state は送らない)
        finally:
            self.starting = False

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    def _reset_detection(self) -> None:
        self._speech_ms = self._silence_ms = self._timer_ms = 0.0
        self._speech_active = False

    async def idle_watch(self) -> None:
        limit = self.server.cfg.idle_timeout_ms / 1000 / self.server.cfg.speed
        while self.in_conversation:
            await asyncio.sleep(0.05)
            if self.speaking or (self.turn_task and not self.turn_task.done()):
                self.touch()
            elif time.monotonic() - self.last_activity > limit:
                return await self.end("idle_timeout")

    async def end(self, reason: str) -> None:
        """サーバー起因の会話終了(conversation.ended を送る)。"""
        if not self.in_conversation:
            return
        self.in_conversation = False
        self.started = False
        self.mode = None
        await self.cancel_turn()
        await self.send({"type": "conversation.ended", "reason": reason})

    async def on_stop(self, _msg: dict) -> None:
        if self.starting and self.start_task:
            self.start_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self.start_task
            self.starting = False
            self.in_conversation = False
            return await self.send({"type": "conversation.ended", "reason": "client_request"})
        if not self.in_conversation:
            return log.info("[%s] 会話中でない conversation.stop は無視します(冪等)", self.tag())
        await self.end("client_request")

    async def cancel_turn(self) -> None:
        t, self.turn_task = self.turn_task, None
        if t and not t.done():
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        self.speaking = False

    async def on_interrupt(self, _msg: dict) -> None:
        if not self.in_conversation:
            return
        was_active = bool(self.turn_task and not self.turn_task.done())
        await self.cancel_turn()
        await self.flush_and_listen(was_active)

    async def flush_and_listen(self, finalize_agent: bool = True) -> None:
        await self.send({"type": "audio.flush"})
        if finalize_agent and self.agent_text:
            await self.send(
                {
                    "type": "transcript",
                    "turn_id": self.turn_id,
                    "role": "agent",
                    "text": self.agent_text,
                    "final": True,
                }
            )
        self.agent_text = ""
        await self.send({"type": "state", "state": "listening"})
        self._reset_detection()
        self.touch()

    # ---------------------------------------------------------------- 上りのフレーム
    async def on_binary(self, data: bytes) -> None:
        if not data:
            return
        kind, payload = data[0], data[1:]
        if kind == KIND_AUDIO_UP:
            return await self.on_audio(payload)
        if kind in (KIND_VIDEO, KIND_SNAPSHOT):
            ok = payload[:2] == b"\xff\xd8"
            key = "video_frames" if kind == KIND_VIDEO else "snapshot_frames"
            if not self.started and kind == KIND_VIDEO:
                self.stats["dropped_before_started"] += 1
                return log.warning(
                    "[%s] conversation.started の前(または会話外)に映像(0x03)が届きました(破棄)",
                    self.tag(),
                )
            self.stats[key] += 1
            if (
                self.stats[key] == 1
                or self.stats[key] % VIDEO_LOG_EVERY == 0
                or kind == KIND_SNAPSHOT
            ):
                log.info(
                    "[%s] ← %s %d 枚目 %d バイト(JPEG %s)",
                    self.tag(),
                    "映像" if kind == KIND_VIDEO else "スナップショット",
                    self.stats[key],
                    len(payload),
                    "OK" if ok else "NG",
                )
            if kind == KIND_SNAPSHOT:
                self.snapshots.append(payload)
            return
        log.warning("[%s] 未知のフレーム種別: 0x%02x", self.tag(), kind)

    async def on_audio(self, payload: bytes) -> None:
        if not self.started:
            self.stats["dropped_before_started"] += 1
            if self.stats["dropped_before_started"] in (1, 50):
                log.warning(
                    "[%s] conversation.started の前(または会話外)に音声(0x01)が届きました(破棄)",
                    self.tag(),
                )
            return
        busy = self.speaking or bool(self.turn_task and not self.turn_task.done())
        assert self.hello
        audio = self.hello["audio"]
        rate = audio["sample_rate"]
        if self.mode == "half_duplex" and busy:
            self.stats["half_duplex_violations"] += 1
            if self.stats["half_duplex_violations"] in (1, 25):
                log.warning(
                    "[%s] 半二重なのに、エージェントの発話中に音声(0x01)が届きました(クライアントのバグの可能性)",
                    self.tag(),
                )
            return
        self.stats["audio_up_frames"] += 1
        frame_ms = (
            (len(payload) / 2 / rate * 1000) if audio["codec"] == "pcm16" else audio["frame_ms"]
        )
        trigger = self.server.cfg.trigger
        if trigger == "auto":
            trigger = "energy" if audio["codec"] == "pcm16" else "timer"
        if trigger == "energy" and audio["codec"] != "pcm16":
            trigger = "timer"
        if trigger == "admin":
            return
        if busy:  # open モード: エージェントの発話中の音声。energy なら割り込み(barge-in)を検出する
            if trigger == "energy" and self._detect_energy(payload, frame_ms) == "start":
                log.info("[%s] 発話の割り込みを検出(barge-in)", self.tag())
                await self.cancel_turn()
                await self.flush_and_listen()
            return
        if trigger == "energy":
            ev = self._detect_energy(payload, frame_ms)
            if ev == "start":
                self.touch()
            elif ev == "end":
                await self.start_turn()
        else:  # timer
            self._timer_ms += frame_ms
            if self._timer_ms >= self.server.cfg.utterance_ms:
                self._timer_ms = 0.0
                self.touch()
                await self.start_turn()

    def _detect_energy(self, pcm: bytes, frame_ms: float) -> str | None:
        loud = rms_int16le(pcm) >= ENERGY_RMS_THRESHOLD
        if loud:
            self._speech_ms += frame_ms
            self._silence_ms = 0.0
            if not self._speech_active and self._speech_ms >= ENERGY_MIN_SPEECH_MS:
                self._speech_active = True
                return "start"
        else:
            if self._speech_active:
                self._silence_ms += frame_ms
                if self._silence_ms >= ENERGY_END_SILENCE_MS:
                    self._reset_detection()
                    return "end"
            else:
                self._speech_ms = 0.0
        return None

    # ---------------------------------------------------------------- ターン
    def available_scenarios(self) -> list[str]:
        names = {t["name"] for t in (self.hello or {}).get("tools", [])}
        out = ["plain"]
        if names:
            out.append("tool")
        if "take_snapshot" in names:
            out.append("snapshot")
        out.append("long")
        return out

    def image_tool(self) -> str | None:
        """`take_snapshot` 以外の image ツール(rev4。例: take_photo)の名前。"""
        for t in (self.hello or {}).get("tools", []):
            if t.get("image") and t["name"] != "take_snapshot":
                return t["name"]
        return None

    def next_scenario(self) -> str:
        if self._forced:
            s, self._forced = self._forced, None
            return s
        cfg = self.server.cfg.scenario
        if cfg != "cycle":
            return cfg
        avail = self.available_scenarios()
        s = avail[self._scenario_i % len(avail)]
        self._scenario_i += 1
        return s

    async def start_turn(self, scenario: str | None = None) -> bool:
        if not self.started or (self.turn_task and not self.turn_task.done()):
            return False
        sc = scenario or self.next_scenario()
        if sc == "photo" and self.image_tool() is None:
            sc = "plain"
        if sc in ("tool", "snapshot") and sc not in self.available_scenarios():
            sc = "plain"
        self.turn_task = asyncio.create_task(self.run_turn(sc))
        return True

    async def run_turn(self, scenario: str) -> None:
        self.turn_id += 1
        self.stats["turns"] += 1
        tid = self.turn_id
        self.agent_text = ""
        log.info("[%s] ターン %d を開始(シナリオ: %s)", self.tag(), tid, scenario)
        await self.send(
            {
                "type": "transcript",
                "turn_id": tid,
                "role": "user",
                "text": USER_TEXT[scenario],
                "final": True,
            }
        )
        await self.send({"type": "state", "state": "thinking"})
        await self.sleep(0.3)
        reply = {"plain": "reply_plain", "long": "reply_long"}.get(scenario, "reply_plain")
        if scenario in ("tool", "snapshot", "photo"):
            ok = await self.call_scenario_tool(scenario)
            reply = (
                ("reply_snapshot" if scenario == "snapshot" else "reply_tool_ok")
                if ok
                else "reply_tool_fail"
            )
        await self.speak(reply, tid)

    async def call_scenario_tool(self, scenario: str) -> bool:
        assert self.hello
        tools = self.hello["tools"]
        if scenario == "snapshot":
            name, args = "take_snapshot", {}
            self.snapshots.clear()
        elif scenario == "photo":
            assert self.image_tool() is not None
            name, args = self.image_tool(), {}
            self.snapshots.clear()
        else:
            tool = next((t for t in tools if t["name"] == "set_volume"), tools[0])
            name, args = tool["name"], ({"level": 30} if tool["name"] == "set_volume" else {})
        result = await self.call_tool(name, args)
        if result is None:
            return False  # タイムアウト
        if not result.get("ok"):
            return False
        if scenario in ("snapshot", "photo") and not self.snapshots:
            log.error(
                "[%s] 撮影ツールの tool_result(ok)を受けたが、その前に 0x04(スナップショット)が届いていません"
                "(プロトコル違反。01-protocol.md §5.3)",
                self.tag(),
            )
            return False
        return True

    async def call_tool(self, name: str, args: dict, origin: dict | None = None) -> dict | None:
        call_id = f"c-{uuid.uuid4().hex[:6]}"
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self.pending[call_id] = fut
        msg: dict[str, Any] = {"type": "tool_call", "call_id": call_id, "name": name, "args": args}
        if origin:
            msg["origin"] = origin
        await self.send(msg)
        try:
            return await asyncio.wait_for(fut, self.server.cfg.tool_timeout_ms / 1000)
        except TimeoutError:
            await self.send(
                {
                    "type": "error",
                    "code": "tool_timeout",
                    "message": f"{name} の応答がありません",
                    "fatal": False,
                }
            )
            return None
        finally:
            self.pending.pop(call_id, None)

    async def on_tool_result(self, msg: dict) -> None:
        fut = self.pending.get(msg["call_id"])
        if fut is None or fut.done():
            return log.warning(
                "[%s] 未知(または応答済み)の call_id の tool_result: %s", self.tag(), msg["call_id"]
            )
        fut.set_result(msg)

    async def speak(self, asset: str, tid: int) -> None:
        assert self.hello
        a = self.server.assets
        codec = self.hello["audio"]["codec"]
        if codec == "pcm16":
            frames, frame_ms = a.pcm_chunks(asset), PCM_CHUNK_MS
        else:
            frame_ms = self.hello["audio"]["frame_ms"]
            frames = a.opus_packets(asset, frame_ms)
        lead_ms = int(self.cfg.get("downlink_lead_ms", 0) or 0)
        fragments = cumulative_fragments(a.text(asset))
        total_ms = len(frames) * frame_ms
        frag_at = [
            total_ms * len(f) / len(fragments[-1]) for f in fragments
        ]  # 累積の断片が話し終わる時刻
        self.speaking = True
        self.agent_text = ""
        await self.send({"type": "state", "state": "speaking"})  # 最初の音声パケットの直前
        t0 = time.monotonic()
        nxt = 0
        for i, frame in enumerate(frames):
            due = max(0.0, (i * frame_ms - lead_ms) / 1000) / self.server.cfg.speed
            delay = t0 + due - time.monotonic()
            if delay > 0:
                await asyncio.sleep(delay)
            with contextlib.suppress(ConnectionClosed):
                await self.ws.send(bytes([KIND_AUDIO_DOWN]) + frame)
            while nxt < len(fragments) and i * frame_ms >= frag_at[nxt] - frame_ms:
                self.agent_text = fragments[nxt]
                last = nxt == len(fragments) - 1
                if not last:
                    await self.send(
                        {
                            "type": "transcript",
                            "turn_id": tid,
                            "role": "agent",
                            "text": self.agent_text,
                            "final": False,
                        }
                    )
                nxt += 1
        # 音声を送り切ってから final の transcript と listening を送る(§3.3、§3.4)
        await self.send(
            {
                "type": "transcript",
                "turn_id": tid,
                "role": "agent",
                "text": fragments[-1],
                "final": True,
            }
        )
        self.agent_text = ""
        await self.send({"type": "state", "state": "listening"})
        self.speaking = False
        self._reset_detection()
        self.touch()


# ======================================================================================
# サーバー
# ======================================================================================
class MockServer:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.devices, self.groups = load_devices(cfg.devices_file)
        self.assets = Assets()
        self.schemas = Schemas()
        self.sessions: dict[str, Session] = {}
        self._group_locks: dict[str, asyncio.Lock] = {}
        self._closing: set[asyncio.Task] = set()

    # ---------------------------------------------------------------- グループ(exclusive_conversation)
    async def begin_conversation(self, s: Session) -> bool:
        """登録できたら True。先勝ち(first。既定)で、同じグループに会話中の別のデバイスがあれば False。"""
        group = s.cfg.get("group")
        lock = self._group_locks.setdefault(group or f"_{s.device_id}", asyncio.Lock())
        async with lock:  # conversation.start の登録を、グループ単位で直列化する(§7.3)
            g = self.groups.get(group) or {} if group else {}
            if g.get("exclusive_conversation"):
                policy = g.get("exclusive_policy", "first")
                if policy not in ("first", "latest"):
                    raise SystemExit(
                        f"グループ {group!r} の exclusive_policy {policy!r} は不正です"
                    )
                others = [
                    o
                    for o in self.sessions.values()
                    if o is not s and o.cfg.get("group") == group and o.in_conversation
                ]
                if others and policy == "first":
                    log.info(
                        "[%s] 同じグループ(%s)で会話中のため busy: %s",
                        s.tag(),
                        group,
                        others[0].tag(),
                    )
                    return False
                for other in others:
                    log.info(
                        "[%s] 同じグループ(%s)の別の会話を中断します: %s",
                        s.tag(),
                        group,
                        other.tag(),
                    )
                    await other.end("preempted")
            s.in_conversation = True
            return True

    # ---------------------------------------------------------------- HTTP(認証と管理)
    async def process_request(self, conn: ServerConnection, request: Any):
        url = urlparse(request.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/v1/ws":
            return self.authenticate(conn, request)
        if url.path == "/healthz":
            return self.json_response(
                conn,
                {
                    "status": "ok",
                    "mock": True,
                    "sessions": len(self.sessions),
                    "protocol_revision": (PROTOCOL / "PROTOCOL_REVISION").read_text().strip(),
                },
            )
        if url.path.startswith("/admin/"):
            return await self.admin(conn, url.path, q)
        return conn.respond(HTTPStatus.NOT_FOUND, "not found\n")

    def authenticate(self, conn: ServerConnection, request: Any):
        h = request.headers
        device_id = h.get("Device-Id")
        auth = h.get("Authorization", "")
        if not device_id or not auth.startswith("Bearer "):
            return conn.respond(
                HTTPStatus.UNAUTHORIZED, "Device-Id と Authorization: Bearer <token> が必要です\n"
            )
        if not self.cfg.no_auth:
            dev = self.devices.get(device_id)
            if dev is None or str(dev.get("token")) != auth[len("Bearer ") :]:
                log.warning("認証失敗: Device-Id=%s", device_id)
                return conn.respond(HTTPStatus.UNAUTHORIZED, "認証に失敗しました\n")
        return None

    def json_response(self, conn: ServerConnection, body: Any, status: HTTPStatus = HTTPStatus.OK):
        resp = conn.respond(status, json.dumps(body, ensure_ascii=False, indent=2) + "\n")
        resp.headers["Content-Type"] = "application/json; charset=utf-8"
        return resp

    async def admin(self, conn: ServerConnection, path: str, q: dict[str, str]):
        if path == "/admin/sessions":
            return self.json_response(
                conn,
                [
                    {
                        "device_id": s.device_id,
                        "session_id": s.id,
                        "name": s.cfg.get("name"),
                        "group": s.cfg.get("group"),
                        "in_conversation": s.in_conversation,
                        "mode": s.mode,
                        "state": s.state,
                        "turn_id": s.turn_id,
                        "tools": [t["name"] for t in (s.hello or {}).get("tools", [])],
                        "stats": s.stats,
                    }
                    for s in self.sessions.values()
                ],
            )
        s = self.sessions.get(q.get("device", ""))
        if s is None:
            return self.json_response(
                conn,
                {"error": "device が接続していません", "device": q.get("device")},
                HTTPStatus.NOT_FOUND,
            )
        if path == "/admin/turn":
            sc = q.get("scenario") or None
            if sc and sc not in [*SCENARIO_ORDER, *EXTRA_SCENARIOS]:
                return self.json_response(
                    conn,
                    {"error": f"scenario は {[*SCENARIO_ORDER, *EXTRA_SCENARIOS]}"},
                    HTTPStatus.BAD_REQUEST,
                )
            started = await s.start_turn(sc)
            return self.json_response(conn, {"started": started, "scenario": sc})
        if path == "/admin/send":
            try:
                msg = json.loads(q["json"])
            except (KeyError, json.JSONDecodeError):
                return self.json_response(
                    conn, {"error": "json=<JSON> が必要です"}, HTTPStatus.BAD_REQUEST
                )
            errs = self.schemas.errors(msg)
            if errs:
                return self.json_response(
                    conn, {"error": "スキーマに合いません", "details": errs}, HTTPStatus.BAD_REQUEST
                )
            await s.send(msg)
            return self.json_response(conn, {"sent": msg})
        if path == "/admin/tool_call":
            try:
                args = json.loads(q.get("args", "{}"))
            except json.JSONDecodeError:
                return self.json_response(
                    conn, {"error": "args は JSON です"}, HTTPStatus.BAD_REQUEST
                )
            origin = None
            if q.get("origin"):
                origin = {
                    "device_id": q["origin"],
                    **({"name": q["origin_name"]} if q.get("origin_name") else {}),
                }
            result = await s.call_tool(q.get("name", ""), args, origin)
            if result is None:
                return self.json_response(
                    conn,
                    {"error": "tool_result がタイムアウトしました"},
                    HTTPStatus.GATEWAY_TIMEOUT,
                )
            return self.json_response(conn, result)
        return self.json_response(conn, {"error": "未知のパス"}, HTTPStatus.NOT_FOUND)

    # ---------------------------------------------------------------- WebSocket
    async def close_old(self, old: Session) -> None:
        with contextlib.suppress(Exception):
            await old.ws.close(4009, "replaced")

    async def handler(self, ws: ServerConnection) -> None:
        h = ws.request.headers
        device_id = h["Device-Id"]
        if h.get("Protocol-Version") != "1":
            return await ws.close(4002, "Protocol-Version は 1 です")
        old = self.sessions.get(device_id)
        s = Session(self, ws, device_id, self.devices.get(device_id, {}))
        self.sessions[device_id] = s
        log.info("[%s] 接続(Client-Id=%s)", s.tag(), h.get("Client-Id", "-"))
        if old is not None:
            log.info("[%s] 同じ Device-Id の古い接続を閉じます(4009)", s.tag())
            # 古い接続の close は待たない(クローズなしで消えた接続だと、ハンドシェイクが最大10秒
            # かかり、新しい接続の hello.ack が遅れる)
            task = asyncio.get_running_loop().create_task(self.close_old(old))
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)
        await s.run()


@contextlib.asynccontextmanager
async def serve_mock(cfg: Config):
    """テストからも使える。`async with serve_mock(cfg) as (server, ws_server): ...`"""
    mock = MockServer(cfg)
    async with serve(
        mock.handler,
        cfg.host,
        cfg.port,
        process_request=mock.process_request,
        ping_interval=20,
        ping_timeout=20,
        max_size=8 * 1024 * 1024,
    ) as ws_server:
        yield mock, ws_server


def parse_args(argv: list[str] | None = None) -> tuple[Config, str]:
    ap = argparse.ArgumentParser(description="モックサーバー(Gemini なし)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--devices-file", type=Path, default=None)
    ap.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="時間の倍率(音声の送出、待ち時間。テストでは大きくする)",
    )
    ap.add_argument("--trigger", choices=["auto", "energy", "timer", "admin"], default="auto")
    ap.add_argument(
        "--utterance-ms", type=int, default=3000, help="timer のとき、発話とみなす音声の長さ"
    )
    ap.add_argument(
        "--scenario", choices=["cycle", *SCENARIO_ORDER, *EXTRA_SCENARIOS], default="cycle"
    )
    ap.add_argument(
        "--live-delay-ms", type=int, default=300, help="conversation.start から started までの遅延"
    )
    ap.add_argument("--idle-timeout-ms", type=int, default=120_000)
    ap.add_argument("--tool-timeout-ms", type=int, default=15_000)
    ap.add_argument(
        "--no-auth", action="store_true", help="認証しない(任意の Device-Id と token を受け付ける)"
    )
    ap.add_argument("--log-level", default="INFO")
    a = ap.parse_args(argv)
    cfg = Config(
        a.host,
        a.port,
        a.devices_file,
        a.speed,
        a.trigger,
        a.utterance_ms,
        a.scenario,
        a.live_delay_ms,
        a.idle_timeout_ms,
        a.tool_timeout_ms,
        a.no_auth,
    )
    return cfg, a.log_level


async def amain(cfg: Config) -> None:
    async with serve_mock(cfg) as (mock, ws_server):
        port = ws_server.sockets[0].getsockname()[1]
        log.info(
            "モックサーバーを起動しました: ws://%s:%d/v1/ws(デバイス: %s)",
            cfg.host,
            port,
            ", ".join(mock.devices) or "-",
        )
        log.info("管理用 HTTP: http://localhost:%d/admin/sessions", port)
        await ws_server.serve_forever()


if __name__ == "__main__":
    config, level = parse_args()
    logging.basicConfig(
        level=level.upper(), format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S"
    )
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(amain(config))
