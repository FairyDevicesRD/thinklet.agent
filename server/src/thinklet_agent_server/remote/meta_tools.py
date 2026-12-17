"""Gemini に渡すメタツール(protocol/01-protocol.md §7.1)。

クライアントが `hello.tools` に載せるものではなく、サーバーが、グループのデバイスの会話に追加する。
"""

from __future__ import annotations

from typing import Any

LIST_DEVICES = "list_devices"
CALL_DEVICE_TOOL = "call_device_tool"
META_TOOL_NAMES = frozenset({LIST_DEVICES, CALL_DEVICE_TOOL})

META_TOOL_DECLARATIONS: list[dict[str, Any]] = [
    {
        "name": LIST_DEVICES,
        "description": (
            "同じグループにあるほかのデバイスの一覧を返す。各デバイスの呼び名、別名、種類、"
            "接続中か、遠隔から呼べるツール(名前・説明・引数)がわかる。"
        ),
    },
    {
        "name": CALL_DEVICE_TOOL,
        "description": (
            "ほかのデバイスのツールを実行して、結果を返す。device は list_devices の呼び名か別名、"
            "tool はそのデバイスのツール名、args はツールの引数。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "device": {"type": "string", "description": "デバイスの呼び名または別名"},
                "tool": {"type": "string", "description": "ツール名"},
                "args": {
                    "type": "object",
                    "description": "ツールの引数(JSON オブジェクト)",
                },
            },
            "required": ["device", "tool"],
        },
    },
]

REMOTE_RULES = """\
- ほかのデバイスの名前(別名を含む)が言われたときだけ、そのデバイスへの操作として
  call_device_tool を使う。名前が言われていない依頼は、このデバイス自身のツールで行う。
- 一覧にないデバイスや、状態が分からないときは、list_devices で確認してから使う。
- デバイスの呼び名は、ユーザーの発話から、一覧にある呼び名か別名に最も近いものを選ぶ。
  曖昧なら聞き返す。
- 操作の結果は、一言で伝える。失敗したら、理由を伝える。"""
