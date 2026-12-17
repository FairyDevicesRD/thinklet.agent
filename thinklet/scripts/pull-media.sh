#!/usr/bin/env bash
# THINKLET に保存された録画と写真を、この PC に取り出す。
#
#   scripts/pull-media.sh [保存先のディレクトリ] [デバイスのシリアル]
#
# 保存先の既定は ./thinklet-media。シリアルは、省略すると、接続中の1台(複数なら ANDROID_SERIAL)。
# 録画と写真は、アプリ専用の領域(Android/data/<パッケージ>/files/)にある。端末の画面からは見えないので、adb で取り出す。
set -euo pipefail

DEST="${1:-./thinklet-media}"
SERIAL="${2:-${ANDROID_SERIAL:-}}"
PACKAGE="ai.fd.thinklet.app.agent"
BASE="/storage/emulated/0/Android/data/${PACKAGE}/files"

ADB=(adb)
if [ -n "$SERIAL" ]; then ADB=(adb -s "$SERIAL"); fi

mkdir -p "$DEST"
for kind in recordings photos; do
  if "${ADB[@]}" shell "test -d ${BASE}/${kind}" 2>/dev/null; then
    "${ADB[@]}" pull "${BASE}/${kind}" "$DEST/" >/dev/null
    echo "pulled ${kind}:"
    ls -l "$DEST/${kind}"
  else
    echo "no ${kind} on the device (${BASE}/${kind})"
  fi
done
