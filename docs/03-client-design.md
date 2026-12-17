# thinklet/(クライアントアプリ)設計書

> `thinklet/`(THINKLET クライアントアプリ)の設計書。実装を読む人、改造・貢献する人向け。
>
> 関連文書: 全体像は [`00-overview.md`](00-overview.md)、通信仕様は [`01-protocol.md`](01-protocol.md)、別プロダクトの Actuator アプリから参考にした点と THINKLET 固有の参考情報は [`04-actuator-reference.md`](04-actuator-reference.md)、構築と運用の手順は [`../thinklet/docs/operations.md`](../thinklet/docs/operations.md)。

THINKLET 上で動くクライアントアプリ。音声・映像の入出力、ボタン制御、サーバー通信、端末操作ツールの実行を行う。

## 1. 基本情報
- パッケージ名: `ai.fd.thinklet.app.agent`
- minSdk 27 / targetSdk・compileSdk 36、Kotlin、Gradle Kotlin DSL
- **THINKLET は画面のない首掛けデバイス**。装着者への通知は**音(効果音と音声)と LED** で行う(§8)。画面は、USB 接続して scrcpy でミラーリングする開発者・観客向けの「デモ表示」と位置づける
- UI: Jetpack Compose + Material3(デモ表示用の画面のみ。設定画面は作らない)
- アーキテクチャ: MVVM レイヤード + Hilt(`ui` / `domain` / `data` / `di`)

## 2. 責務
1. ボタン入力で待機モードと会話モードを切り替える
2. 会話中のマイク音声を送信し、応答音声を再生する(割り込み対応)
3. 会話中のカメラ映像を低 fps で送信し、スナップショットを撮る
4. サーバーから呼ばれたツール(端末操作)を実行して結果を返す
5. 状態を、装着者には音・音声・LED で、開発者や観客にはデモ表示(scrcpy)で伝える

## 3. 状態機械

```
Disconnected ──接続成功──► Standby ──center単押し──► Connecting ──conversation.started──► Conversation
     ▲                       ▲                                                              │
     └── 切断(自動再接続) ────┴──────── center長押し/終了通知 ──────────────────────────────┘

Conversation = Listening ⇄ Thinking ⇄ Speaking
```

状態は `domain/model/ConversationState.kt`(`Disconnected` / `Standby` / `Connecting` / `Listening` / `Thinking` / `Speaking`)、遷移は `domain/statemachine/ConversationStateMachine.kt` が持つ。

- `Standby` は WebSocket 接続済みでマイク・カメラ停止
- `Conversation`(`Listening` / `Thinking` / `Speaking`)のあいだだけ、音声の送信とカメラ映像の送信を動かす。**`conversation.start` を送ってから、サーバーの `conversation.started` を受けるまで(`Connecting`)は動かさない**(Live セッションの確立待ち)。10 秒で来なければ `conversation.stop` を送って Standby へ戻り、失敗の音を鳴らす
- `Thinking` / `Speaking` はサーバーの `state` メッセージに従う(`01-protocol.md` §3.4)。`Listening` は既定状態(`conversation.started` の直後も `Listening`)。**マイクの開閉などの動作は `Speaking` / `Listening` にだけ依存させ、`Thinking` は表示にのみ使う**
- `conversation.ended` を受けたら、マイクとカメラを止めて Standby へ戻る(すでに戻っていれば何もしない)。`conversation.stop` を送った場合は、送った時点で Standby に戻る
- 切断時は会話を即座に終了し、`Disconnected` から指数バックオフ(`ReconnectBackoff`)で再接続する

## 4. ボタン操作
| 入力 | Standby | Conversation |
|---|---|---|
| center 単押し | `conversation.start` | `interrupt`(ローカル再生キューも破棄) |
| center 長押し | なし | `conversation.stop` |
| left / right | 音量 −/+ | 音量 −/+ |

### 入力の取得方法
THINKLET の開発者ドキュメントによれば、`key_config` は**ランチャーが前面のときだけ**機能し、アプリが前面のときは、アプリがキーイベントを直接受ける。また POWER の短押しは常に Home に戻る。したがって、次の A と B の**両方**を使う(実機で確認済み)。

- **A: アプリが前面のとき** — `MainActivity` の `dispatchKeyEvent` でキーイベントを受ける。center は `KEYCODE_CAMERA`、left / right は音量キー(`KEYCODE_VOLUME_UP` / `DOWN`)に対応する。
  - **単押しと長押しは、アプリ自身で判定する**(`onKeyDown` / `onKeyUp`、`event.startTracking()` と `FLAG_LONG_PRESS`)。
  - **left / right(音量キー)は、OS が音量を変えるので、アプリは消費しない**(二重に音量を変えない)。
- **B: ランチャーが前面のとき(Home に戻ったときなど)** — `key_config.json` の `launch-app` で `MainActivity` を起動し、**`onNewIntent` を「ボタン押下」として扱う**。`MainActivity` は `launchMode="singleTask"`。単押しと長押しは `key-event`(`single-released` / `long-released`)で設定を分ける。
  - 長押し(`long-pressed`)で起動すると、起動直後から `onKeyDown` が届く点に注意する(開発者ドキュメントの注意書き。二重に処理しない)。

実装は `ui/button/ButtonInput.kt`。`CenterKeyDetector`(A: 単押し・長押しの判定)と `ButtonIntents`(B: `action-name` → ボタンの種類)。`MainActivity` が受けたボタンを、`AgentController`(`data/service/`。状態機械の操作を実行する役。サービスが保持する)へ渡す。B 用の設定のサンプルは `thinklet/key_config.example.json`。`key_config` の仕様: https://fairydevicesrd.github.io/thinklet.app.developer/docs/keyConfig/

## 5. コンポーネント

```
ui/
  MainActivity                 # ボタン入力の受け口(権限は adb で付与する。§6)
  button/                      # ButtonInput(CenterKeyDetector、ButtonIntents)
  demo/                        # デモ表示(状態、字幕、ツールログ、送信フレーム、設定の要約。§8.3)
domain/
  model/                       # ConversationState
  statemachine/                # ConversationStateMachine、ConnectionAnnouncer
  repository/                  # CameraGateway、DeviceRepositories
  tool/                        # AgentTool、ToolRegistry と各ツール
  demo/                        # DemoState
data/
  ws/                          # AgentWebSocketClient(OkHttp)、ProtocolMessages、ReconnectBackoff
  audio/                       # マイク入力、再生、効果音、音量
  camera/                      # CameraXController、VideoSettings、recording/(録画)
  device/                      # 音量、バッテリー、アプリ起動の実装
  led/                         # カメラLEDの制御(sdk-led。§8.2)
  tts/                         # ローカルTTS(Josee TTS)による音声案内(§8.1)
  config/                      # AgentConfig、ConfigFileWatcher(§7)
  demo/                        # DemoStore
  service/                     # AgentService、AgentController、PowerLocks
di/                            # Hilt モジュール(AppModule)
```

### 5.1 AgentService
- `LifecycleService` を継承したフォアグラウンドサービス。接続・状態機械・音声・カメラを保持する
- フォアグラウンドサービスタイプ: `microphone` と `camera`。THINKLET の OS は Fairy OS(AOSP ベース。Android 8.1 相当、API 27)なのでサービスタイプの制約(Android 10 / 14 以降)は端末では効かないが、`targetSdk` が 36 のため、マニフェストの宣言(`foregroundServiceType`、対応する権限)は必要
- Android 8.0 以降では、フォアグラウンドサービスの通知に **`NotificationChannel`** が必要(通知は装着者に見えないが必須)
- 通知には現在の状態(待機/会話中/切断)を出すが、**装着者には見えない**ので、状態の通知手段としては頼らない(§8)
- サービスが動いているあいだ、Wi-Fi の高性能ロックと CPU の部分ウェイクロックを保持する(`PowerLocks`)。待機中の `keepalive ping timeout` による切断への対策。バッテリーを消費するので、終了で必ず手放す
- `agent_config.json` の変更を監視し(`ConfigFileWatcher`)、変わったら接続を張り直す(§7)。カメラ(`CameraXController`)は、サービスのライフサイクルに結びつける

### 5.1.1 `hello` の宣言内容
- `device.type`: `thinklet`
- `audio`: `codec: pcm16`、`sample_rate: 16000`
- `capabilities`: `video: stream`、`duplex: full`(エコーキャンセルが効かない端末では `half` に切り替える)、`camera.max_edge` は端末のカメラ仕様に合わせる
- 常時接続のクライアントとして動く(ESP32 の「会話ごとの接続」は使わない)

### 5.2 AgentWebSocketClient
- OkHttp WebSocket。ヘッダは `01-protocol.md` §1 に従う
- 受信したテキストは JSON をパースして Flow で流す。バイナリは先頭バイトで分岐する
- 送信は 1 本のキューに直列化する(音声・映像・制御の混在でも順序を守る)
- 映像フレームは送信バッファが詰まったら古いものを捨てる(音声は捨てない)

### 5.3 マイク入力(`data/audio/`)
- `AudioRecord`、16kHz / mono / PCM16、`VOICE_COMMUNICATION` ソースを優先
- 端末が対応していれば `AcousticEchoCanceler` / `NoiseSuppressor` を有効化する
- 40ms(640 サンプル = 1280 バイト)ごとに送信
- マイクは、会話と録画で共有する(`SharedMicSource`。§5.5)

### 5.4 再生(`data/audio/`)
- `AudioTrack`、24kHz / mono / PCM16、ストリームモード
- `audio.flush` と `interrupt` で書き込みキューを破棄(`pause` + `flush`)
- 再生終了を検知してデモ表示の状態を更新する

### 5.5 カメラ(`data/camera/`)
- CameraX の `ImageAnalysis` で、`hello.ack.video` の `fps` / `max_edge` / `jpeg_quality` に従って JPEG 化して送信する
- 会話中のみ起動し、会話終了で解除する
- **カメラを使っている間は、カメラ LED を点灯する**(会話中の映像送信、録画)。止めたら消灯する(§8.2)
- **送信したフレームを、デモ表示にも渡す**(最新の 1 枚を、約 1fps で更新。§8.3)。ライブのプレビュー(`Preview`)はデモ表示には使わない。サービスのライフサイクルに結びつけたカメラに、Activity の Surface を付け外しすると、カメラが中断するため
- ストリームの JPEG は、**`hello.ack.video.max_edge`**(例 640)と `camera.max_edge` の小さい方以下で、`0x03` として送る
- スナップショット: 高解像度の JPEG を 1 枚生成する。長辺は **`hello.ack.video.snapshot_max_edge`**(例 1280)と `camera.max_edge` の小さい方以下。**`0x04`(スナップショット)として送信**し、その後に `tool_result` を返す(ストリームの `0x03` とは別の種別。`01-protocol.md` §2、§5.3)
- 録画(`data/camera/recording/`): **CameraX の `VideoCapture` は使わない**(会話中は、CameraX 自身の `AudioRecord` が会話のものと競合して無音になるため)。`Preview` の出力を、動かしっぱなしの H.264 エンコーダー(`VideoEncoder`)に渡し、会話と共有したマイク(`SharedMicSource`)の PCM を AAC に符号化し(`AudioEncoder`)、同じ時計(`CLOCK_BOOTTIME`)の時刻で、`MediaMuxer` に**直接**書く(`RecordingPipeline`。後から合成しない)。会話中も待機中も同じ方法で、途中で会話が始まる・終わるときも継ぎ目がない。設定 `recording.audio: false` で映像だけになる。保存先は端末内の所定ディレクトリ

### 5.6 ツール基盤
```kotlin
interface AgentTool {
    val name: String
    val description: String
    val parametersSchema: JsonObject   // JSON Schema
    val remote: Boolean                // 他のデバイスから呼べるか(§5.7.1)
    suspend fun execute(args: JsonObject): ToolResult
}
```
- `ToolRegistry` に登録した全ツールの定義を `hello.tools` として送る
- `tool_call` を受けたら該当ツールを実行し、`tool_result` を返す。例外は `ok:false` に変換する
- 実行は `tool_timeout_ms` 未満で完了させる。長い処理は開始だけ行って即座に返す

### 5.7 ツール一覧
| name | 引数 | 説明 |
|---|---|---|
| `set_volume` | `level: 0-100` | 音量を絶対値で設定 |
| `volume_up` / `volume_down` | なし | 音量を 1 段階変更 |
| `get_device_status` | なし | バッテリー残量、音量、現在時刻を返す |
| `take_snapshot` | なし | 高解像度の 1 枚を撮影して AI に見せる(§5.5) |
| `take_photo` | なし | 写真を端末に保存する |
| `start_recording` / `stop_recording` | なし | 録画の開始・停止 |
| `launch_app` | `app: enum` | 許可リスト内の THINKLET アプリを起動(§5.8) |

### 5.7.1 他のデバイスから呼べるツール(`remote`)と、待機中の `tool_call`

デバイス間操作(`01-protocol.md` §7)で、THINKLET は呼ぶ側にも呼ばれる側にもなる。`hello.tools` の各ツールに `remote` を付ける。`ToolRegistry` は、`remote` でないツールを、他のデバイスからの呼び出し(`tool_call.origin` 付き)では実行しない。

| ツール | `remote` | 理由 |
|---|---|---|
| `set_volume` / `volume_up` / `volume_down` | `true` | 他デバイスから操作してよい |
| `get_device_status` | `true` | |
| `start_recording` / `stop_recording` | `true` | 待機中でも実行する |
| `take_photo` | `true` | |
| `take_snapshot` | `false` | 会話中の映像の送信と一体のため、他デバイスから呼んでも意味がない |
| `launch_app` | `false` | 他のアプリが前面に出ると会話が止まるため |

- **待機中(会話していない状態)でも `tool_call` を受けて実行する。** `AgentService` は、会話の有無と無関係に、接続中は `tool_call` を処理する。
- `origin` が付いた `tool_call`(他のデバイスからの操作)では、**原則として効果音も音声も鳴らさない**(近くのデバイスのマイクに混入しないため)。確認は、デモ表示のツールログに出す。
- **例外: カメラを使うツール(`start_recording` / `stop_recording` / `take_photo`)は、他のデバイスからの操作でも、短い通知音を鳴らし、カメラ LED を点灯する。** 首に掛けたカメラが、装着者に気づかれずに録画を始めないようにするため。音声(TTS)は使わず、通知音だけにする(混入を最小にする)。
- 録画の開始は、待機中はカメラの使用を伴う。THINKLET は Android 8.1 相当なので、Android 10 以降の「バックグラウンドからのカメラ起動の制約」は効かない。カメラの排他(他のアプリや OS が使っているとき)には、制限がある(§10)。
- `conversation.ended`(`reason: preempted`)を受けたら、通常の終了と同様に、マイクとカメラを止めて待機状態へ戻る。

### 5.8 アプリ起動
- 許可リストは `enum` で固定する。実装(`AndroidAppLauncher`)が知っているアプリは `proximitychecker`、`soundcompass`、`camerarecorder`。そのうち起動を許すものを、設定の `launch_apps` で選ぶ(既定は `proximitychecker` のみ。§7)。パッケージ名・クラス名は `04-actuator-reference.md` §4 を参照
- 他のアプリを起動すると本アプリはバックグラウンドになり、会話が止まる。既定の許可リストを、カメラを奪わない近接センサーのアプリだけにしているのは、このため
- 撮影・録画は本アプリ内で完結させる。`launch_app` は他のアプリを見せたい場面に限定する

## 6. 権限
- `INTERNET`、`RECORD_AUDIO`、`CAMERA`
- `FOREGROUND_SERVICE`、`FOREGROUND_SERVICE_MICROPHONE`、`FOREGROUND_SERVICE_CAMERA`
- `WAKE_LOCK`(`PowerLocks` が、サービスの動作中に Wi-Fi と CPU のスリープを止めるため)
- `POST_NOTIFICATIONS`(Android 13 / API 33 で追加された権限。**THINKLET(Android 8.1 相当)では不要**。`targetSdk` 36 のためマニフェストには宣言するが、`pm grant` の対象にしない)
- `MODIFY_AUDIO_SETTINGS`(音量操作)
- ローカル開発では cleartext の `ws://` を許可する(`networkSecurityConfig` で開発ビルドのみ)

### 権限の付与(adb)
画面のないデバイスでは、許可ダイアログを操作できないので、**adb で付与する**。
```bash
adb shell pm grant ai.fd.thinklet.app.agent android.permission.RECORD_AUDIO
adb shell pm grant ai.fd.thinklet.app.agent android.permission.CAMERA
```
- Android 8.1 相当では、`POST_NOTIFICATIONS` は存在しない権限なので、`pm grant` するとエラーになる。付与しない。
- scrcpy で画面を出している開発中は、ダイアログを操作してもよい。

## 7. 設定

### 7.1 設定の読み込み(優先順位)
1. **`agent_config.json`**(アプリの外部ファイル領域に `adb push` で置く。`key_config.json` と同じ作法)
2. **`BuildConfig` の初期値**(`local.properties` から入れる)

- `agent_config.json` があれば優先し、**書いた項目だけが `BuildConfig` の初期値を上書きする**(`server_url` は `ws://` か `wss://`、`device_id` と `device_token` は ASCII)。
- 起動時と、ファイルの変更を検知したとき(置く・消す・置き換える)に読み込み、**約 1 秒でつなぎ直す**(実機で確認)。
- 壊れたファイル・使えない値は、直前の設定を保ち、**理由をログと画面に出す**(使えない URL でサービスが落ちないように、読み込みの時点で検証する)。知らないキーは無視する。
- 配置先: `/storage/emulated/0/Android/data/ai.fd.thinklet.app.agent/files/agent_config.json`
```bash
adb push agent_config.json /storage/emulated/0/Android/data/ai.fd.thinklet.app.agent/files/agent_config.json
```

### 7.2 項目
| キー | 内容 |
|---|---|
| `server_url` | 例: `ws://192.168.1.10:8080/v1/ws` |
| `device_id` | 例: `thinklet-001` |
| `device_token` | サーバーの `devices.yaml` に登録したトークン |
| `launch_apps` | `launch_app` で起動を許すアプリの名前の配列(任意。既定は `["proximitychecker"]`) |
| `recording.audio` | 録画に音声を入れるか(任意。既定は `true`。`false` で映像だけ) |

- **設定画面は作らない。** 現在の設定の要約(トークンはマスク)は、デモ表示に出す(§8.3)。
- 認証情報は git にコミットしない。サンプルの `agent_config.example.json` と `local.properties.example` だけをリポジトリに置く。

## 8. 装着者への通知(音・音声・LED)と、デモ表示

### 8.1 音と音声(音優先)
- 状態は、まず**効果音**で伝える。エラーは、続けて**ローカル TTS による短い音声案内**を流す(Gemini に接続できないときも、音声で状況を伝えられるようにするため)。
- ローカル TTS は **Josee TTS**(`FairyDevicesRD/droid.josee.tts`)を使う。詳細と注意点は `04-actuator-reference.md` §7.3。

| 事象 | 効果音 | 音声案内(ローカル TTS) |
|---|---|---|
| 会話開始 | 上昇音 | なし |
| 会話終了 | 下降音 | なし |
| 接続できない(Wi-Fi、サーバー) | 警告音 | 「サーバーに接続できません」 |
| 認証エラー(401 / 4001) | 警告音 | 「認証に失敗しました。設定を確認してください」 |
| セッション切断、`error(fatal)` | 下降音の連続 | 「通信が切れました」 |
| 再接続に成功 | 短い通知音 | 「接続しました」(切断後の復帰のみ。起動時は鳴らさない) |
| 別のデバイスが会話中で、開始を断られた(`error(busy)`。stop は送らず Standby へ戻る。自動で再試行しない) | 中くらいの高さの短い 2 連(警告音・下降音と区別) | 「ほかの端末が使用中です」 |
| 録画の開始・停止、撮影 | 専用の短い音(他のデバイスからの操作でも鳴らす) | なし(自分の発話で操作した場合は、エージェントの音声で伝わる) |

- **音声案内は、会話中は鳴らさない**(エージェントの音声やマイクと重なるため)。エラーで会話が終わった後に流す。
- 音声案内の文言は、定数にまとめる(`VoicePhrases`。多言語化の余地)。
- Josee TTS が使えないとき(未インストール、初期化失敗)は、効果音だけにする。
- ローカル TTS の出力は、Android の `TextToSpeech` API の `speak()` で再生する。
- **案内の規則**(`ConnectionAnnouncer`):
  - 話す前に、**猶予(5 秒)**を置く(サーバーの再起動などの瞬断では、鳴らさない・話さない)。
  - **1 回の途切れでは 1 回だけ**話す(再試行のたびに繰り返さない。「接続できない」から原因が認証エラーと分かったときだけ、もう 1 回)。
  - 話した後に直ったときだけ「接続しました」と言う(起動時の最初の接続では言わない)。話している途中の「通信が切れました」は止めてから話す。
  - 会話を始めるとき、話している途中や順番待ちの案内を止める。
  - Josee TTS の初期化(初回は約 2 秒)の前に頼まれた案内は、初期化が済んでから話す。
- 効果音は、上の表のほか、再接続と、カメラを使うツール(高く短い 1 音。**音量の下限(通話の系統の最大の 3/5)まで、鳴らすあいだだけ上げる**)がある。通知音は、実行の**前**に鳴らす(失敗した呼び出しでも鳴る。気づかれずに撮影が始まらないことを優先する)。

### 8.2 LED(カメラ LED)
- THINKLET の SDK(`ai.fd.thinklet:sdk-led`、`LedClient.updateCameraLed(Boolean)`)で制御できるのは、**カメラ LED のオン/オフだけ**。実装は `data/led/LedController.kt`。
- **カメラを使っている間(会話中の映像送信、録画)は点灯し、止まったら消灯する**。周囲の人にも、撮影中であることが分かる。他のデバイスの指示で録画を始めたときも、点灯する(§5.7.1)。
- 状態を点滅パターンで表現することはしない(オン/オフの切り替えを繰り返すと、サービスへの接続のたびに負荷がかかるため)。

### 8.3 デモ表示(scrcpy)
- 開発・デモでは、THINKLET を USB で PC につなぎ、**scrcpy で画面をミラーリング**して見せる(THINKLET の開発者ドキュメントの手順に従う。`04-actuator-reference.md` §7.2)。
- デモ表示に出す内容は、観客が見て分かるものにする(大きな文字)。

| 項目 | 内容 |
|---|---|
| 状態 | 待機中 / 聞いています / 考え中 / 話しています / エラー(大きく、色分け) |
| 字幕 | ユーザーとエージェントの**両方**の発話(`transcript`)。`text` は累積した全文なので、**受信するたびに表示を置き換える**。新しい `turn_id` が来たら、前の表示を消して切り替える(`01-protocol.md` §3.2) |
| ツールログ | 実行したツールと結果。他のデバイスから呼ばれたものは、呼び出し元の呼び名を付ける |
| 送信フレーム | **AI に送った最新の映像フレーム**(約 1fps で更新)。「AI の視点」を見せる |
| 設定の要約 | サーバー URL、Device-Id、接続状態(トークンはマスク) |

- カメラが動いていないとき(待機中)は、送信フレームは表示しない(消灯、プライバシー)。
- 状態はサービスが管理するので、**デモ表示がなくても動作が成立する**(画面は付加情報)。

## 9. テスト
- ユニット: 状態機械(遷移表の網羅)、メッセージ JSON 変換、`ToolRegistry`、設定の読み込み、再接続のバックオフ、録画のロジック
- 結合: サーバー本体 + モック Gemini での往復
- 実機確認: ボタン、エコーキャンセル、バックグラウンドからのマイク/カメラ、アプリ起動後の挙動
- 画面なしでの確認: 画面を見ずに、効果音と LED だけで状態が分かること。ネットワークを切ったとき、Josee TTS の音声案内が流れること
- scrcpy での確認: デモ表示の見え方、送信フレームの更新

## 10. 制限事項
- ストリーミングと録画の同時利用ができるかは、端末に依存する(実機で確認する)。
- 待機中に、他のアプリや OS がカメラを使っているときの `start_recording` の挙動は、未確認。サービスの中からの CameraX のバインドは、実機で動くことを確認している。
- `duplex: full` のエコーキャンセルの効き具合は、端末と使い方に依存する。効かない場合は `half` に切り替える(§5.1.1)。
- Josee TTS の音の聞こえ方(明瞭さ、音量)は、耳で確認する必要がある(未確認。`04-actuator-reference.md` §7.3)。
- `launch_app` で他のアプリを前面に出すと、会話が止まる(§5.8)。
- 状態の通知に使える LED は、カメラ LED のオン/オフだけ(§8.2)。
