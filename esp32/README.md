# thinklet.agent.esp32

[English](README.en.md) | 日本語

M5Stack **AtomS3R Cam + Atomic Echo Base** で動く、**音声と映像の AI 対話エージェント**のクライアントファームウェア(ESP-IDF v5.5.3、C++)。
ボタンを押して話しかけると、`thinklet.agent.server` を通して Gemini Live と日本語で会話する。会話中は、カメラの映像をサーバーへ送り、「いま見えているものを教えて」のように、見たものについて聞ける。
THINKLET(画面のない首掛けの Android デバイス)と同じサーバー・同じプロトコルで動き、**デバイス間操作**(別のデバイスのエージェントが、この端末の音量などを操作する)にも対応する。

- **画面はない**。状態は、効果音で知らせる。
- 半二重(エージェントが話している間は、マイクを止める)。話している途中は、ボタンの単押しで割り込める。
- 同じグループで、会話できるのは 1 台だけ(先に始めた方が優先。後から始めた側は「使用中」の音が鳴る)。

## 必要なもの

| 部品                | 内容                                                                                                |
| ------------------- | --------------------------------------------------------------------------------------------------- |
| M5Stack AtomS3R Cam | ESP32-S3(8MB Flash、8MB Octal PSRAM)、GC0308 カメラ(最大 640x480)。画面はなく、ボタンはリセットだけ |
| Atomic Echo Base    | スピーカーとマイク(ES8311)。AtomS3R Cam の下に重ねる                                                |
| ボタン(1 つ)        | 押すと信号線が GND につながるもの。確認済み: Seeed Grove LED Button(Red)                            |
| USB ケーブル        | 書き込み・給電・シリアルコンソール(USB Serial/JTAG)                                                 |
| サーバー            | `thinklet.agent.server`(Gemini につながる実サーバー、または Gemini なしのモックサーバー)            |
| 開発環境            | macOS または Linux、Python 3.9〜3.13、git、ネットワーク(ESP-IDF の展開に必要)                       |

### ボタンの接続

AtomS3R Cam の HY2.0 ポートの **GPIO2** と **GND** の間に、ボタンの信号をつなぐ(内蔵のプルアップを使うので、外付けの抵抗は要らない)。
Grove LED Button(Red)を Grove ケーブルでつなぐと、ボタンの信号が GPIO2 に来ることを、実機で確認した(GPIO1 は変化しない)。線の色とポートの表記の対応は、ケーブルによって違う可能性がある。つなぎ替えたら、起動ログの `button: level` が、押す・離すで変わるかを確かめる。

## 操作

| 操作                      | 待機中                            | 会話中                                 |
| ------------------------- | --------------------------------- | -------------------------------------- |
| 単押し(押して離す)        | 会話を開始(開始の音 → 話す)       | エージェントが話している間は、割り込み |
| 長押し(約 1 秒)           | なし                              | 会話を終了(終了の音)                   |
| シリアルの `talk` / `end` | 単押し / 長押しと同じ(デバッグ用) | 同左                                   |

**音の一覧**(画面も LED もないので、音で知らせる。他のデバイスから操作されたときは、鳴らさない。例外は、写真(シャッター音)だけ):

| 音                    | 意味                                                                                                 |
| --------------------- | ---------------------------------------------------------------------------------------------------- |
| 上がる 2 音(低→高)    | 会話の開始                                                                                           |
| 下がる 2 音(高→低)    | 会話の終了                                                                                           |
| 上がる 3 つの短い音   | サーバーにつながった(起動後の最初、または切断からの復帰)                                             |
| 下がる 3 つの短い音   | つながっていたサーバーから切れた(再接続に失敗し続けても、最初の 1 回だけ)                            |
| 低い 2 音             | エラー(会話中の切断、認証エラーなど)                                                                 |
| 中くらいの短い 2 連   | 使用中(同じグループの別のデバイスが会話中。会話は始まらない)                                         |
| 高く短い 2 音(カシャ) | 写真を撮る(`take_photo`)。他のデバイスから頼まれたときも鳴る。会話中に鳴ると、マイクに入ることがある |

## できること

| 機能                   | 内容                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 会話                   | ボタンを 1 回押す → 開始の音 → 話す → エージェントが音声で応答する                                                                                                                                                                                                                                                                                                                      |
| 映像                   | 会話中だけカメラの電源を入れ(本体の電源 LED が点く)、1 fps(640x480、JPEG)でサーバーへ送る。「いま見えているものを教えて」と頼むと、ツール `take_snapshot` で 1 枚撮って送る                                                                                                                                                                                                             |
| 端末操作ツール(音声で) | 音量(設定・上げる・下げる)、端末の状態(電波、稼働時間、空きメモリ)、スナップショット                                                                                                                                                                                                                                                                                                    |
| 写真                   | ツール `take_photo`。待機中でも、他のデバイス(THINKLET)から「写真を撮って」と頼める。カメラの電源を入れて(約 1 秒)1 枚撮り、**サーバーに保存**する(`PHOTO_DIR`。自動では消えない)。**撮る直前にシャッター音が鳴る**。保存はサーバー側なので、サーバーを 1.0-rev4 以上にする(古いサーバーでは、保存されないのに成功と返る)。呼び出し元が取り消すと、音は鳴ったのに保存されないことがある |
| デバイス間操作         | 待機中でも、他のデバイス(THINKLET)のエージェントから、音量などを操作される。**音は鳴らさない**(写真のシャッター音だけ例外)                                                                                                                                                                                                                                                              |
| 自動復帰               | Wi-Fi の切断、サーバーの再起動から、自動で復帰する(バックオフ 1〜10 秒)                                                                                                                                                                                                                                                                                                                 |

## 全体の構成

```text
   THINKLET (Android)          AtomS3R Cam + Echo Base (このリポジトリ)
   thinklet.app.agent                 thinklet.agent.esp32
          │  WebSocket (JSON + Opus)        │  WebSocket (JSON + Opus 24kHz + JPEG)
          └──────────────┬──────────────────┘
                         ▼
               thinklet.agent.server  ── Gemini Live
               (中継、ツールの橋渡し、デバイス間操作)
```

3 つのリポジトリの関係:

| リポジトリ                             | 役割                                                                                                  |
| -------------------------------------- | ----------------------------------------------------------------------------------------------------- |
| `thinklet.agent.esp32`(このリポジトリ) | ESP32(AtomS3R Cam + Echo Base)のクライアントファームウェア                                            |
| `thinklet.app.agent`                   | THINKLET(Android)のクライアントアプリ                                                                 |
| `thinklet.agent.server`                | 中継サーバー。Gemini Live との接続、ツールの橋渡し、デバイス間操作、**プロトコルの正本(`protocol/`)** |

プロトコルの仕様は `protocol/01-protocol.md`。正本は `thinklet.agent.server` の `protocol/` で、このリポジトリの `protocol/` は、`scripts/sync-protocol.sh` で同期したコピー(**直接編集しない**)。`protocol/examples/` の JSON は、host テストで使う。

### 設計の要点

- **状態**: 接続中 → 待機 → 会話の開始待ち → 聞いている(マイクが開いている)→ 考え中 → 話している。エラーは、効果音と、シリアルのログで知らせる(画面がない)。
- **半二重**: エージェントが話している間は、マイクを止める(`speaking` の間は音声を送らない)。再開は、`state: listening` を受け、再生が終わり、短い待ち(約 200ms)の後。
- **常時接続**: 待機中も WebSocket をつないだままにする(自前のバックオフで再接続)。待機中でも、他のデバイスからのツール呼び出しを受けて実行する。
- **音声**: Opus(24kHz、mono、60ms)。`conversation.started` を受けてから、マイクを開く。
- **映像**: 会話中だけカメラの電源を入れ、1 fps の JPEG(`0x03`)を送る。ツール `take_snapshot` / `take_photo` の画像は `0x04`。`conversation.stop` の前に、映像の送信を止める。
- **ツール**: `hello.tools` で定義を送り、`tool_call` を受けて実行する(音量、状態、スナップショット、写真)。
- **テスト**: ESP-IDF なしで動く host テスト(`scripts/host_test.sh`)で、状態機械、メッセージ、ボタンの判定、映像のゲートなどを確かめる。

### ファームウェアの構成(`main/`)

```text
 app/        Application(イベントの調停)、状態機械、半二重のゲート、判断のルール(session_policy)、
             映像のゲート(video_gate)、接続・切断の音の条件(connection_cue)、エラーの分類
 net/        WebSocket(agent_protocol)、制御メッセージの組み立て・解析(message_codec)、Wi-Fi
 audio/      ES8311 / I2S、Opus、再生キュー、効果音の合成、AudioService(マイク・再生のタスク)
 camera/     カメラ(GC0308)の電源と初期化、JPEG エンコード、ストリームとスナップショットの送出
 input/      外付けボタンの検出(デバウンス、単押し・長押し)、入力イベントへの割り当て
 tools/      端末操作ツール
 settings/   NVS の設定、シリアルコンソール
 board/      AtomS3R Cam + Echo Base のピン配置
host_test/   ESP-IDF なしで動く単体テスト(GoogleTest)
```

## サーバーの準備

サーバーは [`thinklet.agent.server`](https://github.com/FairyDevicesRD/thinklet.agent.server)(別のリポジトリ)。詳しくは、そちらの README を参照。ここでは、ファームウェアをつなぐための最小限だけを書く。

- **Gemini なし(動作確認用のモック)**: `uv sync` → `uv run python scripts/make_mock_assets.py`(初回のみ)→ `uv run python scripts/mock_server.py --port 8080`。接続先は `ws://<サーバーの PC の IP>:8080/v1/ws`。モックは、登録のない `Device-Id` を拒否する(`config/devices.example.yaml` を `config/devices.yaml` にコピーして、この端末の MAC を書く。`devices.yaml` があれば、モックはそちらを優先して読む。または `--no-auth` で起動する)。
- **Gemini につなぐ(実サーバー)**: Google Cloud のプロジェクト(Vertex AI が使える状態)と `gcloud`(ADC の設定)が要る。`config/devices.yaml` と `.env` を用意して、`uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8081` で起動する。接続先は `ws://<サーバーの PC の IP>:8081/v1/ws`。
- **デバイスの登録**: サーバーの `config/devices.yaml` に、この端末の `id`(MAC アドレス。起動ログの `device id`)と `token`、呼び名(`name`)、`group` を書く。サンプルは、サーバーの `config/devices.example.yaml`。ここで決めた `token` と接続先 URL を、下の「設定」でこの端末に入れる。
- サーバーを動かす PC と、この端末は、同じ LAN(2.4GHz の Wi-Fi)につなぐ。

## ビルドと書き込み

```bash
bash scripts/setup_esp_idf.sh                  # ESP-IDF v5.5.3 を、このリポジトリの中に展開(初回のみ。数 GB)
cp sdkconfig.defaults.local.example sdkconfig.defaults.local   # 接続先などの初期値(git 管理外。後でシリアルでも設定できる)
scripts/idf.sh -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.atoms3r-cam-echo-base;sdkconfig.defaults.local" set-target esp32s3
scripts/idf.sh build
scripts/idf.sh -p /dev/cu.usbmodem2101 flash      # ポート名は、環境に合わせる(ls /dev/cu.usbmodem*)
```

- `scripts/idf.sh` は、ESP-IDF の環境を有効にして `idf.py` を実行する。`.esp-idf/`、`.esp-idf-tools/` は、リポジトリの中に展開され、git 管理外。
- `sdkconfig.defaults.local` には、Wi-Fi のパスワードやトークンが入るので、**コミットしない**(`.gitignore` 済み)。

## 設定

Wi-Fi(2.4GHz)、サーバーの URL、デバイスのトークンは、USB のシリアルコンソール(115200 bps)で設定できる(NVS に保存される)。

| コマンド                            | 内容                                                              |
| ----------------------------------- | ----------------------------------------------------------------- |
| `set wifi <ssid> [password]`        | Wi-Fi(2.4GHz のみ。空白を含むときは `"..."` で囲む)               |
| `set server <ws://host:port/v1/ws>` | サーバーの URL                                                    |
| `set token <token>`                 | デバイスのトークン(サーバーの `devices.yaml` の token と合わせる) |
| `show`                              | 現在の設定(秘密は、一部だけ表示)                                  |
| `talk` / `end`                      | 単押し / 長押しと同じ                                             |
| `diag wifi_off <秒>`                | Wi-Fi を一時的に切って、復帰を試す                                |
| `agent_help`                        | コマンドの一覧                                                    |

- 設定を反映するには、再起動する。USB の抜き差しが確実(シリアルのポートを開くと、実機が再起動する。`reboot` のあと、まれに USB が固まる)。
- **デバイスの ID は、MAC アドレス**(起動ログの `device id`)。サーバーの `devices.yaml` に、この ID と token を登録しておく。
- サーバーは、`thinklet.agent.server`(Gemini なしのモックサーバーと、Gemini につながる実サーバーがある)。

## テスト

```bash
scripts/host_test.sh      # ESP-IDF 不要(初回のみ、GoogleTest と cJSON の取得でネットワークが要る)。メッセージの組み立て・解析、状態機械、半二重、ボタンの判定、映像のゲート、ツールなど
```

`protocol/examples/` の golden JSON を使って、メッセージの組み立てと解析が、仕様どおりに往復できることも検証している。
実機でのテストは、ビルドして書き込み、シリアルのログとサーバー側のログで確かめる(Wi-Fi、音声、映像、ボタン)。

## ドキュメント

| ファイル                  | 内容                                                 |
| ------------------------- | ---------------------------------------------------- |
| `docs/demo-runbook.md`    | 書き込み、設定、動作確認、トラブル対応               |
| `protocol/01-protocol.md` | WebSocket プロトコル(`thinklet.agent.server` が正本) |
| `THIRD_PARTY_NOTICES.md`  | 使っている OSS、流用したコードの帰属                 |

関連リポジトリ: `thinklet.agent.server`(サーバー)、`thinklet.app.agent`(THINKLET アプリ)。

## セキュリティ

脆弱性の報告の方法と、運用上の注意(平文の `ws://`、認証情報、カメラ・マイク、写真の保存など)は、`SECURITY.md` を参照。

## ライセンス

MIT License(`LICENSE`)。使っている OSS と、流用したコードの帰属は、`THIRD_PARTY_NOTICES.md` を参照。

**注意**: ファームウェアが使う Espressif のコンポーネント(`esp_audio_codec`、`esp_new_jpeg`)のライセンスは、**Espressif の製品(ESP32 シリーズ)での使用に限られる**。このファームウェアは ESP32-S3 専用なので問題ないが、他のチップに移植するときは、各コンポーネントのライセンスを確認すること。
