#!/usr/bin/env bash
# thinklet.agent.server の protocol/ を、このリポジトリの protocol/ に同期する。
# 使い方: scripts/sync-protocol.sh [サーバーリポジトリの protocol/ のパス]
#   既定: ../thinklet.agent.server/protocol(無く、旧名の ../thinklet-agent-server/protocol が
#         あるときは、そちら。環境変数 PROTOCOL_SRC でも指定できる)
set -euo pipefail

DEFAULT_SRC="../thinklet.agent.server/protocol"
if [ ! -d "$DEFAULT_SRC" ] && [ -d "../thinklet-agent-server/protocol" ]; then
  DEFAULT_SRC="../thinklet-agent-server/protocol"  # 旧名のディレクトリ
fi
SRC="${1:-${PROTOCOL_SRC:-$DEFAULT_SRC}}"
DEST="$(cd "$(dirname "$0")/.." && pwd)/protocol"

if [ ! -f "$SRC/01-protocol.md" ]; then
  echo "protocol/ が見つかりません: $SRC" >&2
  exit 1
fi

mkdir -p "$DEST"
rsync -a --delete --exclude '.synced-from' "$SRC"/ "$DEST"/
if COMMIT="$(git -C "$SRC" rev-parse --short HEAD 2>/dev/null)"; then
  echo "thinklet.agent.server@${COMMIT}" > "$DEST/.synced-from"
else
  echo "unknown" > "$DEST/.synced-from"
fi
echo "同期しました: $SRC -> $DEST ($(cat "$DEST/PROTOCOL_REVISION"), $(cat "$DEST/.synced-from"))"
