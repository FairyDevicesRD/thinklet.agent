"""公開前の確認: 資格情報・内部情報が、追跡されているファイルに混入していないこと。"""

import re
import subprocess
from pathlib import Path

ROOT = Path(
    subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=Path(__file__).resolve().parent,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
)  # リポジトリのルート(モノレポ全体を検査する)
SKIP = {"uv.lock"}
EXAMPLE_IPS = {"192.168.1.10", "10.0.0.5"}  # 設定例・テストの値として、書いてよい
PATTERNS = {
    "個人のパス": re.compile(r"/Users/(?!YOUR_NAME\b|\.\.\.)[A-Za-z0-9._-]+"),
    "LAN の IP": re.compile(
        r"\b(192\.168|10\.\d{1,3}|172\.(1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"
    ),
    "Bearer トークン": re.compile(r"Bearer\s+(?!<token>|\$|\{)[A-Za-z0-9_\-]{20,}"),
    "秘密鍵": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "API キー(Google)": re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
}


def tracked_text_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\n")
    files = []
    for name in filter(None, out):
        p = ROOT / name
        if p.name in SKIP or not p.is_file():
            continue
        try:
            p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue  # バイナリ(音声のアセットなど)
        files.append(p)
    return files


def test_no_credentials_or_personal_paths_in_tracked_files():
    found = []
    for p in tracked_text_files():
        text = p.read_text(encoding="utf-8")
        for label, pat in PATTERNS.items():
            for m in pat.finditer(text):
                if m.group(0) in EXAMPLE_IPS:
                    continue
                found.append(f"{p.relative_to(ROOT)}: {label}: {m.group(0)[:40]}")
    assert not found, "\n".join(found)


def test_local_config_files_are_not_tracked():
    out = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split("\n")
    forbidden = {
        "server/config/devices.yaml",
        "server/.env",
        "thinklet/local.properties",
        "thinklet/agent_config.json",
        "esp32/sdkconfig.defaults.local",
        "CLAUDE.local.md",
    }
    assert not forbidden & set(out)
    assert not [
        n for n in out if n.startswith((".claude/", "internal/")) or n.endswith("CLAUDE.local.md")
    ]
