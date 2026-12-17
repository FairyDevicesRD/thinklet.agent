"""下り音声の送出ペース制御。

Gemini は音声を実時間より速く送ってくることがある。ESP32 は受信バッファが小さいので、
**実時間 + `lead_ms` までしか先行して送らない**。音声と、順序が大事な制御メッセージ
(`state` など)は、同じキューで送る(`listening` が、そのターンの `0x02` をすべて送った後に出る)。
`lead_ms` が `None` なら、待たずに順序どおり送る。
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)


@dataclass
class _Item:
    gen: int
    audio: bytes | None = None
    duration_ms: int = 0
    control: dict[str, Any] | None = None
    on_sent: Callable[[], None] | None = None


class Pacer:
    def __init__(
        self,
        send_audio: Callable[[bytes], Awaitable[None]],
        send_control: Callable[[dict[str, Any]], Awaitable[None]],
        lead_ms: int | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._send_audio = send_audio
        self._send_control = send_control
        self.lead = None if lead_ms is None else lead_ms / 1000
        self._clock = clock
        self._queue: asyncio.Queue[_Item] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        self._gen = 0
        self._flushed = asyncio.Event()
        self._play_end = 0.0  # 送った音声を、クライアントが再生し終える時刻の見込み
        self.sent_audio_ms = 0

    @property
    def pending(self) -> int:
        return self._queue.qsize()

    def enqueue_audio(self, packet: bytes, duration_ms: int) -> None:
        self._put(_Item(self._gen, audio=packet, duration_ms=duration_ms))

    def enqueue_control(
        self, msg: dict[str, Any], on_sent: Callable[[], None] | None = None
    ) -> None:
        self._put(_Item(self._gen, control=msg, on_sent=on_sent))

    def flush(self) -> int:
        """溜めているものを、すべて破棄する(`interrupt` / `audio.flush` のとき)。"""
        dropped = self._queue.qsize()
        while not self._queue.empty():
            self._queue.get_nowait()
            self._queue.task_done()
        self._gen += 1
        self._flushed.set()
        self._play_end = 0.0
        return dropped

    async def drain(self) -> None:
        """積んだものを、すべて送り終える(または破棄する)まで待つ。"""
        await self._queue.join()

    async def close(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    def _put(self, item: _Item) -> None:
        if self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._run())
        self._queue.put_nowait(item)

    async def _run(self) -> None:
        while True:
            item = await self._queue.get()
            try:
                await self._send(item)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # 切断後の送信など。切断の後始末は Session が行う
                log.warning("pacer の送出に失敗: %s", type(e).__name__)
            finally:
                self._queue.task_done()

    async def _send(self, item: _Item) -> None:
        if item.gen != self._gen:
            return
        if item.audio is not None:
            if not await self._wait_for_slot():
                return  # 待っている間に flush された
            now = self._clock()
            self._play_end = max(self._play_end, now) + item.duration_ms / 1000
            self.sent_audio_ms += item.duration_ms
            await self._send_audio(item.audio)
        else:
            assert item.control is not None
            await self._send_control(item.control)
            if item.on_sent is not None:
                item.on_sent()

    async def _wait_for_slot(self) -> bool:
        """先行量が `lead` 以内になるまで待つ。flush されたら False。"""
        if self.lead is None:
            return True
        while True:
            ahead = self._play_end - self._clock()
            if ahead <= self.lead:
                return True
            self._flushed.clear()
            try:
                await asyncio.wait_for(self._flushed.wait(), timeout=ahead - self.lead)
                return False
            except TimeoutError:
                continue
