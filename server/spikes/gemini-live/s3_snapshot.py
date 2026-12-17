"""S3: スナップショットの渡し方と順序。

状況: ストリームのフレーム(古い画像 OLD: 緑の三角形)が1fpsで流れている。
ユーザーが「いま撮って、何が写っているか教えて」と言うと、モデルが take_snapshot を呼ぶ。
クライアントは新しい画像 NEW(赤い円)を渡してから tool response を返す。
モデルの答えが「赤い円」なら、スナップショットが反映されている。「緑の三角形」なら、古いフレームを見ている。

確認すること(スナップショット。protocol/01-protocol.md §5.3):
- mode=stream_only: ストリームだけで「いま見えているものは?」に答えられるか(基準)
- mode=realtime: 新画像を send_realtime_input(video=...) で送ってから tool response
- mode=client_content: 新画像を send_client_content(画像パート)で送ってから tool response
- --gap-ms: 画像を送ってから tool response を返すまでの間隔(0 だと順序が逆転しうるか)

使い方の例:
  python s3_snapshot.py --mode stream_only
  python s3_snapshot.py --mode realtime
  python s3_snapshot.py --mode realtime --gap-ms 0
  python s3_snapshot.py --mode client_content
"""

import argparse
import asyncio
import io

from google.genai import types
from PIL import Image, ImageDraw, ImageFont

from common import (DEFAULT_MODEL, Timeline, default_config, make_client, receiver, say_pcm, send_pcm, silence,
                    summarize_transcripts)

SYSTEM = ("あなたは目の見える音声アシスタントです。ユーザーに「撮って」と頼まれたら、take_snapshot を呼びます。"
          "画像の内容は、色と形を一文で答えます。")


def make_image(kind: str) -> bytes:
    img = Image.new("RGB", (640, 480), "white")
    d = ImageDraw.Draw(img)
    if kind == "OLD":
        d.polygon([(320, 80), (140, 400), (500, 400)], fill=(0, 160, 0))  # 緑の三角形
    else:
        d.ellipse([160, 90, 480, 410], fill=(220, 0, 0))  # 赤い円
    try:
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 64)
    except Exception:
        font = ImageFont.load_default()
    d.text((20, 10), kind, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    return buf.getvalue()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--mode", choices=["stream_only", "realtime", "client_content", "tool_parts"], default="realtime")
    ap.add_argument("--gap-ms", type=int, default=300)
    ap.add_argument("--stop-stream", action="store_true",
                    help="tool_call を受けたらストリーム(古い画像)を止める。新しい画像だけが最新になる状態を作る")
    ap.add_argument("--stream-new-after", action="store_true",
                    help="スナップショットを送った後は、ストリームのフレームも新しい画像にする(実機に近い)")
    args = ap.parse_args()
    ctl = {"video": None, "current": None}

    old, new = make_image("OLD"), make_image("NEW")
    decl = {"name": "take_snapshot", "description": "カメラで、いまの様子を1枚撮影する。撮影した画像はこのあと見える。",
            "parameters": {"type": "object", "properties": {}}}
    tools = [types.Tool(function_declarations=[decl])] if args.mode != "stream_only" else None
    cfg_kw = {"tools": tools} if tools else {}
    config = default_config(SYSTEM, **cfg_kw)

    tl = Timeline(f"s3_snapshot_{args.mode}_gap{args.gap_ms}{'_stopstream' if args.stop_stream else ''}{'_newafter' if args.stream_new_after else ''}")
    client = make_client()
    await tl.add("connect", model=args.model, mode=args.mode, gap_ms=args.gap_ms)

    async with client.aio.live.connect(model=args.model, config=config) as session:
        async def on_message(msg: types.LiveServerMessage) -> None:
            if not msg.tool_call:
                return
            for fc in msg.tool_call.function_calls or []:
                if args.stop_stream and ctl["video"]:
                    ctl["video"].cancel()
                    await tl.add("stream_stopped")
                await asyncio.sleep(0.3)  # 実機の撮影時間を模擬
                if args.mode == "realtime":
                    await tl.add("send_snapshot", via="realtime_input(video)")
                    await session.send_realtime_input(video=types.Blob(data=new, mime_type="image/jpeg"))
                elif args.mode == "client_content":
                    await tl.add("send_snapshot", via="client_content(inline_data)")
                    await session.send_client_content(
                        turns=types.Content(role="user", parts=[
                            types.Part(inline_data=types.Blob(data=new, mime_type="image/jpeg")),
                            types.Part(text="これは、いま撮影した写真です。")]),
                        turn_complete=False)
                if args.stream_new_after:
                    ctl["current"] = new
                await asyncio.sleep(args.gap_ms / 1000)
                await tl.add("send_tool_response", with_image=(args.mode == "tool_parts"))
                kw = {}
                if args.mode == "tool_parts":
                    kw["parts"] = [types.FunctionResponsePart(
                        inline_data=types.FunctionResponseBlob(mime_type="image/jpeg", data=new, display_name="snapshot.jpg"))]
                await session.send_tool_response(function_responses=[types.FunctionResponse(
                    id=fc.id, name=fc.name, response={"result": "撮影しました。画像を添付します。"}, **kw)])

        rx = asyncio.create_task(receiver(session, tl, on_message))

        ctl["current"] = old

        async def stream_old() -> None:
            while True:
                await session.send_realtime_input(video=types.Blob(data=ctl["current"], mime_type="image/jpeg"))
                await asyncio.sleep(1.0)

        video = asyncio.create_task(stream_old())
        ctl["video"] = video
        await asyncio.sleep(2.0)  # ストリームのフレームが先に届くようにする
        q = ("いま見えているものを、色と形で答えてください。" if args.mode == "stream_only"
             else "いま、写真を撮って、何が写っているか教えてください。")
        await send_pcm(session, say_pcm(q), tl=tl, label="user")
        idle = asyncio.create_task(send_pcm(session, silence(40_000), tl=tl, label="idle_silence"))
        await tl.wait_for(lambda e: e["kind"] == "turn_complete", timeout=40)
        if args.mode != "stream_only":
            # tool response の後の応答の turn_complete も待つ
            resp = tl.first("send_tool_response")
            if resp:
                await tl.wait_for(lambda e: e["kind"] == "turn_complete" and e["t"] > resp["t"], timeout=30)
        await asyncio.sleep(1.5)
        video.cancel()
        idle.cancel()
        rx.cancel()

    # ---- 分析 ----
    print("\n==== 分析 ====")
    out = "".join((e["text"] or "") for e in tl.of("out_tr"))
    print("エージェントの発話:", out)
    saw_new = any(w in out for w in ("赤", "円", "丸", "NEW", "レッド"))
    saw_old = any(w in out for w in ("緑", "三角", "OLD", "グリーン"))
    print(f"新しい画像(赤い円)に言及: {saw_new} / 古い画像(緑の三角形)に言及: {saw_old}")
    print("tool_call:", tl.first("tool_call") is not None)
    summarize_transcripts(tl)
    tl.save()


asyncio.run(main())
