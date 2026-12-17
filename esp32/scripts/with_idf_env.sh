#!/usr/bin/env bash
#
# with_idf_env.sh — 任意のコマンドを、ESP-IDF をアクティベートした状態で実行する。
#
# 使い方:
#   scripts/with_idf_env.sh esptool.py --chip esp32s3 -p /dev/cu.usbmodem2101 chip_id
#   scripts/with_idf_env.sh python -m esp_idf_monitor --help
#   scripts/with_idf_env.sh cmake --version
#
# idf.py だけを使うなら、scripts/idf.sh のほうが短い。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_SH="${ROOT}/idf_env.sh"

if [[ $# -eq 0 ]]; then
  echo "使い方: scripts/with_idf_env.sh <コマンド> [引数...]" >&2
  exit 2
fi
if [[ ! -f "$ENV_SH" ]]; then
  echo "ESP-IDF が展開されていません。次を実行してください: bash scripts/setup_esp_idf.sh" >&2
  exit 1
fi

# shellcheck disable=SC1090
source "$ENV_SH" >/dev/null

cd "$ROOT"
exec "$@"
