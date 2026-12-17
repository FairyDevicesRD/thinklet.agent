"""S2: 手動の中断(interrupt)。

確認すること(手動中断):
- method=client_content: 空の send_client_content(turn_complete=True) で、生成が止まるか
- method=speech: ユーザーが「ストップ」と話しかけたとき(VAD の割り込み)に、interrupted が届くか
- method=none: 何もしない場合の、応答の長さ(基準)
- 中断した後に届く音声チャンクの数と時間、interrupted / turn_complete / generation_complete の順序

使い方の例:
  python s2_interrupt.py --method client_content
  python s2_interrupt.py --method speech
  python s2_interrupt.py --method none
"""

import argparse
import asyncio

from google.genai import types

from common import (DEFAULT_MODEL, OUT_RATE, Timeline, default_config, make_client, receiver, say_pcm, send_pcm,
                    silence, summarize_transcripts)

SYSTEM = ("あなたは音声アシスタントです。日本語で答えます。"
          "ユーザーから「（ボタンで中断しました）」という入力が来たら、音声を出さず、何も応答しないでください。")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--method", choices=["client_content", "speech", "none", "text_interrupt", "activity_start"], default="client_content")
    ap.add_argument("--after-ms", type=int, default=2500, help="最初の音声から、中断するまでの時間")
    ap.add_argument("--activity", choices=["default", "interrupts", "no_interruption"], default="default",
                    help="realtime_input_config.activity_handling(割り込みの扱い)")
    ap.add_argument("--mute-while-speaking", action="store_true", help="モデルが話し始めたら、無音の送信を止める(半二重の状態)")
    ap.add_argument("--phrase", default="ストップ。もう十分です。", help="割り込みの発話(--method speech)")
    args = ap.parse_args()

    tl = Timeline(f"s2_interrupt_{args.method}_act-{args.activity}{'_mute' if args.mute_while_speaking else ''}")
    client = make_client()
    await tl.add("connect", model=args.model, method=args.method)
    extra = {}
    if args.activity != "default":
        ah = {"interrupts": types.ActivityHandling.START_OF_ACTIVITY_INTERRUPTS,
              "no_interruption": types.ActivityHandling.NO_INTERRUPTION}[args.activity]
        extra["realtime_input_config"] = types.RealtimeInputConfig(activity_handling=ah)
    await tl.add("config", activity=args.activity)
    async with client.aio.live.connect(model=args.model, config=default_config(SYSTEM, **extra)) as session:
        rx = asyncio.create_task(receiver(session, tl))
        await send_pcm(session, say_pcm("日本の歴史について、できるだけ長く、詳しく話してください。"), tl=tl, label="user")
        idle = asyncio.create_task(send_pcm(session, silence(60_000), tl=tl, label="idle_silence"))
        first = await tl.wait_for(lambda e: e["kind"] == "audio", timeout=30)
        if not first:
            await tl.add("result", got_audio=False)
        else:
            if args.mute_while_speaking:
                idle.cancel()
                await tl.add("muted_input_while_speaking")
            await asyncio.sleep(args.after_ms / 1000)
            t_cmd = await tl.add("interrupt_command", method=args.method)
            if args.method == "client_content":
                await session.send_client_content(turns=None, turn_complete=True)
            elif args.method == "text_interrupt":
                await session.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text="（ボタンで中断しました）")]),
                    turn_complete=True)
            elif args.method == "activity_start":
                await session.send_realtime_input(activity_start=types.ActivityStart())
                await tl.add("sent_activity_start")
                await asyncio.sleep(0.3)
                await session.send_realtime_input(activity_end=types.ActivityEnd())
                await tl.add("sent_activity_end")
            elif args.method == "speech":
                idle.cancel()
                await send_pcm(session, say_pcm(args.phrase), tl=tl, label="user_stop")
                idle = asyncio.create_task(send_pcm(session, silence(30_000), tl=tl, label="idle_silence2"))
            # 中断後の様子を観察する
            await asyncio.sleep(8.0 if args.method != "none" else 30.0)
        idle.cancel()
        rx.cancel()

    # ---- 分析 ----
    print("\n==== 分析 ====")
    cmd = tl.first("interrupt_command")
    if cmd:
        after = [e for e in tl.of("audio") if e["t"] > cmd["t"]]
        total_after_ms = sum(e["bytes"] for e in after) * 1000 // (OUT_RATE * 2)
        print(f"中断コマンド: {cmd['t']} ms")
        print(f"**中断後に届いた音声チャンク: {len(after)} 個({total_after_ms} ms 分)**")
        if after:
            print(f"  最後の音声が届いた時刻: {after[-1]['t']} ms(コマンドから {after[-1]['t'] - cmd['t']} ms 後)")
        for kind in ("interrupted", "generation_complete", "turn_complete"):
            e = tl.first(kind, after=cmd["t"] - 1)
            print(f"  {kind}: " + (f"{e['t']} ms(コマンドから {e['t'] - cmd['t']} ms 後)" if e else "届かず"))
    all_audio_ms = sum(e["bytes"] for e in tl.of("audio")) * 1000 // (OUT_RATE * 2)
    print(f"応答音声の合計: {all_audio_ms} ms")
    summarize_transcripts(tl)
    tl.save()


asyncio.run(main())
