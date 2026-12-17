"""プレビュー用の最新フレーム(会話中の `0x03` だけ。メモリのみ)。"""

from __future__ import annotations


class PreviewStore:
    """デバイス id → (JPEG、受信時刻 `time.monotonic()`)。最新の 1 枚だけ。"""

    def __init__(self) -> None:
        self._frames: dict[str, tuple[bytes, float]] = {}

    def update(self, device_id: str, jpeg: bytes, received_at: float) -> None:
        self._frames[device_id] = (jpeg, received_at)

    def get(self, device_id: str) -> tuple[bytes, float] | None:
        return self._frames.get(device_id)

    def clear(self, device_id: str) -> None:
        self._frames.pop(device_id, None)
