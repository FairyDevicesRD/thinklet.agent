# THINKLET AI エージェントシステム 全体設計

> 目的と読者: システム全体の目的、構成、設計判断、操作モデル、使い方の例を説明する。このリポジトリを初めて読む利用者・開発者・貢献者が、最初に読む文書。

THINKLET を音声・映像のインターフェースとする、AI 対話エージェントシステム。同じサーバー・同じプロトコルで、ESP32 系の小型デバイス(M5Stack)もクライアントにできる。

## 関連文書

| ファイル | 内容 | 対象ディレクトリ |
|---|---|---|
| `00-overview.md` | 本書。全体像 | 全体 |
| `01-protocol.md` | WebSocket プロトコル仕様(JSON Schema と golden JSON は、ルートの `protocol/`) | 全体 |
| `02-server-design.md` | サーバー設計 | `server/` |
| `03-client-design.md` | THINKLET クライアント設計 | `thinklet/` |
| `04-actuator-reference.md` | Actuator(別のリポジトリ)から流用した知見 | `thinklet/` |
| `05-esp32-firmware-design.md` | ESP32 ファームウェア設計(xiaozhi-esp32 の調査結果を含む) | `esp32/` |

運用手順書は、`server/docs/runbook.md`、`thinklet/docs/operations.md`、`esp32/docs/demo-runbook.md`。

プロトコルを変更するときは、`protocol/` を正として、3 つのディレクトリを同じ変更でそろえる。

## 1. 目的とスコープ

現場作業支援を想定し、ハンズフリーで対話できる AI エージェントを THINKLET 上に実現する。次のことができる。

1. ボタン 1 つで会話を開始・終了できる(待機モード ⇄ 会話モード)
2. 音声に加えてカメラ映像を AI が理解する(「この部品は何?」)
3. AI が THINKLET 自身を操作できる(音量変更、撮影、録画、アプリ起動)
4. 同じサーバーに、AtomS3R Cam + Atomic Echo Base(音声と映像、画面なし)も接続して対話できる(複数のクライアント種別・複数台の接続)
5. **デバイス間操作**: あるデバイスに話しかけて、別のデバイスを操作できる(例: THINKLET に「アトムの音量を下げて」、Atom に「シンクレットで録画を始めて」)

### クライアントの種別

| クライアント | 入力 | 備考 |
|---|---|---|
| THINKLET(`thinklet/`) | 音声 + 映像(ストリーム、スナップショット) | PCM、全二重、常時接続。呼び名「シンクレット」。OS は Fairy OS(AOSP ベース、Android アプリと互換。Android 8.1 相当) |
| AtomS3R Cam + Atomic Echo Base(`esp32/`) | 音声 + 映像(ストリーム、スナップショット。センサー GC0308 のため**最大 640x480**。画面なし) | Opus、半二重、外付けボタン 1 つ(HY2.0 の G2)、常時接続。呼び名「アトム」 |

呼び名は、サーバーの `devices.yaml` の `name` と `aliases` で決める。

### スコープ外

- 別のデバイスに喋らせる(`announce`。待機中のデバイスへ音声を送って再生する)。プロトコルに余地のみ残してある
- 他のデバイスの会話への割り込み、グループをまたぐ操作
- 本番のホスティング(ローカルでの起動を前提とする)
- ウェイクワード
- ESP32 の OTA、Wi-Fi プロビジョニング用のスマホアプリ
- ESP32 の高解像度の映像(AtomS3R Cam のセンサー GC0308 は 0.3MP で、長辺 640 まで。1280 のスナップショットは出せない)
- ESP32 の IMU(BMI270)のタップによる入力(入力は `ButtonGesture` のイベントに抽象化してあるので、あとから足せる)
- xiaozhi 互換アダプタ(既製ファームウェアの接続)。ファームウェアを新規に作るため不要

## 2. 構成

```text
[THINKLET]                                       [PC / クラウド]
 ┌────────────────────────────┐   WebSocket    ┌──────────────────────────┐
 │ thinklet/                   │◄══════════════►│ server/                   │
 │  ボタン/状態機械            │ JSON + バイナリ  │  セッション管理            │
 │  音声入出力(PCM)           │ (音声/JPEG)     │  Gemini Live ブリッジ      │──► Gemini Live API
 │  カメラ(映像/撮影/録画)     │                 │  音声コーデック(Opus/PCM)  │
 │  端末操作ツール(アプリ内)    │                 │  デバイス管理・認証         │
 └────────────────────────────┘                 └──────────────────────────┘
                                                          ▲
[AtomS3R Cam + Atomic Echo Base]                          │ WebSocket
 ┌────────────────────────────┐                           │ JSON + バイナリ(音声/JPEG)
 │ esp32/                      │◄══════════════════════════╝
 │  外付けボタン1つ/状態機械    │
 │  音声入出力(Opus)           │
 │  カメラ(JPEG、最大 640x480) │
 │  通知は効果音のみ(画面なし)   │
 │  端末操作ツール(ファーム内)   │
 └────────────────────────────┘
```

| ディレクトリ | 役割 |
|---|---|
| `thinklet/` | THINKLET 上のクライアントアプリ。音声・映像の入出力、ボタン制御、サーバー通信、端末操作ツールの実行 |
| `esp32/` | AtomS3R Cam + Atomic Echo Base 用ファームウェア(ESP-IDF)。音声入出力、カメラ映像、外付けボタン制御、効果音による通知、サーバー通信、端末操作ツールの実行 |
| `server/` | 対話オーケストレーション。Gemini Live API との橋渡し、ツール呼び出しの中継、デバイス認証 |
| `protocol/` | プロトコルの JSON Schema、サンプルメッセージ(golden JSON)、`PROTOCOL_REVISION` |

`thinklet.app.actuator`(別のリポジトリ)は、Android 上で MCP ツールとして端末を操作する別のアプリで、このシステムでは使わない。実装の参考にしている(`04-actuator-reference.md`)。

## 3. 主要な設計判断

| 項目 | 決定 | 理由 |
|---|---|---|
| AI エンジン | Gemini Live API(音声 to 音声) | 低遅延、割り込み・VAD 内蔵、function calling 対応 |
| サーバー言語 | Python(FastAPI + uvicorn、`google-genai`) | Live API の公式 SDK が最も充実 |
| 通信 | WebSocket 1 本(JSON 制御 + バイナリ音声/映像) | 実装が単純で、`ws://` で開発を始められ、TCP/443 で通りやすい。他方式との比較は §3.1 |
| 音声コーデック | `pcm16` と `opus` を `hello` で交渉。サーバーが変換する | THINKLET は PCM、ESP32 は帯域とメモリのため Opus |
| 音声のサンプルレート | 上りは `16000` または `24000` をデバイスが宣言する。下りは 24kHz | ES8311 は入出力を同一レートで動かすため、ESP32 側のリサンプルを不要にする |
| 映像 | `capabilities.video` = `none` / `snapshot` / `stream`。THINKLET は `stream`(会話中のみ低 fps)+ スナップショット | Live API は映像をフレーム列として受ける。カメラのない機種は `none` |
| 会話モード | `conversation.start` の `mode` = `open`(全二重)/ `half_duplex`(発話中は上り音声を止める)。`push_to_talk` は予約 | AEC がないデバイスは半二重で動かす。ESP32 は `half_duplex` |
| ツール実行 | クライアント内で実装する。MCP は経由せず、`hello.tools` で定義を送る | Actuator との連携を不要にし、ESP32 でも MCP の JSON-RPC 実装を不要にする |
| 接続モデル | THINKLET も ESP32 も**常時接続**。待機中も WebSocket を維持する(マイク・カメラのデータは送らない)。会話ごとの接続も許容するが、その機種はデバイス間操作の対象にならない | 待機中のデバイスにも指示を届けるため |
| Live セッション | 会話開始で開き、会話終了で閉じる | コスト管理 |
| 複数台 | 1 接続 = 1 セッション = 1 Live セッション。ツールはセッション単位で隔離する | THINKLET と ESP32 を同時に接続できる |
| デバイス間操作 | サーバーが中継する(§3.2) | デバイス同士を直接つながない。接続の増減に動的に対応できる |
| Gemini の接続 | Vertex AI + ADC(API キーは使わない)。既定のモデルは `gemini-3.8-live`、ロケーションは `us-central1`。環境変数 `GEMINI_LIVE_MODEL` / `GOOGLE_CLOUD_LOCATION` で切り替える | 実測で、`us-central1` では `gemini-3.8-live` に接続できた。`global` と `asia-northeast1` では接続できなかった |
| Live の設定 | `response_modalities=["AUDIO"]`、入出力の文字起こしを有効、コンテキスト圧縮(スライディングウィンドウ)とセッション再開を有効、VAD は既定 | 接続の寿命(約 10 分)に備える |
| THINKLET の通知 | THINKLET は画面のない首掛けデバイス。装着者へは、効果音、ローカル TTS(Josee TTS)の音声案内(エラー時)、カメラ LED(カメラ使用中)で伝える。画面は、scrcpy でミラーリングする開発者向けの表示(状態、字幕、ツールログ、AI に送ったフレーム) | 装着者は画面を見られないため。詳細は `03-client-design.md` |
| THINKLET の設定 | `agent_config.json`(`adb push`)> `BuildConfig`(`local.properties`)。設定画面は作らない。権限は `adb shell pm grant` で付与する | 画面のないデバイスのため。詳細は `03-client-design.md` |

### 3.1 通信方式の比較

| 方式 | 利点 | 採用しない理由 |
|---|---|---|
| **WebSocket(採用)** | 実装が単純。`ws://` で開発を始められる。TCP/443 で通りやすい。サーバー〜Gemini 間も WebSocket(Live API の標準) | — |
| WebTransport / QUIC | ストリーム間の HOL ブロッキングがない。データグラム、接続マイグレーション | Android のネイティブ向け公式 SDK がない。TLS が必須。UDP が通らない環境がある。LAN 内では利点が効かない |
| Media over QUIC(MoQ) | QUIC 上のメディア配信 | 仕様が 1.0 前で変動中。配信(pub/sub)寄りで、双方向の対話への適合は未確認 |
| WebRTC | Opus、ジッタバッファ、AEC が標準 | シグナリングと STUN/TURN が必要で、構成が大きく変わる。Android は公式配布が途絶え、コミュニティ製のライブラリに依存する |
| gRPC | 型付きの双方向ストリーミング | Android の導入コストが増える割に、利点が薄い |

- メッセージ層(JSON 制御 + 先頭 1 バイト種別のバイナリフレーム)は、トランスポートに依存しない形にしてある。載せ替えても、上位の設計はほぼ変わらない。
- 次の場合は、乗り換えを検討する。
  - エコーが実機で解決しない: WebRTC(LiveKit / Pipecat の Gemini Live 統合)
  - モバイル回線での運用(Wi-Fi ⇄ LTE の切替、ロス耐性が必要): WebTransport / MoQ
  - サーバー中継の遅延が問題になる: クライアントから Gemini へ直接接続(エフェメラルトークン。ツール仲介と認証の再設計が必要)

### 3.2 デバイス間操作

あるデバイス A のエージェントが、同じグループのデバイス B のツールを呼ぶ。仕様は `01-protocol.md` §7、サーバーの実装は `02-server-design.md`。

```text
デバイスA ──音声──► サーバー ◄──► Gemini(Aの会話)
                      │ ① Gemini が call_device_tool(B, ツール, 引数) を呼ぶ
                      │ ② 権限・オンライン状態を確認
                      ▼
デバイスB ◄─ tool_call(origin=A) ─┘ ③ B が実行し tool_result を返す
                                     ④ 結果が A の Gemini に戻る
```

| 項目 | 内容 |
|---|---|
| 経路 | すべてサーバー経由。デバイス同士は直接つながない |
| Gemini への見せ方 | 汎用メタツール `list_devices` / `call_device_tool`。呼ばれたときに動的に一覧を作る |
| 呼べるツール | デバイスが `remote: true` と宣言したものだけ(既定 `false`) |
| 権限 | 同じ `group` のデバイス同士のみ |
| 待機中のデバイス | 常時接続のため、待機中でも `tool_call` を受けて実行する。マイクとカメラは動かさない |
| 呼ばれた側の振る舞い | 原則、**効果音・音声を鳴らさない**(近くのデバイスのマイクへの混入を防ぐ)。ESP32 は画面がないため、通知しない。**例外: カメラを使うツール(THINKLET の録画・撮影、ESP32 の `take_photo`)は、必ず知らせる**(装着カメラの無通知の撮影を防ぐ。THINKLET は短い通知音とカメラ LED、ESP32 は LED がないのでシャッター音) |
| 同時会話 | `exclusive_conversation` が有効なグループでは、会話中のデバイスを 1 台に制限する。方針は `exclusive_policy` で選ぶ(下記) |

`exclusive_policy`:

- **`first`(既定。先勝ち)**: 会話中のデバイスがあれば、後から `conversation.start` を送ったデバイスに `error(busy)` を返して断る(先の会話は続く)。クライアントは待機に戻り、「使用中」を音で知らせる。
- **`latest`(後勝ち)**: 後から開始した方が優先で、先の会話は `preempted` で終了する。

ロックは、会話の終了・切断・`idle_timeout`(120 秒)などで必ず解放する。

## 4. 操作モデル

### THINKLET

```
Standby(待機) ──center単押し──► Conversation(会話: Listening ⇄ Thinking ⇄ Speaking)
     ▲                                  │
     └── center長押し / 無操作タイムアウト ──┘
```

| 入力 | 待機中 | 会話中 |
|---|---|---|
| center 単押し | 会話開始 | エージェントの発話を中断(割り込み) |
| center 長押し | なし | 会話終了 |
| left / right | 音量 −/+ | 音量 −/+ |

待機中は、マイク・カメラのデータを一切送らない。

### AtomS3R Cam + Atomic Echo Base(外付けボタン 1 つ)

AtomS3R Cam 本体には、リセット以外のボタンがない。ボタンは、HY2.0 ポートの G2 と GND の間に付ける外付けの 1 つだけ(押すと GND につながる単純なボタン)。THINKLET の center と同じ割り当てにする。

| 入力 | 待機中 | 会話中 |
|---|---|---|
| 単押し | 会話開始 | エージェントの発話を中断(割り込み) |
| 長押し | なし | 会話終了 |

- 半二重のため、エージェントが話している間はマイクを止める。話を遮るには単押しで中断する。
- 音量は音声指示(ツール `set_volume`)で変える。音量ボタンはない。
- 画面もユーザー LED もない(内蔵の LED はカメラの電源 LED だけで、制御できない)。状態は効果音だけで伝える(開始、終了、エラー、使用中、接続、切断を、音の高さと回数で聞き分ける)。他のデバイスから操作されたときは、鳴らさない。
- カメラは会話中だけ電源を入れる(開始から約 0.8 秒で準備できる)。映像は `conversation.started` の後から、1 fps、長辺 640、JPEG(品質 70)で送る。

## 5. 利用シナリオ

### THINKLET

1. center を押す → 「はい、どうぞ」と応答し、会話モードへ
2. 「いま見えているものを説明して」→ 映像を見て回答する(scrcpy の画面に、AI に送ったフレームが出る)
3. 「音量を下げて」→ ツール `set_volume` が実行される
4. 「録画を始めて」→ ツール `start_recording` が実行され、録画開始音が鳴り、カメラ LED が点灯する
5. 「この部品の名前は?」→ スナップショットを撮って回答する
6. center 長押し → 会話を終了し、待機へ

### ESP32(AtomS3R Cam + Atomic Echo Base)

1. ボタンを押す → 効果音とともに会話モードへ(画面はない)
2. 「富士山の高さを教えて」「音量を下げて」など → 応答し、`set_volume` が実行される
3. 「いま見えているものを説明して」→ カメラ映像(最大 640x480)を見て回答する
4. 話している途中でボタンを押す → 発話が止まる(中断)
5. ボタンを長押し → 会話を終了し、待機へ

### デバイス間操作

同時に会話するのは 1 台にする(近くのデバイスの音の混入を避けるため。サーバーでも `exclusive_conversation` と `exclusive_policy` で保証する)。既定は先勝ちで、会話中に、同じグループの別のデバイスが会話を始めようとすると、`error(busy)` で断られ、「使用中」の音が鳴る。先に会話を終える必要がある。

1. THINKLET のボタンを押して「アトムの音量を下げて」と言う → THINKLET が「アトムの音量を下げました」と答える。待機中の Atom の音量が下がる(Atom は画面がなく、音も鳴らさないので、通知はない)
2. THINKLET の会話を終える
3. Atom のボタンを押して「シンクレットで録画を始めて」と言う → Atom が「録画を始めました」と答え、THINKLET が録画を開始する(THINKLET は待機中)
4. Atom の会話を終える

### ESP32 の写真とプレビュー

- THINKLET に「アトムで写真を撮って」と頼むと、ESP32 でシャッター音が鳴り、サーバーに写真が保存される(待機中・会話中の両方。プロトコル 1.0-rev4 の image ツール)。
- サーバーのプレビューページ(ブラウザ)で、会話中のデバイスの映像(約 1 fps)が見える。会話が終わると消える。

## 6. 設計・開発上の取り決め

### 6.1 Opus

24000 Hz / mono / 60 ms / application AUDIO / 24〜32 kbps 固定 / complexity 0〜2 / DTX・FEC オフ。詳細は `01-protocol.md` §6。

### 6.2 認証

クライアントは `(Device-Id, token)` の組で認証する。サーバーから Gemini へは ADC を使う(ローカルは `gcloud auth application-default login`、Cloud Run などはサービスアカウント)。`01-protocol.md` §1、`02-server-design.md` を参照。

### 6.3 共有契約とリポジトリ運用

| 項目 | 内容 |
|---|---|
| プロトコルの正本 | ルートの `protocol/`。`01-protocol.md`、メッセージごとの JSON Schema、サンプルメッセージ(golden JSON)、`PROTOCOL_REVISION` |
| 参照方法 | `thinklet/`・`esp32/`・`server/` は、同じ `protocol/` を直接参照する |
| 互換性のテスト | 各ディレクトリのテストで、golden JSON を読み込み、メッセージの往復(組み立てと解析)をテストする |
| モックサーバー | `server/scripts/mock_server.py`(Gemini なし)。Gemini の接続なしで、THINKLET(PCM)と ESP32(Opus)のクライアントを開発できる(`server/docs/mock-server.md`) |
| ブランチ | `main` + 機能ブランチ。PR 必須 |
| CI | ビルド・テストは、利用者がソースからビルドする方針のため、自動では動かさない(`workflow_dispatch` の手動実行)。gitleaks は push・PR で全履歴を検査する。手元の確認は、server: `uv run pytest` と `ruff`、THINKLET: `./gradlew spotlessCheck test lint`、ESP32: host テスト(GoogleTest)と `idf.py build` |
| ログ | 3 者とも `session_id`(サーバー採番)と `call_id` をログに出す。クライアントは、受信した `state` / `tool_call` を時刻つきで出す。音声・映像の内容は出さない |
| 設定のサンプル | `devices.example.yaml`、THINKLET の `local.properties.example`、ESP32 の `sdkconfig.defaults.local.example` で、`device_id` / `token` / `group` / 呼び名をそろえる |

### 6.4 プロトコルを実装するときの要点

- `state` の送出タイミングは `01-protocol.md` §3.4、`transcript` は累積(受信のたびに置き換え)で `turn_id` を持つこと(§3.2)、会話の開始は `conversation.started` を待つこと(§3.2)、半二重の再開条件は §3.3 を正とする。
- 会話中でない `conversation.stop` は無視し、会話の終了は常に `conversation.ended` が確認になる(§3.1、§3.2)。
- スナップショットは `0x04`(単発の画像専用。`take_snapshot` の応答と、`image: true` のツール(ESP32 の `take_photo` など)の応答)で送り、ストリーム(`0x03`)と区別する(§2、§5.3)。`take_snapshot` の画像は Gemini に渡し、それ以外の image ツールの画像はサーバーが保存する。

## 7. 制限事項

- THINKLET の全二重での AEC(エコー除去)の効果は未確認。
- ESP32 の映像は、センサー GC0308 の制約で最大 640x480(1 fps のストリーム)。
- ESP32 の IMU(BMI270)のタップによる入力は未対応。軽いタップと装着時の誤検出は未確認。
- 利用するネットワークでの UDP の可否と、WebTransport / MoQ / WebRTC 系ライブラリの現状は未確認(採用していないため、調べていない)。
