# 運用メモ(THINKLET クライアント)

THINKLET に `thinklet.app.agent` を入れて、動かして、デモで使うための手順。**実機で確認した手順だけ**を書く。
測っていない所要時間は「未計測」と書く。

- パッケージ名: `ai.fd.thinklet.app.agent`、`MainActivity`: `ai.fd.thinklet.app.agent.ui.MainActivity`
- 以降の `<シリアル>` は、`adb devices` に出る THINKLET のシリアル。複数の端末があるときは、`adb -s <シリアル>` を付ける。
- `adb` と `scrcpy` は、PC のターミナルで実行する。

## 1. 準備(開発用の Mac)

| 必要なもの | 備考 |
|---|---|
| JDK 17、Android SDK(platform 36、build-tools、platform-tools) | `local.properties` の `sdk.dir` に、SDK のパス |
| `adb`、`scrcpy` | THINKLET の画面を見せるのに使う |
| データ通信対応の USB ケーブル | 充電専用のケーブルでは、`adb` がつながらない |

`local.properties`(**コミットしない**。`local.properties.example` をコピーして書き換える):

```properties
sdk.dir=/path/to/android-sdk
AGENT_SERVER_URL=ws://<サーバーのIP>:8081/v1/ws
AGENT_DEVICE_ID=thinklet-001
AGENT_DEVICE_TOKEN=<サーバーの devices.yaml のトークン>
```

- `AGENT_DEVICE_ID` と `AGENT_DEVICE_TOKEN` は、サーバーの `config/devices.yaml` と同じ値にする(認証は、`Device-Id` とトークンの組で行う)。
- THINKLET SDK(`ai.fd.thinklet:sdk-audio`、`sdk-led`)は GitHub Packages にある。取得の認証情報(`USERNAME`、`TOKEN`)は、環境変数か `local.properties` に置く(Gradle のキャッシュにあれば、不要)。

## 2. ビルドとインストール

```bash
./gradlew test lint              # ローカルのテスト(デモまでは CI を使わない)
./gradlew assembleDebug
adb -s <シリアル> install -r app/build/outputs/apk/debug/app-debug.apk
```

- `install -r` は、アプリのデータ(録画、写真、`agent_config.json`)を残す。`adb uninstall` や「データ消去」は、それらを消す。

## 3. 権限の付与(画面のない端末は、adb で付与する)

```bash
adb -s <シリアル> shell pm grant ai.fd.thinklet.app.agent android.permission.RECORD_AUDIO
adb -s <シリアル> shell pm grant ai.fd.thinklet.app.agent android.permission.CAMERA
```

- `POST_NOTIFICATIONS` は、Android 13 以降の権限。THINKLET(Android 8.1)では、付与しない(`pm grant` が `Unknown permission` で失敗する)。
- 付与できたかの確認: `adb shell dumpsys package ai.fd.thinklet.app.agent | grep granted=true`。

## 4. 起動と終了

```bash
adb -s <シリアル> shell am start -n ai.fd.thinklet.app.agent/.ui.MainActivity   # 起動(フォアグラウンドサービスも始まる)
adb -s <シリアル> shell am force-stop ai.fd.thinklet.app.agent                    # 終了
```

- 起動すると、サーバーに接続し、画面に「待機中」が出る(接続できなければ「未接続」)。
- サービスが動いているあいだは、Wi-Fi の省電力と CPU のスリープを止める(`PowerLocks`)。バッテリーは減る。
- **画面が消灯(`Dozing`)していると、`adb shell input keyevent` のキーがアプリに届かない**。必要なら `adb shell input keyevent KEYCODE_WAKEUP`。画面のない THINKLET で、画面の消灯中に物理の center が効くかは、未確認。

## 5. ボタン(center)の割り当て

| 操作 | 待機中 | 会話中 |
|---|---|---|
| center 短押し | 会話を始める | 発話を中断する(割り込み) |
| center 長押し(約 0.5 秒) | なし | 会話を終える |
| left / right | 音量の上げ下げ(OS) | 音量の上げ下げ(OS) |

- アプリが前面のとき: アプリがキー(`KEYCODE_CAMERA`)を直接受ける(単押し・長押しをアプリで判定)。
- アプリが**前面にない**とき(POWER の短押しで Home に戻ったなど): ランチャーの `key_config.json` で、center をアプリの起動に割り当てる。

```bash
# 元の設定は、先に退避する(上書きされる)
adb -s <シリアル> pull /storage/emulated/0/Android/data/ai.fd.thinklet.app.launcher/files/key_config.json ./key_config.backup.json
adb -s <シリアル> push key_config.example.json /storage/emulated/0/Android/data/ai.fd.thinklet.app.launcher/files/key_config.json
```

- `key_config.example.json`: center の短押し(`single-released`)と長押し(`long-released`)で、アプリを `ACTION_CENTER_SINGLE` / `ACTION_CENTER_LONG` で起動する。ランチャーは、キーのたびにファイルを読み直す(再起動は不要)。
- 元に戻す: 退避したファイルを、同じ場所に `push` する。
- POWER の**長押し**は、電源 OFF になる(端末の仕様)。使っている間は押さない。

## 6. 設定(`agent_config.json`。接続先の切り替え)

`local.properties`(ビルド時の初期値)より、端末の `agent_config.json` が**優先**される。書いた項目だけが上書きする。

```json
{
  "server_url": "ws://<サーバーのIP>:8081/v1/ws",
  "device_id": "thinklet-001",
  "device_token": "<トークン>"
}
```

```bash
adb -s <シリアル> push agent_config.json /storage/emulated/0/Android/data/ai.fd.thinklet.app.agent/files/agent_config.json
adb -s <シリアル> shell rm /storage/emulated/0/Android/data/ai.fd.thinklet.app.agent/files/agent_config.json   # 消すと、初期値に戻る
```

- **置く・置き換える・消すと、約 1 秒で、新しい設定につなぎ直す**(実機で確認)。アプリの再起動は不要。
- `server_url` は `ws://` か `wss://`。それ以外は、拒否して、直前の設定を保つ。壊れたファイル(書き込み途中など)も、直前の設定を保つ。
- `launch_app` で起動を許すアプリは、`"launch_apps": ["proximitychecker"]` のように、名前の配列で選ぶ(書かなければ、**`proximitychecker`(近接センサーのアプリ)だけ**)。選べる名前は `proximitychecker`、`soundcompass`、`camerarecorder`。`[]` で、どれも許さない。`soundcompass` と `camerarecorder` は、起動するとカメラを開き、会話中の本アプリのカメラを奪うので、デモでは許さない。設定を変えると、つなぎ直すときに、Gemini への宣言(`hello.tools`)も変わる。
- **他のアプリを起動したあと、本アプリに戻す**: 電源ボタン(OS が Home に戻す)→ **center 短押し**(`key_config.json` の候補 B が、本アプリを前面に出す。待機中なら、会話も始まる)。`key_config.json` は、`adb push key_config.example.json /storage/emulated/0/Android/data/ai.fd.thinklet.app.launcher/files/key_config.json`。`launch_app` で起動したアプリ(近接センサー)が前面でも、会話・マイク・カメラ・LED は続く(実機で確認済み)。
- `agent_config.json` は、**コミットしない**(`.gitignore` 済み)。サンプルは `agent_config.example.json`。
- 画面(scrcpy)の下に、いまのサーバー、デバイス ID、マスクしたトークンが出る。

## 7. 音声案内(Josee TTS)

接続できない、認証に失敗、通信が切れた、再接続した、を、**会話の外で**日本語で話す(会話中は話さない)。
エンジンが入っていないときは、効果音だけになる(画面には出ない。`logcat` の `AgentVoice` に出る)。

- エンジンは、**ローカルTTSのアプリ**(`FairyDevicesRD/droid.josee.tts`)。**APK(約 82MB)は、このリポジトリに入れない**。
- 入れる手順(Mac):
  1. `droid.josee.tts` を取得する。
  2. **Mac では、`models/build.sh` の NDK のパス(`prebuilt/linux-x86_64`、3 行)を `prebuilt/darwin-x86_64` に直す**。
  3. `models/fetch.sh` → `models/patch.sh` → `models/build.sh` → `models/allocate.sh` → `engine/` で `./gradlew assembleDebug`(NDK 26.3 以降、arm64-v8a)。
  4. `adb -s <シリアル> install -r engine/app/build/outputs/apk/debug/<APK>`。
- 確認: `adb shell pm list packages | grep josee` が `package:ai.fd.josee.app.tts` を返す。ログ `AgentVoice: Josee TTS ready`。
- **システムの既定の TTS エンジンは、変えない**(アプリが、パッケージ名を指定して使う)。
- 帰属表示は `THIRD_PARTY_NOTICES.md`。

## 8. 録画と写真の取り出し

録画と写真は、アプリ専用の領域(`Android/data/<パッケージ>/files/`)に保存される。**端末の画面からは見えない**ので、`adb` で取り出す。

```bash
./scripts/pull-media.sh <出力先ディレクトリ> <シリアル>   # recordings/ と photos/ をまとめて取り出す
```

- 録画: `recordings/rec_<時刻>.mp4`(H.264 800x600 + AAC 16kHz モノ。マイクの音声が入る。`agent_config.json` の `"recording": {"audio": false}` で、映像だけ。上限は 10 分・300MB)。QuickTime や VLC で再生できる。
- 写真: `photos/photo_<時刻>.jpg`。
- 取り出したファイルは、Mac の QuickTime や VLC で再生できる。

## 9. scrcpy で画面を見せる

```bash
scrcpy -s <シリアル>
```

- 画面は 1080x1920(縦)。デモ表示は、状態(待機中・聞いています・考え中・話しています)、字幕、AI に送った映像、ツールのログを、大きな文字で出す。
- 画面が消えていたら、`adb shell input keyevent KEYCODE_WAKEUP`。アプリが前面にある間は、画面を消灯させない。

## 10. ネットワークの切り替え(Wi-Fi が使えないとき: スマホのテザリング)

3台(Mac、THINKLET、ESP32)を、同じテザリングにつなぐ(ESP32 は 2.4GHz のみ)。**所要時間は未計測**(10/29 の通しで計測して、ここに書く)。

| 作業 | 内容 | 時間の目安 |
|---|---|---|
| 1. Mac(サーバー) | Mac をテザリングにつなぎ、**Mac の IP を確認**(`ipconfig getifaddr en0`)。サーバーを起動し、`curl -s localhost:8081/healthz` で確認(`thinklet.agent.server` の `docs/runbook.md`) | 未計測 |
| 2. THINKLET の Wi-Fi | **scrcpy の画面で、設定 → Wi-Fi から、テザリングを選んで、パスワードを入力する**(Android 8.1 には、`adb` で Wi-Fi につなぐコマンドがない)。パスワードは、このリポジトリに書かない | 未計測(実機で測る) |
| 3. THINKLET の接続先 | `agent_config.json` の `server_url` を `ws://<MacのIP>:8081/v1/ws` にして `adb push`(上の §6)。約 1 秒でつなぎ直す(確認済み) | 約 1 秒(確認済み) + 手作業 |
| 4. ESP32 | `thinklet.agent.esp32` の手順で、`set wifi`(SSID・パスワード)、`set server`、reboot。2.4GHz を確認(資格情報は、このリポジトリに書かない) | `esp32` の手順書に従う |
| 5. 疎通確認 | `curl -s <MacのIP>:8081/healthz` の `sessions` が 2。THINKLET の画面が「待機中」 | 未計測 |

- つなぎ直したあと、**「接続しました」の音声案内**が鳴る場合がある(切断の案内を話した後に直ったとき)。
- THINKLET と Mac が、同じネットワークにいることを確認する(別のネットワークだと、「サーバーに接続できません」の音声案内が出る)。
- 別のデバイス(ESP32 など)が会話中に、center を押すと、会話は始まらず、**短い 2 連の中くらいの音と「ほかの端末が使用中です」の音声案内**が鳴って、待機に戻る(サーバーの先勝ち設定。`error(busy)`)。先の会話が終わってから、押し直す。自動では再試行しない。

## 11. よくあるトラブル

| 症状 | 原因と対処 |
|---|---|
| 画面が「未接続」のまま / 「サーバーに接続できません」 | サーバーが動いていない、IP が違う、別のネットワーク。`curl -s <IP>:8081/healthz` を Mac から試す。THINKLET の `server_url` を、画面の下の表示で確認 |
| 「認証に失敗しました」 | `device_id` かトークンが、サーバーの `devices.yaml` と違う。`agent_config.json` か `local.properties` を直す |
| center を押しても反応がない | 画面が消灯(`Dozing`)している(`KEYCODE_WAKEUP`)。アプリが前面にない(`key_config.json` を確認)。権限(§3) |
| 会話を始めても、自分の声に反応しない | マイクの権限(`RECORD_AUDIO`)が無い。`logcat` の `AgentMic` に `RECORD_AUDIO is not granted` |
| エージェントの声が小さい | 通話の系統の音量は 5 段階(`STREAM_VOICE_CALL`)。left / right ボタンで上げる。「音量を上げて」でも上がる |
| 「画像を見せて」で見えない | カメラの権限(`CAMERA`)が無い、他のアプリがカメラを使っている。`logcat` の `AgentCamera` |
| 録画・写真が見つからない | 端末の画面からは見えない。`scripts/pull-media.sh`(§8) |
| 音声案内が話さない | Josee TTS が入っていない(§7)。`logcat` の `AgentVoice` に `not available` |
| 他のデバイスのカメラの映像を、AI が見られない | **仕様**。`take_snapshot` は、他のデバイスから呼べない(`remote: false`)。写真は THINKLET に保存されるだけ |
| `adb` が端末を見つけない | データ通信対応のケーブルか。`adb kill-server && adb start-server`。端末の USB デバッグが有効か |
| `logcat` で、古い行が消える | バッファが小さい(カメラの詳細ログで押し出される)。ファイルに取りながら試す(`adb logcat -v time -s AgentController:I ... > log.txt`) |
| 待機中に、1 秒ほど切れて、すぐ戻る | `keepalive ping timeout`(Wi-Fi の省電力)。`PowerLocks` で減らしている。3 秒以内に直れば、音声案内は話さない |

ログのタグ: `AgentController`(状態、ツール)、`AgentWebSocket`(接続)、`AgentMic`、`AgentPlayback`、`AgentCamera`、`AgentCue`(効果音)、`AgentVoice`(音声案内)、`AgentConfig`(設定)、`AgentPower`、`LedClient`(カメラ LED)。音声・映像の内容、トークンは、ログに出さない。

## 12. 使う前のチェックリスト

- [ ] サーバー(Mac)が動いている: `curl -s localhost:8081/healthz` が `status: ok`、`sessions` が 2(THINKLET と ESP32)
- [ ] THINKLET の電池が十分(`adb shell dumpsys battery | grep level`)。USB 給電なら、`AC powered: true`
- [ ] アプリが入っていて、権限が付いている(§2、§3)
- [ ] THINKLET の接続先が、使うサーバーになっている(§6、§10)。画面の下の表示で確認
- [ ] Josee TTS が入っている(§7): Wi-Fi を切って、音声案内が話すことを、1 回確認する
- [ ] `scrcpy` で画面が出る。画面が消灯していない
- [ ] center 短押しで、会話が始まる(「聞いています」)。長押しで、終わる(「待機中」)
- [ ] 音量が、使う場所で聞こえる大きさ(left / right ボタン、または「音量を上げて」)
- [ ] 物を見せて、「これ何?」に正しく答える(`take_snapshot`)。画像の向きが、上下逆でない
- [ ] 「録画して」「録画を止めて」で、カメラ LED が点灯・消灯する。`scripts/pull-media.sh` で、取り出して再生できる
- [ ] ESP32 から、THINKLET の音量・録画を操作できる。録画では、THINKLET が短い「ピッ」を鳴らし、LED が点く
- [ ] THINKLET から、「アトムの音量を上げて」が通る
- [ ] 録画・写真が溜まっていない(`adb shell ls .../files/recordings`)。不要なら消す
- [ ] `adb` と `scrcpy` が、つながっている端末は 1 台だけ(複数なら `-s <シリアル>`)
- [ ] 資格情報(トークン、Wi-Fi のパスワード)が、画面・資料に映らない(画面のトークンは、マスクされる)
