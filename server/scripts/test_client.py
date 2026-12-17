"""手動確認用のテストクライアント。

WAV(PCM16 mono)を送って、応答音声を WAV に保存し、`state` / `transcript` を表示する。
`--codec opus --mode half_duplex` で、ESP32 の挙動を模擬する(Opus 24kHz、`speaking` の間は送らない)。

  uv run python scripts/test_client.py --wav in.wav --out out.wav \\
      --url ws://127.0.0.1:8081/v1/ws --device-id thinklet-001 --token change-me
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import sys
import time
import wave
from pathlib import Path

from websockets.asyncio.client import connect

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from thinklet_agent_server.audio.codec import OpusDecoder, OpusEncoder  # noqa: E402

FRAME_MS = 40
OPUS_FRAME_MS = 60
VOLUME_TOOLS = [
    {
        "name": "set_volume",
        "description": "端末の音量を0〜100%で設定する",
        "remote": True,
        "parameters": {
            "type": "object",
            "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
            "required": ["level"],
        },
    },
    {
        "name": "volume_up",
        "description": "端末の音量を1段階上げる",
        "remote": True,
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "volume_down",
        "description": "端末の音量を1段階下げる",
        "remote": True,
        "parameters": {"type": "object", "properties": {}},
    },
]
STATUS_TOOL = {
    "name": "get_device_status",
    "description": "端末の現在の状態(電池残量、音量、充電中か)を取得する",
    "remote": True,
    "parameters": {"type": "object", "properties": {}},
}
STATUS_RESULT = {"battery_percent": 73, "charging": False, "volume_percent": 40}
SNAPSHOT_TOOLS = [
    {
        "name": "take_snapshot",
        "description": "カメラで写真を1枚撮って、見えているものを確認する",
        "remote": False,
        "parameters": {"type": "object", "properties": {}},
    },
    {  # rev4: image ツール。0x04 を送ってから tool_result(サーバーが保存する)
        "name": "take_photo",
        "description": "写真を撮って、サーバーに保存する",
        "remote": True,
        "image": True,
        "parameters": {"type": "object", "properties": {}},
    },
]
IMAGE_TOOL_NAMES = {t["name"] for t in SNAPSHOT_TOOLS}
TOOLS = [
    {
        "name": "set_volume",
        "description": "端末の音量を0〜100%で設定する",
        "remote": True,
        "parameters": {
            "type": "object",
            "properties": {"level": {"type": "integer", "minimum": 0, "maximum": 100}},
            "required": ["level"],
        },
    }
]


def read_wav(path: Path, rate: int) -> bytes:
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels(), w.getsampwidth(), w.getframerate()) != (1, 2, rate):
            raise SystemExit(f"{path}: PCM16 mono {rate}Hz の WAV が必要です")
        return w.readframes(w.getnframes())


def write_wav(path: Path, pcm: bytes, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


async def run_standby(a: argparse.Namespace, headers: dict[str, str], hello: dict) -> None:
    """Standby のデバイスを模擬する(他のデバイスからの tool_call を受けて、いつも成功で返す)。"""
    t0 = time.monotonic()
    async with connect(a.url, additional_headers=headers, max_size=None) as ws:
        await ws.send(json.dumps(hello))
        print("<-", await ws.recv())
        print(f"Standby で待機します({a.timeout:.0f} 秒)")
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(a.timeout):
                async for msg in ws:
                    if isinstance(msg, bytes):
                        continue
                    m = json.loads(msg)
                    print(f"<- [{time.monotonic() - t0:6.2f}s]", msg)
                    if m["type"] == "tool_call":
                        reply = {"type": "tool_result", "call_id": m["call_id"], "ok": True}
                        reply["result"] = (
                            STATUS_RESULT if m["name"] == "get_device_status" else m["args"]
                        )
                        await ws.send(json.dumps(reply))
                        print("->", json.dumps(reply, ensure_ascii=False))


async def run(a: argparse.Namespace) -> None:
    headers = {
        "Authorization": f"Bearer {a.token}",
        "Device-Id": a.device_id,
        "Protocol-Version": "1",
    }
    opus = a.codec == "opus"
    t0 = time.monotonic()
    first_audio = asyncio.Event()
    hello = {
        "type": "hello",
        "protocol_version": 1,
        "device": {
            "id": a.device_id,
            "type": "esp32" if opus else "thinklet",
            "model": "test-client",
        },
        "audio": (
            {"codec": "opus", "sample_rate": a.rate, "channels": 1, "frame_ms": OPUS_FRAME_MS}
            if opus
            else {"codec": "pcm16", "sample_rate": a.rate, "channels": 1}
        ),
        "capabilities": {
            "video": "stream" if a.video_jpeg else ("snapshot" if a.snapshot_jpeg else "none"),
            "duplex": "half" if opus else "full",
        },
        "tools": (TOOLS if a.tools else [])
        + (VOLUME_TOOLS if a.volume_tools else [])
        + ([STATUS_TOOL] if a.status_tool else [])
        + (SNAPSHOT_TOOLS if a.snapshot_jpeg else []),
    }
    frame_ms = OPUS_FRAME_MS if opus else FRAME_MS
    if a.standby:
        await run_standby(a, headers, hello)
        return
    pcm = read_wav(a.wav, a.rate)
    step = a.rate * frame_ms // 1000 * 2
    out = bytearray()
    audio_times: list[float] = []
    marks: dict[str, float] = {}
    done = asyncio.Event()
    answered = asyncio.Event()  # agent の最終 transcript を受けた
    speaking = asyncio.Event()  # 半二重: speaking の間は、マイクを送らない
    encoder = OpusEncoder(a.rate, OPUS_FRAME_MS) if opus else None
    decoder = OpusDecoder(24000, OPUS_FRAME_MS) if opus else None

    def mic(chunk: bytes) -> bytes:
        chunk = chunk.ljust(step, b"\x00")
        return b"\x01" + (encoder.encode(chunk) if encoder else chunk)

    async with connect(a.url, additional_headers=headers, max_size=None) as ws:
        await ws.send(json.dumps(hello))
        print("<-", await ws.recv())
        await ws.send(json.dumps({"type": "conversation.start", "mode": a.mode}))
        while True:
            msg = await ws.recv()
            if isinstance(msg, str):
                print("<-", msg)
                m = json.loads(msg)
                if m["type"] == "conversation.started":
                    break
                if m["type"] == "error":
                    return

        async def receive() -> None:
            try:
                async for msg in ws:
                    if isinstance(msg, bytes):
                        if msg[:1] == b"\x02":
                            first_audio.set()
                            audio_times.append(round(time.monotonic() - t0, 2))
                            out.extend(decoder.decode(msg[1:]) if decoder else msg[1:])
                        continue
                    m = json.loads(msg)
                    print(f"<- [{time.monotonic() - t0:6.2f}s]", msg)
                    if m["type"] == "state":
                        marks.setdefault(m["state"], time.monotonic() - t0)
                    if m["type"] == "tool_call":
                        marks["calls"] = marks.get("calls", 0) + 1
                    if m["type"] == "state" and a.mode == "half_duplex":
                        (speaking.set if m["state"] == "speaking" else speaking.clear)()
                    if m["type"] == "tool_call" and m["name"] in IMAGE_TOOL_NAMES:
                        await ws.send(b"\x04" + a.snapshot_jpeg.read_bytes())  # 0x04 のあとに結果
                        await ws.send(
                            json.dumps({"type": "tool_result", "call_id": m["call_id"], "ok": True})
                        )
                        print(f"-> 0x04 + tool_result({m['name']})")
                    elif m["type"] == "tool_call":  # ダミーのツール: いつも成功する
                        reply = {"type": "tool_result", "call_id": m["call_id"], "ok": True}
                        reply["result"] = (
                            STATUS_RESULT if m["name"] == "get_device_status" else m["args"]
                        )
                        await ws.send(json.dumps(reply))
                        print("->", json.dumps(reply, ensure_ascii=False))
                    if m["type"] == "transcript" and m["role"] == "agent" and m["final"]:
                        answered.set()
                    if m["type"] == "state" and m["state"] == "listening" and answered.is_set():
                        done.set()  # 応答の音声のあとに届く listening で、終わりとする
            finally:
                done.set()

        rx = asyncio.create_task(receive())

        async def streamer() -> None:
            frame = b"\x03" + a.video_jpeg.read_bytes()
            while True:
                await ws.send(frame)
                await asyncio.sleep(1.0)  # 1fps

        if a.video_jpeg:
            asyncio.create_task(streamer())

        async def interrupter() -> None:
            await first_audio.wait()
            await asyncio.sleep(a.interrupt_after)
            print(f"-> [{time.monotonic() - t0:6.2f}s] interrupt")
            await ws.send(json.dumps({"type": "interrupt"}))

        if a.interrupt_after is not None:
            asyncio.create_task(interrupter())
        # 実時間のペースで送り、最後に無音を足して発話の終わりを伝える
        for i in range(0, len(pcm), step):
            await ws.send(mic(pcm[i : i + step]))
            await asyncio.sleep(frame_ms / 1000)
        for _ in range(a.tail_ms // frame_ms):
            if not speaking.is_set():  # 半二重: エージェントの発話中は送らない
                await ws.send(mic(b""))
            await asyncio.sleep(frame_ms / 1000)
        try:
            await asyncio.wait_for(done.wait(), timeout=a.timeout)
        except TimeoutError:
            print("(タイムアウト)")
        if a.interrupt_after is not None:
            await asyncio.sleep(4)  # 中断の後に、音声が漏れてこないか見る
            print("音声フレームの到着(秒):", audio_times[-5:])
            if a.followup_wav:
                done.clear()
                answered.clear()
                print(f"-> [{time.monotonic() - t0:6.2f}s] 次の発話(通常の応答に戻るか)")
                follow = read_wav(a.followup_wav, a.rate)
                for i in range(0, len(follow), step):
                    await ws.send(mic(follow[i : i + step]))
                    await asyncio.sleep(frame_ms / 1000)
                for _ in range(a.tail_ms // frame_ms):
                    await ws.send(mic(b""))
                    await asyncio.sleep(frame_ms / 1000)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(done.wait(), timeout=a.timeout)
        await ws.send(json.dumps({"type": "conversation.stop"}))
        await asyncio.sleep(0.3)
        rx.cancel()

    if "thinking" in marks and "speaking" in marks:
        print(
            f"集計: ツール呼び出し {int(marks.get('calls', 0))} 回、"
            f"thinking → speaking {marks['speaking'] - marks['thinking']:.1f} 秒"
        )
    if out:
        write_wav(a.out, bytes(out), 24000)
        print(f"応答音声: {a.out}({len(out) / 48000:.1f} 秒)")
    else:
        print("応答音声はありませんでした")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--wav", type=Path, default=None)
    ap.add_argument("--standby", action="store_true", help="会話せずに待機して、tool_call に答える")
    ap.add_argument("--out", type=Path, default=Path("response.wav"))
    ap.add_argument("--url", default="ws://127.0.0.1:8081/v1/ws")
    ap.add_argument("--device-id", default="thinklet-001", help="opus のときは ESP32 の ID にする")
    ap.add_argument("--token", default="change-me")
    ap.add_argument("--rate", type=int, default=None, choices=[16000, 24000])
    ap.add_argument("--codec", default="pcm16", choices=["pcm16", "opus"])
    ap.add_argument("--mode", default="open", choices=["open", "half_duplex"])
    ap.add_argument(
        "--interrupt-after",
        type=float,
        default=None,
        help="最初の応答音声から何秒後に interrupt するか",
    )
    ap.add_argument("--followup-wav", type=Path, default=None, help="中断の後に、続けて送る発話")
    ap.add_argument("--video-jpeg", type=Path, default=None, help="0x03 として 1fps で送る JPEG")
    ap.add_argument(
        "--snapshot-jpeg", type=Path, default=None, help="take_snapshot に 0x04 で答える JPEG"
    )
    ap.add_argument(
        "--volume-tools", action="store_true", help="set_volume / volume_up / volume_down を宣言"
    )
    ap.add_argument("--status-tool", action="store_true", help="ダミーの get_device_status を宣言")
    ap.add_argument("--tools", action="store_true", help="ダミーのツール set_volume を宣言する")
    ap.add_argument("--tail-ms", type=int, default=2000)
    ap.add_argument("--timeout", type=float, default=30.0)
    a = ap.parse_args()
    if not a.standby and a.wav is None:
        ap.error("--wav が必要です(--standby のときは不要)")
    a.rate = a.rate or (24000 if a.codec == "opus" else 16000)
    asyncio.run(run(a))


if __name__ == "__main__":
    main()
