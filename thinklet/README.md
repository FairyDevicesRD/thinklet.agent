# thinklet.app.agent

[English](README.en.md) | 日本語

**THINKLETで動くAI 対話エージェントのクライアントアプリ**

首に掛けた THINKLET のボタンを押して話しかけると、サーバー経由で Gemini が、音声で答える。カメラに映っているものを見て説明し、
音量の調整、録画、写真の撮影といった端末の操作を、声で頼める。同じサーバーにつながった、別のデバイス(小型の ESP32)から、
この THINKLET を操作することも、この THINKLET から、そのデバイスを操作することもできる。

画面がないので、装着者には**効果音・日本語の音声案内・カメラ LED**で状態を伝える。USB でつないで scrcpy でミラーリングすると、
開発者やデモ展示向けの**デモ表示**(状態、字幕、AI に送った映像、ツールのログ)が見える。

- パッケージ: `ai.fd.thinklet.app.agent`、Kotlin、Jetpack Compose、Hilt、minSdk 27(THINKLET は Android 8.1)
- 通信: `thinklet.agent.server` と WebSocket(常時接続)。仕様は [`protocol/01-protocol.md`](protocol/01-protocol.md)
- 状態: 主な機能(接続、会話、ボタン、ツール、カメラ、通知・音声案内、デモ表示、設定、デバイス間操作)は実装済みで、実機(THINKLET)と実サーバーで通し確認をしている

## できること

| 機能               | 内容                                                                                                                                                                                                                                                                                                                                       |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 会話               | center ボタンの短押しで開始、会話中の短押しで割り込み、長押しで終了。マイクの音声を送り、エージェントの声を再生する(AEC あり)                                                                                                                                                                                                              |
| 見る               | 会話中、カメラの映像を約 1fps で送る。「これ何?」で、高解像度の1枚(スナップショット)を撮って答える                                                                                                                                                                                                                                         |
| 端末の操作(ツール) | 音量(設定・上げ下げ)、電池と時刻、アプリの起動、写真の撮影、録画(映像 + マイクの音声。H.264 800x600 + AAC 16kHz モノ)                                                                                                                                                                                                                      |
| デバイス間操作     | 同じサーバーの別のデバイスから、待機中の THINKLET の音量や録画を操作できる。カメラを使う操作は、装着者に気づかれないよう、通知音とカメラ LED で知らせる。同じグループの別のデバイスが会話中のときは、サーバーが会話の開始を断り(`error(busy)`)、「ほかの端末が使用中です」と音と音声で知らせて、待機に戻る(自動では再試行しない。押し直す) |
| 装着者への通知     | 効果音、日本語の音声案内(オフラインのローカル TTS、Josee TTS)、カメラ LED(カメラを使っている間は点灯)                                                                                                                                                                                                                                      |
| デモ表示           | scrcpy 用の画面(大きな文字、配色を明示)。状態、字幕、AI の視点の映像、ツールのログ、設定の要約                                                                                                                                                                                                                                             |
| 設定               | `agent_config.json` を `adb push` すると、約 1 秒でつなぎ直す(`local.properties` の初期値より優先)                                                                                                                                                                                                                                         |

## 構成

```mermaid
flowchart LR
    subgraph THINKLET["THINKLET(このアプリ)"]
        BTN["ボタン<br/>center / left / right"] --> CTRL["AgentController<br/>状態機械 + 操作の実行"]
        CTRL <--> WS["WebSocket クライアント<br/>(OkHttp、再接続、ping)"]
        MIC["マイク<br/>AudioRecord + AEC"] --> CTRL
        CTRL --> SPK["再生<br/>AudioTrack"]
        CAM["カメラ<br/>CameraX"] --> CTRL
        CTRL --> TOOLS["ツール<br/>音量・電池・録画・撮影・アプリ起動"]
        CTRL --> LED["カメラ LED"]
        CTRL --> VOICE["効果音 + 音声案内<br/>(Josee TTS)"]
        CTRL --> DEMO["デモ表示<br/>(scrcpy)"]
    end
    WS <-->|"WebSocket<br/>JSON + バイナリ"| SRV["thinklet.agent.server"]
    SRV <-->|"Gemini Live"| GEM["Gemini"]
    SRV <-->|"同じプロトコル"| ESP["ESP32 のデバイス"]
```

- **状態機械**(`domain/statemachine/`)は、副作用を持たない純粋な関数。`AgentController`(`data/service/`)が、その結果(マイクの開始、`conversation.stop` の送信など)を実行する。
- **プロトコル**(`protocol/`)の正本は、`thinklet.agent.server`。テストは、そこから同期した golden JSON(`protocol/examples/`)で、メッセージの組み立てと解析を往復で確認する。
- 層: `ui/`(ボタン、デモ表示)→ `domain/`(状態機械、ツール、デモの表示内容)→ `data/`(WebSocket、音声、カメラ、LED、TTS、設定、サービス)。依存性の注入は Hilt(`di/`)。

## 使い方の例

1. center を押す → 開始の音、カメラ LED が点灯。scrcpy の帯が「聞いています」(緑)になる
2. 「いま見えているものを説明して」→ 映像を見て答える(画面に、AI に送ったフレームが出る)
3. 「音量を下げて」→ ツールが実行され、音量が下がる(画面のツールログに出る)
4. 「録画を始めて」→ 録画開始の通知音、LED は点灯のまま。「録画を止めて」で停止。録画は音声つき(会話中でも待機中でも入る)で、`adb pull`(`./scripts/pull-media.sh`)して、QuickTime や VLC で再生できる
5. 「この部品の名前は?」→ スナップショットを撮って答える
6. 話している途中で center を押す → 発話が止まる(割り込み)。center 長押しで、会話を終える
7. デバイス間操作: THINKLET で「アトムの音量を下げて」と言うと、待機中の ESP32 の音量が下がる。ESP32 に「シンクレットで録画を始めて」と言うと、待機中の THINKLET が録画を始める(通知音と LED)

## 必要なもの

- **THINKLET**(Android 8.1)と、USB ケーブル。`adb` が使えること。
- **ビルド環境**: JDK 17、Android SDK(`compileSdk` 36)。デモ表示を PC に映すなら [scrcpy](https://github.com/Genymobile/scrcpy)。
- **サーバー**: `thinklet.agent.server`(下の「関連リポジトリ」)を、THINKLET から届くネットワークで動かす。サーバーの `devices.yaml` の `device_id` / `device_token` を、このアプリの設定(下記)と合わせる。
- **THINKLET SDK の取得**: `ai.fd.thinklet:sdk-audio` / `sdk-led` は GitHub Packages で配布されている。`read:packages` 権限の GitHub のトークンを用意し、`local.properties` の `USERNAME` と `TOKEN`(または、同じ名前の環境変数)に書く。
- (任意)日本語の音声案内に、Josee TTS(別のアプリ。下記)。

## 動かす

```bash
cp local.properties.example local.properties   # sdk.dir、USERNAME / TOKEN、接続先(AGENT_SERVER_URL ほか)を書き換える
./gradlew test lint                             # ローカルのテスト(JVM)と lint
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant ai.fd.thinklet.app.agent android.permission.RECORD_AUDIO   # 画面がないので、adb で付与する
adb shell pm grant ai.fd.thinklet.app.agent android.permission.CAMERA
adb shell am start -n ai.fd.thinklet.app.agent/.ui.MainActivity
scrcpy                                           # デモ表示を、PC に映す
```

- 接続先のサーバーは、`thinklet.agent.server`(本物のサーバーと、Gemini なしで開発できるモックサーバー)。
- 日本語の音声案内には、Josee TTS(別のアプリ)を入れる。APK は、このリポジトリに入れていない。導入手順は [`docs/06-operations.md`](docs/06-operations.md) の §7。
- 導入、権限、設定、ボタンの割り当て(`key_config.json`。`key_config.example.json` の使い方は §5)、録画の取り出し、ネットワークの切り替え、トラブルシューティング、使う前のチェックリストは、[`docs/06-operations.md`](docs/06-operations.md)。
- 録画と写真の取り出し: `./scripts/pull-media.sh`。録画の音声を切るときは、`agent_config.json` に `"recording": {"audio": false}`。

## テスト

- ローカルのテスト **296 件**(`./gradlew test`)。状態機械の遷移表、プロトコルのメッセージ(golden JSON)、`MockWebServer` を使った WebSocket(再接続・認証・ping)、`AgentController`(偽の接続・マイク・再生・カメラで、会話の開始・中断・終了、ツール、音声案内、デモ表示への通知)、設定、デモ表示の内容など。
- 実機(THINKLET)での確認の手順は、[`docs/06-operations.md`](docs/06-operations.md)。

## ドキュメント

| 資料                                                 | 内容                                                                                                       |
| ---------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| [`docs/06-operations.md`](docs/06-operations.md)     | 運用メモ(導入、権限、設定、録画の取り出し、ネットワークの切り替え、トラブルシューティング、チェックリスト) |
| [`protocol/01-protocol.md`](protocol/01-protocol.md) | WebSocket プロトコル仕様(正本は `thinklet.agent.server` の `protocol/`)                                    |

第三者のソフトウェアの帰属表示は [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

## 関連リポジトリと、全体の構成

3 つのリポジトリで 1 つのシステムを作る。どのデバイスも、同じ WebSocket プロトコルで `thinklet.agent.server` につながり、サーバーが Gemini Live との間を仲立ちする。

| リポジトリ                                                                           | 役割                                                                                                                     |
| ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ |
| [`thinklet.app.agent`](https://github.com/FairyDevicesRD/thinklet.app.agent)(このリポジトリ) | THINKLET(Android 8.1、画面なし)のクライアントアプリ                                                                      |
| [`thinklet.agent.server`](https://github.com/FairyDevicesRD/thinklet.agent.server)   | サーバー。Gemini Live との接続、デバイス間操作の中継、**プロトコルの正本**(`protocol/`)、Gemini を使わないモックサーバー |
| [`thinklet.agent.esp32`](https://github.com/FairyDevicesRD/thinklet.agent.esp32)     | ESP32(AtomS3R Cam + Atomic Echo Base。画面なし、外付けボタン 1 つ)のクライアント                                         |

- **プロトコルの正本は `thinklet.agent.server` の `protocol/`**。このリポジトリの `protocol/` は、そこから `scripts/sync-protocol.sh` でコピーしたもの(編集しない)。現在のリビジョンは `protocol/PROTOCOL_REVISION`。
- 関連:[`thinklet.app.actuator`](https://github.com/FairyDevicesRD/thinklet.app.actuator) は、THINKLET を MCP で操作する別のアプリ(Actuator)。このアプリとは独立で、その実装の一部(アプリの起動情報、LED、ローカル TTS の使い方)を参考にしている。

## このアプリの設計の要点

- **状態機械**: `Disconnected` / `Standby` / `Connecting` / `Listening` / `Thinking` / `Speaking`。待機中も WebSocket は維持し、会話の開始(`conversation.start`)から `conversation.started` を受けるまで、マイクとカメラは動かさない。サーバーが別のデバイスの会話中を理由に断ったとき(`error(busy)`)は、待機に戻り、音と音声で知らせる。
- **ボタン**: center の短押しで開始・割り込み、長押しで終了。left / right は OS が音量を変える。入力は 2 経路を併用する(`dispatchKeyEvent` と、`key_config.json` による起動 + `onNewIntent`)。`MainActivity` は `singleTask`。
- **音声**: マイクは 16kHz / mono / PCM16(AEC・ノイズ抑制つき)、再生は 24kHz / mono / PCM16。会話と録画でマイクを 1 本だけ共有する。
- **カメラ**: 会話中は約 1fps の JPEG を送る。「これ何?」では、高解像度の 1 枚(`take_snapshot`)を `0x04` で送った後に `tool_result` を返す。写真と録画は端末に保存し、カメラの使用中は LED を点灯する。
- **ツール**: `hello.tools` で宣言し、サーバーの Gemini や、他のデバイスから呼ばれる。他のデバイスから呼べるのは、`remote` を宣言したものだけ(`take_snapshot` と、`launch_app` は呼べない)。
- **設定**: `agent_config.json`(`adb push`)が `local.properties` の初期値(`BuildConfig`)より優先される。設定画面はない。
- **レイヤー**: `ui/` → `domain/` → `data/`、依存性の注入は Hilt(`di/`)。状態機械は副作用のない純粋な関数で、`AgentController` が結果を実行する。

## ライセンス

[MIT License](LICENSE)(Copyright (c) 2026 Fairy Devices)。使っている第三者のソフトウェアとそのライセンスは、[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) を参照。
