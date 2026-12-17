"""S0: 疎通と、メッセージの全体像の確認。

確認すること:
- DEFAULT_MODEL(gemini-3.8-live)で接続でき、音声で応答が返る
- system_instruction が効くか(ドキュメントには記載がなかった)
- どの種類のメッセージが届くか(voice_activity / interaction_status / usage など)
- 文字起こしが、累積か差分か。finished が付くか(01-protocol.md §3.2 の transcript 規則)
- turn_complete と generation_complete の時間差、音声が実時間より速く届くか(pacer)
- --silence N: 応答後に N 秒の無音を送り、モデルが勝手に話し出さないか(proactive audio)
"""

import argparse
import asyncio

from google.genai import types

from common import (DEFAULT_MODEL, OUT_RATE, Timeline, default_config, make_client, receiver, say_pcm,
                    send_pcm, silence, summarize_transcripts)

SYSTEM = "あなたは「アトム」という名前の小さな音声アシスタントです。必ず日本語で、一文で短く答えます。文末は「です」か「ます」にします。"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--text", default="こんにちは。あなたの名前を教えてください。")
    ap.add_argument("--no-system", action="store_true")
    ap.add_argument("--silence", type=int, default=0, help="応答後に送る無音の秒数(勝手に話し出さないかの確認)")
    args = ap.parse_args()

    tl = Timeline("s0_smoke")
    client = make_client()
    config = default_config(None if args.no_system else SYSTEM)
    await tl.add("connect", model=args.model, system_instruction=not args.no_system)
    async with client.aio.live.connect(model=args.model, config=config) as session:
        rx = asyncio.create_task(receiver(session, tl))
        pcm = say_pcm(args.text, 16000)
        await send_pcm(session, pcm, 16000, tl=tl, label="user")
        last_user = tl.now_ms()
        # 発話の終わりを VAD に伝えるため、無音を実時間で送り続ける
        sil_task = asyncio.create_task(send_pcm(session, silence(8000), 16000, tl=tl, label="trailing_silence"))
        done = await tl.wait_for(lambda e: e["kind"] == "turn_complete", timeout=40)
        sil_task.cancel()
        await tl.add("result", got_turn_complete=bool(done))
        if args.silence:
            n_before = len(tl.of("audio"))
            await send_pcm(session, silence(args.silence * 1000), 16000, tl=tl, label="idle_silence")
            await tl.add("result", unsolicited_audio_chunks=len(tl.of("audio")) - n_before)
        rx.cancel()

    # ---- 分析 ----
    print("\n==== 分析 ====")
    kinds: dict[str, int] = {}
    for e in tl.events:
        kinds[e["kind"]] = kinds.get(e["kind"], 0) + 1
    print("届いたメッセージの種類:", kinds)
    first_audio = tl.first("audio", after=last_user - 10_000)
    tc = tl.first("turn_complete")
    gc = tl.first("generation_complete")
    if first_audio:
        print(f"ユーザー発話の送信終了 → 最初の音声: {first_audio['t'] - last_user} ms")
    if gc and tc:
        print(f"generation_complete → turn_complete: {tc['t'] - gc['t']} ms")
    audio_bytes = sum(e["bytes"] for e in tl.of("audio"))
    audio_ms = audio_bytes * 1000 // (OUT_RATE * 2)
    if first_audio:
        last_audio = [e for e in tl.of("audio")][-1]
        span = last_audio["t"] - first_audio["t"]
        print(f"応答音声の長さ {audio_ms} ms を、{span} ms で受信(実時間より速ければ pacer が必要)")
    summarize_transcripts(tl)
    print("\nturn_complete のイベント:", [e for e in tl.of("turn_complete")])
    print("voice_activity が届いたか:", bool(tl.of("voice_activity", "vad_signal")))
    tl.save()


asyncio.run(main())
