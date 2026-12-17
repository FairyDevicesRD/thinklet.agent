"""S1: ツール呼び出し(同期/非同期、scheduling、取り消し)。

確認すること(ツール呼び出し):
- ツール実行中(tool_call から tool response まで)に、モデルが話すか黙るか
- behavior=BLOCKING / NON_BLOCKING / 未指定 の違い
- scheduling=INTERRUPT / WHEN_IDLE / SILENT が、応答後の発話にどう効くか
- ツール待ちの間にユーザーが話しかけたとき、tool_call_cancellation が届くか(--cancel)

使い方の例:
  python s1_tools.py --behavior blocking
  python s1_tools.py --behavior non_blocking --scheduling interrupt
  python s1_tools.py --behavior non_blocking --scheduling silent
  python s1_tools.py --behavior non_blocking --cancel
"""

import argparse
import asyncio

from google.genai import types

from common import (DEFAULT_MODEL, Timeline, default_config, make_client, receiver, say_pcm, send_pcm, silence,
                    summarize_transcripts)

SYSTEM = ("あなたは音声アシスタントです。天気を聞かれたら、必ず lookup_weather を呼びます。"
          "ツールを呼ぶ前に、「調べます」と一言だけ言ってください。結果が来たら、一文で答えます。")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--behavior", choices=["default", "blocking", "non_blocking"], default="default")
    ap.add_argument("--scheduling", choices=["none", "interrupt", "when_idle", "silent"], default="none")
    ap.add_argument("--delay", type=float, default=6.0, help="ツールの実行にかかる秒数")
    ap.add_argument("--cancel", action="store_true", help="ツール待ちの間にユーザーが話しかける")
    args = ap.parse_args()

    decl: dict = {
        "name": "lookup_weather",
        "description": "指定した都市の現在の天気を調べる",
        "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
    }
    if args.behavior != "default":
        decl["behavior"] = args.behavior.upper()
    config = default_config(SYSTEM, tools=[types.Tool(function_declarations=[decl])])

    tl = Timeline(f"s1_tools_{args.behavior}_{args.scheduling}{'_cancel' if args.cancel else ''}")
    client = make_client()
    await tl.add("connect", model=args.model, behavior=args.behavior, scheduling=args.scheduling, delay=args.delay)

    async with client.aio.live.connect(model=args.model, config=config) as session:
        tool_pending: dict = {}

        async def respond(fc_id: str, name: str) -> None:
            await asyncio.sleep(args.delay)
            if args.cancel and tl.of("tool_call_cancellation"):
                await tl.add("skip_response_because_cancelled")
                return
            kw = dict(id=fc_id, name=name, response={"temperature": "18度", "sky": "晴れ"})
            if args.scheduling != "none":
                kw["scheduling"] = args.scheduling.upper()
            await tl.add("send_tool_response", scheduling=kw.get("scheduling"))
            await session.send_tool_response(function_responses=[types.FunctionResponse(**kw)])

        async def on_message(msg: types.LiveServerMessage) -> None:
            if msg.tool_call:
                for fc in msg.tool_call.function_calls or []:
                    tool_pending[fc.id] = asyncio.create_task(respond(fc.id, fc.name))

        rx = asyncio.create_task(receiver(session, tl, on_message))
        await send_pcm(session, say_pcm("東京の今日の天気を調べて、教えてください。"), tl=tl, label="user")
        # 待っている間も、マイクの無音を送り続ける(実機の状態に近づける)
        idle = asyncio.create_task(send_pcm(session, silence(40_000), tl=tl, label="idle_silence"))

        call = await tl.wait_for(lambda e: e["kind"] == "tool_call", timeout=30)
        if not call:
            await tl.add("result", tool_called=False)
        elif args.cancel:
            await asyncio.sleep(1.5)
            await send_pcm(session, say_pcm("あ、やっぱりやめてください。"), tl=tl, label="user_cancel")
        # tool response の後の応答を待つ
        resp = await tl.wait_for(lambda e: e["kind"] == "send_tool_response", timeout=args.delay + 15)
        await tl.wait_for(lambda e: e["kind"] == "turn_complete" and (not resp or e["t"] > resp["t"]), timeout=25)
        await asyncio.sleep(2.0)
        idle.cancel()
        rx.cancel()
        for t in tool_pending.values():
            t.cancel()

    # ---- 分析 ----
    print("\n==== 分析 ====")
    call = tl.first("tool_call")
    resp = tl.first("send_tool_response")
    if call and resp:
        during = [e for e in tl.of("audio") if call["t"] < e["t"] < resp["t"]]
        before = [e for e in tl.of("audio") if e["t"] < call["t"]]
        after = [e for e in tl.of("audio") if e["t"] > resp["t"]]
        print(f"tool_call: {call['t']} ms / tool response 送信: {resp['t']} ms")
        print(f"tool_call より前の音声チャンク: {len(before)}(『調べます』の一言があれば >0)")
        print(f"**ツール実行中(tool_call〜response)の音声チャンク: {len(during)}** (>0 なら、実行中にモデルが話す)")
        print(f"tool response の後の音声チャンク: {len(after)}")
        if after:
            print(f"tool response → 最初の音声: {after[0]['t'] - resp['t']} ms")
    print("tool_call_cancellation:", tl.of("tool_call_cancellation"))
    print("turn_complete の数:", len(tl.of("turn_complete")))
    summarize_transcripts(tl)
    tl.save()


asyncio.run(main())
