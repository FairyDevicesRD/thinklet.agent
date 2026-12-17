"""S5: 上りのサンプルレート(16k / 24k)と、audioStreamEnd。

確認すること(音声のレートと、発話の終わり):
- rates: 同じ発話を 16kHz と 24kHz(mime の rate=24000)で送り、入力の文字起こしと応答の速さを比べる
- end: 発話のあとに無音を送らず、audio_stream_end=True だけで発話の終わりが伝わるか
- end(対照): 無音も audio_stream_end も送らない場合に、応答が返るか(=クライアントが無音を送り続ける必要があるか)

使い方の例:
  python s5_rates_and_end.py rates
  python s5_rates_and_end.py end
"""

import argparse
import asyncio

from common import (DEFAULT_MODEL, Timeline, default_config, make_client, receiver, say_pcm, send_pcm, silence)

SYSTEM = "あなたは音声アシスタントです。日本語で、一文で短く答えます。"
UTTERANCE = "音量を三十パーセントに下げてください。"


async def one_turn(client, model: str, name: str, rate: int, trailing: str) -> dict:
    """trailing: 'silence'=無音を送る / 'stream_end'=audio_stream_end を送る / 'none'=何も送らない"""
    tl = Timeline(name)
    async with client.aio.live.connect(model=model, config=default_config(SYSTEM)) as session:
        rx = asyncio.create_task(receiver(session, tl))
        await asyncio.sleep(0.5)
        await send_pcm(session, say_pcm(UTTERANCE, rate), rate=rate, tl=tl, label="user")
        t_end = tl.now_ms()
        idle = None
        if trailing == "silence":
            idle = asyncio.create_task(send_pcm(session, silence(8000, rate), rate=rate, tl=tl, label="trailing"))
        elif trailing == "stream_end":
            await session.send_realtime_input(audio_stream_end=True)
            await tl.add("sent_audio_stream_end")
        got = await tl.wait_for(lambda e: e["kind"] == "audio", timeout=15)
        if idle:
            idle.cancel()
        await tl.wait_for(lambda e: e["kind"] == "turn_complete", timeout=20)
        rx.cancel()
    intr = "".join((e["text"] or "") for e in tl.of("in_tr"))
    res = {"case": name, "rate": rate, "trailing": trailing, "got_audio": bool(got),
           "first_audio_after_ms": (got["t"] - t_end) if got else None, "input_transcript": intr}
    print("\n>>>", res)
    tl.save()
    return res


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("which", choices=["rates", "end"])
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()
    client = make_client()
    results = []
    if args.which == "rates":
        for rate in (16000, 24000):
            results.append(await one_turn(client, args.model, f"s5_rate{rate}", rate, "silence"))
    else:
        for trailing in ("silence", "stream_end", "none"):
            results.append(await one_turn(client, args.model, f"s5_end_{trailing}", 16000, trailing))
    print("\n==== まとめ ====")
    for r in results:
        print(r)


asyncio.run(main())
