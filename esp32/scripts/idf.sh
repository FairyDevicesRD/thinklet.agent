#!/usr/bin/env bash
#
# idf.sh — idf.py を、ESP-IDF をアクティベートした状態で実行するラッパー。
#
# Claude Code の Bash ツールなどでは、呼び出しごとにシェルの状態(環境変数)が消えるため、
# `source idf_env.sh` を毎回付けなくて済むようにする。ESP-IDF の展開は scripts/setup_esp_idf.sh。
#
# 使い方:
#   scripts/idf.sh build
#   scripts/idf.sh set-target esp32s3
#   scripts/idf.sh -p /dev/cu.usbmodem2101 flash monitor
#   scripts/idf.sh menuconfig
#
# 環境変数:
#   ESPPORT   シリアルポート(-p を毎回付けなくてよい)。例: export ESPPORT=/dev/cu.usbmodem2101
#
# idf.py 以外のコマンド(esptool.py、python など)を、同じ環境で実行するには、scripts/with_idf_env.sh を使う。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_SH="${ROOT}/idf_env.sh"

if [[ ! -f "$ENV_SH" ]]; then
  echo "ESP-IDF が展開されていません。次を実行してください: bash scripts/setup_esp_idf.sh" >&2
  exit 1
fi

# export.sh の案内メッセージは stdout に出るので捨てる(エラーは stderr に残る)
# shellcheck disable=SC1090
source "$ENV_SH" >/dev/null

cd "$ROOT"
exec idf.py "$@"
