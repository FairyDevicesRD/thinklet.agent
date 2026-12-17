"""モックサーバー用の、エージェントの音声アセットを作る(macOS の say + ffmpeg が必要)。

出力(scripts/mock_assets/):
  <name>.wav                 24kHz / mono / PCM16(pcm16 クライアント向け)
  <name>.opus<20|40|60>.pkts Opus のパケット列(opus クライアント向け)。1パケット = [u16 長さ(ビッグエンディアン)][パケット]
  manifest.json              アセットの名前、テキスト、長さ

Opus の設定は protocol/01-protocol.md §6 の固定パラメータに従う
(24000 Hz、mono、application AUDIO、24 kbps 固定、フレーム長 20/40/60 ms)。

モックサーバー(mock_server.py)は、ここで作ったアセットだけを使う。say / ffmpeg は、アセットを作り直すときだけ必要。

  uv run python scripts/make_mock_assets.py [--out DIR]
"""

import argparse
import json
import shutil
import struct
import subprocess
import tempfile
import wave
from pathlib import Path

OUT = Path(__file__).parent / "mock_assets"
RATE = 24000
BITRATE = "24k"
FRAME_MS = (20, 40, 60)

ASSETS = {
    "reply_plain": "こんにちは。アトムです。ご用件をどうぞ。",
    "reply_tool_ok": "音量を三十パーセントにしました。",
    "reply_tool_fail": "すみません、操作に失敗しました。",
    "reply_snapshot": "写真を確認しました。机の上に、いくつかものが見えます。",
    "reply_long": (
        "日本の歴史は非常に長く、いくつかの大きな時代に分けられます。"
        "まず、縄文時代や弥生時代といった原始時代から始まり、その後、大和政権が成立し、"
        "仏教伝来や大化の改新を経て、律令国家が形成されました。"
        "平安時代には貴族文化が栄え、鎌倉時代には武家政権が誕生しました。"
        "戦国時代の動乱を経て、江戸時代には長期の平和が訪れ、"
        "明治維新で近代国家へと生まれ変わりました。"
    ),
}


def ogg_packets(data: bytes) -> list[bytes]:
    """Ogg のページから、Opus のパケットを取り出す(先頭の OpusHead / OpusTags は除く)。"""
    packets: list[bytes] = []
    cur = b""
    i = 0
    while i < len(data):
        assert data[i : i + 4] == b"OggS", "Ogg のページが壊れています"
        nseg = data[i + 26]
        lacing = data[i + 27 : i + 27 + nseg]
        pos = i + 27 + nseg
        for lv in lacing:
            cur += data[pos : pos + lv]
            pos += lv
            if lv < 255:  # パケットの終わり
                packets.append(cur)
                cur = b""
        i = pos
    assert packets[0].startswith(b"OpusHead") and packets[1].startswith(b"OpusTags")
    return packets[2:]


def check_prerequisites() -> None:
    """say(macOS)、afconvert(macOS)、ffmpeg(libopus つき)が必要。なければ、理由を出して終わる。"""
    missing = [t for t in ("say", "afconvert", "ffmpeg") if shutil.which(t) is None]
    if missing:
        raise SystemExit(
            f"{', '.join(missing)} が見つかりません。モックの音声の生成には、macOS の say / afconvert と、"
            "ffmpeg(brew install ffmpeg)が必要です。"
        )


def main() -> None:
    global OUT
    ap = argparse.ArgumentParser(description="モックサーバーの音声アセットを作る")
    ap.add_argument("--out", type=Path, default=OUT, help=f"出力先(既定: {OUT})")
    OUT = ap.parse_args().out
    check_prerequisites()
    OUT.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, dict] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in ASSETS.items():
            aiff, wav = Path(tmp) / f"{name}.aiff", OUT / f"{name}.wav"
            subprocess.run(["say", "-v", "Kyoko", "-o", str(aiff), text], check=True)
            subprocess.run(
                ["afconvert", "-f", "WAVE", "-d", f"LEI16@{RATE}", "-c", "1", str(aiff), str(wav)],
                check=True,
            )
            with wave.open(str(wav), "rb") as w:
                assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, RATE)
                ms = w.getnframes() * 1000 // RATE
            assert ms > 500, f"音声が空です: {name}"
            entry = {"text": text, "ms": ms, "opus_packets": {}}
            for fm in FRAME_MS:
                ogg = Path(tmp) / f"{name}.{fm}.ogg"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-i",
                        str(wav),
                        "-c:a",
                        "libopus",
                        "-b:a",
                        BITRATE,
                        "-vbr",
                        "off",
                        "-application",
                        "audio",
                        "-frame_duration",
                        str(fm),
                        "-f",
                        "ogg",
                        str(ogg),
                    ],
                    check=True,
                )
                pkts = ogg_packets(ogg.read_bytes())
                (OUT / f"{name}.opus{fm}.pkts").write_bytes(
                    b"".join(struct.pack(">H", len(p)) + p for p in pkts)
                )
                entry["opus_packets"][str(fm)] = len(pkts)
                print(
                    f"{name}: {ms} ms, opus {fm} ms x {len(pkts)} パケット(平均 {sum(map(len, pkts)) // len(pkts)} バイト)"
                )
            manifest[name] = entry
    (OUT / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print("OK:", OUT)


if __name__ == "__main__":
    main()
