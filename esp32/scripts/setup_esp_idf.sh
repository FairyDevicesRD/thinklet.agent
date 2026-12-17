#!/usr/bin/env bash
#
# setup_esp_idf.sh — ESP-IDF を、プロジェクト配下にローカル展開する。
#
# Fairy Devices の別のファームウェア(非公開)の同名のスクリプトを参考にした。システムにグローバルにインストールせず、
# プロジェクト内の固定パスに置く(Claude Code などのツールから、同じパスで使えるようにするため)。
#
# インストール先(いずれも .gitignore 済み):
#   .esp-idf/         ESP-IDF のリポジトリ本体
#   .esp-idf-tools/   コンパイラ・デバッガ・Python 仮想環境などのツール群
#   idf_env.sh        アクティベート用のスクリプト(絶対パスを含むので、このスクリプトが生成する)
#
# 参考にしたスクリプトとの違い:
#   - **Python を 3.9〜3.13 から自動で選ぶ**。システムの python3 が 3.14 以上でも失敗しない
#     (ESP-IDF v5.5 の対応は 3.9〜3.13)。選んだ Python は、idf_env.sh でも、同じものが使われる
#   - バージョンを指定できる(--version、IDF_VERSION)。既定は v5.5.3
#   - --check で、現在の状態を確認できる(何もインストールしない)
#
# 使い方:
#   bash scripts/setup_esp_idf.sh                 # インストール(済みなら、何もしない)
#   bash scripts/setup_esp_idf.sh --version v6.0.1  # 別の版を入れる(--force と併用して入れ替える)
#   bash scripts/setup_esp_idf.sh --force         # 削除して、入れ直す
#   bash scripts/setup_esp_idf.sh --check         # 状態の確認のみ
#   scripts/idf.sh build                          # 以降は、ラッパーで idf.py を実行する
#
# ネットワーク: github.com、dl.espressif.com(および espressif のミラー)、pypi.org、files.pythonhosted.org。
#   ネットワークが制限された環境では実行できない。
# 容量: 数 GB(ESP-IDF 本体、サブモジュール、ツールチェーン)。時間: 数分〜十数分。

set -euo pipefail

IDF_VERSION="${IDF_VERSION:-v5.5.3}"
IDF_TARGETS="${IDF_TARGETS:-esp32s3}"   # AtomS3R は ESP32-S3。カンマ区切りで複数指定できる
FORCE=0
CHECK=0

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
IDF_PATH="${PROJECT_ROOT}/.esp-idf"
IDF_TOOLS_PATH="${PROJECT_ROOT}/.esp-idf-tools"
PYTHON_SHIM_DIR="${IDF_TOOLS_PATH}/python-shim"   # python / python3 を、選んだインタプリタに向ける
IDF_ENV_SH="${PROJECT_ROOT}/idf_env.sh"
SETUP_MARKER="${IDF_TOOLS_PATH}/.setup-complete"   # インストールが最後まで成功したときだけ作る(途中で失敗した状態と区別する)

PY_MIN_MINOR=9    # ESP-IDF v5.5 が対応する Python: 3.9〜3.13
PY_MAX_MINOR=13

log_info()  { printf "\033[1;34m[INFO]\033[0m  %s\n" "$*"; }
log_ok()    { printf "\033[1;32m[ OK ]\033[0m  %s\n" "$*"; }
log_warn()  { printf "\033[1;33m[WARN]\033[0m  %s\n" "$*"; }
log_error() { printf "\033[1;31m[ERR ]\033[0m  %s\n" "$*" >&2; }

usage() { sed -n '2,32p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; }

while [[ $# -gt 0 ]]; do
  case "$1" in
    --version) IDF_VERSION="${2:?--version にはタグ(例: v5.5.3)を指定してください}"; shift 2 ;;
    --force)   FORCE=1; shift ;;
    --check)   CHECK=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) log_error "未知の引数: $1"; usage; exit 1 ;;
  esac
done

# ------------------------------------------------------------------ #
# 証明書
# ------------------------------------------------------------------ #
# macOS の python.org 版 Python は、証明書(certifi)を導入していないと、ツールチェーンのダウンロードが
# CERTIFICATE_VERIFY_FAILED で失敗する。システムの証明書バンドルを使うようにする。
setup_ssl_certs() {
  [[ -n "${SSL_CERT_FILE:-}" ]] && return 0
  local f
  for f in /etc/ssl/cert.pem /etc/ssl/certs/ca-certificates.crt; do
    if [[ -f "$f" ]]; then export SSL_CERT_FILE="$f"; return 0; fi
  done
}

# ------------------------------------------------------------------ #
# Python の選択(3.9〜3.13)
# ------------------------------------------------------------------ #
python_ok() {
  # $1: インタプリタ。バージョンの範囲内で、venv / ssl / ctypes が使えること
  "$1" - "$PY_MIN_MINOR" "$PY_MAX_MINOR" <<'PYEOF' 2>/dev/null
import sys
lo, hi = int(sys.argv[1]), int(sys.argv[2])
v = sys.version_info
if v.major != 3 or not (lo <= v.minor <= hi):
    sys.exit(1)
import venv, ssl, ctypes  # noqa: F401
PYEOF
}

find_python() {
  local candidates=()
  [[ -n "${IDF_PYTHON:-}" ]] && candidates+=("$IDF_PYTHON")
  local v
  for v in 3.12 3.13 3.11 3.10 3.9; do
    candidates+=("$(command -v "python${v}" 2>/dev/null || true)")
  done
  # uv が管理する Python
  local d
  for d in "$HOME"/.local/share/uv/python/cpython-3.1[0-3]*/bin/python3 "$HOME"/.local/share/uv/python/cpython-3.9*/bin/python3; do
    [[ -x "$d" ]] && candidates+=("$d")
  done
  candidates+=("$(command -v python3 2>/dev/null || true)")
  local c
  for c in "${candidates[@]}"; do
    [[ -n "$c" && -x "$c" ]] || continue
    if python_ok "$c"; then
      # シンボリックリンクを解決して返す
      "$c" -c 'import sys, os; print(os.path.realpath(sys.executable))'
      return 0
    fi
  done
  return 1
}

make_python_shim() {
  # $1: 選んだ Python の実体。PATH の先頭に置くディレクトリに、python / python3 を作る
  mkdir -p "$PYTHON_SHIM_DIR"
  ln -sf "$1" "$PYTHON_SHIM_DIR/python3"
  ln -sf "$1" "$PYTHON_SHIM_DIR/python"
}

write_env_script() {
  cat > "$IDF_ENV_SH" <<ENVEOF
#!/usr/bin/env bash
# ESP-IDF 環境をアクティベートする(scripts/setup_esp_idf.sh が自動生成。絶対パスを含むので .gitignore 済み)
# 使い方: source idf_env.sh      (毎回の呼び出しでアクティベートするには、scripts/idf.sh を使う)
export IDF_PATH="${IDF_PATH}"
export IDF_TOOLS_PATH="${IDF_TOOLS_PATH}"
# 選んだ Python(3.9〜3.13)を先頭にする。システムの python3 が新しすぎても、同じインタプリタが使われる
export PATH="${PYTHON_SHIM_DIR}:\${PATH}"
# macOS の python.org 版 Python で、ダウンロードの証明書エラーを避ける(setup_esp_idf.sh と同じ)
if [ -z "\${SSL_CERT_FILE:-}" ] && [ -f /etc/ssl/cert.pem ]; then export SSL_CERT_FILE=/etc/ssl/cert.pem; fi
# shellcheck disable=SC1091
source "\${IDF_PATH}/export.sh"
ENVEOF
  chmod +x "$IDF_ENV_SH"
}

installed_version() { git -C "$IDF_PATH" describe --tags 2>/dev/null || echo "不明"; }

verify_env() {
  # idf_env.sh を読み込んで、idf.py が動くことを確認する(別プロセスで)
  bash -c 'source "$1" >/dev/null 2>&1 && idf.py --version' _ "$IDF_ENV_SH" 2>&1 | tail -1
}

# ------------------------------------------------------------------ #
# --check
# ------------------------------------------------------------------ #
if [[ $CHECK -eq 1 ]]; then
  echo "プロジェクト       : ${PROJECT_ROOT}"
  echo "IDF_PATH           : ${IDF_PATH} $([[ -d $IDF_PATH ]] && echo "($(installed_version))" || echo "(未展開)")"
  echo "IDF_TOOLS_PATH     : ${IDF_TOOLS_PATH} $([[ -d $IDF_TOOLS_PATH ]] && echo "(あり)" || echo "(なし)")"
  echo "idf_env.sh         : $([[ -f $IDF_ENV_SH ]] && echo あり || echo なし)"
  echo "インストール完了   : $([[ -f $SETUP_MARKER ]] && echo "はい($(cat "$SETUP_MARKER"))" || echo "いいえ(未完了。再実行すると、続きから再開する)")"
  if PY="$(find_python)"; then echo "使う Python        : ${PY} ($("$PY" --version 2>&1))"; else echo "使う Python        : 見つかりません(3.${PY_MIN_MINOR}〜3.${PY_MAX_MINOR} が必要)"; fi
  echo "システムの python3 : $(python3 --version 2>&1) ($(command -v python3 || echo なし))"
  for c in git cmake ninja; do echo "$c: $(command -v "$c" || echo なし)"; done
  if [[ -f $IDF_ENV_SH && -d $IDF_PATH ]]; then echo "idf.py             : $(verify_env)"; fi
  exit 0
fi

# ------------------------------------------------------------------ #
# 前提のチェック
# ------------------------------------------------------------------ #
check_requirements() {
  local missing=() cmd
  for cmd in git cmake ninja; do command -v "$cmd" >/dev/null 2>&1 || missing+=("$cmd"); done
  if [[ ${#missing[@]} -ne 0 ]]; then
    log_error "必要なコマンドが見つかりません: ${missing[*]}"
    if [[ "$(uname)" == "Darwin" ]]; then echo "  macOS: brew install ${missing[*]}"; else echo "  Ubuntu/Debian: sudo apt-get install git cmake ninja-build"; fi
    exit 1
  fi
}

if ! PYTHON="$(find_python)"; then
  log_error "Python 3.${PY_MIN_MINOR}〜3.${PY_MAX_MINOR} が見つかりません(システムの python3: $(python3 --version 2>&1))。"
  echo "  例: brew install python@3.12  または  uv python install 3.12" >&2
  echo "  任意のインタプリタを使うには、IDF_PYTHON=/path/to/python3.12 を指定してください。" >&2
  exit 1
fi
check_requirements

# ------------------------------------------------------------------ #
# 既存のインストール
# ------------------------------------------------------------------ #
setup_ssl_certs

if [[ $FORCE -eq 1 ]]; then
  log_warn "既存の ESP-IDF を削除します: ${IDF_PATH}、${IDF_TOOLS_PATH}、${IDF_ENV_SH}"
  rm -rf "$IDF_PATH" "$IDF_TOOLS_PATH" "$IDF_ENV_SH"
fi

# git のリポジトリとして壊れているとき(クローンの途中で止まったなど)は、削除してやり直す
if [[ -d "$IDF_PATH" ]] && ! git -C "$IDF_PATH" describe --tags >/dev/null 2>&1; then
  log_warn "ESP-IDF のディレクトリが壊れています。削除して入れ直します: ${IDF_PATH}"
  rm -rf "$IDF_PATH"
fi

# 完了済み(IDF 本体があり、最後まで成功した印がある)
if [[ -d "$IDF_PATH" && -f "$SETUP_MARKER" ]]; then
  cur="$(installed_version)"
  if [[ "$cur" != "$IDF_VERSION" ]]; then
    log_warn "ESP-IDF は ${cur} がインストール済みです(指定: ${IDF_VERSION})。入れ替えるには --force を付けてください。"
  else
    log_ok "ESP-IDF ${cur} は、すでにインストールされています。"
  fi
  make_python_shim "$PYTHON"
  [[ -f "$IDF_ENV_SH" ]] || { log_info "idf_env.sh が見つかりません。再生成します。"; write_env_script; }
  echo "  idf.py: $(verify_env)"
  exit 0
fi

# ------------------------------------------------------------------ #
# インストール(途中で失敗した場合は、再実行すると、続きから再開する)
# ------------------------------------------------------------------ #
log_info "ESP-IDF ${IDF_VERSION} をインストールします"
echo "  IDF_PATH       : ${IDF_PATH}"
echo "  IDF_TOOLS_PATH : ${IDF_TOOLS_PATH}"
echo "  ターゲット     : ${IDF_TARGETS}"
echo "  Python         : ${PYTHON} ($("$PYTHON" --version 2>&1))"
echo "  証明書         : ${SSL_CERT_FILE:-(Python の既定)}"
echo

make_python_shim "$PYTHON"

if [[ ! -d "$IDF_PATH" ]]; then
  log_info "ESP-IDF をクローン中(shallow clone)..."
  git clone --depth 1 --branch "${IDF_VERSION}" https://github.com/espressif/esp-idf.git "${IDF_PATH}"
else
  cur="$(installed_version)"
  if [[ "$cur" != "$IDF_VERSION" ]]; then
    log_error "途中まで入っている ESP-IDF は ${cur} です(指定: ${IDF_VERSION})。--force を付けて、入れ直してください。"
    exit 1
  fi
  log_info "前回の途中から再開します(ESP-IDF ${cur} のクローンは済み)。"
fi

log_info "サブモジュールを初期化中..."
git -C "${IDF_PATH}" submodule update --init --recursive --depth 1

log_info "ツールチェーンと Python 環境をインストール中(ターゲット: ${IDF_TARGETS})..."
PATH="${PYTHON_SHIM_DIR}:${PATH}" IDF_TOOLS_PATH="${IDF_TOOLS_PATH}" "${IDF_PATH}/install.sh" "${IDF_TARGETS}"

log_info "アクティベーションスクリプトを生成: idf_env.sh"
write_env_script

log_info "動作を確認中..."
ver="$(verify_env)"
echo "  idf.py: ${ver}"
if [[ "$ver" != *"${IDF_VERSION}"* ]]; then
  log_error "idf.py が動かないか、バージョンが指定(${IDF_VERSION})と一致しません。上の表示を確認してください。"
  exit 1
fi

echo "${IDF_VERSION}" > "$SETUP_MARKER"   # ここまで成功したときだけ、完了の印を付ける

echo
log_ok "インストール完了。"
echo
echo "  scripts/idf.sh build                              # 毎回アクティベートして idf.py を実行する(推奨)"
echo "  source idf_env.sh                                 # 対話シェルでアクティベートする"
echo "  scripts/idf.sh -p /dev/cu.usbmodem2101 flash monitor"
