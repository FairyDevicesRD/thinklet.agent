"""バイナリフレーム(protocol/01-protocol.md §2)。先頭1バイトが種別。"""

from __future__ import annotations

from enum import IntEnum


class FrameType(IntEnum):
    AUDIO_UP = 0x01  # client→server 音声(マイク)
    AUDIO_DOWN = 0x02  # server→client 音声(エージェント発話)
    VIDEO = 0x03  # client→server 映像ストリームの1フレーム(JPEG)
    SNAPSHOT = 0x04  # client→server スナップショット(JPEG)


def parse_frame(data: bytes) -> tuple[FrameType | None, bytes]:
    """未知の種別は `(None, payload)`(無視してログに残す)。"""
    if not data:
        return None, b""
    try:
        return FrameType(data[0]), data[1:]
    except ValueError:
        return None, data[1:]


def make_frame(kind: FrameType, payload: bytes) -> bytes:
    return bytes([kind]) + payload
