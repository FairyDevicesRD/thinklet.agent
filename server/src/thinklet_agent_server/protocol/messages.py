"""制御メッセージ(protocol/01-protocol.md §3、protocol/schemas/ と対応)。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class _Msg(BaseModel):
    model_config = ConfigDict(extra="ignore")


class DeviceInfo(_Msg):
    id: str
    type: str | None = None
    model: str | None = None
    app_version: str | None = None


class AudioParams(_Msg):
    codec: str
    sample_rate: int
    channels: int = 1
    frame_ms: int | None = None


class Camera(_Msg):
    max_edge: int | None = None


class Capabilities(_Msg):
    video: str = "none"
    duplex: str = "full"
    camera: Camera | None = None


class ToolDecl(_Msg):
    name: str
    description: str = ""
    remote: bool = False
    image: bool = False  # rev4: tool_result の前に 0x04 を 1 枚送るツール
    parameters: dict[str, Any] | None = None


class Hello(_Msg):
    type: str = "hello"
    protocol_version: int
    device: DeviceInfo
    audio: AudioParams
    capabilities: Capabilities
    tools: list[ToolDecl] = Field(default_factory=list)


class ConversationStart(_Msg):
    mode: str | None = None


class ToolResult(_Msg):
    call_id: str
    ok: bool
    result: Any = None
    error: str | None = None


# ---- server → client(辞書を作る。送出は Session が JSON にする) ----
def error(code: str, message: str, fatal: bool = False) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message, "fatal": fatal}


def conversation_started(mode: str) -> dict[str, Any]:
    return {"type": "conversation.started", "mode": mode}


def conversation_ended(reason: str) -> dict[str, Any]:
    return {"type": "conversation.ended", "reason": reason}


def state(value: str) -> dict[str, Any]:
    return {"type": "state", "state": value}


def audio_flush() -> dict[str, Any]:
    return {"type": "audio.flush"}
