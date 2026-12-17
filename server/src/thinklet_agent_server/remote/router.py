"""RemoteToolRouter(protocol/01-protocol.md §7)。

あるデバイスのエージェント(Gemini)が呼んだ `list_devices` / `call_device_tool` を処理する。
エラーはクライアントには送らず、Gemini へのツール応答に含める(§7.2)。
"""

from __future__ import annotations

import json
import logging
import time
from typing import TYPE_CHECKING, Any

from thinklet_agent_server.devices.registry import DeviceConfig, normalize_label
from thinklet_agent_server.remote.acl import find_remote_tool, remote_tools, same_group
from thinklet_agent_server.remote.meta_tools import CALL_DEVICE_TOOL, LIST_DEVICES
from thinklet_agent_server.session.tool_bridge import is_image_tool

if TYPE_CHECKING:
    from thinklet_agent_server.session.manager import SessionManager
    from thinklet_agent_server.session.session import Session

log = logging.getLogger(__name__)
audit = logging.getLogger("thinklet_agent_server.audit")  # 出力先とレベルを、設定で分けられるように


class RemoteResult:
    """Gemini へのツール応答に変える結果。"""

    def __init__(
        self,
        response: dict[str, Any],
        image_jpeg: bytes | None = None,
        code: str | None = None,
    ) -> None:
        self.response = response
        self.image_jpeg = image_jpeg
        self.code = code  # エラーのとき: target_not_found など


def _err(code: str, message: str) -> RemoteResult:
    return RemoteResult({"error": code, "message": message}, code=code)


class RemoteToolRouter:
    def __init__(self, manager: SessionManager, log_args: bool = False) -> None:
        self.manager = manager
        self.log_args = log_args  # 引数に機微な情報が入りうるので、既定では監査ログに出さない

    # ------------------------------------------------------------------ list_devices
    def list_devices(self, caller: Session) -> RemoteResult:
        return RemoteResult({"result": {"devices": self.peers(caller)}})

    def peers(self, caller: Session) -> list[dict[str, Any]]:
        """同じグループの、ほかのデバイス(呼び名、別名、接続中か、遠隔から呼べるツール)。"""
        devices: list[dict[str, Any]] = []
        for cfg in self.manager.registry.devices.values():
            if cfg.id == caller.device.id or not same_group(caller.device, cfg):
                continue
            target = self.manager.sessions.get(cfg.id)
            hello = target.hello if target is not None else None
            tools = remote_tools(hello.tools) if hello else []
            if hello is not None and hello.capabilities.video == "none":
                tools = [t for t in tools if not is_image_tool(t)]  # 撮れないデバイス
            devices.append(
                {
                    "device": cfg.name or cfg.id,
                    "aliases": list(cfg.aliases),
                    "type": hello.device.type if hello else None,
                    "online": target is not None and hello is not None,
                    "tools": [
                        {"name": t.name, "description": t.description, "parameters": t.parameters}
                        for t in tools
                    ],
                }
            )
        return devices

    # ------------------------------------------------------------------ call_device_tool
    def resolve(self, caller: DeviceConfig, name: str) -> DeviceConfig | None:
        """呼び名または別名から、デバイスを引く。呼び出し元のグループを先に探す。"""
        key = normalize_label(name)
        candidates = sorted(
            self.manager.registry.devices.values(),
            key=lambda d: 0 if same_group(caller, d) else 1,
        )
        for cfg in candidates:
            labels = [*([cfg.name] if cfg.name else []), *cfg.aliases]
            if key in {normalize_label(x) for x in labels}:
                return cfg
        return None

    async def call_device_tool(
        self, caller: Session, device: str, tool: str, args: dict[str, Any]
    ) -> RemoteResult:
        started = time.monotonic()
        code: str | None = "cancelled"  # 呼び出し元の会話が先に終わったときも、記録に残す
        try:
            result = await self._call(caller, device, tool, args)
            code = result.code
            return result
        finally:
            audit.info(
                "call_device_tool caller=%s target=%r tool=%s ok=%s code=%s args=%s (%.0f ms)",
                caller.device.id,
                device,
                tool,
                code is None,
                code or "-",
                args if self.log_args else "(省略)",
                (time.monotonic() - started) * 1000,
            )

    async def _call(
        self, caller: Session, device: str, tool: str, args: dict[str, Any]
    ) -> RemoteResult:
        cfg = self.resolve(caller.device, device)
        if cfg is None:
            return _err("target_not_found", f"{device!r} という呼び名のデバイスはありません")
        if cfg.id == caller.device.id or not same_group(caller.device, cfg):
            return _err("target_forbidden", "このデバイスは操作できません")
        target = self.manager.sessions.get(cfg.id)
        if target is None or target.hello is None:
            return _err("target_offline", f"{cfg.name or cfg.id} は接続していません")
        if find_remote_tool(target.hello.tools, tool) is None:
            return _err("target_forbidden", f"{tool!r} は、遠隔から呼べるツールではありません")
        origin = {"device_id": caller.device.id}
        if caller.device.name:
            origin["name"] = caller.device.name
        outcome = await target.tools.call(tool, args, origin=origin)
        if outcome.ok:
            return RemoteResult({"result": outcome.result}, image_jpeg=outcome.snapshot)
        if outcome.error == "tool_timeout":
            return _err("target_timeout", f"{cfg.name or cfg.id} から応答がありません")
        if outcome.error == "disconnected":
            return _err("target_offline", f"{cfg.name or cfg.id} との接続が切れました")
        return _err("target_error", outcome.error or "ツールが失敗しました")

    # ------------------------------------------------------------------ 入口
    async def handle(self, caller: Session, name: str, args: dict[str, Any]) -> RemoteResult:
        if name == LIST_DEVICES:
            result = self.list_devices(caller)
            audit.info(
                "list_devices caller=%s devices=%d",
                caller.device.id,
                len(result.response["result"]["devices"]),
            )
            return result
        if name == CALL_DEVICE_TOOL:
            a = args.get("args", {})
            if isinstance(a, str):  # モデルが JSON の文字列で渡すことがある
                try:
                    a = json.loads(a) if a.strip() else {}
                except ValueError:
                    return _err("target_error", "args は JSON オブジェクトで渡してください")
            if a is None:
                a = {}
            if not isinstance(a, dict):
                return _err("target_error", "args は JSON オブジェクトで渡してください")
            return await self.call_device_tool(
                caller, str(args.get("device", "")), str(args.get("tool", "")), a
            )
        return _err("internal", f"未知のメタツール: {name}")
