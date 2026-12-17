"""環境変数と設定。資格情報は扱わない(認証は ADC)。"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# プロトコルが決める値(protocol/01-protocol.md)。サーバー側の既定として hello.ack に載せる。
PROTOCOL_VERSION = "1"
TOOL_TIMEOUT_MS = 15_000
CONVERSATION_IDLE_TIMEOUT_MS = 120_000
AUDIO_DOWN_SAMPLE_RATE = 24_000
SUPPORTED_UP_SAMPLE_RATES = (16_000, 24_000)
SUPPORTED_CODECS = ("pcm16", "opus")
SUPPORTED_FRAME_MS = (20, 40, 60)
CLOSE_AUTH_FAILED = 4001
CLOSE_UNSUPPORTED_VERSION = 4002
CLOSE_FATAL_ERROR = 1008  # fatal な error を送った後(モックと同じ。Policy Violation)
CLOSE_REPLACED = 4009


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = 8080
    devices_file: Path = ROOT / "config" / "devices.yaml"
    log_level: str = "INFO"
    tool_timeout_ms: int = TOOL_TIMEOUT_MS
    conversation_idle_timeout_ms: int = CONVERSATION_IDLE_TIMEOUT_MS
    google_cloud_project: str | None = None
    google_cloud_location: str = "us-central1"
    gemini_live_model: str = "gemini-3.8-live"
    gemini_live_voice: str | None = None  # Gemini の声(prebuilt の名前。未設定は、モデルの既定)
    photo_dir: Path = ROOT / "photos"  # image ツール(take_photo)の写真の保存先
    preview_token: str | None = None  # プレビューページの合言葉(16 文字以上。未設定なら無効)
    audit_log_args: bool = False  # デバイス間操作の監査ログに、ツールの引数を出すか

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env
        devices_file = Path(e.get("DEVICES_FILE", "config/devices.yaml"))
        if not devices_file.is_absolute():
            devices_file = ROOT / devices_file
        photo_dir = Path(e.get("PHOTO_DIR", "photos"))
        if not photo_dir.is_absolute():
            photo_dir = ROOT / photo_dir
        return cls(
            host=e.get("SERVER_HOST", cls.host),
            port=int(e.get("SERVER_PORT", cls.port)),
            devices_file=devices_file,
            log_level=e.get("LOG_LEVEL", cls.log_level),
            tool_timeout_ms=int(e.get("TOOL_TIMEOUT_MS", cls.tool_timeout_ms)),
            conversation_idle_timeout_ms=int(
                e.get("CONVERSATION_IDLE_TIMEOUT_MS", cls.conversation_idle_timeout_ms)
            ),
            google_cloud_project=e.get("GOOGLE_CLOUD_PROJECT") or None,
            google_cloud_location=e.get("GOOGLE_CLOUD_LOCATION", cls.google_cloud_location),
            gemini_live_model=e.get("GEMINI_LIVE_MODEL", cls.gemini_live_model),
            gemini_live_voice=e.get("GEMINI_LIVE_VOICE") or None,
            photo_dir=photo_dir,
            preview_token=e.get("PREVIEW_TOKEN") or None,
            audit_log_args=e.get("AUDIT_LOG_ARGS", "").lower() in ("1", "true", "yes"),
        )


def load_dotenv(path: Path | None = None) -> None:
    """`.env` があれば読む。すでにある環境変数は上書きしない。"""
    p = path or ROOT / ".env"
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
