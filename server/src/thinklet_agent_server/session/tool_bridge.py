"""`tool_call` の発行と `tool_result` の待ち。

Session ごとに1つ。会話中かどうかに関係なく、`tool_call` を送って結果を待てる(他のデバイスからの
操作に使う)。`call_id` は、このセッション(宛先)ごとに一意。
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from thinklet_agent_server.session.session import Session

log = logging.getLogger(__name__)

SNAPSHOT_TOOL = "take_snapshot"  # protocol/01-protocol.md §5.3
# 期限切れ・取り消しの後、遅れた 0x04 を次の呼び出しと取り違えないよう、次の image ツールの
# 呼び出しを(その宛先の tool_result が届くまで、最長)この秒数だけ待たせる(§5.3 の image ツール)
IMAGE_SETTLE_GRACE_S = 3.0


def is_image_tool(decl: Any) -> bool:
    """`tool_result` の前に 0x04 を 1 枚送るツールか(`take_snapshot`、または `image: true`)。"""
    return decl.name == SNAPSHOT_TOOL or bool(getattr(decl, "image", False))


@dataclass
class ToolOutcome:
    ok: bool
    result: Any = None
    error: str | None = None
    snapshot: bytes | None = None  # take_snapshot の、tool_result より前に届いた 0x04


@dataclass
class _Pending:
    name: str
    future: asyncio.Future[dict[str, Any]]
    snapshot: bytes | None = None
    started: float = field(default_factory=lambda: asyncio.get_running_loop().time())


class ToolBridge:
    def __init__(self, session: Session) -> None:
        self.s = session
        self._seq = 0
        self._pending: dict[str, _Pending] = {}
        # 0x04 には call_id がないので、image ツールは宛先ごとに1件ずつにする(取り違えを防ぐ)
        self._image_lock = asyncio.Lock()
        self._settle_until = 0.0  # 期限切れ・取り消しの後、この時刻(loop.time())まで次を待たせる
        self._abandoned: set[str] = set()  # 期限切れ・取り消しになった image 呼び出しの call_id
        self._settled = asyncio.Event()
        self._settled.set()

    def _is_image(self, name: str) -> bool:
        if name == SNAPSHOT_TOOL:
            return True
        hello = getattr(self.s, "hello", None)
        return any(is_image_tool(t) for t in (hello.tools if hello else []) if t.name == name)

    def _arm_settle(self, call_id: str) -> None:
        self._settle_until = asyncio.get_running_loop().time() + IMAGE_SETTLE_GRACE_S
        self._abandoned.add(call_id)
        self._settled.clear()

    async def _wait_settled(self) -> None:
        remaining = self._settle_until - asyncio.get_running_loop().time()
        if not self._settled.is_set() and remaining > 0:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._settled.wait(), remaining)
        self._abandoned.clear()
        self._settled.set()

    @property
    def pending_count(self) -> int:
        return len(self._pending)

    async def call(
        self,
        name: str,
        args: dict[str, Any],
        origin: dict[str, str] | None = None,
        timeout_ms: int | None = None,
    ) -> ToolOutcome:
        """宛先(このセッションのクライアント)へ `tool_call` を送り、`tool_result` を待つ。

        `tool_timeout_ms` 内に返らなければ、`error(tool_timeout)` をクライアントに送り、
        失敗の `ToolOutcome`(`error="tool_timeout"`)を返す。接続が切れたら `error="disconnected"`。
        """
        if not self._is_image(name):
            return await self._call(name, args, origin, timeout_ms)
        async with self._image_lock:
            await self._wait_settled()
            outcome = await self._call(name, args, origin, timeout_ms)
        if not outcome.ok:
            return outcome
        if name == SNAPSHOT_TOOL:
            if outcome.snapshot is None:  # §5.3: 0x04 が届いていない
                log.error("[%s] take_snapshot が ok なのに 0x04 がありません", self.s.tag)
                return ToolOutcome(False, error="snapshot was not received")
            return outcome
        return await self._save_photo(name, outcome)

    async def _save_photo(self, name: str, outcome: ToolOutcome) -> ToolOutcome:
        """`take_snapshot` 以外の image ツール: 画像は保存し、Gemini にも呼び出し元にも渡さない。"""
        if outcome.snapshot is None:
            log.error("[%s] %s が ok なのに 0x04 がありません", self.s.tag, name)
            return ToolOutcome(False, error="photo was not received")
        try:
            path, size = await self.s.manager.photos.save(self.s.device.id, outcome.snapshot)
        except Exception as e:
            log.error("[%s] 写真を保存できません: %s", self.s.tag, type(e).__name__)
            return ToolOutcome(False, error="could not save the photo")
        log.info("[%s] 写真を保存: %s (%d バイト)", self.s.tag, path, size)
        return ToolOutcome(True, result={"path": path, "bytes": size})

    async def _call(
        self,
        name: str,
        args: dict[str, Any],
        origin: dict[str, str] | None,
        timeout_ms: int | None,
    ) -> ToolOutcome:
        self._seq += 1
        call_id = f"c-{self._seq}"
        pending = _Pending(name, asyncio.get_running_loop().create_future())
        self._pending[call_id] = pending
        msg: dict[str, Any] = {"type": "tool_call", "call_id": call_id, "name": name, "args": args}
        if origin:
            msg["origin"] = origin
        timeout = (timeout_ms or self.s.settings.tool_timeout_ms) / 1000
        try:
            await self.s.send(msg)
            raw = await asyncio.wait_for(pending.future, timeout)
        except TimeoutError:
            log.warning(
                "[%s] tool_result がタイムアウト: call_id=%s name=%s", self.s.tag, call_id, name
            )
            if self._is_image(name):
                self._arm_settle(call_id)
            with contextlib.suppress(Exception):  # 宛先が切断していても、呼び出し元は止めない
                await self.s.send_error("tool_timeout", f"tool_result がありません: {name}")
            return ToolOutcome(False, error="tool_timeout")
        except asyncio.CancelledError:
            if self._is_image(name):
                self._arm_settle(call_id)
            raise
        except Exception as e:  # 送信できない(宛先が切断した)
            log.warning("[%s] tool_call を送れません: %s", self.s.tag, type(e).__name__)
            return ToolOutcome(False, error="disconnected")
        finally:
            self._pending.pop(call_id, None)
        log.info(
            "[%s] tool_result: call_id=%s name=%s ok=%s (%.0f ms)",
            self.s.tag,
            call_id,
            name,
            raw["ok"],
            (asyncio.get_running_loop().time() - pending.started) * 1000,
        )
        if not raw["ok"]:
            return ToolOutcome(False, error=raw.get("error") or "tool failed")
        return ToolOutcome(True, result=raw.get("result"), snapshot=pending.snapshot)

    def fail_all(self, error: str = "disconnected") -> None:
        """接続が切れた。保留中の呼び出しを、すぐ失敗にする(呼び出し元を待たせない)。"""
        for p in self._pending.values():
            if not p.future.done():
                p.future.set_result({"ok": False, "result": None, "error": error})

    def on_tool_result(self, call_id: str, ok: bool, result: Any, error: str | None) -> None:
        pending = self._pending.get(call_id)
        if pending is None or pending.future.done():
            log.info(
                "[%s] 未知(または処理済み)の call_id の tool_result を無視: %s", self.s.tag, call_id
            )
            # 放棄した image 呼び出しの結果が、すべて届いたら解く(0x04 が先に届くので、
            # 遅れた 0x04 ももう来ない)。無関係な call_id の遅れた結果では解かない
            self._abandoned.discard(call_id)
            if not self._abandoned:
                self._settled.set()
            return
        pending.future.set_result({"ok": ok, "result": result, "error": error})

    def on_snapshot(self, jpeg: bytes) -> bool:
        """`0x04`。`tool_result` より前に届いた1枚を、保留中の `take_snapshot` に結びつける。"""
        for call_id, p in reversed(list(self._pending.items())):
            if self._is_image(p.name) and p.snapshot is None and not p.future.done():
                p.snapshot = jpeg
                log.info(
                    "[%s] スナップショットを受信: call_id=%s (%d バイト)",
                    self.s.tag,
                    call_id,
                    len(jpeg),
                )
                return True
        log.warning(
            "[%s] 保留中の image ツールがないのに 0x04 が届きました。破棄します", self.s.tag
        )
        return False
