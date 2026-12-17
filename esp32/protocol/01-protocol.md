# WebSocket プロトコル仕様 v1

`thinklet.app.agent`(THINKLET)、`thinklet.agent.esp32`(ESP32)と `thinklet.agent.server`(サーバー)の間の通信仕様。
**この文書が正**であり、全リポジトリに同一内容を置く。変更時は全リポジトリを更新する。

- ステータス: ドラフト(1.0-rev4。`PROTOCOL_REVISION` を参照)
  - 改訂1: ESP32クライアント対応、Opus、会話モード、能力宣言を追加
  - 改訂2(設計の見直し): `conversation.started`、`state` の送出規則(§3.4)、`transcript` の累積と `turn_id`、スナップショット専用のフレーム(`0x04`)と `snapshot_max_edge`、認証の規則、会話終了の応答の一本化
  - rev3: 先勝ちの排他(`error(busy)`、§7.3)
  - rev4: `hello.tools[].image`(`0x04` を 1 枚送ってから `tool_result` を返すツールの宣言)を追加。`take_snapshot` 以外の image ツール(例: ESP32 の `take_photo`)の画像は、サーバーが保存し、Gemini には渡さない(§5.3)。追加のみで、後方互換(ただし §5.3 の「rev3 との組み合わせ」を参照)
- 実装済みのクライアントはまだない。互換性より整合性を優先して改訂してよい

## 1. 接続

- URL: `ws://<host>:8080/v1/ws`(ローカル開発)。運用では `wss://`
- HTTPヘッダ:

| ヘッダ | 必須 | 内容 |
|---|---|---|
| `Authorization` | 必須 | `Bearer <device_token>`(`Bearer ` を付けた形式で送る。サーバーはこの形式のみ受理する) |
| `Device-Id` | 必須 | デバイス固有ID。任意の文字列(例: `thinklet-001`)。ESP32 は MAC アドレス(例: `aa:bb:cc:dd:ee:ff`)を使ってよい。**これが正**(下記) |
| `Protocol-Version` | 必須 | `1` |
| `Client-Id` | 任意 | クライアントが生成したUUID。ログ用途 |

- **認証は `(Device-Id, token)` の組で行う。** サーバーの `devices.yaml` に、その `id` が登録されていて、`token` が一致したときだけ受理する(トークンだけ合っていても、別の ID を名乗れない)。失敗は HTTP 401 で拒否する。
- `hello.device.id` は `Device-Id` ヘッダと**一致しなければならない**。不一致なら、サーバーは `error(bad_request, fatal: true)` を返して接続を閉じる。ヘッダを正とする。
- 同一 `Device-Id` の接続が既にある場合、**古い接続をクローズ**(コード `4009`)して新しい接続を採用する。

### 接続モデル
クライアントは次のどちらでもよい。サーバーはどちらも受理する。

| モデル | 使うクライアント | 動作 |
|---|---|---|
| 常時接続 | THINKLET、ESP32(デバイス間操作の対象になる機種はこちら) | 起動中ずっと接続。`hello` 後は Standby。ボタンで `conversation.start` |
| 会話ごとの接続 | 省電力を優先する機種(現在の対象機種では使わない) | ボタン押下で接続し、`hello` / `hello.ack` の直後に `conversation.start`。会話終了で切断 |

- **デバイス間操作(§7)の対象になるには、常時接続である必要がある。** 会話ごとの接続のデバイスは、待機中は接続がないため「オンラインでない」扱いになり、他のデバイスから操作されない。
- Standby(会話していない状態)でも、接続中は制御メッセージ(`tool_call` など)を受ける。**マイクとカメラのデータ(`0x01` / `0x03`)は、Standby では送らない。**
- Gemini Live セッションは、どちらのモデルでも会話中のみ開く(§5)。
- ハートビート: サーバーが WebSocket の ping を20秒間隔で送る。クライアントは pong を返す(一般的なライブラリは自動で返す)。クライアントから ping を送る必要はない。
- 常時接続のクライアントは、切断時に指数バックオフ(1s→最大10s)で再接続する。

## 2. フレーム種別

### テキストフレーム
UTF-8 JSON。すべて `type` を持つ。

### バイナリフレーム
先頭1バイトが種別、残りがペイロード。

| 先頭バイト | 方向 | 内容 |
|---|---|---|
| `0x01` | client→server | 音声(マイク)。形式は `hello.audio` で宣言した `codec` に従う |
| `0x02` | server→client | 音声(エージェント発話)。形式は `hello.ack.audio_down` に従う |
| `0x03` | client→server | **映像ストリームの1フレーム**。JPEG 1枚。`capabilities.video` が `stream` のクライアントが、会話中に低fpsで送る |
| `0x04` | client→server | **スナップショット / 写真**(`take_snapshot`、または `image: true` のツールの応答)。JPEG 1枚。`capabilities.video` が `snapshot` または `stream` のクライアントが送る |

- `capabilities.video` が `none` のクライアントは、`0x03` も `0x04` も送らない。
- `0x03` と `0x04` を区別するのは、サーバーがスナップショットを確実に特定し、順序を制御するため(§5.3)。上限の解像度も別に定める(`hello.ack.video`)。

### 音声ペイロード

| `codec` | ペイロード |
|---|---|
| `pcm16` | PCM16 LE mono。1フレームは 20〜100ms 分(推奨 40ms) |
| `opus` | **1バイナリフレーム = 1 Opus パケット**。1パケットの長さが `frame_ms`(20 / 40 / 60) |

- 上り(`0x01`)のサンプルレートは `hello.audio.sample_rate`(`16000` または `24000`)。**サーバーは、そのレートのまま Gemini へ送れる**(`audio/pcm;rate=24000` として送り、文字起こしも応答の速さも 16kHz と同等であることを実測済み。16kHz への変換は不要)。
- 下り(`0x02`)のサンプルレートは `hello.ack.audio_down.sample_rate`(現状 `24000`)。サーバーが Gemini の出力を変換・エンコードする。

## 3. 制御メッセージ

### 3.1 client → server

#### `hello`(接続直後に必ず最初に送る)
THINKLET の例:
```json
{
  "type": "hello",
  "protocol_version": 1,
  "device": { "id": "thinklet-001", "type": "thinklet", "model": "THINKLET", "app_version": "0.1.0" },
  "audio": { "codec": "pcm16", "sample_rate": 16000, "channels": 1 },
  "capabilities": { "video": "stream", "duplex": "full", "camera": { "max_edge": 1280 } },
  "tools": [
    {
      "name": "set_volume",
      "description": "端末の音量を0〜100%で設定する",
      "remote": true,
      "parameters": {
        "type": "object",
        "properties": { "level": { "type": "integer", "minimum": 0, "maximum": 100 } },
        "required": ["level"]
      }
    }
  ]
}
```
ESP32(AtomS3R + Atomic Echo Base)の例:
```json
{
  "type": "hello",
  "protocol_version": 1,
  "device": { "id": "aa:bb:cc:dd:ee:ff", "type": "esp32", "model": "AtomS3R+EchoBase", "app_version": "0.1.0" },
  "audio": { "codec": "opus", "sample_rate": 24000, "channels": 1, "frame_ms": 60 },
  "capabilities": { "video": "none", "duplex": "half" },
  "tools": [ { "name": "set_volume", "description": "音量を0〜100%で設定する", "remote": true, "parameters": { "type": "object", "properties": { "level": { "type": "integer" } }, "required": ["level"] } } ]
}
```

| フィールド | 内容 |
|---|---|
| `device.type` | `thinklet` / `esp32`。サーバーのログと設定の振り分けに使う。動作は `capabilities` で決まる |
| `audio.codec` | `pcm16` / `opus` |
| `audio.sample_rate` | `16000` または `24000` |
| `audio.frame_ms` | `opus` のとき必須(`20` / `40` / `60`)。`pcm16` では省略可 |
| `capabilities.video` | `none`(映像なし)/ `snapshot`(要求時に1枚)/ `stream`(低fpsで連続送信 + スナップショット) |
| `capabilities.duplex` | `full`(話しながら聞ける。AEC前提)/ `half`(発話中はマイクを止める) |
| `capabilities.camera.max_edge` | カメラが出せるJPEGの長辺の最大値。`video` が `none` なら不要。ストリームとスナップショットは、これと `hello.ack.video` の上限の**小さい方以下**で送る |
| `tools[].parameters` | JSON Schema(OpenAPIサブセット。Gemini の function declaration にそのまま渡せる範囲に限る) |
| `tools[].image` | `true` のツールは、`tool_result` の**前に `0x04` を 1 枚**送る(§5.3)。省略時は `false`。`take_snapshot` は、宣言がなくても image ツールとして扱う(従来どおり) |
| `tools[].remote` | `true` のツールだけ、**他のデバイスのエージェントから呼べる**(§7)。省略時は `false`。自分の会話中のエージェントからは、この値に関わらず呼べる |

- ESP32 では `hello` のサイズを小さく保つ(ツール定義は必要最小限、説明は短く)。

#### `conversation.start`
会話モードへの遷移(ボタン押下)。サーバーは Gemini Live セッションを開く。
```json
{ "type": "conversation.start", "mode": "half_duplex" }
```
- `mode` は省略可。省略時は `capabilities.duplex` から決める(`full` → `open`、`half` → `half_duplex`)。
- **クライアントは、サーバーから `conversation.started`(§3.2)を受けるまで、`0x01` / `0x03` を送らない。** Live セッションの確立には時間がかかるため。サーバーは、`conversation.started` を送る前に届いた `0x01` / `0x03` を破棄する。**`0x04` は、保留中の `take_snapshot` / image ツールの呼び出しがあれば、会話の状態にかかわらず受理する**(待機中・会話の開始前を含む。保留中の呼び出しがなければ破棄する)。
- 会話中にもう一度 `conversation.start` を送った場合は、サーバーは無視して、ログに残す。

| `mode` | 動作 |
|---|---|
| `open` | 上り・下りを同時に流す。ユーザーが話し始めたら Gemini のVADで割り込む |
| `half_duplex` | `state: speaking` の間、クライアントは上り音声を送らない(§3.3)。割り込みは `interrupt` のみ |
| `push_to_talk` | **予約(v1 では未定義)**。ボタンを押している間だけ話す方式。実現には Gemini Live の手動の発話区間制御が必要で、仕様は未確認 |

#### `conversation.stop`
会話終了。サーバーは Live セッションを閉じる。
```json
{ "type": "conversation.stop" }
```
- サーバーは、**必ず `conversation.ended`(`reason: client_request`)で応えて**、会話の終了を確認する。
- クライアントは、`stop` を送った時点で Standby に戻ってよい(`conversation.ended` は確認として受け、無視してもよい)。
- すでに会話が終わっている(`preempted` やタイムアウトなど、サーバー起因で `conversation.ended` を送済み)ときに届いた `stop` は、**無視する**(冪等)。エラーにはしない。

#### `interrupt`
エージェントの発話を中断する(ボタン単押し)。
```json
{ "type": "interrupt" }
```

#### `tool_result`
`tool_call` への応答。
```json
{ "type": "tool_result", "call_id": "c-123", "ok": true, "result": { "level": 30 } }
```
失敗時:
```json
{ "type": "tool_result", "call_id": "c-123", "ok": false, "error": "camera busy" }
```

### 3.2 server → client

#### `hello.ack`
```json
{
  "type": "hello.ack",
  "session_id": "s-abc",
  "audio_down": { "codec": "opus", "sample_rate": 24000, "channels": 1, "frame_ms": 60 },
  "video": { "fps": 1, "max_edge": 640, "snapshot_max_edge": 1280, "jpeg_quality": 70 },
  "tool_timeout_ms": 15000,
  "conversation_idle_timeout_ms": 120000
}
```
- `session_id` は、**ログとデバッグ用の識別子**。プロトコルの動作には使わない(クライアントは保存しなくてよい)。
- `audio_down.codec` は、原則として `hello.audio.codec` と同じ。`opus` のとき `frame_ms` は `hello.audio.frame_ms` と同じにする。
- `video` は `capabilities.video` が `stream` / `snapshot` のときだけ含める。
  - `max_edge`: **ストリーム(`0x03`)**のJPEGの長辺の上限。`fps` もストリームのみ。
  - `snapshot_max_edge`: **スナップショット(`0x04`)**のJPEGの長辺の上限。
  - クライアントは、それぞれ `camera.max_edge` との**小さい方以下**で送る。

#### `conversation.started`
`conversation.start` への応答。**Gemini Live セッションが確立した後に**送る。
```json
{ "type": "conversation.started", "mode": "half_duplex" }
```
- `mode` は、サーバーが解決した最終的な会話モード。
- **この時点から会話中で、状態は `listening`**(`state` は別に送らない)。クライアントは、この後から `0x01` / `0x03` を送り始め、マイクとカメラを起動する。
- Live セッションの確立に失敗したときは、`conversation.started` を送らず、`error(live_unavailable)` を送る。
- 同じグループで別のデバイスが会話中で、サーバーが先勝ち(§7.3)のときは、`conversation.started` を送らず、`error(busy)` を送る。
- クライアントは、`conversation.start` を送ってから一定時間(目安 10秒。定数)`conversation.started` も `error(live_unavailable)` / `error(busy)` も来なければ、開始に失敗したとして `conversation.stop` を送り、Standby へ戻る。

#### `state`
```json
{ "type": "state", "state": "thinking" }
```
`state` は `listening` / `thinking` / `speaking` の3つ(会話中のみ)。**Standby(待機)に対応する `state` は定義しない**(Standby は、会話の外の状態で、`conversation.ended` や `conversation.stop` で決まる)。
- いつ送られるかは、**§3.4 の規則**に従う。
- クライアントは `speaking` 中の `0x02` を再生する。`audio.flush` を受けたら再生キューを即座に空にする(割り込み時)。通常の終了(`listening`)では、キューを空にせず、再生し切る。
- **`thinking` は補助的な状態**。クライアントの動作(マイクの開閉など)は、`speaking` と `listening` だけに依存させ、`thinking` は表示にのみ使う。サーバーは、Live API の `voice_activity`(`ACTIVITY_END`。ユーザーの発話の終了)を受けたときに送る(実測で、Vertex AI の `gemini-3.8-live` は、発話の開始と終了のシグナルを送ってくる)。

#### `transcript`
```json
{ "type": "transcript", "turn_id": 12, "role": "user", "text": "音量を下げて", "final": true }
```
- **`text` は、そのターンの先頭からの累積**(差分ではない)。クライアントは、**受信するたびに表示を丸ごと置き換える**(追記しない)。サーバーが、Live API の断片を連結して送る。
- `turn_id`: 会話中の「ユーザーの発話とエージェントの応答」の1往復の番号(会話ごとに1から増える整数)。**`role` が違っても、同じ往復は同じ `turn_id`**。クライアントは、新しい `turn_id` が来たら、前の表示を消して切り替える。
- `role` は `user` / `agent`。
- `final`:
  - `role: user`: 確定したら `true`。**実測では、ユーザーの文字起こしは、発話が終わったときに1回だけ(全文)届く**(途中結果は届かない)ので、`final: true` の1件のみになる。途中結果(`final: false`)は、Live API が送る場合に備えた余地。
  - `role: agent`: そのターンの発話が終わった(`turnComplete`)または中断された(`interrupted`)ら `true`。**実測では、エージェントの文字起こしは、短い断片(空文字や `null` を含む)として順次届く**ので、サーバーが連結して、累積した全文を送る。
- 日本語の文字起こしには、**単語の間に空白が入る**ことがある(例: 「日本 の 歴史 について」)。サーバーは、日本語の文字(ひらがな・カタカナ・漢字・句読点)の間の空白を取り除いて送る(サーバーの実装は `session/state_emitter.py`)。
- UI表示とデバッグ用。字幕を表示するクライアント(画面のあるもの)は、必要な `role` だけ使えばよい(`role: agent` を表示に使う、など)。画面のないクライアント(AtomS3R Cam の ESP32 など)は、`transcript` を無視してよい(受けても何もしない)。

#### `audio.flush`
割り込み発生時にクライアントの再生キューを即座に破棄させる。
```json
{ "type": "audio.flush" }
```

#### `tool_call`
```json
{ "type": "tool_call", "call_id": "c-123", "name": "set_volume", "args": { "level": 30 } }
```
他のデバイスのエージェントからの呼び出し(§7)には `origin` が付く。
```json
{
  "type": "tool_call", "call_id": "c-124", "name": "set_volume", "args": { "level": 30 },
  "origin": { "device_id": "thinklet-001", "name": "シンクレット" }
}
```
- クライアントは `tool_timeout_ms` 以内に `tool_result` を返す。
- **`tool_call` は会話中に限らず、接続中ならいつでも届く**(Standby でも)。
- **`origin` が付いた `tool_call` では、原則として効果音・音声を鳴らさない。** 近くにある他のデバイスのマイクに混入しないため。確認の通知は、画面などのあるクライアントだけが視覚的な手段で行う。画面のないクライアント(AtomS3R Cam の ESP32 など)は、通知しない。
- **例外: カメラを使うツール(録画の開始・停止、撮影)は、他のデバイスからの操作でも、短い通知音を鳴らし、カメラ使用中の表示(LED など)を点ける。** 装着型カメラが、装着者に気づかれずに撮影を始めないようにするため。

#### `error`
```json
{ "type": "error", "code": "live_unavailable", "message": "Gemini session failed", "fatal": false }
```
| code | 意味 | 想定動作 |
|---|---|---|
| `bad_request` | 不正なメッセージ | ログのみ |
| `live_unavailable` | Gemini 接続失敗 | Standbyへ戻し、通知 |
| `tool_timeout` | ツール応答なし | ログのみ(サーバーがモデルへエラーを返す) |
| `session_limit` | セッション上限 | サーバーが自動再接続を試行。失敗時のみ通知 |
| `busy` | 同じグループで別のデバイスが会話中のため、会話を開始できない(§7.3。`fatal: false`) | Standby に戻り、「使用中」を通知。自動で再試行しない |
| `unsupported` | 宣言された `codec` / `capabilities` をサーバーが扱えない | 会話を開始せず、設定を見直す |
| `internal` | その他 | 内容次第でStandbyへ |

`fatal: true` の場合、サーバーは続けて接続を閉じる。

- **未知の `code`** は、`fatal` でなければログに残すだけにする(開始待ちのタイマーは止めない)。
- `live_unavailable` と `busy` は、**`conversation.start` の拒否**を表す。この後に `conversation.ended` は来ない。接続は維持され、Session は Standby のまま。クライアントは Standby へ戻り、開始待ちのタイマーを止める。`conversation.stop` は送らなくてよい(送っても無視される)。

#### `conversation.ended`
会話の終了の通知。サーバー起因の終了(無操作タイムアウト、エラー、他デバイスによる中断)と、`conversation.stop` への確認応答に使う。
```json
{ "type": "conversation.ended", "reason": "idle_timeout" }
```
`reason`: `idle_timeout` / `error` / `client_request` / `preempted`
- `client_request`: クライアントの `conversation.stop` への確認応答。
- `preempted`: 同じグループの別のデバイスが会話を開始したため、この会話を終了した(§7.3)。クライアントは通常の終了と同様に Standby へ戻る。
- `idle_timeout`: `conversation_idle_timeout_ms` の間、**ユーザーの発話が検出されなかった**(`transcript` の `role: user` が来なかった)ため終了した。エージェントが話している間は、無操作とみなさない。
- クライアントは、`conversation.ended` を受けたら、マイクとカメラを止めて Standby へ戻る(すでに戻っていれば何もしない)。

### 3.3 半二重(`half_duplex`)の規則

- クライアントは、`state: speaking` を受けてから、次の2つが揃うまで `0x01` を送らない。
  1. サーバーから `state: listening` を受けた
  2. **ローカルの再生キューが空になった**(その後、短いガード時間(目安 200ms)を置く)
- **`state: listening` は、そのターンの `0x02` をすべて送り終えた後にだけ送られる**(§3.4)。同じ WebSocket 上で順序が保たれるので、クライアントが `listening` を受けた時点で、そのターンの音声はすべて受信済みである。これにより、「再生キューが一瞬空になった時点でマイクが開き、発話の途中でエコーが入る」ことを防ぐ。
- サーバーは、`speaking` の間に届いた `0x01` を破棄する(保険)。
- ユーザーが話を遮りたいときは `interrupt` を送る。クライアントは再生キューを破棄し、サーバーは `audio.flush` と `state: listening` を返す。

### 3.4 `state` の送出規則(サーバー)

Live API は、「ユーザーの発話の終了」を通知しない。サーバーは、次の規則で `state` を送る(実装は `session/state_emitter.py`)。

| 送る `state` | 条件 |
|---|---|
| (なし) | `conversation.started` を送った直後が `listening`(`state` は送らない) |
| `thinking` | ユーザーの発話の終了(`voice_activity` の `ACTIVITY_END`)を受けたとき、またはツール呼び出しを受けたとき(**エージェントの音声がまだ流れていないとき**)。補助的(§3.2) |
| `speaking` | そのターンの**最初の音声パケット(`0x02`)を送る直前**。ツール実行中でも、モデルが話し始めれば `speaking` にする(ツール呼び出しの有無にかかわらず、**音声が流れているか**で決める) |
| `listening` | そのターンが終わった(`turnComplete`)とき、または中断された(`interrupted`、`interrupt` 受信)とき。**`turnComplete` の場合は、送出ペース制御(`pacer`)が、そのターンの音声をすべて送り終えてから送る**。中断の場合は、`audio.flush` の直後に即座に送る。**ただし、ツール呼び出しが未応答(保留中)のときは、`turnComplete` を受けても送らない**(`thinking` のまま。下記) |

- **実測で分かった重要な挙動**: Live API は、**ツール呼び出しを出した時点で `turnComplete` を送ってくる**(モデルの1ターンが、ツール呼び出しで終わる)。ツールの応答を返すと、モデルが続けて話す。したがって、`turnComplete` だけで `listening`(クライアントのマイクを開く)にすると、ツール実行中にマイクが開き、その後のエージェントの発話と重なる。**保留中のツール呼び出しがある間は、`listening` にしない。** ツールの応答を返し、そのあとのターンが終わったときに `listening` にする。

- 取りうる遷移は、`listening → (thinking) → speaking → listening` の繰り返し。`thinking` は省略されることがある。ツールの実行中にモデルが話し続ける場合は、`speaking` のまま変わらない。
- ツール呼び出しだけで音声が出ないターン(ツールの実行後に応答の音声が来る)では、`listening → thinking → speaking → listening` となる。
- クライアントは、これ以外の順序で `state` を受けても、エラーにしない(最後に受けた `state` に従う)。

## 4. クローズコード

| コード | 意味 |
|---|---|
| 1000 | 正常終了 |
| 4001 | 認証失敗 |
| 4002 | プロトコルバージョン非対応 |
| 4009 | 同一デバイスの新規接続により置換 |

## 5. シーケンス

### 5.1 会話の開始〜ツール実行〜終了(常時接続・全二重)
```
Client                          Server                        Gemini Live
  │ ── hello ───────────────────►│
  │ ◄───────────── hello.ack ────│
  │      (Standby: 待機)          │
  │ ── conversation.start ──────►│ ── open session ───────────►│
  │ ◄── conversation.started ────│   (Live 確立後。ここから listening)
  │ ── 0x01 audio ──────────────►│ ── realtime audio ─────────►│
  │ ── 0x03 jpeg (1fps) ────────►│ ── realtime video ─────────►│
  │ ◄── transcript(user, turn 1)─│ ◄── input transcription ────│
  │ ◄── state: thinking ─────────│
  │ ◄── tool_call ───────────────│ ◄── tool call ──────────────│
  │ ── tool_result ─────────────►│ ── tool response ──────────►│
  │ ◄── state: speaking ─────────│   (最初の 0x02 の直前)
  │ ◄── 0x02 audio ──────────────│ ◄── audio out ──────────────│
  │ ◄── transcript(agent, turn 1)│ ◄── output transcription ───│
  │ ◄── state: listening ────────│ ◄── turn complete ──────────│   (音声を送り切った後)
  │ ── conversation.stop ───────►│ ── close session ──────────►│
  │ ◄── conversation.ended ──────│   (reason: client_request)
```

### 5.2 割り込み
- `open` モード: ユーザーが話し始めた場合(Gemini の VAD による割り込み)、サーバーが `audio.flush` + `state: listening` を送る。
- ボタン単押し(全モード共通): クライアントが `interrupt` を送り、同時にローカルの再生キューを破棄する。サーバーは以降の `0x02` 送出を止め、`audio.flush` を返す。

### 5.3 スナップショット
- `take_snapshot` ツールが呼ばれたら、クライアントは高解像度のJPEG(長辺は `hello.ack.video.snapshot_max_edge` 以下)を **`0x04`(スナップショット)で1枚**送った後に `tool_result` を返す。
- サーバーは `tool_result` を受けた時点で、**受信済みの `0x04` フレームを、Gemini への tool response の `parts`(画像の `inline_data`)に載せて返す**。**実測で、スナップショットを映像(`send_realtime_input`)や会話の内容(`send_client_content`)として別に送っても、ツール応答の後の応答には反映されなかった**(ストリームを止めて、6秒空けても同じ)。ツール応答の `parts` に載せたときだけ、新しい画像の内容を答えた。`0x03`(ストリーム)のフレームとは区別されるので、取り違えない。
- 同じ `call_id` に対する `0x04` は1枚だけ。`tool_result` より前に届いた `0x04` を、その呼び出しのスナップショットとみなす。`tool_result`(`ok: true`)を受けたのに `0x04` が届いていなければ、サーバーは Gemini にエラーを返す。
- `capabilities.video` が `none` のクライアントは、このツールを `hello.tools` に載せない(`image: true` のツールも同じ)。

#### image ツール(`image: true`。rev4)
- `take_snapshot` 以外にも、`hello.tools[].image: true` を宣言したツール(例: ESP32 の `take_photo`)は、`tool_result` の前に `0x04` を 1 枚送る。
- サーバーは、**`take_snapshot` の `0x04` だけを Gemini に渡す**(従来どおり)。**それ以外の image ツールの `0x04` は、サーバーが保存し、Gemini には渡さない。** そのツールの結果は `{"path": "<保存先の相対パス>", "bytes": <サイズ>}` になる(THINKLET の `take_photo` の結果と同じ形)。呼び出し元(他のデバイスのエージェント)にも、画像は渡さない。
- `tool_result`(`ok: true`)を受けたのに `0x04` が無ければ、失敗として扱う(`take_snapshot` と同じ)。保存に失敗したときも失敗。
- **`0x04` には `call_id` がない**ため、サーバーは**宛先のデバイスごとに、image ツールの呼び出しを 1 件ずつ**にする(前の呼び出しが終わるまで、次を送らない)。呼び出しが期限切れ・取り消しになった後は、遅れて届く `0x04` を次の呼び出しのものと取り違えないよう、その宛先からの `tool_result` が届くか、短い猶予(既定 3 秒)が過ぎるまで、次の image ツールの呼び出しを待たせる。**クライアントは、撮影の期限(5 秒)を守り、期限切れなら `0x04` を送らず、`ok: false` を返す。**
- 待機中のデバイスにも、他のデバイスからの image ツール(`remote: true`)を送ってよい(§6)。
- **rev3 のサーバーとの組み合わせ**: rev3 のサーバーは `image` を知らず、image ツールの `0x04` を捨てたまま `ok` を返してしまう(AI が「保存した」と答える)。`image: true` を宣言するクライアントは、**rev4 のサーバーと同時に更新する**。
- Gemini へ渡す方式は、実測で検証済み(`spikes/gemini-live/`)。

### 5.4 ESP32・半二重(常時接続)
```
Client                          Server                        Gemini Live
  │ ═ WebSocket connect ════════►│   (起動時・再接続時のみ)
  │ ── hello ───────────────────►│
  │ ◄───────────── hello.ack ────│
  │      (Standby: 待機。接続は維持)
  │ ── conversation.start ──────►│ ── open session ───────────►│
  │      (mode 省略 = half_duplex)│
  │ ◄── conversation.started ────│   (この後からマイクを開く)
  │ ── 0x01 opus ───────────────►│ ── (decode, 16kHz) ────────►│
  │ ◄── state: thinking ─────────│
  │ ◄── state: speaking ─────────│
  │ ◄── 0x02 opus ───────────────│ ◄── audio out (24kHz) ──────│
  │      (再生中は 0x01 を送らない) │
  │ ◄── state: listening ────────│   (音声を送り切った後)
  │      (再生キューが空 + ガード後に 0x01 再開)
  │ ── conversation.stop ───────►│ ── close session ──────────►│
  │ ◄── conversation.ended ──────│
  │      (Standby に戻る。接続は維持)
```
- 会話ごとの接続(接続を維持しない)を使う機種は、`conversation.start` の前に接続し、会話終了後に切断する。その機種はデバイス間操作の対象にならない(§1)。

### 5.5 デバイス間操作(A が B のツールを呼ぶ)
```
デバイスA                  Server                    Gemini(Aの会話)         デバイスB(Standby でも可)
  │ ── 0x01 audio ────────►│ ── audio ──────────────►│
  │  「Bの音量を下げて」     │ ◄── tool call: list_devices ──│
  │                        │  (サーバーが権限・オンラインを確認)
  │                        │ ── tool response ───────►│
  │                        │ ◄── tool call: call_device_tool(B, set_volume, ...) ──│
  │                        │ ── tool_call(origin=A) ──────────────────────────────►│
  │                        │ ◄───────────────────────────────── tool_result ───────│
  │                        │ ── tool response ───────►│
  │ ◄── 0x02 audio ────────│ ◄── audio out ───────────│
  │  「音量を下げました」    │
```
- `list_devices` と `call_device_tool` は、**サーバーが Gemini に渡すツール**であり、クライアントのプロトコルには現れない(§7)。
- B は通常の `tool_call` として受け、`origin` の有無以外は同じように実行する。

## 6. 実装上の約束
- 上り音声は会話中のみ送る。Standby では `0x01`/`0x03`/`0x04`(スナップショット / 写真。`take_snapshot` と image ツールの応答を除く。image ツールは、他のデバイスからの呼び出しで、待機中にも動く)を送らない。マイク・カメラの取り込み自体も、会話中以外は行わない。
- **`conversation.started` を受けるまで、`0x01`/`0x03` を送らない。** サーバーは、`conversation.started` を送る前に届いた `0x01`/`0x03` を破棄する(`0x04` は、保留中の `take_snapshot` / image ツールの呼び出しがあれば、会話の状態にかかわらず受理する。§5.3)。
- `hello.device.id` は `Device-Id` ヘッダと一致させる(§1)。
- 未知の `type` は無視してログに残す(前方互換)。
- `call_id` はサーバーが採番し、一意とする。
- サーバーは `hello` の `codec` / `sample_rate` / `frame_ms` / `capabilities` を検証し、扱えなければ `error(unsupported, fatal)` を返す。
- **Opus の固定パラメータ**(クライアント・サーバーで同じ値を使う):
  - サンプルレート 24000 Hz、モノラル、フレーム長 60 ms(ESP32。`hello.audio.frame_ms`)
  - application は **AUDIO**(VoIP ではない。上流の xiaozhi-esp32 と同じ)
  - ビットレートは **24〜32 kbps の固定**(AUTO は使わない。帯域が読めないため)
  - complexity は 0〜2、DTX と FEC はオフ
  - 1パケットの最大サイズの目安は 400 バイト

## 7. デバイス間操作

デバイスAのエージェントが、デバイスBのツールを実行できる。**デバイス同士は直接つながらず、すべてサーバーが中継する。**

### 7.1 Gemini に渡されるメタツール(サーバーが追加)
クライアントが `hello.tools` に載せるものではなく、サーバーが会話中の Gemini に追加で渡す。

| ツール | 引数 | 内容 |
|---|---|---|
| `list_devices` | なし | 同じグループのデバイスの一覧を返す。各デバイスの `device`(呼び名)、`aliases`、`type`、`online`、`tools`(`remote: true` のツールの名前・説明・引数スキーマ) |
| `call_device_tool` | `device`(呼び名またはエイリアス)、`tool`、`args` | 指定したデバイスのツールを呼び、その `tool_result` を返す |

- 自分自身は一覧に含まれない(自分のツールは通常のツールで呼ぶ)。
- 呼び名は、デバイス設定(サーバーの `devices.yaml`)で決める。クライアントは名前を宣言しない。

### 7.2 サーバー内で処理するエラー
次のエラーは、クライアントには送らず、**Gemini へのツール応答としてエラーを返す**。エージェントがユーザーに状況を伝えられるようにする。

| code | 意味 |
|---|---|
| `target_not_found` | 該当する呼び名のデバイスがない |
| `target_offline` | デバイスが接続していない(会話ごとの接続のデバイスを含む) |
| `target_forbidden` | グループが違う、または対象のツールが `remote: false` |
| `target_timeout` | 相手が `tool_timeout_ms` 以内に応答しない |
| `target_error` | 相手が `ok: false` を返した(`error` の内容を伝える) |

### 7.3 同じグループでは、同時に会話できるのは1台
- 近くにある複数のデバイスが同時に会話すると、互いの音を拾って混乱する。サーバーはグループ単位で、**会話中のデバイスを1台に制限できる**(`exclusive_conversation`)。
- 会話中に同じグループの別のデバイスが `conversation.start` を送ったときの扱いは、サーバーの設定 `exclusive_policy` で決まる。
  - **`first`(先勝ち。既定)**: 後から開始しようとした方を断る。サーバーは、その `conversation.start` に `conversation.started` を送らず、`error(busy)`(`fatal: false`)を返す。接続は維持され、Session は Standby のまま。先の会話は影響を受けない。クライアントは Standby に戻り、「使用中」を通知する(自動で再試行しない。先の会話が終わっても、サーバーから通知はしない。使う人が押し直す)。
  - **`latest`(後勝ち)**: 後から開始した方を優先する。先の会話は `conversation.ended`(`reason: preempted`)で終了させる。
- **2台がほぼ同時に `conversation.start` を送っても、互いに中断し合わない。** サーバーは、グループ単位で `conversation.start` の処理を**直列化**する(先に処理された方が会話中として登録される。`first` では後の方が `busy`、`latest` では後の方が先の方を `preempted` にする。両方が終わることも、両方が会話中になることもない)。
- デバイス間操作(§5、`call_device_tool`)は、会話に数えない。相手が会話中でも Standby でも呼べる。
- 中断された側が、その後に `conversation.stop` を送っても、サーバーは無視する(§3.1。エラーにしない)。
- この設定が無効なグループでは、同時に会話してよい(その場合の混信は運用で避ける)。

### 7.4 今回やらないこと(余地のみ)
- **別のデバイスに喋らせる**(Standby のデバイスへ、サーバーから音声を送って再生させる)。`announce` のようなメッセージを将来追加できるよう、未定義のまま空けておく。
- 他のデバイスの会話への割り込み、グループをまたぐ操作。

## 付録A. xiaozhi プロトコルとの対応と相違点

xiaozhi-esp32 / xiaozhi-esp32-server のソース(ローカル)を確認した上での対応。互換アダプタは作らない(このプロトコルのスコープ外)。

| xiaozhi | このシステム | 備考 |
|---|---|---|
| `hello`(`audio_params`、`features`) | `hello` / `hello.ack` | xiaozhi は上り16kHz・Opus・60msをビルド時固定で送る。本仕様は宣言制 |
| `listen` `start` / `stop` + `mode` | `conversation.start` / `stop` + `mode` | `auto` ≒ `half_duplex`、`realtime` ≒ `open`、`manual` ≒ `push_to_talk`(予約) |
| `abort` | `interrupt` | |
| `stt` | `transcript`(role=user) | |
| `tts` `start` / `stop` / `sentence_start` | `state`(speaking / listening)+ `transcript`(role=agent) | |
| `mcp`(JSON-RPC。`tools/list` はページング付き) | `hello.tools` + `tool_call` / `tool_result` | デバイスにMCPの実装が不要 |
| `llm`(emotion)、`system`、`alert`、`custom` | なし | 必要になったら `notify` 等を追加 |
| バイナリ v1(生Opus)/ v2 / v3 | 先頭1バイト種別 | 映像(`0x03`)を載せるため |
| 映像: ツール `take_photo` が別途 HTTP POST | `0x03` でWebSocket上を送る | 経路を増やさない |
| ヘッダ `Device-Id`(MAC)、`Client-Id`(UUID) | 同じ(`Client-Id` は任意) | |
| 会話ごとに接続を開閉 | 常時接続と会話ごと接続の両方。デバイス間操作の対象は常時接続のみ | xiaozhi 標準は会話ごと。本システムの ESP32 は常時接続 |
| (なし) | デバイス間操作(`tools[].remote`、`tool_call.origin`、メタツール) | xiaozhi にはない |
