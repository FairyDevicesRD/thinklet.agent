# protocol/ — WebSocket プロトコルの正本

- [`../docs/01-protocol.md`](../docs/01-protocol.md) — プロトコル仕様(**人が読む正本**。ここには置かず、`docs/` にある)
- `schemas/*.schema.json` — テキストフレーム(JSON)の JSON Schema(Draft 2020-12)。メッセージの `type` ごとに1ファイル
- `examples/valid/*.json` — 正しいメッセージの例(**golden JSON**)。`server/`・`thinklet/`・`esp32/` のテストで共通に使う
- `examples/invalid/*.json` — スキーマに通ってはいけない例
- `PROTOCOL_REVISION` — リビジョン(現在 `1.0-rev4`)

## バイナリフレーム(スキーマの対象外)

先頭1バイトが種別、残りがペイロード(`docs/01-protocol.md` §2)。

| 先頭バイト | 方向 | 内容 |
|---|---|---|
| `0x01` | client→server | 音声(マイク)。`hello.audio` で宣言した `codec` / `sample_rate` に従う(`pcm16`、または `opus` で1フレーム=1パケット) |
| `0x02` | server→client | 音声(エージェント発話)。`hello.ack.audio_down` に従う |
| `0x03` | client→server | 映像ストリームの1フレーム(JPEG) |
| `0x04` | client→server | スナップショット(JPEG。`take_snapshot` の応答、または `image: true` のツールの応答) |

## 変更のしかた

`protocol/` はこのリポジトリに 1 つだけある。変更は、`server/`・`thinklet/`・`esp32/` の変更と合わせて、1 つの PR にまとめる。

1. `docs/01-protocol.md` を変更する。
2. `schemas/` と `examples/`(valid と invalid)を更新する。
3. `PROTOCOL_REVISION` を上げる(`server/src/thinklet_agent_server/main.py` の `PROTOCOL_REVISION` も同じ値にする)。
4. 3 つのテストを通す(`server/` は `uv run pytest`、`thinklet/` は `./gradlew test`、`esp32/` は `scripts/host_test.sh`)。

各テストで、`examples/valid/` の golden JSON を読み込み、メッセージの組み立てと解析の往復を確認する。
