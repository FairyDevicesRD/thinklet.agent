"""S6: 実機のマイクに近い連続ストリーム(低いノイズ + 発話)での、割り込みとツールの取り消し。

S2 / S1 の --cancel は、ゼロの無音を送り続ける作りで、実機と違った。ここで、全二重(マイクを止めない)の
場合に、VAD による割り込み(barge-in)と tool_call_cancellation が働くかを確かめる。

  python s6_fullduplex.py barge_in      # モデルが話している間に、ユーザーが話しかける
  python s6_fullduplex.py tool_cancel   # ツール待ちの間に、ユーザーが話しかける
"""

import argparse
import asyncio

from google.genai import types

from common import (DEFAULT_MODEL, MicStream, Timeline, default_config, make_client, receiver, say_pcm)

SYSTEM = "あなたは音声アシスタントです。日本語で答えます。天気を聞かれたら lookup_weather を呼びます。"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=["barge_in", "tool_cancel"])
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--delay", type=float, default=8.0)
    args = ap.parse_args()

    decl = {"name": "lookup_weather", "description": "指定した都市の現在の天気を調べる",
            "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}
    cfg = default_config(SYSTEM, tools=[types.Tool(function_declarations=[decl])])
    tl = Timeline(f"s6_{args.which}")
    client = make_client()
    await tl.add("connect", model=args.model, which=args.which)
    async with client.aio.live.connect(model=args.model, config=cfg) as session:
        pending = {}

        async def respond(fc) -> None:
            await asyncio.sleep(args.delay)
            await tl.add("send_tool_response")
            await session.send_tool_response(function_responses=[types.FunctionResponse(
                id=fc.id, name=fc.name, response={"temperature": "18度", "sky": "晴れ"})])

        async def on_message(msg: types.LiveServerMessage) -> None:
            if msg.tool_call:
                for fc in msg.tool_call.function_calls or []:
                    pending[fc.id] = asyncio.create_task(respond(fc))

        rx = asyncio.create_task(receiver(session, tl, on_message))
        mic = MicStream(session, tl=tl)
        mic.start()
        await asyncio.sleep(1.0)
        if args.which == "barge_in":
            mic.say(say_pcm("日本の歴史について、できるだけ長く、詳しく話してください。"), "q")
            first = await tl.wait_for(lambda e: e["kind"] == "audio", timeout=30)
            await asyncio.sleep(2.5)
            await tl.add("barge_in_speech")
            mic.say(say_pcm("ちょっと待ってください。ストップしてください。もう話さなくて大丈夫です。"), "barge_in")
            await asyncio.sleep(14)
        else:
            mic.say(say_pcm("東京の今日の天気を調べて、教えてください。"), "q")
            await tl.wait_for(lambda e: e["kind"] == "tool_call", timeout=30)
            await asyncio.sleep(2.0)
            await tl.add("cancel_speech")
            mic.say(say_pcm("あ、やっぱりやめてください。"), "cancel")
            await asyncio.sleep(args.delay + 10)
        mic.stop()
        rx.cancel()
        for t in pending.values():
            t.cancel()

    print("\n==== 分析 ====")
    for e in tl.events:
        if e["kind"] in ("voice_activity", "interrupted", "in_tr", "turn_complete", "tool_call",
                         "tool_call_cancellation", "send_tool_response", "barge_in_speech", "cancel_speech",
                         "generation_complete", "mic_error", "receiver_error"):
            print(f"  {e['t']:>6} ms {e['kind']} {({k: v for k, v in e.items() if k not in ('t', 'kind')})}")
    tl.save()


asyncio.run(main())
