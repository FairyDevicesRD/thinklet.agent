# モックサーバー

`scripts/mock_server.py`。**Gemini も ADC も使わず**、`protocol/01-protocol.md` どおりに応答する。
THINKLET(`thinklet.app.agent`)と ESP32(`thinklet.agent.esp32`)が、サーバー本体の完成を待たずに開発できるようにするためのもの。
実サーバーとは**別のコード**で、本体(`src/`)には依存しない。

## 起動

**事前に、音声アセットを生成する(初回だけ。約10秒)**: モックが返すエージェントの音声は、リポジトリに含めていない(macOS の音声合成で作るため)。

```bash
uv run python scripts/make_mock_assets.py     # macOS の say / afconvert と、ffmpeg(brew install ffmpeg)が必要
```

`scripts/mock_assets/` に、WAV と Opus のパケット列ができる(`.gitignore` 済み)。**macOS 以外では生成できない**ので、macOS で作ったディレクトリをコピーする。アセットがないまま起動すると、「`make_mock_assets.py` を先に実行」というエラーで終わる。

```bash
cd thinklet.agent.server
cp config/devices.example.yaml config/devices.yaml   # なくてもよい(example を使う)
uv run python scripts/mock_server.py --port 8080
```

- 接続先: `ws://<このPCのIP>:8080/v1/ws`(THINKLET / ESP32 から接続する。同じ Wi-Fi に接続する。Cleartext の `ws://`)
- 認証: `Authorization: Bearer <token>` と `Device-Id`(`config/devices.yaml` の `id` と `token`)。**不一致は HTTP 401**
  - 既定のデバイス(`devices.example.yaml`): `thinklet-001` / `change-me`、`aa:bb:cc:dd:ee:ff` / `change-me-too`
  - 別の Device-Id や token で試すときは `--no-auth`
- テスト: `uv run pytest tests/test_mock_server.py`

## 会話のシミュレーション

`conversation.start` → (Live 確立の待ち 300ms を模擬)→ `conversation.started`(ここから `listening`)。
ユーザーの発話の終わりを検出すると、次の順に返す(`01-protocol.md` §3.4 の規則どおり)。

```
transcript(user, final) → state: thinking → [tool_call → (tool_result を待つ)] → state: speaking → 0x02(音声)
  + transcript(agent, 累積の断片) → transcript(agent, final) → state: listening   ← 音声を送り切った後
```

### ユーザーの発話の終わり(`--trigger`)

| 値 | 動き |
|---|---|
| `auto`(既定) | pcm16 は `energy`、opus は `timer` |
| `energy` | pcm16 のみ。音量(RMS)で、発話の開始(300ms)と終了(無音 700ms)を検出する。実機のマイクに近い。**エージェントの発話中(open モード)に話すと、割り込み(`audio.flush` + `listening`)** |
| `timer` | 音声フレームが `--utterance-ms`(既定 3000)分届くたびに、発話が終わったとみなす(中身は見ない) |
| `admin` | 自動では始めない。`/admin/turn` で始める(`idle_timeout` のテストなど) |

### シナリオ(`--scenario`。既定 `cycle` は、使えるものを順に回す)

| シナリオ | 内容 | 使える条件 |
|---|---|---|
| `plain` | 「こんにちは」→ 短い返答 | 常に |
| `tool` | `set_volume`(なければ `hello.tools` の先頭)の `tool_call` → `tool_result` を待つ → 成功/失敗の返答。`tool_result` が `--tool-timeout-ms`(既定 15秒)内に来なければ `error(tool_timeout)` + 失敗の返答 | `hello.tools` がある |
| `snapshot` | `take_snapshot` の `tool_call` → **`0x04` のあとに `tool_result`** を待つ。`0x04` が先に届いていなければ、プロトコル違反としてログに ERROR を出し、失敗の返答 | `take_snapshot` を宣言している |
| `long` | 約34秒の長い返答(割り込みのテスト用) | 常に |

### 音声

- `scripts/mock_assets/` の事前アセットを返す(macOS の `say`(Kyoko)で作った日本語音声。**リポジトリには含めず、`scripts/make_mock_assets.py` で生成する**。上の「起動」を参照)
- **pcm16**: 24kHz / mono / 40ms(1920 バイト)ごとの `0x02`
- **opus**: クライアントが `hello.audio.frame_ms` で宣言した長さ(20/40/60ms)の Opus パケット(24 kbps 固定。1パケット=1フレーム)
- デバイス設定の `downlink_lead_ms` があれば、実時間より先行して送る(サーバー本体の `pacer` の模擬)

## プロトコルの検証(クライアントのバグを見つける)

モックは、クライアントの次のようなプロトコル違反を、ログに出す(`WARNING` / `ERROR`)。

- `conversation.started` の前(または会話外)に、`0x01`(音声)/ `0x03`(映像)を送った(破棄する)
- **半二重(`half_duplex`)で、エージェントの発話中(`speaking`)に `0x01` を送った**(`/admin/sessions` の `half_duplex_violations`)
- `take_snapshot` の `tool_result` の前に `0x04` を送っていない
- `hello.device.id` が `Device-Id` ヘッダと一致しない(fatal な `error`)
- スキーマに合わないメッセージ(`error(bad_request)`)

## 管理用 HTTP(同じポート。認証なし。ローカルの開発用)

| パス | 内容 |
|---|---|
| `GET /healthz` | 状態 |
| `GET /admin/sessions` | 接続中のデバイス、状態、`tools`、統計(受信フレーム数、違反の数) |
| `GET /admin/turn?device=<id>&scenario=plain\|tool\|snapshot\|long` | ターンを今すぐ始める |
| `GET /admin/send?device=<id>&json=<URLエンコードした JSON>` | 任意のメッセージを送る(スキーマで検証する)。`error`、`conversation.ended`、`state` などを送って、クライアントの反応を見る |
| `GET /admin/tool_call?device=<id>&name=<tool>&args=<JSON>&origin=<呼び出し元のdevice_id>[&origin_name=<呼び名>]` | **待機中のデバイスにも** `tool_call`(`origin` 付き)を送り、`tool_result` を待って返す。**デバイス間操作の受け側の確認用** |

```bash
curl -s "http://localhost:8080/admin/sessions"
curl -s "http://localhost:8080/admin/tool_call?device=aa:bb:cc:dd:ee:ff&name=set_volume&args=%7B%22level%22:20%7D&origin=thinklet-001&origin_name=%E3%82%B7%E3%83%B3%E3%82%AF%E3%83%AC%E3%83%83%E3%83%88"
curl -s "http://localhost:8080/admin/turn?device=thinklet-001&scenario=long"
```

## そのほかの動き

- `interrupt` → `audio.flush`(+ 途中の agent の transcript を final)→ `state: listening`
- `conversation.stop` → `conversation.ended(client_request)`。**会話中でないときの `stop` は無視する(冪等)**
- `--idle-timeout-ms`(既定 120秒)の間、ターンが始まらなければ `conversation.ended(idle_timeout)`
- 同じグループ(`devices.yaml` の `group`)で、`exclusive_conversation` が有効なら、`exclusive_policy` に従う。`first`(既定)は、会話中のデバイスがあれば、後から `conversation.start` したデバイスに `error(busy)`(`conversation.started` は送らない。先の会話は続く)。`latest` は、後から開始したデバイスが優先され、先の会話に `conversation.ended(preempted)`(開始の登録は、グループ単位で直列化)
- 同じ `Device-Id` で再接続すると、古い接続を `4009` で閉じる。`Protocol-Version` が `1` 以外なら `4002`
- WebSocket の ping は20秒間隔(クライアントは pong を返す)

## 限界(モックがやらないこと)

- Gemini は使わない。ユーザーの発話の**内容**は理解しない(transcript(user)は、シナリオごとの固定の文)。
- Opus の**デコードはしない**(上りの Opus は、中身を見ない。`timer` の発話検出になる)。
- デバイス間操作のメタツール(`list_devices` / `call_device_tool`)は、モックしない。受け側の動作は `/admin/tool_call` で確認する。
- 時間の倍率は `--speed`(テスト用。既定 1.0)。
