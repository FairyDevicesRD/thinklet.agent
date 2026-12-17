"""Gemini Live の検証コードの共通部品。

- API キーの読み込み(環境変数 または このフォルダの .env)
- 日本語の音声サンプルの生成(macOS の say + afconvert。キャッシュする)
- Live API のメッセージを時刻つきのイベントに変換して記録する Timeline
- 受信ループ、実時間ペースでの音声送信
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import time
import wave
from pathlib import Path
from typing import Any, Callable

from google import genai
from google.genai import types

ROOT = Path(__file__).parent
AUDIO_DIR = ROOT / "audio"
RESULTS_DIR = ROOT / "results"
DEFAULT_MODEL = os.environ.get("SPIKE_MODEL", "gemini-3.8-live")

OUT_RATE = 24000  # Live API の出力音声(PCM16 LE mono)


# --------------------------------------------------------------------------
# キー
# --------------------------------------------------------------------------
def _env_file() -> dict[str, str]:
    out: dict[str, str] = {}
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            if v.strip():
                out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def setting(name: str, default: str | None = None) -> str | None:
    """環境変数 → .env の順に探す。"""
    return os.environ.get(name) or _env_file().get(name) or default


def auth_mode() -> str:
    """'vertex'(ADC。Google Cloud のプロジェクトを使う)か 'apikey'。"""
    forced = setting("SPIKE_AUTH")
    if forced in ("vertex", "apikey"):
        return forced
    if setting("GOOGLE_CLOUD_PROJECT"):
        return "vertex"
    return "apikey"


def make_client() -> genai.Client:
    """認証は ADC(Application Default Credentials)が既定。

    ADC: `gcloud auth application-default login` で作られる資格情報、または
    GOOGLE_APPLICATION_CREDENTIALS のサービスアカウント。API キーは保存・表示しない。
    """
    if auth_mode() == "vertex":
        project = setting("GOOGLE_CLOUD_PROJECT")
        location = setting("GOOGLE_CLOUD_LOCATION", "us-central1")
        print(f"[auth] Vertex AI(ADC)project={project} location={location}")
        return genai.Client(vertexai=True, project=project, location=location)
    key = setting("GEMINI_API_KEY") or setting("GOOGLE_API_KEY")
    if not key:
        raise SystemExit(
            "認証情報がありません。ADC を使うなら GOOGLE_CLOUD_PROJECT(と GOOGLE_CLOUD_LOCATION)を、"
            f"API キーを使うなら GEMINI_API_KEY を、環境変数か {ROOT / '.env'} に設定してください。")
    print("[auth] Gemini Developer API(API キー)")
    return genai.Client(api_key=key)


# --------------------------------------------------------------------------
# 音声サンプル(macOS の say)
# --------------------------------------------------------------------------
def say_pcm(text: str, rate: int = 16000, voice: str = "Kyoko") -> bytes:
    """日本語テキスト → PCM16 LE mono のバイト列(キャッシュあり)。"""
    AUDIO_DIR.mkdir(exist_ok=True)
    key = hashlib.sha1(f"{voice}|{rate}|{text}".encode()).hexdigest()[:16]
    wav_path = AUDIO_DIR / f"{key}.wav"
    if not wav_path.exists():
        aiff = AUDIO_DIR / f"{key}.aiff"
        subprocess.run(["say", "-v", voice, "-o", str(aiff), text], check=True)
        subprocess.run(
            ["afconvert", "-f", "WAVE", "-d", f"LEI16@{rate}", "-c", "1", str(aiff), str(wav_path)],
            check=True,
        )
        aiff.unlink(missing_ok=True)
    with wave.open(str(wav_path), "rb") as w:
        assert w.getnchannels() == 1 and w.getsampwidth() == 2 and w.getframerate() == rate, (
            w.getnchannels(), w.getsampwidth(), w.getframerate())
        return w.readframes(w.getnframes())


def silence(ms: int, rate: int = 16000) -> bytes:
    return b"\x00\x00" * (rate * ms // 1000)


def save_wav(path: Path, pcm: bytes, rate: int = OUT_RATE) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


# --------------------------------------------------------------------------
# イベントの記録
# --------------------------------------------------------------------------
class Timeline:
    """受信メッセージと自分の操作を、時刻つきで記録する。"""

    def __init__(self, name: str, quiet_audio: bool = True):
        self.name = name
        self.t0 = time.monotonic()
        self.events: list[dict[str, Any]] = []
        self.audio_out = bytearray()
        self.quiet_audio = quiet_audio
        self._audio_run = 0
        self._cond = asyncio.Condition()

    def now_ms(self) -> int:
        return int((time.monotonic() - self.t0) * 1000)

    async def add(self, kind: str, **info: Any) -> dict[str, Any]:
        ev = {"t": self.now_ms(), "kind": kind, **info}
        self.events.append(ev)
        # 音声チャンクは連続するので、最初の1個だけ表示する
        if kind == "audio":
            self._audio_run += 1
            if self._audio_run == 1 or not self.quiet_audio:
                print(f"[{ev['t']:>7} ms] audio ... (以降の連続チャンクは省略)")
        else:
            if self._audio_run > 1:
                print(f"[{ev['t']:>7} ms] (audio チャンク計 {self._audio_run} 個)")
            self._audio_run = 0
            detail = {k: v for k, v in info.items()}
            print(f"[{ev['t']:>7} ms] {kind} {json.dumps(detail, ensure_ascii=False) if detail else ''}")
        async with self._cond:
            self._cond.notify_all()
        return ev

    async def wait_for(self, pred: Callable[[dict[str, Any]], bool], timeout: float, since: int = 0) -> dict[str, Any] | None:
        """条件に合うイベントを待つ(すでに記録済みのものも対象)。"""
        deadline = time.monotonic() + timeout
        async with self._cond:
            while True:
                for ev in self.events[since:]:
                    if pred(ev):
                        return ev
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                try:
                    await asyncio.wait_for(self._cond.wait(), timeout=remaining)
                except asyncio.TimeoutError:
                    return None

    def of(self, *kinds: str) -> list[dict[str, Any]]:
        return [e for e in self.events if e["kind"] in kinds]

    def first(self, kind: str, after: int = -1) -> dict[str, Any] | None:
        for e in self.events:
            if e["kind"] == kind and e["t"] > after:
                return e
        return None

    def save(self) -> Path:
        RESULTS_DIR.mkdir(exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        path = RESULTS_DIR / f"{self.name}-{stamp}.jsonl"
        with path.open("w") as f:
            for e in self.events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        if self.audio_out:
            save_wav(RESULTS_DIR / f"{self.name}-{stamp}.wav", bytes(self.audio_out))
        print(f"\n記録: {path}")
        return path


async def log_message(tl: Timeline, msg: types.LiveServerMessage) -> None:
    """LiveServerMessage → Timeline のイベント。"""
    if msg.setup_complete is not None:
        await tl.add("setup_complete")
    sc = msg.server_content
    if sc is not None:
        if sc.model_turn is not None:
            for part in sc.model_turn.parts or []:
                if part.inline_data is not None and part.inline_data.data:
                    tl.audio_out.extend(part.inline_data.data)
                    await tl.add("audio", bytes=len(part.inline_data.data))
                if part.text:
                    await tl.add("model_text", text=part.text)
        if sc.interim_input_transcription is not None:
            await tl.add("in_tr_interim", text=sc.interim_input_transcription.text,
                         finished=sc.interim_input_transcription.finished)
        if sc.input_transcription is not None:
            await tl.add("in_tr", text=sc.input_transcription.text, finished=sc.input_transcription.finished)
        if sc.output_transcription is not None:
            await tl.add("out_tr", text=sc.output_transcription.text, finished=sc.output_transcription.finished)
        if sc.interrupted:
            await tl.add("interrupted")
        if sc.generation_complete:
            await tl.add("generation_complete")
        if sc.waiting_for_input:
            await tl.add("waiting_for_input")
        if sc.turn_complete:
            await tl.add(
                "turn_complete",
                reason=str(sc.turn_complete_reason) if sc.turn_complete_reason else None,
                interaction_status=str(sc.interaction_status) if sc.interaction_status else None,
            )
        elif sc.interaction_status:
            await tl.add("interaction_status", status=str(sc.interaction_status))
    if msg.tool_call is not None:
        for fc in msg.tool_call.function_calls or []:
            await tl.add("tool_call", id=fc.id, name=fc.name, args=dict(fc.args or {}))
    if msg.tool_call_cancellation is not None:
        await tl.add("tool_call_cancellation", ids=list(msg.tool_call_cancellation.ids or []))
    if msg.go_away is not None:
        await tl.add("go_away", time_left=str(msg.go_away.time_left))
    if msg.session_resumption_update is not None:
        u = msg.session_resumption_update
        await tl.add("resumption_update", resumable=u.resumable,
                     handle_tail=(u.new_handle or "")[-8:],
                     last_consumed=u.last_consumed_client_message_index)
    if msg.voice_activity is not None:
        await tl.add("voice_activity", type=str(msg.voice_activity.voice_activity_type),
                     audio_offset=msg.voice_activity.audio_offset)
    if msg.voice_activity_detection_signal is not None:
        await tl.add("vad_signal", type=str(msg.voice_activity_detection_signal.vad_signal_type))
    if msg.usage_metadata is not None:
        await tl.add("usage", total=msg.usage_metadata.total_token_count)


async def receiver(session: Any, tl: Timeline,
                   on_message: Callable[[types.LiveServerMessage], Any] | None = None) -> None:
    """受信ループ。SDK の receive() は1ターンで終わるので、繰り返し呼ぶ。"""
    try:
        while True:
            got_any = False
            async for msg in session.receive():
                got_any = True
                await log_message(tl, msg)
                if on_message is not None:
                    r = on_message(msg)
                    if asyncio.iscoroutine(r):
                        await r
            if not got_any:
                await asyncio.sleep(0.05)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # 接続のクローズなど
        await tl.add("receiver_error", type=type(e).__name__, error=str(e)[:300])


# --------------------------------------------------------------------------
# 送信
# --------------------------------------------------------------------------
async def send_pcm(session: Any, pcm: bytes, rate: int = 16000, chunk_ms: int = 40,
                   realtime: bool = True, tl: Timeline | None = None, label: str = "") -> None:
    """PCM を実時間のペースで送る。"""
    step = rate * chunk_ms // 1000 * 2
    if tl:
        await tl.add("send_audio_start", label=label, ms=len(pcm) * 1000 // (rate * 2), rate=rate)
    for i in range(0, len(pcm), step):
        await session.send_realtime_input(
            audio=types.Blob(data=pcm[i:i + step], mime_type=f"audio/pcm;rate={rate}"))
        if realtime:
            await asyncio.sleep(chunk_ms / 1000)
    if tl:
        await tl.add("send_audio_end", label=label)


def default_config(system: str | None = None, **kw: Any) -> types.LiveConnectConfig:
    base: dict[str, Any] = dict(
        response_modalities=["AUDIO"],
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
    )
    if system:
        base["system_instruction"] = system
    base.update(kw)
    return types.LiveConnectConfig(**base)


def summarize_transcripts(tl: Timeline) -> None:
    """文字起こしが、累積か差分か、finished が付くかを調べる。"""
    for kind, label in (("in_tr", "入力(ユーザー)"), ("out_tr", "出力(エージェント)")):
        evs = tl.of(kind)
        print(f"\n--- {label}の文字起こし: {len(evs)} 件")
        if not evs:
            continue
        texts = [e["text"] or "" for e in evs]
        cumulative = all(texts[i + 1].startswith(texts[i]) for i in range(len(texts) - 1)) and len(texts) > 1
        print("  断片(先頭5件):", texts[:5])
        print("  累積(次の断片が前の断片で始まる)か:", cumulative)
        print("  finished の値:", sorted({str(e.get('finished')) for e in evs}))
        print("  連結した全文:", "".join(texts))


# --------------------------------------------------------------------------
# 実機のマイクに近い、連続した上り音声(低いノイズ + 発話を混ぜる)
# --------------------------------------------------------------------------
class MicStream:
    """1本の連続ストリームを実時間で送る。発話は say() でキューに積み、ノイズに足し込む。

    完全なゼロの無音を送り続けたり、2つの送信を同時に走らせたりすると、実機と違う状態になるため。
    """

    def __init__(self, session: Any, rate: int = 16000, chunk_ms: int = 40, noise: int = 20,
                 tl: Timeline | None = None):
        import array
        import random
        self._array, self._random = array, random
        self.session, self.rate, self.chunk_ms, self.noise, self.tl = session, rate, chunk_ms, noise, tl
        self.queue = bytearray()
        self.paused = False
        self.task: asyncio.Task | None = None

    def start(self) -> None:
        self.task = asyncio.create_task(self._run())

    def stop(self) -> None:
        if self.task:
            self.task.cancel()

    def say(self, pcm: bytes, label: str = "") -> None:
        self.queue.extend(pcm)
        if self.tl:
            asyncio.ensure_future(self.tl.add("mic_say", label=label, ms=len(pcm) * 1000 // (self.rate * 2)))

    @property
    def speaking(self) -> bool:
        return len(self.queue) > 0

    async def _run(self) -> None:
        step = self.rate * self.chunk_ms // 1000
        nxt = time.monotonic()
        try:
            while True:
                nxt += self.chunk_ms / 1000
                if not self.paused:
                    n = step * 2
                    seg = bytes(self.queue[:n])
                    del self.queue[:n]
                    noise = self._array.array("h", (self._random.randint(-self.noise, self.noise) for _ in range(step)))
                    if seg:
                        sp = self._array.array("h")
                        sp.frombytes(seg + b"\x00" * (n - len(seg)))
                        for i in range(step):
                            v = noise[i] + sp[i]
                            noise[i] = max(-32768, min(32767, v))
                    await self.session.send_realtime_input(
                        audio=types.Blob(data=noise.tobytes(), mime_type=f"audio/pcm;rate={self.rate}"))
                delay = nxt - time.monotonic()
                if delay > 0:
                    await asyncio.sleep(delay)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            if self.tl:
                await self.tl.add("mic_error", type=type(e).__name__, error=str(e)[:200])
