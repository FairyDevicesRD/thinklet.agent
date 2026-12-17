"""API キーなしでできる確認: 構文、音声生成、メッセージ→イベント変換のロジック。"""

import asyncio

from google.genai import types

from common import Timeline, log_message, say_pcm, summarize_transcripts


async def main() -> None:
    # 1. 日本語の音声サンプル(16k / 24k)
    a16 = say_pcm("こんにちは。テストです。", 16000)
    a24 = say_pcm("こんにちは。テストです。", 24000)
    print(f"say → PCM: 16k={len(a16)} bytes ({len(a16)*1000//32000} ms), 24k={len(a24)} bytes ({len(a24)*1000//48000} ms)")
    assert len(a16) > 16000 and len(a24) > 24000

    # 2. メッセージ → イベント変換
    tl = Timeline("selftest", quiet_audio=True)
    S = types.LiveServerContent
    msgs = [
        types.LiveServerMessage(setup_complete=types.LiveServerSetupComplete()),
        types.LiveServerMessage(server_content=S(input_transcription=types.Transcription(text="音量を", finished=False))),
        types.LiveServerMessage(server_content=S(input_transcription=types.Transcription(text="音量を下げて", finished=True))),
        types.LiveServerMessage(server_content=S(model_turn=types.Content(role="model", parts=[
            types.Part(inline_data=types.Blob(data=b"\x00\x01" * 100, mime_type="audio/pcm;rate=24000"))]))),
        types.LiveServerMessage(server_content=S(output_transcription=types.Transcription(text="はい", finished=False))),
        types.LiveServerMessage(server_content=S(output_transcription=types.Transcription(text="はい、下げます", finished=True))),
        types.LiveServerMessage(tool_call=types.LiveServerToolCall(function_calls=[
            types.FunctionCall(id="c1", name="set_volume", args={"level": 30})])),
        types.LiveServerMessage(tool_call_cancellation=types.LiveServerToolCallCancellation(ids=["c1"])),
        types.LiveServerMessage(go_away=types.LiveServerGoAway(time_left="30s")),
        types.LiveServerMessage(session_resumption_update=types.LiveServerSessionResumptionUpdate(
            new_handle="handle-abcdef12345678", resumable=True)),
        types.LiveServerMessage(voice_activity=types.VoiceActivity(
            voice_activity_type=types.VoiceActivityType.ACTIVITY_END, audio_offset="1.2s")),
        types.LiveServerMessage(server_content=S(generation_complete=True)),
        types.LiveServerMessage(server_content=S(turn_complete=True,
                                                 interaction_status=types.InteractionStatus.IDLE)),
    ]
    for m in msgs:
        await log_message(tl, m)
    kinds = [e["kind"] for e in tl.events]
    print("\nイベント:", kinds)
    expected = ["setup_complete", "in_tr", "in_tr", "audio", "out_tr", "out_tr", "tool_call",
                "tool_call_cancellation", "go_away", "resumption_update", "voice_activity",
                "generation_complete", "turn_complete"]
    assert kinds == expected, (kinds, expected)
    assert len(tl.audio_out) == 200
    summarize_transcripts(tl)
    print("\nselftest OK")


asyncio.run(main())
