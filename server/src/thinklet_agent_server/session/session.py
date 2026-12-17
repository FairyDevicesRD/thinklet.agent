"""1接続分の状態。

内部の状態は `standby`(会話していない)と `conversation`(会話中)。プロトコルの `state`
(listening / thinking / speaking)とは別のもの。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from pydantic import ValidationError

from thinklet_agent_server.audio.codec import DownlinkFramer, OpusDecoder
from thinklet_agent_server.audio.pacer import Pacer
from thinklet_agent_server.config import (
    AUDIO_DOWN_SAMPLE_RATE,
    CLOSE_FATAL_ERROR,
    SUPPORTED_CODECS,
    SUPPORTED_FRAME_MS,
    SUPPORTED_UP_SAMPLE_RATES,
    Settings,
)
from thinklet_agent_server.devices.registry import DeviceConfig
from thinklet_agent_server.live.bridge import (
    LiveBridge,
    LiveEvents,
    LiveFactory,
    LiveUnavailableError,
    ToolCallRequest,
    ToolResponse,
)
from thinklet_agent_server.protocol import messages as m
from thinklet_agent_server.protocol.frames import FrameType, make_frame, parse_frame
from thinklet_agent_server.remote.meta_tools import META_TOOL_NAMES
from thinklet_agent_server.session.manager import SessionManager
from thinklet_agent_server.session.state_emitter import StateEmitter
from thinklet_agent_server.session.tool_bridge import ToolBridge

log = logging.getLogger(__name__)

UPLINK_QUEUE_FRAMES = 250  # 40ms × 250 = 10秒。Gemini が遅れてもメモリを使い切らない
# 暴走の歯止め: 同じツールを、短時間に何度も呼ぼうとしたら、デバイスに送らず、Gemini に止めさせる
TOOL_REPEAT_LIMIT = 4
TOOL_REPEAT_WINDOW_S = 10.0
MODES = ("open", "half_duplex")
JPEG_MAGIC = b"\xff\xd8"
MAX_VIDEO_FRAME_BYTES = 2 * 1024 * 1024  # ストリームの1枚(長辺 640 なら数十KB)
MAX_SNAPSHOT_BYTES = 8 * 1024 * 1024  # スナップショット(長辺 1280 でも数百KB)
VIDEO_CAPABILITIES = ("none", "snapshot", "stream")
DUPLEX_CAPABILITIES = ("full", "half")


class Transport(Protocol):
    """WebSocket の薄い抽象(テストで差し替えられるようにする)。"""

    async def send_text(self, data: str) -> None: ...
    async def send_bytes(self, data: bytes) -> None: ...
    async def close(self, code: int, reason: str = "") -> None: ...


class ProtocolViolation(Exception):
    def __init__(self, code: str, message: str, fatal: bool = False) -> None:
        super().__init__(message)
        self.code, self.message, self.fatal = code, message, fatal


@dataclass
class Conversation:
    mode: str
    bridge: LiveBridge | None = None
    started: bool = False  # conversation.started を送った後か(それまでの 0x01/0x03/0x04 は破棄)
    idle_task: asyncio.Task[None] | None = None
    emitter: StateEmitter | None = None
    tool_tasks: dict[str, asyncio.Task[None]] = field(default_factory=dict)
    pacer: Pacer | None = None
    uplink: asyncio.Queue[bytes] = field(default_factory=lambda: asyncio.Queue(UPLINK_QUEUE_FRAMES))
    uplink_task: asyncio.Task[None] | None = None
    decoder: OpusDecoder | None = None
    video_latest: bytes | None = None  # 映像は最新の1枚だけ持つ(遅れたら古いものを捨てる)
    video_event: asyncio.Event = field(default_factory=asyncio.Event)
    video_task: asyncio.Task[None] | None = None
    tool_history: dict[str, list[float]] = field(default_factory=dict)  # ツールごとの呼び出しの時刻
    last_activity: float = 0.0  # time.monotonic()。無操作タイムアウトの基準


class Session:
    def __init__(
        self,
        transport: Transport,
        device: DeviceConfig,
        manager: SessionManager,
        settings: Settings,
        live_factory: LiveFactory,
        client_id: str | None = None,
    ) -> None:
        self.transport = transport
        self.device = device
        self.manager = manager
        self.settings = settings
        self.live_factory = live_factory
        self.id = f"s-{uuid.uuid4().hex[:8]}"
        self.client_id = client_id
        self.hello: m.Hello | None = None
        self.conversation: Conversation | None = None
        self.dropped_frames = 0
        self.starting = False  # conversation.start を受けて、会話の登録が済むまで
        self.stop_while_starting = False  # 登録の前に conversation.stop を受けた
        self.tools = ToolBridge(self)
        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[Any]] = set()

    @property
    def tag(self) -> str:
        return f"{self.device.id}/{self.id}"

    @property
    def in_conversation(self) -> bool:
        return self.conversation is not None

    # ------------------------------------------------------------------ 送信
    async def send(self, msg: dict[str, Any]) -> None:
        async with self._send_lock:
            await self.transport.send_text(json.dumps(msg, ensure_ascii=False))

    async def send_error(self, code: str, message: str, fatal: bool = False) -> None:
        await self.send(m.error(code, message, fatal))

    async def close_transport(self, code: int, reason: str = "") -> None:
        with contextlib.suppress(Exception):
            await self.transport.close(code, reason)

    # ------------------------------------------------------------------ 受信ループ
    async def handle_text(self, raw: str) -> None:
        try:
            msg = json.loads(raw)
            if not isinstance(msg, dict) or "type" not in msg:
                raise ValueError("type のない JSON です")
        except ValueError as e:
            await self.send_error("bad_request", f"JSON を解釈できません: {e}")
            return
        kind = msg["type"]
        try:
            if self.hello is None:
                if kind != "hello":
                    raise ProtocolViolation("bad_request", "最初のメッセージは hello です", True)
                await self.on_hello(msg)
            elif kind == "hello":
                await self.send_error("bad_request", "hello は接続ごとに1回です")
            elif kind == "conversation.start":
                await self.on_conversation_start(msg)
            elif kind == "conversation.stop":
                await self.on_conversation_stop()
            elif kind == "interrupt":
                await self.on_interrupt()
            elif kind == "tool_result":
                self.on_tool_result(msg)
            else:
                log.info("[%s] 未知の type を無視します: %r", self.tag, kind)
        except ProtocolViolation as v:
            await self.send_error(v.code, v.message, v.fatal)
            if v.fatal:
                await self.close_transport(CLOSE_FATAL_ERROR, v.code)
                raise

    async def handle_bytes(self, data: bytes) -> None:
        kind, payload = parse_frame(data)
        conv = self.conversation
        if self.hello is None:
            self.dropped_frames += 1  # hello の前
        elif kind is None:
            log.info("[%s] 未知のバイナリ種別を無視します", self.tag)
        elif kind is FrameType.AUDIO_DOWN:
            log.warning("[%s] クライアントから 0x02 が届きました。破棄します", self.tag)
        elif kind is FrameType.SNAPSHOT:
            # take_snapshot の応答は、Standby でも届く(他のデバイスからの操作。§6)
            if self.accepts_jpeg(kind, payload, MAX_SNAPSHOT_BYTES):
                self.tools.on_snapshot(payload)
        elif conv is None or not conv.started:
            self.dropped_frames += 1  # conversation.started の前、または会話外(§3.1)
        else:
            self.on_media_frame(kind, payload)

    def on_media_frame(self, kind: FrameType, payload: bytes) -> None:
        """会話中の 0x01 / 0x03 / 0x04。"""
        conv = self.conversation
        if kind is FrameType.VIDEO and conv is not None and conv.bridge is not None:
            # 映像ストリームは、モデルの文脈づくり用(実測: 最新の1枚の内容は、ツール応答の
            # parts でないと反映されない)。見せたいものは take_snapshot で渡す
            if self.accepts_jpeg(kind, payload, MAX_VIDEO_FRAME_BYTES):
                if conv.video_latest is not None:
                    self.dropped_frames += 1  # 送り切れなかった古い1枚を捨てる
                conv.video_latest = payload
                conv.video_event.set()
                # プレビューは、会話中の 0x03 だけ(0x04 は出さない。終了後に残るのを避ける)
                self.manager.preview.update(self.device.id, payload, time.monotonic())
        elif kind is FrameType.AUDIO_UP and conv is not None and conv.bridge is not None:
            if conv.mode == "half_duplex" and conv.emitter is not None:
                if conv.emitter.delivered_state == "speaking":
                    self.dropped_frames += 1  # 半二重では、speaking の間の 0x01 を破棄する(§3.3)
                    return
            try:
                conv.uplink.put_nowait(payload)
            except asyncio.QueueFull:
                self.dropped_frames += 1

    async def _video_loop(self, conv: Conversation) -> None:
        """映像は、最新の1枚だけを順に Live へ送る(クライアントが速くても、積み上げない)。"""
        assert conv.bridge is not None
        while True:
            await conv.video_event.wait()
            conv.video_event.clear()
            frame, conv.video_latest = conv.video_latest, None
            if frame is not None:
                await conv.bridge.send_video(frame)

    def accepts_jpeg(self, kind: FrameType, payload: bytes, limit: int) -> bool:
        """映像・スナップショットの検査。宣言と違う、JPEG でない、大きすぎるものは破棄する。"""
        assert self.hello is not None
        reason = None
        if self.hello.capabilities.video == "none" or (
            kind is FrameType.VIDEO and self.hello.capabilities.video != "stream"
        ):
            reason = "capabilities.video の宣言と合いません"
        elif not payload.startswith(JPEG_MAGIC):
            reason = "JPEG ではありません"
        elif len(payload) > limit:
            reason = f"大きすぎます({len(payload)} バイト)"
        if reason:
            self.dropped_frames += 1
            log.warning("[%s] 0x%02x のフレームを破棄します: %s", self.tag, kind, reason)
        return reason is None

    async def _uplink_loop(self, conv: Conversation) -> None:
        """上りの音声を、順番にデコードして Gemini へ送る(クライアントのレートのまま)。"""
        assert self.hello is not None and conv.bridge is not None
        a = self.hello.audio
        while True:
            payload = await conv.uplink.get()
            if a.codec == "opus":
                if conv.decoder is None:
                    conv.decoder = OpusDecoder(a.sample_rate, a.frame_ms or 60)
                pcm = await asyncio.to_thread(conv.decoder.decode, payload)
            else:
                pcm = payload[: len(payload) // 2 * 2]
            if pcm:
                await conv.bridge.send_audio(pcm, a.sample_rate)

    async def on_interrupt(self) -> None:
        """ボタンの中断。会話中のときだけ。再生を止め、Gemini の生成を止める。"""
        conv = self.conversation
        if conv is None or not conv.started or conv.emitter is None or conv.bridge is None:
            log.info("[%s] 会話中でないときの interrupt を無視します", self.tag)
            return
        await conv.emitter.manual_interrupt()
        await conv.bridge.send_interrupt()

    def on_tool_result(self, raw: dict[str, Any]) -> None:
        try:
            r = m.ToolResult.model_validate(raw)
        except ValidationError as e:
            raise ProtocolViolation("bad_request", f"tool_result が不正です: {e}") from e
        self.tools.on_tool_result(r.call_id, r.ok, r.result, r.error)

    def live_events(self) -> LiveEvents:
        conv = self.conversation
        assert conv is not None and self.hello is not None
        down = self.hello.audio
        conv.pacer = Pacer(self._send_audio_frame, self.send, lead_ms=self.device.downlink_lead_ms)
        framer = DownlinkFramer(down.codec, AUDIO_DOWN_SAMPLE_RATE, down.frame_ms)
        conv.emitter = StateEmitter(self, conv.pacer, framer)
        return conv.emitter

    async def _send_audio_frame(self, packet: bytes) -> None:
        async with self._send_lock:
            await self.transport.send_bytes(make_frame(FrameType.AUDIO_DOWN, packet))

    # ------------------------------------------------------------------ hello
    async def on_hello(self, raw: dict[str, Any]) -> None:
        try:
            hello = m.Hello.model_validate(raw)
        except ValidationError as e:
            raise ProtocolViolation(
                "bad_request", f"hello が不正です: {e.errors()[0]}", True
            ) from e
        if hello.device.id != self.device.id:
            raise ProtocolViolation(
                "bad_request", "hello.device.id が Device-Id ヘッダと一致しません", True
            )
        a, caps = hello.audio, hello.capabilities
        if a.codec not in SUPPORTED_CODECS:
            raise ProtocolViolation("unsupported", f"audio.codec {a.codec!r} は扱えません", True)
        if a.sample_rate not in SUPPORTED_UP_SAMPLE_RATES:
            raise ProtocolViolation(
                "unsupported", f"audio.sample_rate {a.sample_rate} は扱えません", True
            )
        if a.channels != 1:
            raise ProtocolViolation("unsupported", "audio.channels は 1 のみです", True)
        if a.codec == "opus" and a.frame_ms not in SUPPORTED_FRAME_MS:
            raise ProtocolViolation(
                "unsupported", "opus では audio.frame_ms(20/40/60)が必要です", True
            )
        reserved = {t.name for t in hello.tools} & META_TOOL_NAMES
        if reserved:
            raise ProtocolViolation(
                "unsupported", f"ツール名 {sorted(reserved)} はサーバーが使います", True
            )
        if caps.video not in VIDEO_CAPABILITIES or caps.duplex not in DUPLEX_CAPABILITIES:
            raise ProtocolViolation("unsupported", "capabilities の値を扱えません", True)
        self.hello = hello
        log.info(
            "[%s] hello: type=%s codec=%s rate=%d duplex=%s video=%s tools=%s",
            self.tag,
            hello.device.type,
            a.codec,
            a.sample_rate,
            caps.duplex,
            caps.video,
            [t.name for t in hello.tools],
        )
        await self.send(self.hello_ack(hello))

    def hello_ack(self, hello: m.Hello) -> dict[str, Any]:
        a = hello.audio
        audio_down: dict[str, Any] = {
            "codec": a.codec,
            "sample_rate": AUDIO_DOWN_SAMPLE_RATE,
            "channels": 1,
        }
        if a.codec == "opus":
            audio_down["frame_ms"] = a.frame_ms
        ack: dict[str, Any] = {
            "type": "hello.ack",
            "session_id": self.id,
            "audio_down": audio_down,
            "tool_timeout_ms": self.settings.tool_timeout_ms,
            "conversation_idle_timeout_ms": self.settings.conversation_idle_timeout_ms,
        }
        if hello.capabilities.video != "none":
            ack["video"] = dict(self.device.video)
        return ack

    # ------------------------------------------------------------------ Gemini のツール呼び出し
    def run_live_tool_call(self, call: ToolCallRequest) -> None:
        conv = self.conversation
        if conv is None:
            return
        task = self.spawn(self._live_tool_call(conv, call))
        conv.tool_tasks[call.id] = task

    def cancel_live_tool_call(self, call_id: str) -> None:
        conv = self.conversation
        task = conv.tool_tasks.pop(call_id, None) if conv else None
        if task is not None:
            task.cancel()

    def _tool_repeat_exceeded(self, conv: Conversation, call: ToolCallRequest) -> bool:
        """同じツールを、短時間(TOOL_REPEAT_WINDOW_S 秒に TOOL_REPEAT_LIMIT 回)を超えて呼ぶか。"""
        key = call.name
        if call.name == "call_device_tool":  # 宛先とツールごとに数える
            key = f"call_device_tool:{call.args.get('device')}:{call.args.get('tool')}"
        now = time.monotonic()
        history = [t for t in conv.tool_history.get(key, []) if now - t < TOOL_REPEAT_WINDOW_S]
        if len(history) >= TOOL_REPEAT_LIMIT:
            conv.tool_history[key] = history
            log.warning("[%s] 同じツールの呼び出しが多すぎます。送りません: %s", self.tag, key)
            return True
        history.append(now)
        conv.tool_history[key] = history
        return False

    async def _live_tool_call(self, conv: Conversation, call: ToolCallRequest) -> None:
        """Gemini の tool call を、クライアントへ中継し、結果を Gemini へ返す。"""
        response: dict[str, Any] = {"error": "internal"}
        image: bytes | None = None
        try:
            if self._tool_repeat_exceeded(conv, call):
                response = {
                    "error": "too_many_calls",
                    "message": "同じツールを短時間に呼びすぎました。これ以上は呼ばず、"
                    "これまでの結果を、ユーザーに伝えてください。",
                }
            elif call.name in META_TOOL_NAMES:  # list_devices / call_device_tool
                remote = await self.manager.router.handle(self, call.name, call.args)
                response, image = remote.response, remote.image_jpeg
            else:
                outcome = await self.tools.call(call.name, call.args)
                if outcome.ok:
                    response, image = {"result": outcome.result}, outcome.snapshot
                else:
                    response = {"error": outcome.error}
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("[%s] ツール呼び出しの処理で例外: %s", self.tag, call.name)
        finally:
            conv.tool_tasks.pop(call.id, None)
            if conv.emitter is not None:
                conv.emitter.tool_call_done(call.id)
        # どんな失敗でも、Gemini にはツール応答を返す(返さないと、モデルが待ち続ける)
        if self.conversation is conv and conv.bridge is not None:
            await conv.bridge.send_tool_response(
                [ToolResponse(call.id, call.name, response, image)]
            )

    # ------------------------------------------------------------------ 会話
    def resolve_mode(self, requested: str | None) -> str:
        assert self.hello is not None
        if requested:
            return requested
        if self.hello.capabilities.duplex == "half":
            return self.device.default_mode if self.device.default_mode in MODES else "half_duplex"
        return "open"

    async def on_conversation_start(self, raw: dict[str, Any]) -> None:
        try:
            start = m.ConversationStart.model_validate(raw)
        except ValidationError as e:
            raise ProtocolViolation("bad_request", f"conversation.start が不正です: {e}") from e
        if start.mode is not None and start.mode not in MODES:
            raise ProtocolViolation("bad_request", f"mode {start.mode!r} は扱えません")
        if self.in_conversation or self.starting:
            log.info("[%s] 会話中の conversation.start を無視します", self.tag)
            return
        mode = self.resolve_mode(start.mode)
        self.starting = True
        self.stop_while_starting = False
        # Live の確立に時間がかかる間も、stop / interrupt を受けられるよう、別タスクで進める。
        self.spawn(self.run_start(mode))

    async def run_start(self, mode: str) -> None:
        try:
            await self._run_start(mode)
        finally:
            self.starting = False

    async def _run_start(self, mode: str) -> None:
        if self.in_conversation:
            return
        if not await self.manager.begin_conversation(self, mode):
            # 同じグループで別のデバイスが会話中(先勝ち)。conversation.started は送らない
            await self.send_error("busy", "Another device in the group is in a conversation")
            return
        if self.stop_while_starting:
            # 登録の前に stop が届いていた。会話を残さず、stop への確認応答を返す
            await self.end_conversation("client_request")
            return
        conv = self.conversation
        assert conv is not None
        try:
            bridge = self.live_factory(self, mode)
            await bridge.open()
        except LiveUnavailableError as e:
            log.warning("[%s] Live を確立できません: %s", self.tag, e)
            await self._drop_conversation(conv)
            await self.send_error("live_unavailable", "Gemini session failed")
            return
        except Exception:
            log.exception("[%s] Live の確立で例外", self.tag)
            await self._drop_conversation(conv)
            await self.send_error("live_unavailable", "Gemini session failed")
            return
        if self.conversation is not conv:  # 確立の間に、stop や preempted で終わっていた
            with contextlib.suppress(Exception):
                await bridge.close()
            return
        conv.bridge = bridge
        conv.started = True
        conv.idle_task = self.spawn(self._idle_timer(conv))
        conv.uplink_task = self.spawn(self._uplink_loop(conv))
        conv.video_task = self.spawn(self._video_loop(conv))
        await self.send(m.conversation_started(mode))
        log.info("[%s] 会話を開始しました(mode=%s)", self.tag, mode)

    def register_conversation(self, mode: str) -> None:
        self.conversation = Conversation(mode)

    async def on_conversation_stop(self) -> None:
        if self.conversation is None and self.starting:
            # conversation.start の登録タスクが、まだ会話を登録していない。登録された後に終わらせる
            self.stop_while_starting = True
            return
        await self.end_conversation("client_request")

    async def end_conversation(self, reason: str) -> None:
        """会話を終えて `conversation.ended` を送る。会話中でなければ何もしない(冪等)。"""
        conv = self.conversation
        if conv is None:
            return
        await self._drop_conversation(conv)
        with contextlib.suppress(Exception):
            await self.send(m.conversation_ended(reason))
        log.info("[%s] 会話を終了しました(reason=%s)", self.tag, reason)

    async def _drop_conversation(self, conv: Conversation) -> None:
        if self.conversation is conv:
            self.conversation = None
            # 終了・先取り・切断のすべてがここを通る。会話外の映像を残さない
            # 置き換えられた古い接続の後始末が、新しい接続の映像を消さないようにする
            if self.manager.sessions.get(self.device.id) in (self, None):
                self.manager.preview.clear(self.device.id)
        if conv.idle_task is not None and conv.idle_task is not asyncio.current_task():
            conv.idle_task.cancel()
        for t in (conv.uplink_task, conv.video_task):
            if t is not None and t is not asyncio.current_task():
                t.cancel()
        if conv.pacer is not None:
            await conv.pacer.close()
        for t in conv.tool_tasks.values():
            if t is not asyncio.current_task():
                t.cancel()
        conv.tool_tasks.clear()
        if conv.bridge is not None:
            with contextlib.suppress(Exception):
                await conv.bridge.close()

    def touch(self) -> None:
        """無操作ではない出来事(ユーザーの発話、エージェントの発話)があった。"""
        if self.conversation is not None:
            self.conversation.last_activity = time.monotonic()

    async def _idle_timer(self, conv: Conversation) -> None:
        """`conversation_idle_timeout_ms` の間、何もなければ終了する。"""
        timeout = self.settings.conversation_idle_timeout_ms / 1000
        conv.last_activity = time.monotonic()
        while self.conversation is conv:
            remaining = timeout - (time.monotonic() - conv.last_activity)
            if remaining <= 0:
                await self.end_conversation("idle_timeout")
                return
            await asyncio.sleep(remaining)

    # ------------------------------------------------------------------ 後始末
    def spawn(self, coro: Any) -> asyncio.Task[Any]:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            log.error("[%s] タスクが例外で終了しました", self.tag, exc_info=task.exception())

    async def cleanup(self) -> None:
        """WebSocket の切断時に必ず呼ぶ。Live セッションを閉じる(リーク防止)。"""
        self.tools.fail_all("disconnected")  # 他のデバイスからの呼び出しを、待たせない
        conv = self.conversation
        if conv is not None:
            await self._drop_conversation(conv)
        for t in list(self._tasks):
            if t is not asyncio.current_task():
                t.cancel()
        self.manager.unregister(self)
        log.info("[%s] 切断", self.tag)
