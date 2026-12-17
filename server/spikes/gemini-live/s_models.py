"""S-models: このプロジェクト(ADC)で、どの Live モデルに接続できるかを調べる。

Gemini Developer API 版のドキュメントにある gemini-3.8-live が、Vertex AI でも使えるとは限らない
(フォーラムには、Vertex AI の gemini-3.8-live が許可リスト制で not found になる報告がある)。
最初にこれを実行して、使えるモデルとロケーションの組み合わせを確かめる。

使い方:
  python s_models.py
  python s_models.py --locations us-central1 global asia-northeast1
  python s_models.py --models gemini-3.8-live gemini-live-2.5-flash-native-audio
"""

import argparse
import asyncio

from google import genai
from google.genai import types

from common import auth_mode, default_config, setting

CANDIDATES = [
    "gemini-3.8-live",
    "gemini-3.8-live-extended-thinking",
    "gemini-3.1-flash-live-preview",
    "gemini-live-2.5-flash-native-audio",
    "gemini-live-2.5-flash-preview-native-audio-09-2025",
    "gemini-2.0-flash-live-001",
]


async def probe(client: genai.Client, model: str) -> str:
    try:
        async with asyncio.timeout(20):
            async with client.aio.live.connect(model=model, config=default_config()) as session:
                # テキストを1つ送って、応答が返るところまで確認する
                await session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text="こんにちは、と一言だけ言ってください。")]),
                    turn_complete=True)
                async for msg in session.receive():
                    if msg.server_content and (msg.server_content.model_turn or msg.server_content.turn_complete):
                        return "OK(接続して応答が返った)"
                return "接続できたが応答なし"
    except TimeoutError:
        return "タイムアウト"
    except Exception as e:  # noqa: BLE001
        return f"NG {type(e).__name__}: {str(e)[:220]}"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", default=CANDIDATES)
    ap.add_argument("--locations", nargs="*", default=None,
                    help="Vertex AI のロケーション(省略時は GOOGLE_CLOUD_LOCATION か us-central1)")
    args = ap.parse_args()

    if auth_mode() != "vertex":
        locations = [None]
    else:
        locations = args.locations or [setting("GOOGLE_CLOUD_LOCATION", "us-central1")]

    print(f"認証: {auth_mode()}")
    results = []
    for loc in locations:
        if loc is None:
            client = genai.Client(api_key=setting("GEMINI_API_KEY") or setting("GOOGLE_API_KEY"))
        else:
            client = genai.Client(vertexai=True, project=setting("GOOGLE_CLOUD_PROJECT"), location=loc)
        for model in args.models:
            r = await probe(client, model)
            results.append((loc, model, r))
            print(f"[{loc or 'api-key'}] {model}: {r}")
    print("\n==== まとめ ====")
    for loc, model, r in results:
        print(f"{'✔' if r.startswith('OK') else '✘'} {loc or 'api-key':<14} {model:<55} {r[:90]}")


asyncio.run(main())
