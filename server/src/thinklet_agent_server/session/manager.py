"""Device-Id → Session のレジストリとグループの排他。"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import TYPE_CHECKING

from thinklet_agent_server.config import CLOSE_REPLACED
from thinklet_agent_server.devices.registry import DeviceRegistry
from thinklet_agent_server.photos.store import PhotoStore
from thinklet_agent_server.preview.store import PreviewStore
from thinklet_agent_server.remote.router import RemoteToolRouter

if TYPE_CHECKING:
    from thinklet_agent_server.session.session import Session

log = logging.getLogger(__name__)


class SessionManager:
    def __init__(
        self,
        registry: DeviceRegistry,
        audit_log_args: bool = False,
        photos: PhotoStore | None = None,
    ) -> None:
        self.registry = registry
        self.photos = photos or PhotoStore(Path("photos"))
        self.preview = PreviewStore()
        self.router = RemoteToolRouter(self, log_args=audit_log_args)
        self.sessions: dict[str, Session] = {}
        self._group_locks: dict[str, asyncio.Lock] = {}
        self._background: set[asyncio.Task[None]] = set()

    async def register(self, session: Session) -> None:
        """同じ Device-Id の古い接続があれば、4009 で閉じて置き換える。"""
        old = self.sessions.get(session.device.id)
        self.sessions[session.device.id] = session
        if old is not None:
            log.info("[%s] 同じ Device-Id の古い接続を閉じます(4009)", session.tag)
            self.preview.clear(session.device.id)  # 古い会話の映像を、切断の完了まで残さない
            old.tools.fail_all("disconnected")  # 切断の完了を待たず、保留中の呼び出しを失敗にする
            # 古い接続の close は待たない。クローズなしで消えた接続(ESP32 の再起動)では、クローズの
            # ハンドシェイクが数秒〜10秒かかり、新しい接続の hello.ack が遅れる
            self._spawn_background(old.close_transport(CLOSE_REPLACED, "replaced"))

    def _spawn_background(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def unregister(self, session: Session) -> None:
        if self.sessions.get(session.device.id) is session:
            del self.sessions[session.device.id]

    def online(self, device_id: str) -> bool:
        return device_id in self.sessions

    def group_sessions(self, group: str | None) -> list[Session]:
        if group is None:
            return []
        return [s for s in self.sessions.values() if s.device.group == group]

    async def begin_conversation(self, session: Session, mode: str) -> bool:
        """`conversation.start` の登録。グループ単位で直列化する。登録できたら True。

        `exclusive_conversation` が有効なグループで、同じグループに会話中の別のデバイスがあるとき、
        `exclusive_policy` に従う。
        - `first`(先勝ち): 自分は登録せず False を返す(呼び出し側が `error(busy)` を送る)。
        - `latest`(後勝ち): 相手を `preempted` で終了させ、自分を登録する。その終了処理は、
          ロックの外で並行して行う。
        会話中かどうかは `Session.conversation` の有無で決まる(解放は `_drop_conversation` と
        `cleanup` だけ)ので、登録の解放を取りこぼさない。
        """
        group = session.device.group
        lock = self._group_locks.setdefault(group or f"_{session.device.id}", asyncio.Lock())
        policy = self.registry.exclusive_policy(group)
        preempted: list[Session] = []
        async with lock:
            if policy is not None:
                others = [
                    s for s in self.group_sessions(group) if s is not session and s.in_conversation
                ]
                if others and policy == "first":
                    log.info(
                        "[%s] 同じグループ(%s)で会話中のデバイスがあるため断ります(busy): %s",
                        session.tag,
                        group,
                        others[0].tag,
                    )
                    return False
                preempted = others
            session.register_conversation(mode)
        for other in preempted:
            log.info("[%s] 同じグループ(%s)の会話を中断します: %s", session.tag, group, other.tag)
        for other in preempted:  # 相手の Live の切断を待たない
            other.spawn(other.end_conversation("preempted"))
        return True
