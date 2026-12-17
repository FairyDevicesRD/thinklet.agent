# thinklet.agent.server

[English](README.en.md) | 日本語

**THINKLETとESP32の小型デバイスを、Gemini Live API の音声対話につなぐサーバー。**
話しかけると答え、「音量を下げて」「写真を撮って」でデバイスを操作し、「アトムの音量を下げて」のように**別のデバイスのエージェントを介して、離れたデバイスを操作**できます。

- 音声から音声への対話(Gemini Live API。Vertex AI + ADC)。ユーザーが話しかけて割り込める
- **種類の違うデバイスを、同じサーバー・同じプロトコルで**: THINKLET(Android、全二重、映像つき)と ESP32(AtomS3R Cam。Opus、半二重、音声と映像)
- **デバイス間操作**: あるデバイスのエージェントが、同じグループの別のデバイスのツールを呼ぶ(権限・オンライン状態・同時会話をサーバーが管理。同じグループで会話できるのは1台で、既定は先に会話している方を優先し、後からは断る(`exclusive_policy`))
- カメラ映像を見て答える(連続映像で文脈をつくり、「いま撮って」はスナップショットで最新を渡す)
- 10 分を超える会話も、再接続(セッション再開)で続く

## 主な機能

- Gemini Live(Vertex AI + ADC)との音声対話、Opus、半二重、ツール(`tool_call` / `tool_result`)、スナップショット、映像
- デバイス間操作、同時会話の制限、手動の中断
- **プレビューページ**(`/preview`。会話中の映像を、ブラウザで見る。`PREVIEW_TOKEN` を設定したときだけ有効)
- **写真の保存**(`image: true` のツール。ESP32 の `take_photo`。サーバーの `PHOTO_DIR` に保存)
- 10 分を超える会話の再接続、無操作タイムアウト、同じ ID の再接続の置き換え
- Gemini なしで動かせるモックサーバーと、シナリオの自動確認(`scripts/demo_check.py`)

## 全体の構成

```mermaid
flowchart LR
  subgraph Clients[クライアント]
    T["THINKLET<br/>(Android: マイク・スピーカー・カメラ)"]
    E["ESP32<br/>(AtomS3R Cam + Echo Base: Opus・半二重)"]
  end
  subgraph Server["thinklet.agent.server(このリポジトリ)"]
    WS["/v1/ws<br/>認証・Session"]
    TB["ToolBridge<br/>tool_call ⇄ tool_result"]
    RR["RemoteToolRouter<br/>list_devices / call_device_tool"]
    AU["音声パイプライン<br/>Opus・pacer・半二重"]
    LB["LiveBridge<br/>再接続・中断"]
  end
  G["Gemini Live API<br/>(Vertex AI)"]
  T <-- "WebSocket<br/>音声・映像・JSON" --> WS
  E <-- "WebSocket<br/>Opus・JSON" --> WS
  WS --- TB
  WS --- AU
  TB --- RR
  AU --- LB
  TB --- LB
  LB <-- "音声・映像・ツール" --> G
```

### 3 つのリポジトリの関係

| リポジトリ | 役割 |
|---|---|
| `thinklet.agent.server`(このリポジトリ) | サーバー本体。**プロトコルの正本(`protocol/`)を持つ** |
| [`thinklet.app.agent`](https://github.com/FairyDevicesRD/thinklet.app.agent) | THINKLET(Android)のクライアントアプリ |
| [`thinklet.agent.esp32`](https://github.com/FairyDevicesRD/thinklet.agent.esp32) | ESP32(AtomS3R Cam + Atomic Echo Base)のファームウェア |

- **プロトコル**(WebSocket。テキストの JSON と、種別つきのバイナリフレーム)の正本は、このリポジトリの [`protocol/`](protocol/01-protocol.md)(JSON Schema と、検証用の golden JSON つき)。リビジョンは `protocol/PROTOCOL_REVISION`(現在 1.0-rev4)。変更したら、`protocol/` を 2 つのクライアントのリポジトリに同期する。
- クライアントは `Device-Id` と `Authorization: Bearer <token>` で接続し、`hello` で自分の能力(音声の形式、映像、ツール)を宣言する。サーバーは、その宣言に合わせて動く。
- サーバーと ESP32 は、**同時に更新する**(rev4 の `image` ツールは、古いサーバーでは正しく扱われない)。

## 動かしてみる

### 必要なもの

- **サーバーを動かす環境**: Python 3.12 以降、[uv](https://docs.astral.sh/uv/)、Opus のライブラリ(Mac は `brew install opus`、Debian 系は `apt install libopus0`)。
- **Gemini につなぐとき**(下の「2.」): Google Cloud のプロジェクト(Vertex AI を使える状態)と、`gcloud` コマンド(ADC の設定に使う)。API キーは使わない。
- **実機でつなぐとき**: THINKLET([開発者向けのサイト](https://fairydevicesrd.github.io/thinklet.app.developer/))と、ESP32(AtomS3R Cam + Atomic Echo Base)。クライアントは、別のリポジトリ(下の「関連リポジトリ」)にある。実機がなくても、下の「1.」「3.」で、サーバーの動作とクライアントの開発ができる。
- モックの応答音声と、`demo_check.py --mode live` の発話の生成には、macOS の `say` と `ffmpeg` を使う(それ以外の機能には要らない)。

### 1. Gemini なしで(数秒。認証不要)

```bash
uv sync
uv run python scripts/demo_check.py        # 3つのシナリオを、複数のテストクライアントで通して検証する
uv run pytest -q                           # テスト
```

`demo_check.py` は、THINKLET・ESP32・デバイス間操作のシナリオを再現し、期待する `tool_call` / `state` / `transcript` などを自動で検証して、成功・失敗と各ステップの時間を出す。Gemini の部分だけを台本どおりの偽物にして、サーバー本体の処理は本物で動かす。

### 2. Gemini(Vertex AI)につなぐ

モデルは、既定で `gemini-3.8-live`(`us-central1`)。
```bash
cp config/devices.example.yaml config/devices.yaml      # デバイスの id・token・呼び名・グループ
cp .env.example .env                                    # GOOGLE_CLOUD_PROJECT などを書く
gcloud auth application-default login                   # ADC(API キーは使わない)
uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8081
```

クライアントは `ws://<サーバーの IP>:8081/v1/ws` に接続する。`Device-Id` と `Authorization: Bearer <token>` の組で認証する。

**設定**(`.env`。サンプルは [`.env.example`](.env.example)):

| 変数 | 意味 | 既定 |
|---|---|---|
| `GOOGLE_CLOUD_PROJECT` | Google Cloud のプロジェクト ID(必須) | — |
| `GOOGLE_CLOUD_LOCATION` | Vertex AI のロケーション | `us-central1` |
| `GEMINI_LIVE_MODEL` | Live API のモデル | `gemini-3.8-live` |
| `GEMINI_LIVE_VOICE` | 声(Aoede、Kore など。聴き比べは `scripts/voice_samples.py`) | モデルの既定 |
| `SERVER_HOST` / `SERVER_PORT` | 待ち受け | `0.0.0.0` / `8080` |
| `DEVICES_FILE` | デバイスの設定 | `config/devices.yaml` |
| `PREVIEW_TOKEN` | プレビューページの合言葉(**16 文字以上**)。**未設定なら、プレビューは無効**(404) | 未設定 |
| `PHOTO_DIR` | image ツール(`take_photo`)の写真の保存先。相対なら、リポジトリ直下から | `photos/` |
| `TOOL_TIMEOUT_MS` / `CONVERSATION_IDLE_TIMEOUT_MS` | ツールの応答待ち / 無操作で会話を終えるまで | 15000 / 120000 |

**デバイスの設定**(`config/devices.yaml`。サンプルは [`config/devices.example.yaml`](config/devices.example.yaml)): デバイスごとに `id`(`Device-Id`)、`token`、呼び名(`name` / `aliases`)、`group`、`persona`(エージェントの人格)、`video`(映像の設定)を書く。グループには、同時に会話できるのを1台に制限する `exclusive_conversation` と、その方針 `exclusive_policy`(`first`: 先に会話している方を優先し、後からは断る。`latest`: 後から始めた方を優先)を指定できる。詳しくは、サンプルのコメントと、[`protocol/01-protocol.md`](protocol/01-protocol.md) の §7.3。
実 Gemini での通し確認: `uv run python scripts/demo_check.py --mode live`(ADC が必要。macOS の `say` で発話を作る)。

**Wi-Fi が使えないとき**: 使える Wi-Fi がないときは、スマホのテザリングに、Mac(サーバー)、THINKLET、ESP32(2.4GHz)の3台をつなぐ。IP が変わるので、クライアントの接続先を書き換える。サーバーは `0.0.0.0` で待ち受けているので、再起動は要らない。手順と所要時間は、[運用手順書の §8](docs/runbook.md) を参照。起動・停止・ログの見方・トラブル対処・運用前のチェックリストも、同じ文書にある。

### 3. クライアントの開発用: モックサーバー

```bash
uv run python scripts/make_mock_assets.py        # 初回だけ(約10秒)。応答の音声を生成する
uv run python scripts/mock_server.py --port 8080
```

Gemini も ADC も使わず、プロトコルの規則どおりに応答する([`docs/mock-server.md`](docs/mock-server.md))。クライアントが、サーバー本体の完成を待たずに開発できる。
応答の音声は、リポジトリに含めていない。`make_mock_assets.py` が、**macOS の `say` と `ffmpeg`** で生成する(macOS 以外では、macOS で作ったものをコピーする)。アセットがないと、モックは「先に `make_mock_assets.py` を実行」と出して終わる。他のテストは、アセットなしでも通る(モックのテストだけ、スキップされる)。

### 手動で話してみる

```bash
uv run python scripts/test_client.py --wav in.wav --out response.wav --url ws://127.0.0.1:8081/v1/ws
# --codec opus --mode half_duplex で ESP32 の挙動、--tools / --status-tool / --snapshot-jpeg でツールと映像
```

### プレビューページ(AI の視点)

`PREVIEW_TOKEN`(16 文字以上)を設定して起動し、ブラウザで `http://<サーバー>:8081/preview` を開く。ユーザー名は任意、パスワードに `PREVIEW_TOKEN` を入れる(HTTP Basic)。会話中のデバイスの映像(AI に送っている最新のフレーム。約 1 秒ごと)が見える。会話が終わると「カメラは止まっています」になる(会話外の映像は、保存も表示もしない。メモリだけ)。

- **平文の HTTP なので、LAN 内だけで使う**(デバイスの `ws://` と同じ前提)。合言葉を持つ人には、THINKLET の装着者の視界も見える。
- 止まった映像を生の映像と見間違えないよう、最後のフレームからの経過秒を出す。

### 写真の保存(image ツール)

`hello.tools[].image: true` のツール(ESP32 の `take_photo`)の写真は、サーバーが `PHOTO_DIR/<デバイス名>/<UTC の日時>.jpg` に保存する(自動では消えない。容量は運用で管理する)。結果は `{"path", "bytes"}`。呼び出し元(他のデバイスのエージェント)にも、Gemini にも、画像は渡さない(見せるのは `take_snapshot`)。

- **サーバーと ESP32 は、同時に更新する**(古いサーバーは `0x04` を捨てたまま成功を返す)。
- 既知の制約: 呼び出し元の会話が先に終わると、シャッター音は鳴ったのに、保存されないことがある。
- デバイス名は、`[A-Za-z0-9._-]` 以外を `-` に置き換える(MAC の `:` は `-`)。

## 使い方の例

1. **THINKLET**: ボタンを押して話しかける → 映像を見て説明 → 「音量を下げて」(ツール)→ 「録画を始めて」→ 「この部品の名前は?」(スナップショット)
2. **ESP32**: ボタンを押して話しかける(音声で応答。映像は見える)→ 話している途中で押すと中断
3. **デバイス間操作**: THINKLET に「アトムの音量を下げて」→ 待機中の ESP32 が操作される。ESP32 に「シンクレットで録画を始めて」→ THINKLET が録画を始める(同時に会話できるのは1台)

## ドキュメント

| 文書 | 内容 |
|---|---|
| [`protocol/01-protocol.md`](protocol/01-protocol.md) | **プロトコルの仕様**(接続、フレーム、メッセージ、`state` の規則、デバイス間操作) |
| [`spikes/gemini-live/README.md`](spikes/gemini-live/README.md) | Gemini Live の挙動を実測した検証コードと、その結果の要点 |
| [`docs/runbook.md`](docs/runbook.md) | 運用手順(起動、ログ、トラブル対処、チェックリスト、テザリングへの切り替え) |
| [`docs/mock-server.md`](docs/mock-server.md) | モックサーバー |

## ディレクトリ

```
protocol/                  プロトコルの正本(01-protocol.md、schemas/、examples/)
src/thinklet_agent_server/ サーバー本体
  session/                   Session、ToolBridge、state の送出規則、グループの排他
  live/                      Gemini Live への接続、再接続、設定の組み立て
  audio/                     Opus、下り音声の送出ペース制御
  remote/                    デバイス間操作(メタツール、ルーター、権限)
  preview/                   プレビューページ(最新フレームの保持、HTML)
  photos/                    image ツールの写真の保存
  devices/                   devices.yaml の読み込みと認証
docs/                      設計資料
scripts/                   demo_check.py、mock_server.py、test_client.py
spikes/gemini-live/        Gemini Live の挙動を確かめた検証コード
tests/                     テスト(プロトコルの golden JSON、各コンポーネント、シナリオの通し)
config/                    devices.example.yaml
```

## 設計の要点

- **Gemini の挙動は、実測を前提にしている。** たとえば、ツール呼び出しの時点で `turnComplete` が届くこと、スナップショットはツール応答の画像に載せたときだけ反映されること、接続が約 10 分で切れること(再開ハンドルで続けられる)。詳細は [`spikes/gemini-live/README.md`](spikes/gemini-live/README.md)。
- **システムプロンプトで、Gemini のツールの使い方を方向づけている**(`live/config_builder.py`)。
  - 「いま何が写っている?」のように、見て答える依頼は `take_snapshot`。写真を残す依頼(「撮影して」「写真を保存して」)は、`take_photo` を宣言したデバイスでは `take_photo`(保存)。端末の状態(電池残量など)は推測せずツール。
  - 音量は、同じツールを繰り返し呼ばず、1回で済ませる。他のデバイスの名前が出たときだけ `call_device_tool`。
  - 同じツールを10秒に4回を超えて呼ぼうとしたら、サーバーがデバイスに送らず、Gemini に止めさせる。
  - 会話の開始時に、同じグループの接続中のデバイスとツールをプロンプトに載せ、`list_devices` の往復を省く。
- **Session が 1 接続を持つ**(待機と会話の 2 つの状態)。会話中だけ Gemini Live に接続し、待機中は音声も映像も送らせない。`SessionManager` が、`Device-Id` ごとの接続(同じ ID の再接続は、古い方を 4009 で閉じて置き換える)と、グループの排他を管理する。
- **`ToolBridge` が、`tool_call` / `tool_result` を中継する**。自分の会話の Gemini からの呼び出しも、他のデバイスからの呼び出しも、同じ仕組みで宛先のデバイスに送る。`take_snapshot` の画像は Gemini に渡し、`take_photo` など `image: true` のツールの画像は、サーバーが保存する(宛先ごとに 1 件ずつ実行する)。
- **`state` と `transcript` は、サーバーが規則に従って送る**(`session/state_emitter.py`)。クライアントは、Gemini の細かいイベントを知らなくてよい。
- **同時会話の制限と再接続**: グループ単位で、同時に会話できるのを 1 台に制限できる。接続は約 10 分で切れるので、`LiveBridge` が再開ハンドルで再接続する。
- **公開の範囲**: `/v1/ws` は、`devices.yaml` に登録した `(Device-Id, token)` だけを受け付ける。プレビューページと `ws://` は平文なので、LAN 内で使う(インターネットに出すときは、TLS を終端するリバースプロキシを置く)。
- **認証は ADC。** API キー・トークンは使わず、`devices.yaml` と `.env` はコミットしない。ログに、音声・映像の内容は出さない。
- **テスト**: 単体、プロトコルの golden JSON の検証、Gemini をモックした結合、シナリオの通し(`demo_check.py`)。`uv run pytest` で実行する(モックの音声アセットがないと、モックのテストはスキップされる)。

## 関連リポジトリ

- [`thinklet.app.agent`](https://github.com/FairyDevicesRD/thinklet.app.agent) — THINKLET アプリ(Android)
- [`thinklet.agent.esp32`](https://github.com/FairyDevicesRD/thinklet.agent.esp32) — ESP32 ファームウェア(AtomS3R Cam + Atomic Echo Base)

## ライセンス

MIT ライセンス([`LICENSE`](LICENSE))。Copyright (c) 2026 Fairy Devices。

使っている第三者のソフトウェアと、そのライセンス・帰属は、[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) を参照。
