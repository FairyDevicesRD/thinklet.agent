"""Gemini Live への接続。

認証は Vertex AI + ADC。`GeminiLiveBridge` は、Live のメッセージを `LiveEvents` に変換して
Session へ渡す。`state` / `transcript` の規則は、受け取る側(Session)が持つ。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from google import genai
from google.genai import types

from thinklet_agent_server.config import Settings
from thinklet_agent_server.live.config_builder import build_live_config

if TYPE_CHECKING:
    from thinklet_agent_server.session.session import Session

log = logging.getLogger(__name__)

LIVE_CONNECT_TIMEOUT_S = 15.0


class LiveUnavailableError(Exception):
    """Live セッションを確立できなかった。`error(live_unavailable)` になる。"""


@dataclass(frozen=True)
class ToolCallRequest:
    id: str
    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ToolResponse:
    id: str
    name: str
    response: dict[str, Any]  # {"result": ...} か {"error": "..."}
    image_jpeg: bytes | None = None  # スナップショット。ツール応答の parts に載せる


class LiveEvents(Protocol):
    """Live からの通知(受信ループから、順番に await で呼ばれる)。"""

    async def on_audio(self, pcm: bytes) -> None: ...
    async def on_user_transcript(self, text: str) -> None: ...
    async def on_agent_transcript(self, fragment: str) -> None: ...
    async def on_activity_start(self) -> None: ...
    async def on_activity_end(self) -> None: ...
    async def on_turn_complete(self) -> None: ...
    async def on_interrupted(self) -> None: ...
    async def on_tool_calls(self, calls: list[ToolCallRequest]) -> None: ...
    async def on_tool_cancellation(self, ids: list[str]) -> None: ...
    async def on_reconnected(self) -> None: ...
    async def on_closed(self, error: Exception | None) -> None: ...
    def is_busy(self) -> bool: ...


class LiveBridge(Protocol):
    async def open(self) -> None:
        """Live セッションを確立する。失敗したら `LiveUnavailableError`。"""

    async def send_audio(self, pcm: bytes, sample_rate: int) -> None:
        """ユーザーの音声(PCM16 LE mono)を、そのレートのまま送る。"""

    async def send_tool_response(self, responses: list[ToolResponse]) -> None:
        """ツール呼び出しの結果を返す。"""

    async def send_video(self, jpeg: bytes) -> None:
        """映像ストリームの1フレーム(JPEG)。"""

    async def send_interrupt(self) -> None:
        """手動中断(ボタン)。生成を止める。"""

    async def close(self) -> None:
        """Live セッションを閉じる。何度呼んでもよい。"""


LiveFactory = Callable[["Session", str], LiveBridge]


MANUAL_INTERRUPT_TEXT = "（ボタンで中断しました）"  # 手動中断(実測で検証済み)
GO_AWAY_MARGIN_S = 5.0  # go_away の time_left のうち、再接続のために残しておく時間
GO_AWAY_DEFAULT_WAIT_S = 20.0
GO_AWAY_POLL_S = 0.25
RECONNECT_ATTEMPTS = 2


class SessionLimitError(Exception):
    """Live の接続の寿命(約10分)による切断から、復帰できなかった。`error(session_limit)`。"""


class GeminiLiveBridge:
    def __init__(
        self,
        client: genai.Client,
        model: str,
        config: types.LiveConnectConfig,
        events: LiveEvents,
        tag: str = "",
    ) -> None:
        self.client = client
        self.model = model
        self.config = config
        self.events = events
        self.tag = tag
        self.reconnects = 0
        self._cm: Any = None
        self._session: Any = None
        self._rx: asyncio.Task[None] | None = None
        self._goaway_task: asyncio.Task[None] | None = None
        self._closed = False
        self._handle: str | None = None  # 直近の再開ハンドル
        self._reconnecting = False

    # ------------------------------------------------------------------ 接続
    async def _connect(self, config: types.LiveConnectConfig) -> tuple[Any, Any]:
        cm = self.client.aio.live.connect(model=self.model, config=config)
        session = await asyncio.wait_for(cm.__aenter__(), timeout=LIVE_CONNECT_TIMEOUT_S)
        return cm, session

    async def open(self) -> None:
        try:
            self._cm, self._session = await self._connect(self.config)
        except Exception as e:
            self._cm = self._session = None
            raise LiveUnavailableError(f"{type(e).__name__}: {e}") from e
        self._start_rx()
        log.info("[%s] Live に接続しました(model=%s)", self.tag, self.model)

    def _start_rx(self) -> None:
        self._rx = asyncio.get_running_loop().create_task(self._receive_loop(self._session))

    async def reconnect(self) -> None:
        """直近の再開ハンドルで、透過的に再接続する(会話は続く)。失敗したら例外。"""
        if self._closed or self._reconnecting:
            return
        if self._handle is None:
            raise SessionLimitError("再開ハンドルがありません")
        self._reconnecting = True
        try:
            cfg = self.config.model_copy(
                update={"session_resumption": types.SessionResumptionConfig(handle=self._handle)}
            )
            cm, session = await self._connect(cfg)
            old_cm, old_rx = self._cm, self._rx
            self._cm, self._session = cm, session  # 以降の送信は、新しい接続へ
            self.reconnects += 1
            log.info("[%s] Live に再接続しました(%d 回目)", self.tag, self.reconnects)
            if old_rx is not None and old_rx is not asyncio.current_task():
                old_rx.cancel()
            if old_cm is not None:
                with contextlib.suppress(Exception):
                    await old_cm.__aexit__(None, None, None)
            # 新しい受信ループは、リセットの通知のあとに始める(応答の途中で listening にしないため)
            await self.events.on_reconnected()
            self._start_rx()
        finally:
            self._reconnecting = False

    # ------------------------------------------------------------------ 送信
    async def send_audio(self, pcm: bytes, sample_rate: int) -> None:
        if self._session is None or self._closed or self._reconnecting:
            return  # 再接続の間(約1秒)の音声は破棄してよい
        try:
            await self._session.send_realtime_input(
                audio=types.Blob(data=pcm, mime_type=f"audio/pcm;rate={sample_rate}")
            )
        except Exception as e:
            if not self._closed:
                log.warning("[%s] Live への音声送信に失敗: %s", self.tag, type(e).__name__)

    async def send_video(self, jpeg: bytes) -> None:
        if self._session is None or self._closed or self._reconnecting:
            return
        try:
            await self._session.send_realtime_input(
                video=types.Blob(data=jpeg, mime_type="image/jpeg")
            )
        except Exception as e:
            if not self._closed:
                log.warning("[%s] Live への映像送信に失敗: %s", self.tag, type(e).__name__)

    async def send_interrupt(self) -> None:
        """手動中断(ボタン): テキストの入力で、生成を止める。空の turn_complete は使わない。"""
        if self._session is None or self._closed:
            return
        try:
            await self._session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=MANUAL_INTERRUPT_TEXT)]),
                turn_complete=True,
            )
        except Exception as e:
            if not self._closed:
                log.warning("[%s] 中断の送信に失敗: %s", self.tag, type(e).__name__)

    async def send_tool_response(self, responses: list[ToolResponse]) -> None:
        if self._session is None or self._closed:
            return
        frs = []
        for r in responses:
            kw: dict[str, Any] = {}
            if r.image_jpeg is not None:
                kw["parts"] = [
                    types.FunctionResponsePart(
                        inline_data=types.FunctionResponseBlob(
                            mime_type="image/jpeg", data=r.image_jpeg, display_name="snapshot.jpg"
                        )
                    )
                ]
            frs.append(types.FunctionResponse(id=r.id, name=r.name, response=r.response, **kw))
        try:
            await self._session.send_tool_response(function_responses=frs)
        except Exception as e:
            if not self._closed:
                log.warning("[%s] ツール応答の送信に失敗: %s", self.tag, type(e).__name__)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        current = asyncio.current_task()
        for t in (self._rx, self._goaway_task):
            if t is not None and t is not current:
                t.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t
        self._rx = self._goaway_task = None
        cm, self._cm, self._session = self._cm, None, None
        if cm is not None:
            with contextlib.suppress(Exception):
                await cm.__aexit__(None, None, None)

    # ------------------------------------------------------------------ 受信
    async def _receive_loop(self, session: Any) -> None:
        try:
            while not self._closed and session is self._session:
                got_any = False
                # SDK の receive() は1ターンで終わるので、繰り返し呼ぶ。
                async for msg in session.receive():
                    got_any = True
                    try:
                        await self._dispatch(msg)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        # クライアント側の送信エラーなど。Live の切断ではないので、再接続しない
                        log.exception("[%s] Live の通知の処理に失敗", self.tag)
                if not got_any:
                    await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            if self._closed or session is not self._session:
                return
            log.warning("[%s] Live の受信が終了: %s: %s", self.tag, type(e).__name__, e)
            await self._recover(e)

    async def _recover(self, cause: Exception) -> None:
        """切断(最大時間超過など)から、直近の再開ハンドルで復帰する。失敗したら session_limit。"""
        last: Exception = cause
        for attempt in range(1, RECONNECT_ATTEMPTS + 1):
            try:
                await self.reconnect()
                return
            except Exception as e:
                last = e
                log.warning("[%s] 再接続に失敗(%d 回目): %s", self.tag, attempt, e)
        await self.events.on_closed(SessionLimitError(str(last)))

    async def _go_away(self, time_left_s: float) -> None:
        """切断予告。ターンの切れ目(話していない、ツール待ちでもない)に再接続する。間に合わなければ即座に。"""
        deadline = time.monotonic() + max(time_left_s - GO_AWAY_MARGIN_S, 0.0)
        session = self._session
        while self.events.is_busy() and time.monotonic() < deadline and not self._closed:
            await asyncio.sleep(GO_AWAY_POLL_S)
        if self._closed or session is not self._session:
            return  # すでに、切断からの復帰で接続が替わっている
        try:
            await self.reconnect()
        except Exception as e:
            log.warning("[%s] go_away の再接続に失敗: %s", self.tag, e)
            await self._recover(e)

    async def _dispatch(self, msg: types.LiveServerMessage) -> None:
        ev = self.events
        u = msg.session_resumption_update
        if u is not None and u.resumable and u.new_handle:
            self._handle = u.new_handle
        if msg.go_away is not None and self._goaway_task is None:
            left = _seconds(msg.go_away.time_left)
            log.info("[%s] go_away を受信(残り %s 秒)", self.tag, left)
            self._goaway_task = asyncio.get_running_loop().create_task(
                self._go_away(left if left is not None else GO_AWAY_DEFAULT_WAIT_S)
            )
            self._goaway_task.add_done_callback(lambda _: setattr(self, "_goaway_task", None))
        va = msg.voice_activity
        if va is not None:
            if va.voice_activity_type == types.VoiceActivityType.ACTIVITY_START:
                await ev.on_activity_start()
            elif va.voice_activity_type == types.VoiceActivityType.ACTIVITY_END:
                await ev.on_activity_end()
        if msg.tool_call is not None:
            calls = [
                ToolCallRequest(fc.id or "", fc.name or "", dict(fc.args or {}))
                for fc in msg.tool_call.function_calls or []
            ]
            if calls:
                await ev.on_tool_calls(calls)
        if msg.tool_call_cancellation is not None:
            await ev.on_tool_cancellation(list(msg.tool_call_cancellation.ids or []))
        sc = msg.server_content
        if sc is None:
            return
        if sc.interrupted:
            await ev.on_interrupted()
        if sc.model_turn is not None:
            for part in sc.model_turn.parts or []:
                if part.inline_data is not None and part.inline_data.data:
                    await ev.on_audio(part.inline_data.data)
        if sc.input_transcription is not None and sc.input_transcription.text:
            await ev.on_user_transcript(sc.input_transcription.text)
        if sc.output_transcription is not None and sc.output_transcription.text:
            await ev.on_agent_transcript(sc.output_transcription.text)
        if sc.turn_complete:
            await ev.on_turn_complete()


def _seconds(value: Any) -> float | None:
    """`go_away.time_left`(timedelta、または "30s" のような文字列)を秒にする。"""
    if value is None:
        return None
    if hasattr(value, "total_seconds"):
        return float(value.total_seconds())
    try:
        return float(str(value).rstrip("s"))
    except ValueError:
        return None


def gemini_live_factory(settings: Settings) -> LiveFactory:
    """Vertex AI + ADC。API キーは使わない。クライアントは、最初の会話のときに作る。"""
    client: genai.Client | None = None

    def factory(session: Session, mode: str) -> LiveBridge:
        nonlocal client
        if client is None:
            client = genai.Client(
                vertexai=True,
                project=settings.google_cloud_project,
                location=settings.google_cloud_location,
            )
        assert session.hello is not None
        grouped = session.device.group is not None
        cfg = build_live_config(
            session.device.persona,
            session.hello.tools,
            remote=grouped,
            peers=session.manager.router.peers(session) if grouped else None,
            voice=settings.gemini_live_voice,
        )
        return GeminiLiveBridge(
            client, settings.gemini_live_model, cfg, session.live_events(), tag=session.tag
        )

    return factory


class StubLiveBridge:
    """Gemini に接続せず、すぐ確立したことにする(GOOGLE_CLOUD_PROJECT がないとき)。"""

    async def open(self) -> None:
        pass

    async def send_audio(self, pcm: bytes, sample_rate: int) -> None:
        pass

    async def send_tool_response(self, responses: list[ToolResponse]) -> None:
        pass

    async def send_interrupt(self) -> None:
        pass

    async def send_video(self, jpeg: bytes) -> None:
        pass

    async def close(self) -> None:
        pass


def stub_live_factory(session: Session, mode: str) -> LiveBridge:
    return StubLiveBridge()
