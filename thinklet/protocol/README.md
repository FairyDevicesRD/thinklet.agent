# protocol/ — WebSocket プロトコルの正本

- `01-protocol.md` — プロトコル仕様(**人が読む正本**)
- `schemas/*.schema.json` — テキストフレーム(JSON)の JSON Schema(Draft 2020-12)。メッセージの `type` ごとに1ファイル
- `examples/valid/*.json` — 正しいメッセージの例(**golden JSON**)。3つのリポジトリのテストで共通に使う
- `examples/invalid/*.json` — スキーマに通ってはいけない例
- `PROTOCOL_REVISION` — リビジョン(現在 `1.0-rev4`)

## バイナリフレーム(スキーマの対象外)

先頭1バイトが種別、残りがペイロード(`01-protocol.md` §2)。

| 先頭バイト | 方向 | 内容 |
|---|---|---|
| `0x01` | client→server | 音声(マイク)。`hello.audio` で宣言した `codec` / `sample_rate` に従う(`pcm16`、または `opus` で1フレーム=1パケット) |
| `0x02` | server→client | 音声(エージェント発話)。`hello.ack.audio_down` に従う |
| `0x03` | client→server | 映像ストリームの1フレーム(JPEG) |
| `0x04` | client→server | スナップショット(JPEG。`take_snapshot` の応答、または `image: true` のツールの応答) |

## 変更のしかた

1. **このリポジトリ(`thinklet.agent.server`)で**、`01-protocol.md` を変更する。
2. `schemas/` と `examples/`(valid と invalid)を更新する。
3. `PROTOCOL_REVISION` を上げる(`src/thinklet_agent_server/main.py` の `PROTOCOL_REVISION` も同じ値にする)。
4. `uv run pytest` を通す。
5. `thinklet.app.agent` と `thinklet.agent.esp32` の各リポジトリで、`protocol/` をこのリポジトリの内容に同期する(各リポジトリの同期用のスクリプトを使う)。

各リポジトリのテストで、`examples/valid/` の golden JSON を読み込み、メッセージの組み立てと解析の往復を確認する。
