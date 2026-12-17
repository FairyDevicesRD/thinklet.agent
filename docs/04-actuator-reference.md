# Actuator からの流用点(参考資料)

> `thinklet/` が、別プロダクトの Actuator アプリ(`thinklet.app.actuator`。このモノレポには含まれない)から参考にした点と、THINKLET 固有の参考情報(LED、scrcpy、ローカル TTS)をまとめた参考資料。`thinklet/` を読む人、改造する人向け。
>
> 関連文書: [`03-client-design.md`](03-client-design.md)(`thinklet/` の設計書)、[`../thinklet/docs/06-operations.md`](../thinklet/docs/06-operations.md)(構築と運用)。

## 1. 位置づけ
- Actuator: 外部の MCP クライアント(Claude Code など)から THINKLET を操作する MCP サーバーアプリ
- `thinklet/`(本アプリ): サーバー経由で Gemini と対話し、同等の端末操作をアプリ内ツールとして実行するアプリ
- 両者は、同じ端末に入れても干渉しない。本アプリは MCP サーバーを持たず、ポート 9000 を使わない
- 本アプリは Actuator に依存しない。共通ライブラリ化もしておらず、コードは、必要な分をコピーして使っている

## 2. 参考にした実装
Actuator のリポジトリ(このモノレポの外)でのパスは `app/src/main/java/ai/fd/thinklet/app/actuator/` 配下。

| 機能 | Actuator のクラス | `thinklet/` での扱い |
|---|---|---|
| 音量の上げ下げ | `data/repository/VolumeRepositoryImpl`(THINKLET SDK `sdk-audio`) | `data/device/` に置く。`set_volume` を追加している |
| アプリ起動 | `data/repository/AppLauncherRepositoryImpl`(Intent) | 許可リスト方式にしている(`03-client-design.md` §5.8) |
| レイヤー構成・Hilt 設定 | `di/`、`domain/`、`data/` | 構成を踏襲している |
| フォアグラウンドサービス | `data/service/McpServerService` | `AgentService` の雛形にしている |

## 3. 依存関係(参考)
- THINKLET SDK: `ai.fd.thinklet:sdk-audio`(音量制御)、`ai.fd.thinklet:sdk-led`(カメラ LED。§7.1)。バージョンは同じ(`gradle/libs.versions.toml` の `thinkletSdk`)
- Hilt、KSP
- `lifecycle-service`、`lifecycle-process`
- バージョンは、バージョンカタログ(`thinklet/gradle/libs.versions.toml`)で管理する

## 4. 他の THINKLET アプリの起動情報
`launch_app` の許可リストの元になる情報。クラス名は完全修飾名で Intent に指定する(表の `.MainActivity` は省略表記)。

| アプリ | パッケージ名 | クラス名 |
|---|---|---|
| SoundCompass | `ai.fd.thinklet.app.soundcompass` | `.MainActivity` |
| Camera Recorder | `ai.fd.thinklet.app.camerarecorder` | `.MainActivity` |
| Video Recorder | `com.example.fd.video.recorder` | `.MainActivity` |
| Actuator | `ai.fd.thinklet.app.actuator` | `.MainActivity` |

`thinklet/` の実装(`AndroidAppLauncher`)が許可リストに載せられるのは、このうち SoundCompass(`soundcompass`)と Camera Recorder(`camerarecorder`)と、近接センサーのアプリ(`proximitychecker`)。

## 5. key_config の知見
- ファイル: `key_config.json`
- 配置先: `/storage/emulated/0/Android/data/ai.fd.thinklet.app.launcher/files/key_config.json`
- 転送: `adb push key_config.json /storage/emulated/0/Android/data/ai.fd.thinklet.app.launcher/files/key_config.json`
- ドキュメント: https://fairydevicesrd.github.io/thinklet.app.developer/docs/keyConfig/
- `key-name`: `center` / `left` / `right`
- `key-event`: `single-released` / `long-released` / `released` / `pressed` / `long-pressed` / `double-pressed`
- `action-type` は `launch-app` のみ
- 同じボタンに複数のイベントを設定できる

`thinklet/` を `key_config` 経由で起動する設定の例(`03-client-design.md` §4 の B。`thinklet/key_config.example.json` が同じ形):
```json
{
  "key-config": [
    {
      "key-name": "center",
      "key-event": "single-released",
      "key-action": {
        "action-type": "launch-app",
        "action-param": {
          "package-name": "ai.fd.thinklet.app.agent",
          "class-name": "ai.fd.thinklet.app.agent.MainActivity",
          "flags": ["FLAG_ACTIVITY_NEW_TASK", "FLAG_ACTIVITY_SINGLE_TOP"]
        }
      }
    }
  ]
}
```
長押し用に `long-released` も同様に設定すると、単押しと長押しを区別できる。

## 6. 開発時の補助
Actuator の MCP サーバー(ポート 9000)は、開発中に Claude Code などから端末の音量などを操作する用途にも使える。`thinklet/` の開発・検証と並行して使ってよい。

## 7. THINKLET 固有の参考情報(LED、scrcpy、ローカル TTS)

`thinklet/` が画面のない首掛けデバイスとして動くための、参考情報。

### 7.1 LED(`ai.fd.thinklet:sdk-led`)
SDK のソース(`sdk-led` の sources.jar)と、THINKLET 向けのカメラ録画アプリの実装で確認した内容。

| 項目 | 内容 |
|---|---|
| 依存 | `ai.fd.thinklet:sdk-led`(`gradle/libs.versions.toml` の `thinklet-sdk-led`。`sdk-audio` と同じバージョン) |
| API | `LedClient(context).updateCameraLed(isActive: Boolean)` |
| 仕組み | `ai.fd.thinklet.system` の `LEDControlService` にバインドし、`Messenger` で `what = 2`(カメラ LED)、`arg1 = 1/0` を送る。呼ぶたびにバインドして、完了後にアンバインドする |
| 制御できる LED | **カメラ LED のオン/オフのみ**。他の LED、色、点滅パターンの API は SDK にない |

- カメラを使う間は点灯し、止めたら消灯する(`03-client-design.md` §8.2)。

### 7.2 scrcpy での画面表示
- THINKLET の開発者ドキュメント(`thinklet.app.developer` の `startGuide/2_useCamera.md`)に、手順がある。PC と THINKLET を**データ通信対応の USB ケーブル**で接続し、`scrcpy` をインストールしてミラーリングする。
- 画面のない THINKLET でも、scrcpy で開発・デモの画面を出せる(`03-client-design.md` §8.3)。

### 7.3 ローカル TTS(Josee TTS)
`FairyDevicesRD/droid.josee.tts` の README(GitHub の公開ページ)の内容と、THINKLET(THINKLET_LC01 / Android 8.1)の実機での確認結果。**ライブラリではなく、Android の TextToSpeech エンジンのアプリ**。

| 項目 | 内容 |
|---|---|
| 概要 | インターネット接続不要で日本語と英語の音声合成ができる、Android 向けの Text-to-Speech エンジン(完全オフライン) |
| 構成 | アプリ → Android `TextToSpeech` フレームワーク(`android.speech.tts`)→ Josee TTS サービス(`ai.fd.josee.app.tts.TtsService`)→ OpenJTalk(日本語)/ Flite(英語) |
| 動作環境 | Android 8.1 以上(API 27 以上)、**arm64-v8a のみ** |
| 音声 | 日本語は HTS Voice「Mei」(日本語女性音声)、英語は CMU US CLB |
| 導入 | エンジンの APK をビルドして `adb install`。「設定 → システム → 言語と入力 → テキスト読み上げの出力」で「Josee TTS」を優先エンジンにする。確認: `adb shell settings get secure tts_default_synth` |
| ライセンス | プロジェクトのコードは MIT。OpenJTalk、HTS Engine、MeCab、NAIST 辞書は Modified BSD。音声「Mei」は CC BY 3.0。Flite と CMU US CLB は BSD 系。README は、いずれも商用利用は可で、**帰属表示が必須**としている |
| サンプル | `sample/`(パッケージ `ai.fd.droid.sample.tts_client`)に、`TextToSpeech` API の呼び出し例がある |

**使い方**: `TextToSpeech(context, listener, "ai.fd.josee.app.tts")` で、**パッケージ名を指定して**エンジンを生成し、`speak()` で再生する。システムの既定のエンジン(`tts_default_synth`)は変えない(THINKLET の既定は標準の Pico のまま)。エンジンが無い・初期化に失敗したときは、効果音だけにする(`03-client-design.md` §8.1)。

**実機での確認結果**:
- エンジンの**パッケージ名は `ai.fd.josee.app.tts`**(サービスは `ai.fd.josee.app.tts.TtsService`、バージョン 1.0.0)。
- 日本語・英語とも利用できる(`isLanguageAvailable` が両方 `LANG_AVAILABLE`)。
- **初回の遅延**(実測): エンジンの初回の初期化は約 2.2 秒、以降は約 0.4 秒。発話の遅延(要求から `onStart` まで)は、約 0.4〜1.0 秒。本アプリは、サービスの開始時に初期化して、最初の音声案内で待たせない。
- **PCM を取り出せる**: `synthesizeToFile` で、48kHz・モノラル・16bit の WAV が出る(本アプリは `speak()` で再生するので、使わない)。
- **速度の調整が効く**: `setSpeechRate(1.5f)` で、約 1.5 倍速になる。
- **ネットワークを切っても動く**(Wi-Fi を無効にして確認)。
- **サイズ**: APK は約 82MB(展開後 約 212MB。日本語辞書 103MB、英語の音声 27MB)。arm64-v8a のみ。**APK は、このモノレポに入れない**(導入手順だけを置く。`../thinklet/docs/06-operations.md`)。

**帰属表示**: Josee TTS と音声の帰属表示(OpenJTalk、HTS Engine、MeCab、NAIST 辞書、音声「Mei」(CC BY 3.0)、Flite、CMU US CLB)は、`thinklet/THIRD_PARTY_NOTICES.md` に書く。

## 8. 制限事項
- Josee TTS の音の聞こえ方(明瞭さ、音量)は、耳で確認する必要がある(未確認。待機中・通話の系統の音量で聞こえるか)。
- Josee TTS をソースからビルドする場合、Mac では `droid.josee.tts` の `models/build.sh` の NDK コンパイラのパスを `prebuilt/linux-x86_64` から `prebuilt/darwin-x86_64` に直す必要がある(3 行)。
- `sdk-led` で制御できるのは、カメラ LED のオン/オフだけ(§7.1)。
- Actuator のクラス名・パスは、Actuator の現行の版に対する参考であり、版が変われば変わりうる。
