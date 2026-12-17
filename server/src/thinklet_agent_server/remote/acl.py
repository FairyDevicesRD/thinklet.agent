"""グループと `remote` フラグによる権限判定。"""

from __future__ import annotations

from thinklet_agent_server.devices.registry import DeviceConfig
from thinklet_agent_server.protocol.messages import ToolDecl


def same_group(caller: DeviceConfig, target: DeviceConfig) -> bool:
    """`group` が未設定のデバイスは、どのデバイスとも連携しない。"""
    return caller.group is not None and caller.group == target.group


def remote_tools(tools: list[ToolDecl]) -> list[ToolDecl]:
    return [t for t in tools if t.remote]


def find_remote_tool(tools: list[ToolDecl], name: str) -> ToolDecl | None:
    return next((t for t in remote_tools(tools) if t.name == name), None)
