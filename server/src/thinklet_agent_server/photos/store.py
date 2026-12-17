"""写真の保存(protocol/01-protocol.md §5.3 の image ツール。`take_photo` など)。

`<photo_dir>/<デバイス名>/<YYYYmmdd-HHMMSS-mmm>.jpg`(時刻は **UTC**)。自動では消さない。
ブロッキングな I/O はスレッドに逃がす。
"""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import UTC, datetime
from pathlib import Path

_UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


def safe_device_dir(device_id: str) -> str:
    """デバイス id を、ディレクトリ名にしてよい形にする(許可リスト。MAC の `:` は `-`)。"""
    name = _UNSAFE.sub("-", device_id)
    if name in ("", ".", ".."):
        raise ValueError(f"使えないデバイス名: {device_id!r}")
    return name


class PhotoStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    @staticmethod
    def _stamp() -> str:
        now = datetime.now(UTC)
        return now.strftime("%Y%m%d-%H%M%S-") + f"{now.microsecond // 1000:03d}"

    async def save(self, device_id: str, jpeg: bytes) -> tuple[str, int]:
        """保存して `(photo_dir からの相対パス(/ 区切り)、バイト数)` を返す。失敗は OSError。"""
        directory = safe_device_dir(device_id)
        stamp = self._stamp()
        return await asyncio.to_thread(self._write, directory, stamp, jpeg)

    def _write(self, directory: str, stamp: str, jpeg: bytes) -> tuple[str, int]:
        folder = self.root / directory
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{uuid.uuid4().hex}.tmp"  # `.jpg` 以外の名前で書いてから rename
        try:
            tmp.write_bytes(jpeg)
            for n in range(100):
                name = f"{stamp}.jpg" if n == 0 else f"{stamp}-{n}.jpg"
                target = folder / name
                try:
                    os.link(tmp, target)  # 既存を上書きしない
                except FileExistsError:
                    continue
                return f"{directory}/{name}", len(jpeg)
            raise FileExistsError(stamp)
        finally:
            tmp.unlink(missing_ok=True)
