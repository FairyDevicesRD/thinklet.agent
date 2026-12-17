"""Opus のエンコード/デコードと、下り音声のフレーム化。

固定パラメータは protocol/01-protocol.md §6: 24kHz mono、application=AUDIO、24 kbps の固定
(CBR)、complexity 2、DTX・FEC はオフ。libopus はシステムライブラリが必要(`opuslib-next`)。
"""

from __future__ import annotations

import logging

import opuslib_next as opus

log = logging.getLogger(__name__)

OPUS_SAMPLE_RATE = 24_000
OPUS_BITRATE = 24_000
OPUS_COMPLEXITY = 2
PCM16_FRAME_MS = 40  # pcm16 の下りは、推奨の 40ms ごとに区切る
BYTES_PER_SAMPLE = 2


def frame_bytes(sample_rate: int, frame_ms: int) -> int:
    return sample_rate * frame_ms // 1000 * BYTES_PER_SAMPLE


class OpusEncoder:
    def __init__(self, sample_rate: int = OPUS_SAMPLE_RATE, frame_ms: int = 60) -> None:
        self.samples = sample_rate * frame_ms // 1000
        self._enc = opus.Encoder(sample_rate, 1, opus.APPLICATION_AUDIO)
        self._enc.bitrate = OPUS_BITRATE
        self._enc.vbr = False
        self._enc.complexity = OPUS_COMPLEXITY
        self._enc.dtx = False
        self._enc.inband_fec = False

    def encode(self, pcm_frame: bytes) -> bytes:
        """ちょうど1フレーム分の PCM16 → 1パケット。"""
        return self._enc.encode(pcm_frame, self.samples)


class OpusDecoder:
    def __init__(self, sample_rate: int, frame_ms: int) -> None:
        self.samples = sample_rate * frame_ms // 1000
        self._dec = opus.Decoder(sample_rate, 1)
        self.lost = 0

    def decode(self, packet: bytes) -> bytes:
        """1パケット → PCM16。壊れたパケットや空のパケットは、PLC(補間)で埋める。"""
        if packet:
            try:
                return self._dec.decode(packet, self.samples)
            except opus.OpusError as e:
                log.warning("Opus のデコードに失敗(PLC で埋めます): %s", e)
        self.lost += 1
        try:
            return self._dec.decode(b"", self.samples)
        except opus.OpusError:
            return b"\x00" * (self.samples * BYTES_PER_SAMPLE)


class DownlinkFramer:
    """Gemini の PCM16(24kHz)を、クライアントが宣言したフレームに区切る(`opus` はエンコードする)。

    端数は持ち越す。ターンの終わりに `flush()` で、無音で埋めて吐き出す。
    """

    def __init__(self, codec: str, sample_rate: int, frame_ms: int | None) -> None:
        self.codec = codec
        self.frame_ms = frame_ms if codec == "opus" and frame_ms else PCM16_FRAME_MS
        self._size = frame_bytes(sample_rate, self.frame_ms)
        self._buf = bytearray()
        self._enc = OpusEncoder(sample_rate, self.frame_ms) if codec == "opus" else None

    def push(self, pcm: bytes) -> list[bytes]:
        """ブロッキング(Opus のエンコード)。呼び出し側は、スレッドに逃がす。"""
        self._buf.extend(pcm)
        out = []
        while len(self._buf) >= self._size:
            out.append(self._frame(bytes(self._buf[: self._size])))
            del self._buf[: self._size]
        return out

    def flush(self) -> list[bytes]:
        if not self._buf:
            return []
        frame = bytes(self._buf) + b"\x00" * (self._size - len(self._buf))
        self._buf.clear()
        return [self._frame(frame)]

    def reset(self) -> None:
        self._buf.clear()

    def _frame(self, pcm: bytes) -> bytes:
        return self._enc.encode(pcm) if self._enc is not None else pcm
