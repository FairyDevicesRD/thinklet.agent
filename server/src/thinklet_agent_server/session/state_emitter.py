"""`state` と `transcript` の送出規則(protocol/01-protocol.md §3.4)。

Live API からの通知(`LiveEvents`)を受けて、クライアントへ `state` / `transcript` / `0x02` を送る。
Gemini Live の実測の挙動に従う(`spikes/gemini-live/`):
- `thinking` は、ユーザーの発話の終了(`ACTIVITY_END`)かツール呼び出しで送る。補助的。
- `speaking` は、最初の音声パケットを送る直前。
- `listening` は、`turnComplete`(音声を送り切った後)か `interrupted`。**保留中のツール呼び出しが
  あるときは、`turnComplete` でも送らない**(Live はツール呼び出しの時点で `turnComplete` を送る)。
- `turn_id` は、ユーザーの発話の開始(`ACTIVITY_START`)で進める。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING

from thinklet_agent_server.audio.codec import DownlinkFramer
from thinklet_agent_server.audio.pacer import Pacer
from thinklet_agent_server.live.bridge import SessionLimitError, ToolCallRequest
from thinklet_agent_server.protocol import messages as m

if TYPE_CHECKING:
    from thinklet_agent_server.session.session import Session

log = logging.getLogger(__name__)

# 日本語の文字(ひらがな・カタカナ・漢字・句読点・記号・全角)の間の空白
_JA = r"　-〿぀-ヿ㐀-鿿＀-￯"
_JA_SPACES = re.compile(rf"(?<=[{_JA}])\s+(?=[{_JA}])")

LISTENING, THINKING, SPEAKING = "listening", "thinking", "speaking"

# 手動中断の後、最初の turnComplete から、まだ音声を捨てる時間(中断テキストへの短い応答の漏れ)
DISCARD_TAIL_S = 1.5


def strip_japanese_spaces(text: str) -> str:
    return _JA_SPACES.sub("", text)


class StateEmitter:
    def __init__(self, session: Session, pacer: Pacer, framer: DownlinkFramer) -> None:
        self.s = session
        self.pacer = pacer
        self.framer = framer
        self.state = LISTENING  # 送出キューに積んだ最後の state(重複を省く基準)
        self.delivered_state = LISTENING  # クライアントへ実際に送った最後の state(半二重の判定)
        self.turn_id = 0
        self.agent_text = ""
        self.pending_tools: set[str] = set()
        # Live は、ツール呼び出しの時点で turnComplete を送る(実測)。ツールの応答が速いと、
        # その turnComplete が応答の後に届くので、保留がなくても listening にしてはいけない
        self.tool_turn_complete_expected = False
        # 手動中断の後、モデルが出す音声と文字起こしを捨てる。終わりは次の turnComplete か、
        # ユーザーの次の発話の開始
        self.discarding = False
        self._discard_deadline: float | None = None  # 最初の turnComplete の後、いつまで捨てるか
        self.user_speaking = False
        self._frame_lock = asyncio.Lock()  # framer(スレッドで動く)と reset の競合を防ぐ

    # ------------------------------------------------------------------ state
    async def _set_state(self, new: str) -> None:
        """`state` は、音声と同じ送出キューに積む(`listening` は音声を送り切った後になる)。"""
        if new == self.state:
            return
        self.state = new
        self.pacer.enqueue_control(m.state(new), on_sent=lambda: self._delivered(new))

    def _delivered(self, state: str) -> None:
        self.delivered_state = state

    # ------------------------------------------------------------------ ツール
    async def tool_call_started(self, call_id: str) -> None:
        self.pending_tools.add(call_id)
        self.tool_turn_complete_expected = True
        if self.state == LISTENING:
            await self._set_state(THINKING)

    def tool_call_done(self, call_id: str) -> None:
        self.pending_tools.discard(call_id)

    # ------------------------------------------------------------------ LiveEvents
    def is_busy(self) -> bool:
        """ターンの途中か(再接続のタイミングを選ぶために、LiveBridge が見る)。"""
        return self.user_speaking or self.state != LISTENING or bool(self.pending_tools)

    async def manual_interrupt(self) -> None:
        """ボタンの `interrupt`: 再生を止め、以降のモデルの音声を、ターンが終わるまで捨てる。"""
        await self._finish_agent_transcript()  # 途中までの文字起こしを確定する
        self.discarding = True
        self._discard_deadline = None
        await self.flush_downlink()

    def _is_discarding(self) -> bool:
        if self.discarding and self._discard_deadline and time.monotonic() > self._discard_deadline:
            self.discarding = False
        return self.discarding

    async def on_reconnected(self) -> None:
        """Live を再接続した。途中だったターンは続かないので、`listening` に戻す。"""
        await self._finish_agent_transcript()
        await self._enqueue_frames(self.framer.flush)
        if not self.pending_tools:
            await self._set_state(LISTENING)

    async def on_activity_start(self) -> None:
        self.discarding = False  # ユーザーが話し始めたので、以降の応答は通常どおり
        self.user_speaking = True
        self.s.touch()
        await (
            self._finish_agent_transcript()
        )  # バージイン: 前のターンの文字起こしを確定してから進める
        self.turn_id += 1

    async def on_activity_end(self) -> None:
        self.user_speaking = False
        if self.state == LISTENING:
            await self._set_state(THINKING)

    async def on_user_transcript(self, text: str) -> None:
        log.debug("[%s] user: %s", self.s.tag, text)
        self.s.touch()
        await self.s.send(self._transcript("user", text.strip(), final=True))

    async def on_agent_transcript(self, fragment: str) -> None:
        if self._is_discarding():
            return
        self.agent_text += fragment
        if not self.agent_text.strip():
            return  # 改行だけの断片は、見せるものがない
        await self.s.send(self._transcript("agent", self.agent_text, final=False))

    async def on_audio(self, pcm: bytes) -> None:
        if self._is_discarding():
            return
        self.s.touch()
        self.tool_turn_complete_expected = (
            False  # 応答の音声が始まった。以降の turnComplete は応答のもの
        )
        await self._set_state(SPEAKING)
        await self._enqueue_frames(self.framer.push, pcm)

    async def _enqueue_frames(self, fn, *args) -> None:
        # Opus のエンコードはブロッキングなので、スレッドに逃がす
        async with self._frame_lock:
            if self.framer.codec == "opus":
                frames = await asyncio.to_thread(fn, *args)
            else:
                frames = fn(*args)
        for f in frames:
            self.pacer.enqueue_audio(f, self.framer.frame_ms)

    async def on_turn_complete(self) -> None:
        if self._is_discarding():
            if self._discard_deadline is None:
                # 中断されたターンの終わり。中断テキストへの短い応答が続くことがあるので、少し待つ
                self._discard_deadline = time.monotonic() + DISCARD_TAIL_S
            else:
                log.info("[%s] 手動中断後の応答が終わりました。破棄を終えます", self.s.tag)
                self.discarding = False
            return
        await self._finish_agent_transcript()
        await self._enqueue_frames(self.framer.flush)  # 端数の音声を送り切る
        if self.tool_turn_complete_expected:
            self.tool_turn_complete_expected = False
            return  # ツール呼び出しのターンの終わり。応答後のターンが終わるまで、listening にしない
        if self.pending_tools:
            return
        self.s.touch()
        await self._set_state(LISTENING)

    async def on_interrupted(self) -> None:
        if not self.discarding:
            await self._finish_agent_transcript()
        await self.flush_downlink()

    async def flush_downlink(self) -> None:
        """再生中の音声を止める: 溜めた音声を破棄し、`audio.flush` と `listening` を直ちに送る。"""
        async with self._frame_lock:
            self.pacer.flush()  # エンコード中のパケットが、flush のあとに積まれないようにする
            self.framer.reset()
        self.state = LISTENING
        await self.s.send(m.audio_flush())
        if self.delivered_state != LISTENING:
            self.delivered_state = LISTENING
            await self.s.send(m.state(LISTENING))

    async def on_tool_calls(self, calls: list[ToolCallRequest]) -> None:
        for c in calls:
            await self.tool_call_started(c.id)
            self.s.run_live_tool_call(c)

    async def on_tool_cancellation(self, ids: list[str]) -> None:
        for i in ids:
            self.tool_call_done(i)
            self.s.cancel_live_tool_call(i)

    async def on_closed(self, error: Exception | None) -> None:
        code = "session_limit" if isinstance(error, SessionLimitError) else "live_unavailable"
        try:
            await self.s.send_error(code, "Gemini session closed")
        except Exception:
            # 切断済みの接続への送信は失敗しうる。それでも会話の登録は必ず解放する(先勝ちでは、
            # 取りこぼすとグループが塞がる)
            log.debug("[%s] error を送れませんでした", self.s.tag, exc_info=True)
        finally:
            await self.s.end_conversation("error")

    # ------------------------------------------------------------------ transcript
    def _transcript(self, role: str, text: str, final: bool) -> dict:
        return {
            "type": "transcript",
            "turn_id": max(self.turn_id, 1),
            "role": role,
            "text": strip_japanese_spaces(text),
            "final": final,
        }

    async def _finish_agent_transcript(self) -> None:
        if not self.agent_text.strip():
            self.agent_text = ""  # 改行だけの断片など、見せるものがない
            return
        if self.agent_text:
            await self.s.send(self._transcript("agent", self.agent_text, final=True))
            self.agent_text = ""
