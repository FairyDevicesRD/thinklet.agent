"""LiveConnectConfig の組み立て。"""

from __future__ import annotations

from typing import Any

from google.genai import types

from thinklet_agent_server.protocol.messages import ToolDecl
from thinklet_agent_server.remote.meta_tools import META_TOOL_DECLARATIONS, REMOTE_RULES

COMMON_RULES = """\
- 日本語で、短く、作業の邪魔にならない口調で話す。
- 明るく、はきはきと、親しみのある丁寧語で話す。
- 端末操作の依頼にはツールを呼び、実行後に結果を一言で伝える。
- 映像について聞かれたら、見えている範囲だけを根拠に答え、見えないものは推測しないと伝える。
- ツールが失敗したら、失敗したことを正直に伝える。
- 「（ボタンで中断しました）」という入力は、ユーザーがボタンで話を止めた合図。
  音声を出さず、何も応答しない。"""


STATUS_RULE = """\
- 端末の状態(電池残量、音量、充電中か、接続など)を聞かれたら、推測や記憶で答えず、
  必ず状態を取得するツール({tool})を呼び、返ってきた値で答える。"""
STATUS_TOOL_NAMES = ("get_device_status",)

# 音量のツール。Gemini は、段階のツール(volume_up / volume_down)を、1回の依頼で何度も連打して、
# 応答に8秒以上かかった(実機の通しで確認)
VOLUME_TOOL_NAMES = ("set_volume", "volume_up", "volume_down")
VOLUME_RULE = """\
- 音量を、最大・最小・半分・〇〇パーセントのような絶対的な値で頼まれたら、
  set_volume を1回だけ呼ぶ。
- volume_up / volume_down は、「少し上げて」「ちょっと下げて」のような1段階の依頼のときだけ、
  1回呼ぶ。
- 同じツールを、1回の依頼で、続けて何度も呼ばない。呼んだら、結果を、ユーザーに一言で伝える。
- **デバイスの名前が言われていない依頼は、このデバイス自身のツール**(set_volume / volume_up /
  volume_down)を呼ぶ。call_device_tool は、ほかのデバイスの名前(アトム、シンクレットなど)が
  言われたときだけ使う(そのときも、set_volume を1回、1段階なら volume_up / volume_down を1回)。"""

SNAPSHOT_RULE = """\
- 「写真を撮って」「撮って」「いま何が写っている」のように、今この瞬間の様子を求められたら、
  まず take_snapshot を呼び、返ってきた画像を根拠に答える。
  連続して届く映像は、少し前の様子かもしれないので、最新の確認には take_snapshot を使う。"""

PHOTO_RULE = """\
- 「写真を保存して」「記録のために撮って」「撮影して」のように、写真を残すことが目的の依頼は、
  take_photo を呼ぶ(写真はサーバーに保存される。画像は見えない)。呼んだら、保存したと一言で伝える。
  「いま何が写っている」のように、見て答えることが目的のときは、take_snapshot を使う。"""


def describe_peers(peers: list[dict[str, Any]]) -> str:
    """会話の開始時点の、同じグループのデバイス。list_devices を呼ぶ往復を省くために、先に渡す。"""
    lines = []
    for p in peers:
        if not p.get("online"):
            continue
        tools = ", ".join(
            f"{t['name']}({', '.join((t.get('parameters') or {}).get('properties', {}))})"
            for t in p["tools"]
        )
        aliases = f"(別名: {'、'.join(p['aliases'])})" if p.get("aliases") else ""
        lines.append(f"  - {p['device']}{aliases}: {tools or 'ツールなし'}")
    if not lines:
        return ""
    return (
        "- 会話の開始時に、同じグループで接続しているデバイスは次のとおり"
        "(接続の状態は、あとで変わることがある)。\n"
        + "\n".join(lines)
        + "\n  ここにあるデバイスのツールは、list_devices を呼ばずに、"
        "call_device_tool を直接呼んでよい。"
        "ここにないデバイスや、状態が分からないときだけ、list_devices で確認する。"
    )


def build_system_instruction(
    persona: str,
    tools: list[ToolDecl] | None = None,
    remote: bool = False,
    peers: list[dict[str, Any]] | None = None,
) -> str:
    rules = COMMON_RULES
    names = {t.name for t in tools or []}
    if "take_snapshot" in names:
        rules += "\n" + SNAPSHOT_RULE
    if "take_photo" in names:
        rules += "\n" + PHOTO_RULE
    if remote or names & set(VOLUME_TOOL_NAMES):
        rules += "\n" + VOLUME_RULE
    for status_tool in STATUS_TOOL_NAMES:
        if status_tool in names:
            rules += "\n" + STATUS_RULE.format(tool=status_tool)
    if remote:
        rules += "\n" + REMOTE_RULES
        if peers:
            peer_text = describe_peers(peers)
            if peer_text:
                rules += "\n" + peer_text
    return "\n\n".join(p for p in (persona.strip(), "共通のルール:\n" + rules) if p)


def tool_declarations(tools: list[ToolDecl]) -> list[dict[str, Any]]:
    out = []
    for t in tools:
        decl: dict[str, Any] = {"name": t.name, "description": t.description}
        if t.parameters:
            decl["parameters"] = t.parameters
        out.append(decl)
    return out


def speech_config(voice: str) -> types.SpeechConfig:
    return types.SpeechConfig(
        voice_config=types.VoiceConfig(
            prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=voice)
        )
    )


def build_live_config(
    persona: str,
    tools: list[ToolDecl],
    resumption_handle: str | None = None,
    remote: bool = False,
    peers: list[dict[str, Any]] | None = None,
    voice: str | None = None,
) -> types.LiveConnectConfig:
    """音声のみの応答、入出力の文字起こし、コンテキスト圧縮とセッション再開(必須)。"""
    cfg: dict[str, Any] = dict(
        response_modalities=["AUDIO"],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        system_instruction=build_system_instruction(persona, tools, remote, peers),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        ),
        session_resumption=types.SessionResumptionConfig(handle=resumption_handle),
    )
    if voice:  # 声の指定(未設定なら、モデルの既定の声)
        cfg["speech_config"] = speech_config(voice)
    decls = tool_declarations(tools) + (META_TOOL_DECLARATIONS if remote else [])
    if decls:
        cfg["tools"] = [types.Tool(function_declarations=decls)]
    return types.LiveConnectConfig(**cfg)
