# esp32/ 設計書

> この文書は、`esp32/`(ESP32 ファームウェア)の設計書。実装を読む人、改造・貢献する人向け。
> 関連文書: 全体像は `00-overview.md`、通信仕様は `01-protocol.md`。実機のセットアップと確認の手順は `../esp32/docs/demo-runbook.md`。

## 1. 概要

M5Stack **AtomS3R Cam + Atomic Echo Base** 上で動くクライアントファームウェア。
音声と映像(JPEG)で、`server/` と対話する。画面はない。

ファームウェアは新規に開発した。構造と、ごく一部のコード・設定値は、xiaozhi-esp32(MIT)を参考にした(帰属は `THIRD_PARTY_NOTICES.md`)。

| 対象 | 取り入れたこと |
|---|---|
| xiaozhi-esp32 | 音声サービスのタスクとキューの構成、半二重の考え方、状態機械、AtomS3R + Echo Base のピン配置と ES8311 の設定値 |

xiaozhi-esp32 との主な違い:

- **会話のたびに接続を開閉せず、常時接続する**(待機中も、他のデバイスからの `tool_call` を受けるため)。
- 端末のツールは、独自のプロトコル(`hello.tools`、`tool_call`、`tool_result`)で扱う(MCP は使わない)。
- 映像は、HTTP POST ではなく、WebSocket のバイナリフレーム(JPEG)で送る。
- ESP-IDF は v5.5.3 に固定している(上流は v6.0.1 以上)。Opus 24kHz のエンコード・デコードと `esp_websocket_client` が、v5.5.3 で動くことを確認している。

### 1.1 ハードウェア

| 項目 | 内容 |
|---|---|
| SoC | AtomS3R Cam の ESP32-S3-PICO-1-N8R8(8MB Flash、8MB Octal PSRAM) |
| カメラ | GC0308(0.3MP、最大 640x480、YUV422 / RGB565。**JPEG は出せない**)。電源は **GPIO18(POWER_N)を Low** にして入れる(本体の電源 LED と連動) |
| カメラのピン | XCLK=21、SCCB(SDA=12、SCL=9)、VSYNC=10、HREF=14、PCLK=40、D0〜D7=3、42、46、48、4、17、11、13 |
| 音声コーデック | Echo Base の **ES8311**(I2C `0x18`)。マイクとスピーカーを 1 つの I2S で全二重に扱う |
| I2S | WS=GPIO6、BCLK=GPIO8、DIN=GPIO7、DOUT=GPIO5、MCLK なし |
| 音声の I2C | SDA=GPIO38、SCL=GPIO39(ES8311 と、スピーカーのミュートを制御する PI4IOE `0x43`)。コントローラは `I2C_NUM_0` |
| IMU | BMI270(I2C `0x68`、SDA=GPIO45、SCL=GPIO0)。**現在は使っていない** |
| ボタン | 本体には、リセット以外のボタンがない。**外付けのボタン**を、HY2.0 ポートの GPIO2 と GND の間につなぐ(内蔵のプルアップ、押すと Low) |
| 画面・LED | なし。状態は効果音で知らせる(本体の電源 LED は、カメラの電源に連動し、単独では制御できない) |
| IR LED | GPIO47(使わない) |

- ESP32-S3 の **I2C コントローラは 2 つ**しかない。音声を `I2C_NUM_0`、カメラの SCCB を esp32-camera の既定(`I2C_NUM_1`)に置いた。IMU を使うには、3 本目のバスが要る(§12)。
- PSRAM は Octal(8MB)。Flash は 8MB・QIO 80MHz。シリアルは、ESP32-S3 内蔵の USB Serial/JTAG(ポートを開くと、実機が再起動する)。
- 起動時に、I2C で ES8311(`0x18`)と PI4IOE(`0x43`)を探し、見つからなければ、`FatalError` で止まる。

### 1.2 技術スタック

| 項目 | 内容 |
|---|---|
| 言語・規約 | C++(ESP-IDF)。Google C++ Style、clang-format(§11) |
| ESP-IDF | v5.5.3(固定) |
| 音声コーデック(ES8311) | `esp_codec_dev` |
| Opus | `esp_audio_codec` |
| WebSocket | `esp_websocket_client`(自動再接続は無効。自前のバックオフ) |
| カメラ | `esp32-camera`(YUV422 で取得)、JPEG への変換は `esp_new_jpeg`(`espressif/esp_new_jpeg`) |
| JSON | `cJSON` |
| 設定の保存 | NVS |

部品の版は `main/idf_component.yml` で範囲を指定し、`dependencies.lock` で固定している。ビルド構成は `sdkconfig.defaults` + `sdkconfig.defaults.atoms3r-cam-echo-base` + `sdkconfig.defaults.local`(git 管理外)。host テストは `scripts/host_test.sh`(GoogleTest と cJSON を取得。ESP-IDF 不要)。

## 2. 構成

### 2.1 ディレクトリ構成

```text
esp32/
  CMakeLists.txt, partitions.csv, dependencies.lock
  sdkconfig.defaults, sdkconfig.defaults.atoms3r-cam-echo-base, sdkconfig.defaults.local.example
  docs/(運用手順書。プロトコルはルートの `../protocol/`。コピーは持たない)
  main/
    main.cc                    # app_main: Application を起動するだけ
    Kconfig.projbuild          # 接続先の既定値(CONFIG_AGENT_*)
    app/       application、状態機械、判断のルール(session_policy)、半二重のゲート、
               映像のゲート(video_gate)、接続・切断の音の条件(connection_cue)、エラーの分類
    net/       wifi_manager、agent_protocol(WebSocket)、message_codec(JSON)、hello_params、
               disconnect_classifier、ws_message_assembler
    audio/     audio_codec_hal(ES8311 / I2S / PI4IOE)、audio_service、opus_codec、
               packet_ring(下りの再生キュー)、effect_tones / effect_queue(効果音)
    camera/    camera_service(電源、初期化、JPEG、ストリーム、スナップショット)、
               power_up_sequence(準備の順序と、会話の状態の再確認)
    input/     button_detector(デバウンス、単押し・長押し)、button_service(GPIO の読み取り)、
               button_mapping(状態 × 操作 → 入力イベント)
    tools/     tool_registry(端末操作ツール)
    settings/  settings(NVS)、serial_console、console_commands
    board/     atoms3r_cam_echo_base.h(ピン、I2C アドレス)
  host_test/   単体テスト(ESP-IDF 不要。GoogleTest)
  scripts/     idf.sh、setup_esp_idf.sh、host_test.sh など
```

### 2.2 責務の分離

- `Application` が、状態機械・入力・通信・音声・カメラを調停する。各モジュールは互いを直接呼ばず、イベント(キュー)で main タスクへ渡す。WebSocket の受信コールバックでは、重い処理をしない。
- **入力の種類を、状態機械は知らない**。外付けボタン、シリアルコンソールの `talk` / `end` は、どれも `ButtonGesture`(単押し/長押し)に揃えて、同じイベントで渡す(IMU などを足すときも同じ)。
- 判断のルール(切断の分類、`error` の扱い、`hello.ack` の検証、映像の送出の条件、接続音の条件など)は、副作用のない純粋なロジックとして切り出し、host テストで検証する。時刻は、呼び出し側が渡す。
- ボード依存(ピン、Echo Base の検出)は `board/` に閉じ込める。

### 2.3 タスクとイベント

| タスク | 役割 |
|---|---|
| main(イベントループ) | 状態遷移、メッセージの処理 |
| audio_input | I2S から読む → Opus にエンコード → 送信(スタック 24KB) |
| audio_output | 再生キューから取り出す → デコード → I2S へ書く。効果音も再生する(スタック 24KB) |
| camera | カメラの電源・初期化、1 fps のフレームの取得・JPEG 化・送信、スナップショット |
| button | 10ms 周期で GPIO を読み、判定の結果をイベントで渡す |
| websocket(ライブラリ内部) | 受信コールバック。イベントで main へ渡す |

- キューは固定容量で、ヒープの確保を避ける。大きなバッファ(再生キュー、フレームバッファ、JPEG の出力)は、PSRAM に静的に置く。音声フレームのホットパスでは確保しない。

## 3. 状態機械

```text
Starting ──Wi-Fi──► Connecting ──hello.ack──► Idle ──単押し──► ConversationStarting ──started──► Listening ⇄ Thinking ⇄ Speaking
   │ 設定なし            │ 失敗                  ▲ ▲                │ 10 秒で started が来ない / error / busy      │ 長押し / ended / error(fatal)
   ▼                     ▼                       │ └────────────────┴──────────────────────────────────────────────┘
WifiConfiguring     ConnectionError ──単押しで再試行──┘
```

| 状態 | 内容 |
|---|---|
| `Starting` | 起動、Echo Base の検出、Wi-Fi の接続 |
| `Idle` | 待機。WebSocket は接続したまま、マイクとカメラは停止。他のデバイスからの `tool_call` を受けて実行する(§6.3) |
| `Connecting` | WebSocket の接続と `hello`(起動時、切断後の再接続)。成功すれば `Idle` |
| `ConversationStarting` | `conversation.start` を送り、`conversation.started` を待っている(10 秒で、`conversation.stop` を送って `Idle` に戻る) |
| `Listening` | マイクを送信中 |
| `Thinking` | サーバーの `state: thinking` |
| `Speaking` | サーバーの `state: speaking`。**マイクは停止**(半二重) |
| `ConnectionError` | 接続に失敗した(Wi-Fi、サーバー、認証)。単押しで再試行 |
| `SessionError` | サーバーが `error(fatal)` を返した、または会話中に切断された。単押し・長押しで `Idle` へ |
| `FatalError` | 起動時に Echo Base が見つからない等。再起動まで復帰しない |

- 状態機械は `app/device_state_machine`、判断のルールは `app/session_policy`(host テストで検証)。不正な遷移は、拒否してログに残す。
- 会話中の切断では、`SessionError` のまま、裏で再接続する(`tool_call` を受けられるように)。認証失敗(`E-AUTH`)と置き換え(`E-DUP`)は、再接続せず `ConnectionError` で止まる。
- 待機中に切断されたら、`Connecting` に戻って再接続する(指数バックオフ、1s → 最大 10s)。再接続中に単押しされたら、接続が済んだら会話を始める(押してから 10 秒以内)。
- **使用中(`error(busy)`)**: 同じグループで、別のデバイスが会話中のとき、`conversation.start` は `error(busy, fatal: false)` で断られる(`conversation.started` も `ended` も来ない)。`Idle` に戻り、使用中の音を鳴らす。`stop` は送らない。自動では再試行しない。

## 4. 入力

外付けボタンの 1 つで、THINKLET の center と同じ割り当てにする。

| 入力 | `Idle` | `Listening` / `Thinking` | `Speaking` | `ConnectionError` / `SessionError` |
|---|---|---|---|---|
| 単押し | 会話開始 | (何もしない) | `interrupt`(再生キューも破棄) | 再試行 / `Idle` へ |
| 長押し(約 1 秒) | なし | 会話終了 | 会話終了 | `Idle` へ |

- `ButtonDetector`(host テスト済み、時刻を注入): デバウンス 30ms、長押し 1 秒(押し始めから数える。押している間に 1 回だけ出し、離しても単押しは出さない)、**起動時から押されたままのボタンは、離されるまで無視**する。`uint32_t` の時刻の桁あふれにも対応する。
- `ButtonService` が 10ms 周期で GPIO2 を読む。押したときの極性(Low)は、`kPressedLevel`。
- **古い入力は捨てる**: main が長く止まっている間(Wi-Fi の待ちなど)の押下は、2 秒より古ければ捨てる。
- 単押し・長押しの時間は、`constexpr` の定数。
- シリアルコンソールの `talk`(単押し)と `end`(長押し)は、デバッグ用に残している。

## 5. 音声

### 5.1 設定

- ES8311 を **24kHz・mono・16bit** で全二重に動かす。`hello.audio`: `codec: opus`、`sample_rate: 24000`、`frame_ms: 60`。上りを 24kHz のまま Opus にするので、リサンプルは要らない(サーバーが 16kHz に変換する)。
- Opus: 24000Hz・mono・60ms(1440 サンプル)・application AUDIO・**24kbps 固定**・complexity 1・DTX / FEC オフ(`01-protocol.md` §6)。実測: ESP32-S3(240MHz)で、エンコード平均 8.7ms、デコード平均 5.4ms(1 フレームあたり)。

### 5.2 上り・下り

- 上り: `audio_input` が I2S から 60ms 分を読み、Opus にエンコードし、先頭に `0x01` を付けて、1 つのバイナリフレームとして送る(バッファは再利用する)。
- 下り: 先頭の `0x02` を除き、Opus パケットを再生キューへ。`audio_output` がデコードして I2S に書く。`audio.flush` または `interrupt` で、キューと再生中のバッファを破棄する。再生キューは、固定長スロット(512 バイト × 約 200 スロット = 約 12 秒分)を PSRAM に置く(`PacketRing`)。満杯のパケットは捨てて、数える。
- 音量は ES8311 の出力ゲインで制御し、スピーカーのミュートは PI4IOE で行う。

### 5.3 半二重

- `Speaking` に入ったら、マイクの送信を止める。
- 再開の条件は、(1) サーバーから `state: listening` を受けた、(2) ローカルの再生キューが空(最後の書き込みから I2S の DMA が出終わるまで待つ)、(3) ガード時間 **200ms** が経った、のすべて(`HalfDuplexGate`)。再生キューが一瞬空になっただけでは、開かない。
- `conversation.started` を受けてから、マイクを開く。開始の効果音は、その前に鳴らし終える(効果音をマイクが拾わないように)。
- 全二重(デバイス AEC)は、実装していない。`hello` の `capabilities.duplex` を変えるだけで切り替えられるようにしてある。

### 5.4 効果音

画面も LED もないので、状態は音で知らせる。音は、コードから合成する(`audio/effect_tones`。データを持たない)。再生待ちは、小さな FIFO(`EffectQueue`)で、上書きで失われない。

| 音 | 意味 |
|---|---|
| 上がる 2 音(880 → 1320Hz) | 会話の開始 |
| 下がる 2 音(1320 → 880Hz) | 会話の終了 |
| 上がる 3 つの短い音(660 → 880 → 1100Hz) | サーバーにつながった |
| 下がる 3 つの短い音 | つながっていたサーバーから切れた |
| 低い 2 音(330Hz) | エラー |
| 短い 2 連(587Hz) | 使用中(`busy`) |

- 接続・切断の音の条件(`ConnectionCuePolicy`、host テスト済み): 接続は、起動後の最初、または切断の音を鳴らした後の復帰のときだけ。切断は、接続できていた状態からの最初の 1 回だけ(再接続に失敗し続けても鳴らさない)。会話中の切断や認証エラーなど、エラーの音が鳴るときは、重ねて鳴らさない。
- **他のデバイスからの操作(`origin` 付きの `tool_call`)、`preempted` では、音を鳴らさない**(近くのデバイスのマイクへの混入を避けるため)。画面もないので、通知はしない。**例外: `take_photo` は、`origin` の有無にかかわらず、撮影の直前にシャッター音(`Effect::kShutter`、高く短い 2 音)を鳴らす**(THINKLET と同じ規則。撮られたことを、周囲に知らせる)。会話中の撮影では、シャッター音が、半二重の規則(効果音の再生中はマイクを送らない)でマイクを止めるか、または拾われうる。

## 6. 通信

### 6.1 接続のしかた

- **常時接続**。起動して Wi-Fi に接続したら、`esp_websocket_client` で接続 → `hello` を送る → `hello.ack` を待つ(10 秒) → `Idle`。
- 単押しで `conversation.start` を送る(接続済みなので、開始が速い)。**`conversation.started` を受けてから、マイクを開く**。10 秒で来なければ、`conversation.stop` を送って `Idle` に戻る。
- ヘッダ: `Authorization: Bearer <token>`、`Device-Id`(Wi-Fi の MAC)、`Protocol-Version: 1`、`Client-Id`(初回起動で生成した UUID。NVS)。
- `esp_websocket_client`: 自動再接続は無効(自前のバックオフ 1s → 2s → 4s → 8s → 最大 10s)。クライアントの ping は 20 秒、pong のタイムアウトは 60 秒。受信バッファは 2048 バイトで、分割された受信は `WsMessageAssembler`(上限 8192 バイト)で組み立てる。送信と `Stop()` は mutex で排他し、接続の世代番号で、古い接続のイベントを無視する。
- Wi-Fi の省電力は切る(`WIFI_PS_NONE`)。起動直後の最初の接続が、1 回失敗することがあるが、自前の再試行で数秒で接続する。

### 6.2 `hello`

`01-protocol.md` §3.1 の例に従う。この機種は、`capabilities.video: stream`、`camera.max_edge: 640`、音声は Opus 24kHz・半二重、`tools` は §8.3 のツール(各ツールの `remote` に従う。他のデバイスから呼べるのは音量と状態のツールと `take_photo`(`remote: true`、`image: true`)で、`take_snapshot` は `remote: false`)。カメラの初期化に失敗したときは、`video: none` にし、`take_snapshot` と `take_photo` も載せない。`hello.ack` には、サーバーが決めた映像のパラメータ(fps、長辺、JPEG の品質)が入る。

### 6.3 待機中の `tool_call`

- **`Idle` でも、`tool_call` を受けて実行する**。受信コールバックでは実行せず、イベントで main へ渡す。実行するのは、マイクを使わないツールだけ(カメラを使う `take_snapshot` は、`remote: false` で、他のデバイスからは呼べない。`take_photo` は、カメラを使うが、会話の外で単発に撮れる)。`take_photo` は非同期(§7.4)で、main のループを止めない。
- `origin` 付きの `tool_call` では、音を鳴らさない(`take_photo` のシャッター音だけ例外)。

### 6.4 エラーの扱い

| 事象 | 動作 |
|---|---|
| 接続失敗(Wi-Fi、DNS、TCP) | `ConnectionError` |
| HTTP 401 / クローズコード 4001 | `ConnectionError`(`E-AUTH`。再試行しても直らない) |
| クローズコード 4009(同じデバイスの新規接続で置換された) | 再接続しない。`ConnectionError`(`E-DUP`) |
| `hello.ack` のタイムアウト | `ConnectionError`(`E-HELLO`) |
| `error(busy)` | `Idle`、使用中の音(`stop` は送らない) |
| `error(fatal: true)` / 想定外の切断 | `SessionError` |
| `conversation.ended` | `Idle`(終了の音。`preempted` は音なし) |

エラーのコード(ログに出る。`app/error_presentation`):

| コード | 意味 |
|---|---|
| `E-CFG` | Wi-Fi の設定がない |
| `E-WIFI` | Wi-Fi に接続できない |
| `E-NET` | サーバーに接続できない(再接続中) |
| `E-AUTH` | 認証に失敗(トークンの誤り) |
| `E-DUP` | 同じ ID の別の端末が接続した |
| `E-SRV` | サーバーが接続を閉じた / サーバーのエラー |
| `E-HELLO` | `hello.ack` が来ない |
| `E-AUDIO` | 音声の形式が想定と違う |

切断の分類は `ClassifyDisconnect`(host テスト済み)。切断を処理した後に届く古い接続のメッセージは、処理しない。

## 7. 映像

`01-protocol.md` §2、§3.2、§5.3、§7 に従う。

### 7.1 規則(`VideoGate`、host テスト済み)

- **カメラの電源は、会話中と、`take_photo` の撮影中だけ入れる**。`conversation.start` を送ったときから、会話が終わる(`ended`、`stop`、busy、タイムアウト、切断)まで。待機中は、止める(電源 LED も消える)。
- **0x03(1 fps のストリーム)は、`conversation.started` を受けてから**、カメラが準備できている間だけ送る。0x04(`take_snapshot` の応答)も、同じ条件。`take_photo` の 0x04 だけは、会話とは無関係(§7.4)。
- エンコード中に会話が終わったら、フレームを送らずに捨てる(`conversation.stop` の後に 0x03 が届かないように)。

### 7.2 カメラの準備(`RunPowerUp`、host テスト済み)

猶予 200ms → 電源 ON(GPIO18 を Low)→ 500ms 待つ → 初期化(esp32-camera、JPEG エンコーダー)。**各段階の前に、会話が続いているかを確認**し、終わっていたら、そこで止めて、電源を切る。busy は `conversation.start` の直後に来るので、猶予の間に会話が終われば、電源を入れない(電源 LED も点かない)。準備の完了は、開始の約 1.0 秒後で、`conversation.started` までに通常は間に合う。

### 7.3 撮影と JPEG

- GC0308 は JPEG を出せないので、**YUV422 で取得し、`esp_new_jpeg` で JPEG にする**(640x480、品質 70 で、1 枚あたり 65〜93ms、約 20KB)。`frame2jpg` は、遅く(約 440ms)、色もずれたので、採用しなかった。
- フレームバッファは 2 枚(PSRAM)、取得は `CAMERA_GRAB_LATEST`。JPEG の出力バッファ(約 96KB)は、PSRAM に 1 つ置いて再利用する。
- ストリームの間隔は、`hello.ack` の fps(上限 5)。長辺は、サーバーの指定(`max_edge`)以下で、GC0308 が出せる最大の大きさ(640x480、320x240、160x120)を選ぶ。1280 のスナップショットは出せない(センサーの限界)。
- `take_snapshot`: 新しいフレームを撮って、0x04 で送り、`tool_result` を返す。

### 7.4 単発の撮影(`take_photo`。protocol 1.0-rev4)

- 会話の外(待機中)でも撮れる。**`VideoGate` に単発の撮影の状態を持つ**: `OnPhotoRequested()`(撮影中の 2 件目は `camera busy`)、`OnPhotoDone()`、`WantCameraOn() = 会話中 || 撮影中`。`PhotoAllowed()` は「撮影が保留中で、カメラの準備ができている」(会話とは無関係。宛先の会話が終わっても、送信中の写真は捨てない。捨てるのは切断のときだけ)。host テスト済み。
- **電源の試み(`power_attempted_`)は、`OnPhotoRequested()` でも戻す**(戻さないと、会話の後の待機中の撮影で、電源が入らず期限切れになる)。
- 撮影の一連(電源投入 → シャッター音 → 数枚捨てる(電源直後の露出を安定させるため。`kPhotoDiscardFrames`)→ 撮影 → 0x04 → 完了通知)は、**カメラのタスク**が持つ。会話中は、動いているカメラを共用する(同じタスクが、ストリームの間に撮る)。撮影後、会話中でなければ電源を切る。`OnPhotoDone()` は、成功・失敗・期限切れ・切断のどれでも呼ぶ。
- **期限は 5 秒**(`kPhotoTimeoutMs`。サーバーの `tool_timeout_ms` 15 秒より短い)。過ぎたら 0x04 を送らず、`ok: false`(遅れて届いた 0x04 が、次の呼び出しに付かないように。0x04 には `call_id` がない)。
- 完了は、イベント(`kPhotoDone`)で main へ戻し、そこで `tool_result` を送る(**0x04 が先、結果が後**)。切断して接続が変わっていたら、結果は送らない。
- 保存はサーバー(`PHOTO_DIR`)。この端末には、保存先がない。

## 8. 設定とツール

### 8.1 設定(NVS の名前空間 `agent`)

| キー | 内容 |
|---|---|
| `wifi_ssid` / `wifi_pass` | Wi-Fi(2.4GHz)。SSID は 32 バイト、パスワードは 63 バイトまで |
| `server_url` | 例: `ws://192.0.2.10:8080/v1/ws` |
| `device_token` | サーバーの `devices.yaml` に登録したトークン |
| `client_id` | 初回起動で生成する UUID |
| `volume` | 音量(変化したときだけ保存) |

値がなければ、ビルド時の既定値(`sdkconfig.defaults.local` の `CONFIG_AGENT_*`)。読み書きは mutex で守る。認証情報と接続先は、git にコミットしない。

### 8.2 設定の入れ方

スマホアプリによるプロビジョニングは作らない。次のいずれかで入れる。

1. ビルド時の既定値: `sdkconfig.defaults.local`(git 管理外)。
2. シリアルコンソール(USB Serial/JTAG の `esp_console`): `set wifi <ssid> [password]`、`set server <ws://...>`、`set token <token>`、`show`(秘密はマスク)、`talk`、`end`、`diag`、`reboot`、`agent_help`。値の検証は `settings/console_commands`(host テスト済み)。反映は、再起動後。

### 8.3 端末操作ツール(`hello.tools`)

| name | 引数 | `remote` | 内容 |
|---|---|---|---|
| `set_volume` | `level: 0-100` | `true` | 音量を設定(範囲外は丸める) |
| `volume_up` / `volume_down` | なし | `true` | 音量を 10 ずつ変更 |
| `get_device_status` | なし | `true` | 音量、Wi-Fi の RSSI、稼働時間、空きメモリ(PSRAM を含む) |
| `take_photo` | なし | `true`(`image: true`) | 写真を 1 枚撮って、0x04 で送る。サーバーが保存する(§7.4)。シャッター音が鳴る |
| `take_snapshot` | なし | `false` | 1 枚撮って、0x04 で送る(AI に見せる。カメラを使うので、他のデバイスからは呼べない) |

- `remote: true` のツールは、他のデバイスのエージェントからも呼べる(デバイス間操作)。いずれもマイクを使わない。音は、`take_photo` のシャッター音だけ(他は出さない)。
- 実行は `tool_timeout_ms` 未満で完了させる。引数が足りないときや、未知のツールは、`ok: false` と理由を返す。

## 9. テスト

| 層 | 内容 | 実行環境 |
|---|---|---|
| A | host 単体テスト(状態機械、メッセージの JSON、半二重、ボタンの判定、映像のゲート、カメラの準備の順序、効果音、接続音の条件、ツール、コンソールのコマンドなど)。`../protocol/examples/` の golden JSON で、メッセージの組み立てと解析の往復を検証する | 開発 PC(GoogleTest。`scripts/host_test.sh`) |
| B | 実機での確認(音声の入出力、WebSocket、カメラ、ボタン)。シリアルのログとサーバーのログで確かめる | 実機 |
| C | 手動シナリオ(`esp32/docs/demo-runbook.md` のチェックリスト) | 実機 |

## 10. ビルド

- ビルド構成は、`sdkconfig.defaults`、`sdkconfig.defaults.atoms3r-cam-echo-base`、`sdkconfig.defaults.local`(git 管理外。接続先と認証情報を書く。雛形は `sdkconfig.defaults.local.example`)の順に重ねる。`main/Kconfig.projbuild` の `CONFIG_AGENT_*`(Wi-Fi の SSID・パスワード、サーバーの URL、デバイストークン)が、NVS に値がないときの既定値になる。
- ESP-IDF の準備とビルドは、`scripts/setup_esp_idf.sh`、`scripts/idf.sh`。手順は `esp32/README.md`。

## 11. 開発規約

- **Google C++ Style Guide**、**clang-format**(`.clang-format`)。
- **TDD**(新規ロジックは、テストファースト)。
- **メモリ**: ヒープの動的確保は避け、静的確保を優先する。大きなバッファは PSRAM。生の `new` / `delete` は使わず、`std::unique_ptr` と RAII。`shared_ptr` は原則使わない。音声フレームのホットパスでは確保しない。
- **ISR**: `IRAM_ATTR`、`...FromISR` の API だけを使う。
- **タスク**: 長く待つ処理を含むタスクは、ウォッチドッグに配慮する。
- **エラー処理**: `ESP_ERROR_CHECK`、`esp_err_t` の確認とログ(`ESP_LOGE` と `esp_err_to_name`)。
- **マジックナンバー禁止**: タイムアウト、フレーム長、バッファサイズなどは `kPascalCase` の `constexpr`。単位は名前に含める(`kGuardTimeMs` など)。
- xiaozhi-esp32 のコードを流用するときは、MIT の著作権表示とライセンス文を残す(`THIRD_PARTY_NOTICES.md`)。

## 12. 制限事項

- **半二重のみ**。デバイス AEC(全二重)は実装していない。再生直後のエコーの尾は、トーンの予備測定で、200ms 以降は無音時と同じレベルに戻る。本番の音声での測定は、していない。
- **GC0308 は 0.3MP**。映像の長辺は 640 まで。
- **IMU のタップ入力は、実装していない**。BMI270 は、強いタップ(約 1.2g 超)は検出できたが、軽いタップと、身につけたときの誤検出は未確認。3 本目の I2C バスが要る(音声のバスとの共有は、未確認)。入力は `ButtonGesture` に揃えてあるので、足すときは、同じイベントを出せばよい。
- 数時間の連続稼働の安定性は、未確認(予備測定: 待機約 25 分で、切断・メモリの変化なし)。
- 割り込み(`interrupt`)のあとに、エージェントが、また話し出すことがある(原因は未確認)。
- ボタンの信号線の待機中の電圧は、テスターで測っていない(`README.md` の注意を参照)。
- 近接した 2 台の音の混入、デバイス間操作の応答遅延は、未測定。
