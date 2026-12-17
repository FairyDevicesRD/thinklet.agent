"""S4: 長い会話(音声+映像1fps)。圧縮とセッション再開。

確認すること(10 分を超える接続の再開):
- --compression off: 音声+映像で、約2分で切れるか(ドキュメントの記述の確認)。切れたときの終了の形(例外の種類、コード)
- --compression on: 圧縮(スライディングウィンドウ)を有効にすると、3分を超えても切れないか
- go_away(接続の終了予告)がいつ届くか。time_left はいくつか
- session_resumption_update の handle で、再接続しても会話が続くか(再接続後に前の話題を覚えているか)

使い方の例:
  python s4_long.py --minutes 4 --compression on      # 圧縮あり(これが本命)
  python s4_long.py --minutes 3 --compression off     # 圧縮なし(約2分で切れるはず)
"""

import argparse
import asyncio
import io
import time

from google.genai import types
from PIL import Image, ImageDraw

from common import (DEFAULT_MODEL, Timeline, default_config, make_client, receiver, say_pcm, send_pcm, silence,
                    summarize_transcripts)

SYSTEM = "あなたは音声アシスタントです。日本語で、一文で短く答えます。最初に、ユーザーの好きな果物を覚えてください。"


def frame(n: int) -> bytes:
    img = Image.new("RGB", (480, 360), (240, 240, 240))
    d = ImageDraw.Draw(img)
    d.rectangle([20 + (n * 7) % 300, 100, 100 + (n * 7) % 300, 180], fill=(30, 90, 200))
    d.text((20, 20), f"frame {n}", fill="black")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return buf.getvalue()


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--minutes", type=float, default=4.0)
    ap.add_argument("--compression", choices=["on", "off"], default="on")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--ask-every", type=int, default=45, help="質問の間隔(秒)")
    args = ap.parse_args()

    tl = Timeline(f"s4_long_comp-{args.compression}")
    client = make_client()
    handle: str | None = None
    reconnects = 0
    total_s = args.minutes * 60
    t_start = time.monotonic()

    def config() -> types.LiveConnectConfig:
        kw: dict = {"session_resumption": types.SessionResumptionConfig(handle=handle)}
        if args.compression == "on":
            kw["context_window_compression"] = types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow())
        return default_config(SYSTEM, **kw)

    questions = ["私は、りんごが好きです。覚えてください。", "こんにちは。調子はどうですか?",
                 "私の好きな果物は、何でしたか?", "ありがとう。今日はいい天気ですね。"]
    qi = 0

    while time.monotonic() - t_start < total_s:
        await tl.add("connect", attempt=reconnects, resumed=handle is not None,
                     elapsed_s=int(time.monotonic() - t_start))
        try:
            async with client.aio.live.connect(model=args.model, config=config()) as session:
                async def on_message(msg: types.LiveServerMessage) -> None:
                    nonlocal handle
                    u = msg.session_resumption_update
                    if u is not None and u.resumable and u.new_handle:
                        handle = u.new_handle

                rx = asyncio.create_task(receiver(session, tl, on_message))
                idle = asyncio.create_task(send_pcm(session, silence(int(total_s * 1000)), tl=None))
                video = None
                if not args.no_video:
                    async def stream() -> None:
                        n = 0
                        while True:
                            await session.send_realtime_input(
                                video=types.Blob(data=frame(n), mime_type="image/jpeg"))
                            n += 1
                            await asyncio.sleep(1.0)
                    video = asyncio.create_task(stream())
                last_q = 0.0
                while time.monotonic() - t_start < total_s and not rx.done():
                    if time.monotonic() - last_q >= args.ask_every:
                        idle.cancel()  # 質問を、無音の代わりに送る
                        await send_pcm(session, say_pcm(questions[qi % len(questions)]), tl=tl, label=f"q{qi}")
                        qi += 1
                        last_q = time.monotonic()
                        idle = asyncio.create_task(send_pcm(session, silence(60_000), tl=None))
                    await asyncio.sleep(1.0)
                for t in (idle, video, rx):
                    if t:
                        t.cancel()
            if time.monotonic() - t_start < total_s:
                await tl.add("session_ended_early", elapsed_s=int(time.monotonic() - t_start))
        except Exception as e:
            await tl.add("connection_error", type=type(e).__name__, error=str(e)[:300],
                         elapsed_s=int(time.monotonic() - t_start))
        if time.monotonic() - t_start >= total_s:
            break
        reconnects += 1
        if reconnects > 6:
            await tl.add("too_many_reconnects")
            break
        await asyncio.sleep(1.0)

    # ---- 分析 ----
    print("\n==== 分析 ====")
    print(f"実行時間: {int(time.monotonic() - t_start)} 秒 / 再接続: {reconnects} 回 / compression={args.compression}")
    print("go_away:", tl.of("go_away"))
    print("早期終了:", tl.of("session_ended_early", "connection_error", "receiver_error"))
    print("resumption_update の数:", len(tl.of("resumption_update")), "(resumable=True の数:",
          sum(1 for e in tl.of("resumption_update") if e.get("resumable")), ")")
    outs = "".join((e["text"] or "") for e in tl.of("out_tr"))
    print("エージェントの発話(全体):", outs[:600])
    print("『りんご』を覚えていたか(後半の質問の答え):", "りんご" in outs)
    tl.save()


asyncio.run(main())
