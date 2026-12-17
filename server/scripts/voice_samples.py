"""Gemini Live の声の聴き比べ用に、候補の声ごとに、同じ日本語の文を読み上げさせて WAV に保存する。

実 Gemini(Vertex AI + ADC。GOOGLE_CLOUD_PROJECT が要る)を使う。使えない声(モデルが受け付けない名前)は、
その旨を出して、飛ばす。出力: voice_samples/<声>.wav(24kHz / mono / PCM16。`.gitignore` 済み)。

  uv run python scripts/voice_samples.py                       # 候補の声を、すべて
  uv run python scripts/voice_samples.py Aoede Kore            # 指定した声だけ
  afplay voice_samples/Aoede.wav                               # 聴く(macOS)

声を決めたら、.env に GEMINI_LIVE_VOICE=<名前> を書いて、サーバーを再起動する(docs/runbook.md)。
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import wave
from pathlib import Path

from google import genai
from google.genai import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thinklet_agent_server.config import Settings, load_dotenv  # noqa: E402
from thinklet_agent_server.live.config_builder import speech_config  # noqa: E402

# 女性とされる候補(Gemini の prebuilt の声)。
CANDIDATES = [
    "Aoede", "Kore", "Leda", "Zephyr", "Autonoe", "Callirrhoe", "Despina", "Erinome",
    "Laomedeia", "Achernar", "Gacrux", "Pulcherrima", "Vindemiatrix", "Sulafat",
]  # fmt: skip
TEXT = "こんにちは。音量を下げました。富士山の高さは三千七百七十六メートルです。"
SYSTEM = (
    "あなたは、ユーザーが送る文を、一字一句そのまま、日本語で読み上げるだけです。"
    "前置き、あいづち、返事、言い換えはしません。"
)
OUT = ROOT / "voice_samples"
RATE = 24000
TIMEOUT_S = 40


async def synthesize(client: genai.Client, model: str, voice: str) -> bytes:
    cfg = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        speech_config=speech_config(voice),
        system_instruction=SYSTEM,
    )
    pcm = bytearray()
    async with client.aio.live.connect(model=model, config=cfg) as session:
        await session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=TEXT)]), turn_complete=True
        )

        async def collect() -> None:
            while True:
                async for msg in session.receive():
                    sc = msg.server_content
                    if sc is None:
                        continue
                    for part in (sc.model_turn.parts if sc.model_turn else None) or []:
                        if part.inline_data and part.inline_data.data:
                            pcm.extend(part.inline_data.data)
                    if sc.turn_complete:
                        return

        await asyncio.wait_for(collect(), TIMEOUT_S)
    return bytes(pcm)


async def main(voices: list[str]) -> int:
    load_dotenv()
    settings = Settings.from_env()
    if not settings.google_cloud_project:
        print("GOOGLE_CLOUD_PROJECT が未設定です(Vertex AI + ADC)。")
        return 2
    client = genai.Client(
        vertexai=True,
        project=settings.google_cloud_project,
        location=settings.google_cloud_location,
    )
    OUT.mkdir(exist_ok=True)
    ok = 0
    for voice in voices:
        try:
            pcm = await synthesize(client, settings.gemini_live_model, voice)
        except Exception as e:  # noqa: BLE001 使えない声(名前が受け付けられない)など
            print(f"✗ {voice}: 使えません({type(e).__name__}: {str(e)[:100]})")
            continue
        if not pcm:
            print(f"✗ {voice}: 音声が返りませんでした")
            continue
        path = OUT / f"{voice}.wav"
        with wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(pcm)
        ok += 1
        print(f"✓ {voice}: {len(pcm) / (RATE * 2):.1f} 秒  afplay {path.relative_to(ROOT)}")
    print(f"\n{ok} / {len(voices)} の声を保存しました: {OUT.relative_to(ROOT)}/")
    return 0 if ok else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("voices", nargs="*", help="声の名前(省略すると、候補のすべて)")
    a = ap.parse_args()
    sys.exit(asyncio.run(main(a.voices or CANDIDATES)))
