# 運用メモ(書き込み、設定、トラブル対応)

AtomS3R Cam + Atomic Echo Base を動かすための手順とトラブル対応。**資格情報(Wi-Fi のパスワード、トークン)は、このファイルに書かない。**

## 1. 機材

- M5Stack AtomS3R Cam + Atomic Echo Base(USB-C のケーブル 1 本。給電、書き込み、シリアルが、同じケーブル)
- 外付けのボタン(HY2.0 ポートの GPIO2 と GND の間。接続と電圧の注意は `README.md`)
- 開発用の PC と、**2.4GHz** の Wi-Fi(ESP32 は 5GHz に接続できない)。サーバー(`thinklet.agent.server`)が、同じ LAN で動いていること
- サーバー: モック(Gemini なし)または実サーバー(Gemini につながる)。接続先の URL は、サーバーを起動する人が決める

## 2. 書き込みの手順

1. ESP-IDF の展開(初回のみ。ネットワークが必要): `bash scripts/setup_esp_idf.sh`
2. 接続情報の既定値: `sdkconfig.defaults.local.example` を `sdkconfig.defaults.local` にコピーして、自分で書く(git 管理外)。キーは `CONFIG_AGENT_WIFI_SSID`、`CONFIG_AGENT_WIFI_PASSWORD`、`CONFIG_AGENT_SERVER_URL`、`CONFIG_AGENT_DEVICE_TOKEN`。NVS に値があれば、そちらが優先される(シリアルコンソール、§3)
3. ビルドと書き込み:
   ```bash
   scripts/idf.sh -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.atoms3r-cam-echo-base;sdkconfig.defaults.local" set-target esp32s3   # 初回、または sdkconfig.defaults* を変えたとき(sdkconfig を消してから)
   scripts/idf.sh build
   scripts/idf.sh -p /dev/cu.usbmodem2101 flash      # ポートは ls /dev/cu.usbmodem* で確認
   ```
4. host テスト(実機なし): `scripts/host_test.sh`

## 3. 設定(シリアルコンソール)

USB のシリアル(USB Serial/JTAG、115200 bps)に、行で入力する。例: `scripts/idf.sh -p /dev/cu.usbmodem2101 monitor`(終了は Ctrl+])。**ポートを開くと、実機が再起動する。**

| コマンド | 内容 |
|---|---|
| `set wifi <ssid> [password]` | Wi-Fi(2.4GHz)。空白を含むときは `"..."` で囲む |
| `set server <ws://host:port/v1/ws>` | サーバーの URL |
| `set token <token>` | デバイスのトークン |
| `show` | 現在の設定(パスワードとトークンは、一部だけ表示) |
| `talk` / `end` | 単押し / 長押しと同じ(ボタンがないときの操作、デバッグ用) |
| `diag wifi_off <秒>` | Wi-Fi を一時的に切って、復帰を試す |
| `reboot` | 再起動(設定は、再起動後に反映される)。**まれに、再起動のあと USB が固まる**。固まったら、USB を抜き差しする。確実に再起動するには、`reboot` ではなく、USB の抜き差し |
| `agent_help` | コマンドの一覧 |

**デバイスの ID は、MAC アドレス**(起動ログの `device id`)。サーバーの `devices.yaml` に、この ID とトークンを登録する。

## 4. 操作と音

操作表と音の一覧は、`README.md`。画面と LED はないので、状態は、音で確かめる。詳しい状態は、シリアルのログ(`application: STATE ...`)に出る。

| ログの `STATE` | 状態 |
|---|---|
| 2 | Wi-Fi に接続中 |
| 3 | 待機(Press to talk)。`Busy` は、使用中で会話が始まらなかったとき |
| 4 | 会話の開始中(`conversation.start` を送った。`started` を待っている) |
| 5 | 聞いています(マイクが開いている) |
| 6 | 考え中 |
| 7 | 話しています |
| 8 | 接続エラー(`E-...` のコード付き) |

エラーのコードの意味は、`main/app/error_presentation.cc` を参照。

## 5. よくあるトラブル

| 症状 | 対処 |
|---|---|
| 書き込みできない(`No serial data received`) | USB を抜き差しする。それでも駄目なら、reset ボタンを、緑の LED が点くまで約 2 秒長押し(ダウンロードモード)。その後、書き込み直す |
| 起動を繰り返す(panic) | ログを見る(`monitor`)。直るまで、書き込みには、ダウンロードモードが必要になることがある |
| ボタンを押しても、何も起きない | 起動ログの `button: gpio2 level at start: 1` を確認(押していないとき 1)。押す・離すで `button: level` が変わるか。変わらないときは、配線(信号線が GPIO2 か)、ボタンの向きを確認する。`talk` で、会話が始まるかも試す |
| `E-CFG` / `E-WIFI` | Wi-Fi の設定がない / 接続できない。2.4GHz の SSID か、パスワードを確認(§3)。起動直後に 1 回失敗するのは、正常(自動で再試行する) |
| `E-NET` | サーバーが動いているか、URL(IP、ポート)を確認。実機は、バックオフ(1〜10 秒)で自動再接続する |
| `E-AUTH` | トークンの誤り(サーバーの `devices.yaml` の `id` = MAC アドレスと、トークンの組)。`show` で確認する |
| `E-DUP` | 同じ ID(MAC)の別の端末が、接続した。端末が複数ないか確認する |
| `E-HELLO` | サーバーの応答が遅い。もう一度、単押しで再試行する |
| 使用中の音が鳴って、会話が始まらない | 同じグループの別のデバイスが、会話している。先に、その会話を終える |
| 音が出ない / 小さい | 音量(音声で「音量を上げて」)。Echo Base が刺さっているか(起動時に検出できないと、`Fatal error` のログ) |
| 映像が送られない | 会話が始まってから(`conversation.started` の後)、約 1 秒で始まる。起動ログの `camera ready` を確認。カメラの電源 LED は、会話中だけ点く |
| システムの Python が新しすぎる(ESP-IDF v5.5) | `scripts/setup_esp_idf.sh` が、3.9〜3.13 を自動で選ぶ。別のものは `IDF_PYTHON` で指定 |

## 6. ネットワークを切り替えるとき(スマホのテザリングを含む)

実機は **1 つのネットワーク**だけを覚える(NVS)ので、切り替えのたびに、次の手順が要る。**資格情報(SSID・パスワード)は、この文書に書かない。**

1. サーバーを動かす PC の IP を確認する(例: `ipconfig getifaddr en0`)。サーバーを起動し、`curl -s localhost:8081/healthz`(実サーバーの例)で確認する。
2. ESP32 を USB でつなぎ、シリアルを開く(開くと再起動する。待機になるまで待つ)。
3. `set wifi "<SSID>" "<パスワード>"`、`set server ws://<PC の IP>:8081/v1/ws`(トークンは、変えない)。
4. `show` で、SSID とサーバーの URL を確認する。
5. **USB を抜き差しして再起動する**(`reboot` のあと、まれに USB が固まるため。シリアルのウィンドウは、先に閉じる)。
6. 起動ログで `hello.ack` が出て、待機(`STATE 3`)になれば成功。サーバー側の `healthz` の `sessions` が増える。

- 接続できないとき: `E-WIFI` は SSID / パスワード / **2.4GHz か**、`E-NET` は PC の IP とポート・同じネットワークか・ファイアウォール、`E-AUTH` はトークンを確認する。
- ESP32 は **5GHz に接続できない**。スマホのテザリングは **2.4GHz** にする(iPhone: 設定 → インターネット共有 →「互換性を優先」をオン。Android: テザリングの設定で周波数帯を 2.4GHz に)。
- SSID とパスワードは、ASCII(英数字)で、空白を含まないものが、入力しやすく、確実(シリアルへの日本語や特殊な記号の入力は、端末によっては化ける)。パスワードは、8 文字以上(WPA2)。

## 7. 動作確認のチェックリスト

- [ ] サーバーが起動していて、実機のデバイス ID(MAC。起動ログの `device id`)が、サーバーに登録されている
- [ ] 実機を起動して、待機になる(ログの `STATE 3`、接続の音が鳴る)
- [ ] 単押し → 開始の音 → 話す → 応答の音声が聞こえる
- [ ] 「いま見えているものを教えて」→ カメラに写ったものを答える(ツール `take_snapshot`)
- [ ] 他のデバイス(THINKLET)から「アトムで写真を撮って」(**「アトム」は、サーバーの `config/devices.yaml` で、この端末に付けた呼び名(`name`)**。サンプルでは、ESP32 が「アトム」、THINKLET が「シンクレット」。別の呼び名を付けたら、それで頼む)→ **待機中・会話中の両方で**、シャッター音が鳴り、サーバーの `photos/<デバイス>/` に JPEG が保存される(要: サーバー 1.0-rev4 以上)
- [ ] 応答の途中の単押しで、音が止まる(割り込み)
- [ ] 長押し(約 1 秒)で、会話が終わる(終了の音)
- [ ] 「音量を下げて」で、音量が下がる
- [ ] 他のデバイス(THINKLET)が会話中に、ボタンを押すと、使用中の音が鳴って、会話は始まらない
- [ ] 他のデバイスから操作されたとき、音は鳴らない(写真のシャッター音だけ例外)
- [ ] サーバーを再起動しても、自動で復帰する(数秒。切断・接続の音が鳴る)
- [ ] 予備の USB ケーブルと、`scripts/` のコマンドが、手元にある
