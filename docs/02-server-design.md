# サーバー設計書(`server/`)

## 目的と読者

THINKLET や ESP32 などのクライアントと Gemini Live API をつなぐ、対話サーバー(`server/`)の設計を説明する。実装を読む人、改造・貢献する人向け。

- 全体像: `00-overview.md`
- 通信仕様(WebSocket、メッセージ、バイナリフレーム): `01-protocol.md`
- 構築と運用の手順: `../server/docs/runbook.md`
- Gemini なしで動くモックサーバー: `../server/docs/mock-server.md`

## 1. 責務

1. クライアントとの WebSocket 接続の受付、認証、セッション管理(THINKLET と ESP32 を同時に受ける)
2. 会話中の音声・映像を Gemini Live API へ中継し、応答音声と文字起こしをクライアントへ返す
3. 音声コーデックの変換(Opus と PCM)と、下り音声の送出ペース制御
4. Gemini からのツール呼び出しをクライアントへ中継し、結果を Gemini へ返す
5. デバイスごとの設定(システムプロンプト、会話モード、呼び名、グループなど)の管理
6. **デバイス間操作**: あるデバイスのエージェントが、同じグループの別のデバイスのツールを呼べるよう中継し、権限、オンライン状態、同時会話を管理する(§4.8)

## 2. 技術スタック

- Python 3.12 以降。パッケージ管理は `uv`
- FastAPI + uvicorn(WebSocket)
- `google-genai`(Live API)
- pydantic(メッセージモデル)、pytest + pytest-asyncio
- Opus のエンコードとデコードは **`opuslib-next`**(libopus の ctypes バインディング。1 パケット = 1 フレームを直接扱える)。libopus がシステムに必要(Mac は `brew install opus`、Debian 系は `libopus0`)
- サンプルレート変換は**行わない**。上りはクライアントのレートのまま Gemini へ送り、下りは Gemini の 24kHz のまま送る
- ローカル実行を前提とする。コンテナイメージは同梱していない

## 3. ディレクトリ構成

```
server/
  pyproject.toml
  README.md
  docs/                    # 運用手順書(runbook.md)、モックサーバーの説明
  config/
    devices.example.yaml   # デバイス設定のサンプル
  scripts/
    mock_server.py         # Gemini なしで動くモックサーバー
    test_client.py         # WAV を送って応答を保存するテストクライアント
    ...                    # 補助スクリプト(確認用、モックの素材の生成など)
  src/thinklet_agent_server/
    main.py                # FastAPI アプリ、WebSocket エンドポイント
    config.py              # 環境変数・設定の読み込み
    protocol/
      messages.py          # pydantic モデル(01-protocol.md と対応)
      frames.py            # バイナリフレームの種別とパース
    devices/
      registry.py          # devices.yaml の読み込み、認証
    audio/
      codec.py             # Opus のエンコード/デコード(クライアント宣言の frame_ms / sample_rate に従う)
      pacer.py             # 下り音声の送出ペース制御(§4.6)
    preview/
      store.py             # PreviewStore(会話中の 0x03 の最新 1 枚。メモリのみ)
      page.py              # プレビューの HTML(依存なし)
    photos/
      store.py             # PhotoStore(image ツールの写真。PHOTO_DIR)
    remote/
      meta_tools.py        # list_devices / call_device_tool の定義(Gemini に渡す)
      router.py            # RemoteToolRouter(§4.8)
      acl.py               # グループと remote フラグによる権限判定
    session/
      state_emitter.py     # state / transcript の送出規則(§4.5)
      manager.py           # Device-Id → Session のレジストリ、重複接続の置換
      session.py           # 1 接続分の状態(Standby / Conversation)
      tool_bridge.py       # tool_call の発行と tool_result の待ち受け(call_id の管理、タイムアウト)
    live/
      bridge.py            # Gemini Live セッションの開閉・送受信
      config_builder.py    # LiveConnectConfig の組み立て
  tests/
```

## 4. 主要コンポーネント

### 4.1 Session

1 接続 = 1 インスタンス。内部の状態は `standby`(会話していない)と `conversation`(会話中)。プロトコルの `state`(`listening` / `thinking` / `speaking`。`01-protocol.md` §3.4)とは別のもの。

- **接続時の認証**: `(Device-Id, token)` の組を `DeviceRegistry` で照合する。登録された `id` で `token` が一致したときだけ受理する。失敗は、WebSocket のハンドシェイクで **HTTP 401**(`4001` は使わない)。`Protocol-Version` が違えば、接続を受理して `4002` で閉じる。
- **`hello` の検証**: `hello.device.id` が `Device-Id` ヘッダと一致することを確認する。不一致は `error(bad_request, fatal)` を送り、**クローズコード 1008**(Policy Violation)で切断する。ツール名 `list_devices` / `call_device_tool` はサーバーのメタツールなので、`hello.tools` に宣言されたら `error(unsupported, fatal)`。宣言された `codec` / `sample_rate` / `frame_ms` を検証し、扱えなければ `error(unsupported, fatal)` を返す。問題がなければ、認証済みデバイス情報、`audio` / `capabilities`、ツール定義を保持して `hello.ack` を返す。
- **`conversation.start` の処理**:
  1. すでに会話中なら無視する(ログに残す)
  2. グループのロックを取得し、`exclusive_conversation` が有効なら `exclusive_policy` に従う(§4.8)。`first`(既定)で同じグループに会話中のデバイスがあれば、自分は登録せず `error(busy)` を返して終わる。`latest` なら、会話中のデバイスを `preempted` で終了させ、自分を「会話中」として登録する
  3. `mode` を決める(省略時は `capabilities.duplex` から。`full` は `open`、`half` は `half_duplex`)
  4. `LiveBridge` を生成して Gemini Live に接続する
  5. 確立したら `conversation.started`(`mode` 付き)を送る。失敗したら `error(live_unavailable)` を送り、会話中の登録を取り消す
  - `conversation.started` を送る前に届いた `0x01` / `0x03` / `0x04` は破棄する
- 会話ごとに接続する機種でも、`hello` / `hello.ack` の直後に `conversation.start` が届くだけで、同じ経路で処理する。
- `half_duplex` では、`speaking` の間に届いた `0x01` を破棄する(`01-protocol.md` §3.3)。
- **Standby でも `tool_call` を送れる**。他のデバイスからの操作のため、Session は会話の有無と無関係に、`ToolBridge` を通じて `tool_call` を送受信できる。
- **会話の終了**(いずれも `LiveBridge` を閉じ、会話中の登録を外す):
  - `conversation.stop` を受けたら、`conversation.ended`(`client_request`)を返す。**会話中でない**ときの `stop`(`preempted` やタイムアウトの後など)は無視する(冪等)。ただし、`conversation.start` の直後で会話の登録がまだのときに届いた `stop` は、登録の後で終わらせて `conversation.ended`(`client_request`)を返す(会話を残さない)。
  - `conversation_idle_timeout_ms` の間、**ユーザーの発話が検出されなかった**ら、`conversation.ended`(`idle_timeout`)を送る。エージェントが話している間(`speaking` や音声の送出中)は、無操作とみなさない。
  - エラーは `conversation.ended`(`error`)、他デバイスによる中断(`latest`)は `conversation.ended`(`preempted`)。同じグループで会話中のため開始できないとき(`first`)は、`conversation.started` も `conversation.ended` も送らず、`error(busy)` だけを返す(`live_unavailable` と同じく、Standby のまま)。
  - WebSocket の切断時は、必ず Live セッションも閉じる(リーク防止)。

### 4.2 SessionManager

- `Device-Id` をキーに、現在の Session を保持する。
- 同一 ID で新規接続があれば、旧接続を `4009` でクローズして置き換える。**旧接続の close の完了は待たない**(クローズなしで消えた接続では、ハンドシェイクが最大 10 秒かかり、新しい接続の `hello.ack` が遅れるため)。旧接続の保留中のツール呼び出しは、すぐ失敗にする。
- 複数台が同時に接続できる。Session 同士は、デバイス間操作(§4.8)を除いて状態を共有しない。
- オンライン状態(接続中か)と、同じグループのセッション一覧を返す。
- グループ単位で、会話中のデバイスを記録する(`exclusive_conversation` が有効なグループでは 1 台まで。§4.8)。
- **グループ単位の `asyncio.Lock`** を持ち、`conversation.start` の登録処理を直列化する(§4.8)。

### 4.3 LiveBridge

Gemini Live への接続を 1 つ担当する。

#### 接続設定(`LiveConnectConfig`)

- `response_modalities=["AUDIO"]`
- 入力・出力の音声文字起こしを有効化する(`transcript` 用)
- `system_instruction`: デバイス設定のペルソナ + 共通ルール(§6)
- `tools`: `hello.tools` を function declarations に変換して渡す
- 自動 VAD(割り込みを有効)
- **コンテキストウィンドウ圧縮(スライディングウィンドウ)とセッション再開を有効にする。**
  - 実測(Vertex AI の `gemini-3.8-live`)では、圧縮ありで 4 分、圧縮なしで 3.5 分、音声と映像(1fps)の会話が切れなかった。
  - 再開ハンドルは約 40 秒ごとに届く。
  - **接続の寿命は約 10 分**(12 分の試験で確認)。約 9 分に `GoAway`(`time_left` 30 秒)が届き、約 10 分に `1000 Session exceeded maximum allowed duration` で切断される。再開ハンドルで再接続すると会話が続く(切断から再接続まで約 1 秒)。

#### 認証、モデル、ロケーション

- **Vertex AI + ADC(Application Default Credentials)**。`genai.Client(vertexai=True, project=<GOOGLE_CLOUD_PROJECT>, location=<GOOGLE_CLOUD_LOCATION>)`。API キーは使わない。資格情報はコードにも設定ファイルにも置かない(ローカルは `gcloud auth application-default login`、Cloud Run などではサービスアカウントの ID)。
- **モデルは環境変数 `GEMINI_LIVE_MODEL` で指定し、コードに固定しない**。既定は `gemini-3.8-live`、ロケーションは `us-central1`。
- 実測で、`us-central1` の `gemini-3.8-live` と `gemini-live-2.5-flash-native-audio` に接続でき、応答が返った。`gemini-3.8-live-extended-thinking`、`gemini-3.1-flash-live-preview`、`gemini-live-2.5-flash-preview-native-audio-09-2025`、`gemini-2.0-flash-live-001` は、`us-central1` で「not found / アクセス権なし」(1008)だった。`global` と `asia-northeast1` では、どのモデルも使えなかった。**ロケーションは `us-central1` に限られる**。日本からの往復の遅延が加わり、実測で、`conversation.start` から Live の確立まで約 2〜3 秒かかる。
- `gemini-3.8-live` が使えなくなった場合の代替は `gemini-live-2.5-flash-native-audio`(機能差は未検証)。

#### 入力

- `0x01` は `audio/codec.py` でデコードし、**クライアントのレートのまま**(`audio/pcm;rate=<hello.audio.sample_rate>`)音声ブロブとして送る。24kHz の直接入力で、文字起こしも応答の速さも 16kHz と同等であることを実測で確認したので、16kHz への変換はしない。
- `0x03` は映像ブロブ(JPEG)として送る。**最新の 1 枚だけ**を順に送り、遅れたら古いものを捨てる。ストリームは文脈づくり用で、最新の状況の確認は `take_snapshot`(§4.4)で行う。
- `0x04`(スナップショット)は、§4.4 に従って、ツール応答に載せて渡す。

#### 出力の受信ループ

`state` の送出は §4.5 の規則に従う。

- 音声(PCM16 24kHz)は、`audio/codec.py` で `hello.ack.audio_down` の形式(`opus` なら `frame_ms` ごとのパケット)にし、`audio/pacer.py` を経由して `0x02` でクライアントへ送る。
- 文字起こしは `transcript`(**累積した全文**と `turn_id` を付ける。§4.5)。
- ツール呼び出しは `ToolBridge` 経由で `tool_call`。
- 割り込み通知は `audio.flush` + `state: listening`。
- ターン完了は `state: listening`(音声を送り切った後)。
- **切断予告(`go_away`)は、直近の再開ハンドルで透過的に再接続する。**
  - 再接続は**ターンの切れ目**(ユーザーもエージェントも話しておらず、ツール待ちでもない。`StateEmitter.is_busy()` が偽)に行う。
  - `time_left` から余裕(5 秒)を引いた時間まで待ち、間に合わなければ即座に行う。ターンの途中で再接続した場合、そのターンは続かないので、`on_reconnected` で `listening` に戻す。
  - 切断(`1000 Session exceeded maximum allowed duration` など)を受けた場合も、同じ手順で復帰する(最大 2 回)。接続が替わっていたら、`go_away` の再接続は取りやめる。
  - 再接続の間(実測で約 2〜6 秒)に届く `0x01` / `0x03` は破棄する。
  - 失敗したときだけ `session_limit` を通知し、その後 `conversation.ended(error)` を送る。

#### ツール呼び出しの挙動(実測)

- `behavior` が未指定、`BLOCKING`、`NON_BLOCKING` のいずれでも動作する。どの方式でも、ツール実行中(約 6 秒の試験)にモデルは話さない。
- `scheduling` は、`INTERRUPT` / `WHEN_IDLE` が応答後に話し、`SILENT` は話さない。ツール応答に `scheduling` を付けられる(モデルが対応する場合)。
- システムプロンプトで指示すれば、ツールを呼ぶ前に「調べます」と一言話す。
- **ツールの応答を返す前に `turnComplete` が届く**(§4.5)。

### 4.4 ToolBridge

- Gemini の tool call を受けたら `call_id` を採番して `tool_call` を送信する。
- `tool_result` を `call_id` で突き合わせ、Gemini へ tool response として返す。
- `tool_timeout_ms` 内に返らなければ、エラー内容を Gemini に返し、クライアントへ `error(tool_timeout)` を送る。
- **宛先のセッションを指定して `tool_call` を送れる**。自分の会話中のツール呼び出し(宛先 = 自分)と、他のデバイスへの呼び出し(宛先 = 相手、`origin` に呼び出し元を付ける)を、同じ仕組みで扱う。`call_id` は宛先のセッションごとに一意とする。
- 宛先の接続が切れたら(切断、`4009` による置換)、保留中の呼び出しをすぐ失敗にする(`disconnected`)。呼び出し元を `tool_timeout_ms` まで待たせない。
- **同じツールの連打の歯止め**: 1 つの会話で、同じツール(`call_device_tool` は、宛先とツールの組)を、**10 秒に 4 回**(`TOOL_REPEAT_LIMIT` / `TOOL_REPEAT_WINDOW_S`)を超えて呼ぼうとしたら、デバイスに送らず、Gemini に `error: too_many_calls`(「呼びすぎです。これまでの結果をユーザーに伝えてください」)を返す。Gemini が、段階のツール(`volume_up` / `volume_down`)を、1 回の依頼で 5〜10 回連打した実測(応答まで 8.6 秒)への対策。

#### image ツール

`0x04` には `call_id` がないので、**image ツール(`image: true` のツール)は、宛先のセッションごとに 1 件ずつ**にする。複数が同時に保留になると取り違えるため。期限切れ・取り消しの後は、その宛先の `tool_result` が届くか、猶予(`IMAGE_SETTLE_GRACE_S` = 3 秒)が過ぎるまで、次の image ツールを待たせる(遅れた `0x04` を、次の呼び出しのものと取り違えない)。

`0x04` は、`capabilities.video`、JPEG のマジック、サイズ(`0x03` は 2MB、`0x04` は 8MB まで)を検査し、合わなければ破棄してログに出す。

- **`take_snapshot`**(`01-protocol.md` §5.3): `tool_result`(`ok: true`)を受けたら、**その前に受信済みの `0x04` を、Gemini への tool response の `parts`(`FunctionResponsePart` の `inline_data`、`image/jpeg`)に載せて返す**。実測で、映像(`send_realtime_input`)や会話の内容(`send_client_content`)として別に送っても、ツール応答の後の応答に反映されなかったため、この方式にしている。`0x03`(ストリーム)とは取り違えない。`0x04` が無ければ Gemini にエラーを返す。
- **それ以外の image ツール(ESP32 の `take_photo`)**: `0x04` は `PhotoStore.save` で保存し、**Gemini にも呼び出し元にも渡さない**。結果は `{"path", "bytes"}`。`0x04` が無ければ `photo was not received`、保存に失敗したら `could not save the photo`。自分の会話の呼び出しも、他のデバイスからの呼び出し(`router.py`)も `ToolBridge.call` を通るので、保存は 1 か所で行う。

### 4.5 `state` の送出規則(`session/state_emitter.py`)

`01-protocol.md` §3.4 の実装。Live API は、発話の開始と終了を `voice_activity`(`ACTIVITY_START` / `ACTIVITY_END`)で通知してくる(Vertex AI の `gemini-3.8-live` で実測)。次の規則で `state` と `transcript` を作る。

| 送るもの | 条件 |
|---|---|
| `thinking` | ユーザーの発話の終了(`voice_activity` の `ACTIVITY_END`)を受けたとき、またはツール呼び出しを受けたとき(**エージェントの音声パケットをまだ送っていないとき**)。補助的な状態 |
| `speaking` | そのターンの**最初の音声パケットを送る直前**。ツール実行中でもモデルが話し始めれば送る |
| `listening` | `turnComplete` を受け、**`pacer` がそのターンの音声パケットをすべて送り終えた後**。ただし、**保留中のツール呼び出しがあるときは送らない**(`thinking` のまま)。`interrupted` や `interrupt` の場合は、`audio.flush` の直後に即座に送る |
| `transcript`(`user`) | Live の入力文字起こしは、**発話が終わったときに 1 回だけ全文**で届く(実測。途中結果なし、`finished` は未設定)。受け取ったら `final: true` で送る。日本語の文字の間の空白(例: 「日本 の 歴史」)は取り除く |
| `transcript`(`agent`) | 出力文字起こしは、**短い断片(空文字や `null` を含む)として順次**届く(実測。累積ではない)。サーバーが連結して、累積した全文を送る。`turnComplete` または `interrupted` で `final: true` |

- **`turn_id`** は、会話ごとに 1 から数える。**ユーザーの発話の開始(`ACTIVITY_START`)で新しい番号にし**、そのターンのユーザーの文字起こしとエージェントの応答に、同じ番号を使う。入力の文字起こしは発話の終了後に届き、モデルのターンとの順序は保証されない(SDK の説明)ので、`turn_id` は到着順ではなく、直近の `ACTIVITY_START` に結びつける。
- **順序の保証**: `state: listening` は、そのターンの音声パケットと**同じ送信キュー**(`pacer` の出力)に積む。これで、`0x02` がすべて送られた後に `listening` が出る(`audio.flush` の場合は、キューを破棄した直後に `listening` を積む)。
- `state` は、直前に送ったものと同じなら送らない(重複を省く)。
- **ツールの応答が速いとき**: Live がツール呼び出しの時点で送る `turnComplete` は、クライアントの応答(数十 ms)より後に届くことがある。保留が空でも、**ツール呼び出しのターンの `turnComplete` を 1 回だけ飲み込む**(応答の音声が始まったら解除)。さもないと `thinking → listening → speaking` となり、半二重のマイクが早く開く(実測)。

### 4.6 音声パイプライン(`audio/`)

| 方向 | 処理 |
|---|---|
| 上り | `0x01`(`pcm16` / `opus`、16kHz または 24kHz)→ デコード → PCM16(クライアントのレートのまま)→ Gemini(`audio/pcm;rate=...`) |
| 下り | Gemini(PCM16 24kHz)→ `audio_down.codec` へエンコード(`opus` は 24kHz、`frame_ms` はクライアントの宣言値)→ 送出ペース制御 → `0x02` |

- Opus のデコードで欠落パケットが出た場合は、PLC(パケット損失補間)か無音で埋める。
- **下り音声の送出ペース制御(`pacer.py`)**:
  - Gemini は音声を実時間より速く送ってくることがある。ESP32 は受信バッファが小さく、そのまま流すとあふれるおそれがある。
  - デバイス設定の `downlink_lead_ms` が設定されているクライアントには、**実時間 + `downlink_lead_ms` までしか先行して送らない**(目安 1000ms)。未設定のクライアント(THINKLET)には、ペース制御なしで送る。
  - `interrupt` / `audio.flush` のときは、ペース制御用に溜めているパケットを即座に破棄する。
  - **`pacer` は、音声パケットと `state: listening`(ターン終了)を同じ順序のキューで送る**(§4.5)。クライアントが `listening` を受けた時点で、そのターンの音声はすべて受信済みになる(`01-protocol.md` §3.3)。ペース制御なしのクライアントでも、`listening` は音声パケットの後に送る。
- 参考: xiaozhi-esp32 の標準ファームは、デコードキューが約 1.2 秒分(`MAX_DECODE_PACKETS_IN_QUEUE = 1200ms / フレーム長`)。`esp32/` は自前のバッファ(PSRAM)を持つが、サーバー側のペース制御も併用する。

### 4.7 手動割り込み(`interrupt`)

- 以降の `0x02` の送出を止め、`audio.flush` を送る。途中までの agent の `transcript` は、`final: true` で確定してから、`audio.flush` と `listening` を送る。
- **Gemini 側の生成は、`send_client_content` でテキスト「(ボタンで中断しました)」を `turn_complete=True` で送って止める**。システムプロンプトに「この入力が来たら、音声を出さず、何も応答しない」と書いておく。実測で、約 0.16 秒で `interrupted`、約 0.2 秒で `turnComplete` が届き、その後にモデルが約 0.8 秒の短い音声を出す。
- **使わない方式**: 空の `send_client_content(turn_complete=True)` は、いったん止まるが、そのあとモデルが話を再開する(別の生成が始まる)。`send_realtime_input(activity_start / activity_end)` は、自動 VAD が有効なとき、効果がない。
- **以降の音声と文字起こしを捨てる期間**: 中断されたターンの最初の `turnComplete` の後も、次のうち最も早いものまで、Gemini から届く音声をクライアントへ送らずに破棄する。
  - **1.5 秒間**(`DISCARD_TAIL_S`。中断テキストへの短い応答の漏れを防ぐ)
  - **2 回目の `turnComplete`**
  - **ユーザーの次の発話の開始(`ACTIVITY_START`)**

### 4.8 デバイス間操作(`remote/`)

`01-protocol.md` §7 の実装。

#### メタツール

LiveBridge は、会話の開始時に、`hello.tools` に加えて次の 2 つを Gemini の tools に追加する(`meta_tools.py`)。

| ツール | 処理 |
|---|---|
| `list_devices` | `SessionManager` から同じグループのセッションを引き、呼び名、エイリアス、種別、オンライン状態、`remote: true` のツール(名前・説明・スキーマ)を返す。自分自身は除く |
| `call_device_tool(device, tool, args)` | `RemoteToolRouter` に渡す(下記) |

ツールの一覧は、**呼ばれたときに動的に作る**。会話の途中で接続・切断したデバイスも反映される。Live のツール定義はセッション開始時に固定されるため、各デバイスのツールを個別に渡す方式は使わない。

#### RemoteToolRouter の処理

1. `device`(呼び名またはエイリアス)を、`devices.yaml` から解決する。比較は、全角半角・大文字小文字・前後の空白を区別しない(`devices.yaml` の重複検査も同じ正規化)。**`id` では呼べない**。見つからなければ `target_not_found`。
2. 同じグループか、`remote: true` のツールかを確認する。違えば `target_forbidden`。
3. 宛先がオンラインか確認する。違えば `target_offline`。
4. `ToolBridge` で、宛先のセッションに `tool_call`(`origin` = 呼び出し元)を送る。
5. `tool_result` を待つ。`tool_timeout_ms` を超えれば `target_timeout`、`ok: false` なら `target_error`。待っている間に宛先が切断したら、すぐ `target_offline`。`take_snapshot` で `0x04` が届かなければ `target_error`。
6. 結果を、呼び出し元の Gemini へのツール応答として返す。

エラーは、クライアントには送らず、Gemini へのツール応答に含める(`01-protocol.md` §7.2)。

すべての呼び出しを、監査ログに残す(呼び出し元、宛先、ツール、引数、結果、所要時間)。引数に機微な情報が入りうるので、引数は既定では出さない(`AUDIT_LOG_ARGS`。§5)。

#### 同時会話の制限(`exclusive_conversation`、`exclusive_policy`)

有効なグループでは、会話中のデバイスを 1 台に制限する。同じグループで会話中の別のデバイスがあるときの扱いは、`groups.<g>.exclusive_policy` で決める(排他が有効なグループにだけ効く)。

- **`first`(先勝ち。既定)**: 後から開始しようとしたデバイスを断る。`conversation.started` を送らず、`error(busy, fatal: false)` を返す。接続と Standby は維持し、先の会話は影響を受けない。
- **`latest`(後勝ち)**: 後から開始した方を優先し、先の会話に `conversation.ended(preempted)` を送って終了させる。

`conversation.start` の登録処理は、**グループ単位の `asyncio.Lock` で直列化する**。ロックの中で次を行う。

1. 同じグループに会話中の別の Session があるか調べる。会話中かどうかは `Session.conversation` の有無で決め、登録済みで Live の確立中のものも含む。
2. `first` で、あれば、自分は登録せず `False` を返す(呼び出し側が `error(busy)` を送る)。`latest` で、あれば、その会話の終了を起動する(`conversation.ended`、`reason: preempted` を送る。Live セッションの終了は**ロックの外**で並行して行う)。
3. 自分の Session を「会話中」として登録する。

ロックを解放した後に、自分の Live セッションを確立する(`conversation.started` を送る)。先の会話の終了処理は待たない。

- **2 台がほぼ同時に `conversation.start` を送っても、先にロックを取った方が会話中として登録される。** 後の方は、`first` なら `busy`、`latest` ならそれを中断する。両方が終わることも、両方が会話中になることもない。
- 中断された(または `busy` を返された)Session が、その後に `conversation.stop` を送っても、会話中でないので無視する(§4.1)。
- **会話の登録の解放**: `first` では、解放を取りこぼすとグループが締め出される。会話中の判定は `Session.conversation` だけで、これを `None` にするのは `_drop_conversation` だけ。`conversation.stop`、`idle_timeout`、`error`、`go_away` 後の失敗、Live の確立の失敗、WebSocket の切断(`cleanup`)は、すべてここを通る。同じ Device-Id の再接続では、古い Session が `manager.sessions` から外れ、判定の対象から外れる。`tests/test_exclusive_first.py` で保証している。
- デバイス間操作(`call_device_tool`)は、会話に数えない。
- 運用上の注意: 会話中のデバイスが無言で消える(電源断、圏外)と、WebSocket の切断を検出するか `idle_timeout`(既定 120 秒)になるまで、他のデバイスは `busy` になる。

#### 会話の開始時に、同じグループのデバイスを渡す

`list_devices` の往復(1〜2 秒)を省くため、会話の開始時の、同じグループの**接続中のデバイス**(呼び名、別名、遠隔から呼べるツールの名前と引数)を、システムプロンプトに載せる。ここにあるデバイスは、`list_devices` を呼ばずに `call_device_tool` を直接呼んでよい、と指示する。接続の状態は後で変わるので、結果のエラー(`target_offline` など)で分かる。実測で、デバイスの音量を変える依頼の `thinking → speaking` は、この変更で約 5 秒から 1〜4 秒になった(Gemini の応答の遅さによる外れ値もあり、ばらつく)。

音量のツール(`set_volume` / `volume_up` / `volume_down`)がある、またはグループに属するデバイスには、「絶対値(最大・最小・N%)は `set_volume` を 1 回、1 段階の依頼だけ `volume_up` / `volume_down` を 1 回、繰り返さない」と指示する。

#### システムプロンプトへの追記

- 他のデバイスへの操作を頼まれたら、まず `list_devices` で確認し、`call_device_tool` を使う
- デバイスの呼び名は、ユーザーの発話から、一覧にある呼び名かエイリアスに最も近いものを選ぶ。曖昧なら聞き返す
- 操作の結果は一言で伝える。失敗したら、理由を伝える

## 5. 設定

### 環境変数

| 名前 | 内容 | 既定 |
|---|---|---|
| `GOOGLE_GENAI_USE_VERTEXAI` | `true`(Vertex AI を使う) | `true` |
| `GOOGLE_CLOUD_PROJECT` | Google Cloud のプロジェクト ID | 必須 |
| `GOOGLE_CLOUD_LOCATION` | ロケーション。**`us-central1` のみ検証済み**(§4.3) | `us-central1` |
| (資格情報) | **ADC**(`gcloud auth application-default login`、または `GOOGLE_APPLICATION_CREDENTIALS` のサービスアカウント、Cloud Run のサービスアカウント)。**API キーは使わない。資格情報はコードにも設定ファイルにも置かない** | — |
| `GEMINI_LIVE_MODEL` | Live 対応モデル名 | `gemini-3.8-live` |
| `SERVER_HOST` / `SERVER_PORT` | 待受 | `0.0.0.0` / `8080` |
| `DEVICES_FILE` | デバイス設定ファイル | `config/devices.yaml` |
| `LOG_LEVEL` | ログレベル | `INFO` |
| `TOOL_TIMEOUT_MS` | ツールの `tool_result` を待つ時間 | `15000` |
| `CONVERSATION_IDLE_TIMEOUT_MS` | 無操作で会話を終えるまでの時間 | `120000` |
| `PREVIEW_TOKEN` | プレビューページ(`/preview`)の合言葉(16 文字以上。HTTP Basic のパスワード)。**未設定、または短いときは、ルートを登録しない(404)**。更新は会話中の `0x03` だけで、`_drop_conversation` で消す。平文の HTTP なので LAN 内に限る | 未設定 |
| `PHOTO_DIR` | image ツールの写真の保存先(相対なら、`server/` の直下から)。自動では消さない | `photos/` |
| `AUDIT_LOG_ARGS` | デバイス間操作の監査ログに、ツールの引数を出すか(機微な情報が入りうるので、既定は出さない) | `false` |

### devices.yaml

```yaml
groups:
  demo:
    exclusive_conversation: true   # 同じグループで会話中のデバイスを 1 台に制限(§4.8)
    exclusive_policy: first        # first: 先に会話しているデバイスを優先し、後からは断る(busy。既定)/ latest: 後から開始した方を優先(先の会話は preempted)

devices:
  - id: thinklet-001
    token: "change-me"
    name: "シンクレット"           # list_devices / call_device_tool で使う呼び名
    aliases: []
    group: demo                    # 同じグループのデバイス同士で、remote: true のツールを呼べる
    persona: |
      あなたは現場作業を支援する音声アシスタントです。簡潔に答えます。
    video:
      fps: 1
      max_edge: 640              # ストリーム(0x03)の長辺の上限
      snapshot_max_edge: 1280    # スナップショット(0x04)の長辺の上限
      jpeg_quality: 70
  - id: "xx:xx:xx:xx:xx:xx"      # ESP32(AtomS3R Cam + Atomic Echo Base)。MAC アドレス
    token: "change-me-too"
    name: "アトム"
    aliases: ["エーテス", "ESP32"]
    group: demo
    persona: |
      あなたはカメラ映像も見られる小型のアシスタントです。短く答えます。
    video:
      fps: 1
      max_edge: 640              # AtomS3R Cam のセンサー(GC0308)は 640x480 まで
      snapshot_max_edge: 640
      jpeg_quality: 70
    default_mode: half_duplex     # hello の capabilities.duplex が half のときの既定
    downlink_lead_ms: 1000        # 下り音声を実時間よりどれだけ先行して送るか(§4.6)
```

- 映像の設定(`video`)は、`capabilities.video` が `none` のクライアントでは使われない。サーバーは、`hello.capabilities.camera.max_edge` と `video` の上限を突き合わせず、宣言(`none` / `snapshot` / `stream`)、JPEG かどうか、大きさ(ストリーム 2MB、スナップショット 8MB)だけを検査する。長辺は、クライアントが両者の小さい方以下で送る(`01-protocol.md` §3.2)。
- `name` と `aliases` は、**音声認識で聞き間違えにくい名前**にする。グループ内で一意にする(重複したら起動時にエラー)。
- `group` が未設定のデバイスは、どのデバイスとも連携しない。
- `devices.yaml` と `.env` は `.gitignore` に含める。コミットするのはサンプル(`devices.example.yaml`)だけ。

## 6. システムプロンプトの共通ルール

- 日本語で、短く、作業の邪魔にならない口調で話す
- 端末操作の依頼にはツールを呼び、実行後に結果を一言で伝える
- 映像について聞かれたら、見えている範囲だけを根拠に答え、見えないものは推測しないと伝える
- ツールが失敗したら、失敗したことを正直に伝える

## 7. ログと観測

- 構造化ログ(`device_id`、`session_id`、イベント種別)
- 会話ごとに、開始・終了時刻、ツール呼び出し回数と所要時間、Gemini 接続の再接続回数
- 音声・映像の内容はログに出さない。文字起こしは DEBUG レベルのみ

## 8. テスト

テストは `server/tests/` にある(pytest)。主な観点は次のとおり。

- `protocol`: 各メッセージのシリアライズとデシリアライズ(`protocol/` の golden JSON を使う)
- `ToolBridge`: タイムアウト、順序制御
- `SessionManager`: 重複接続の置換
- `audio`: Opus のエンコード → デコードの往復、欠落パケット時の挙動、`pacer` の先行量(実時間 + `downlink_lead_ms` を超えないこと)
- `half_duplex`: `speaking` 中に届いた `0x01` が破棄されること
- `state` の送出規則(§4.5): `listening` が音声パケットの後に出ること、`thinking` が省略されても動くこと、`turnComplete` と `interrupted` の違い
- `transcript`: 断片が累積した全文になること、`turn_id` が往復で一致すること、`final` の条件
- `conversation.started`: 確立後にだけ送られ、それ以前の `0x01` / `0x03` / `0x04` が破棄されること。失敗時は `error(live_unavailable)`
- `conversation.stop` の冪等性(会話中でないとき無視)、`conversation.ended(client_request)` の応答
- 認証: `(Device-Id, token)` の組、`hello.device.id` の不一致
- スナップショット: `0x04` が `tool_result` の前に届くこと、届かないときのエラー
- `RemoteToolRouter`: 呼び名の解決(エイリアス、重複)、権限(グループ違い、`remote: false`)、オフライン、タイムアウト、相手のエラー、`origin` が付くこと、監査ログ
- `exclusive_conversation`: `first`(既定)では、2 台目が `error(busy)` になり、1 台目は影響を受けず、1 台目の終了後に 2 台目が開始できること(ほぼ同時の 2 台、各解放の経路を含む)。`latest` では、後から開始した会話が優先され、先の会話に `preempted` が送られること。無効なグループとグループなしでは、同時に会話できること(`tests/test_exclusive_first.py`)
- Standby のデバイスへ `tool_call` を送って、結果を受けられること
- `LiveBridge` は Gemini をモックして、音声・ツール・割り込みの流れを検証する

手動確認用に、次のスクリプトがある。

- `scripts/test_client.py`: WAV ファイルを送り、応答を保存するテストクライアント。`--codec pcm16|opus`、`--mode open|half_duplex` を選べ、ESP32 の挙動を模擬できる。複数接続でデバイス間操作も試せる。
- `scripts/mock_server.py`: Gemini なしで、`hello.ack`、`conversation.started`、用意した音声の `0x02`、`state`、`transcript`、`tool_call` を返すモックサーバー。クライアントの開発に使う(`../server/docs/mock-server.md`)。

## 9. ローカル起動

```bash
cp config/devices.example.yaml config/devices.yaml
gcloud auth application-default login   # ADC(初回のみ)
export GOOGLE_GENAI_USE_VERTEXAI=true
export GOOGLE_CLOUD_PROJECT=<プロジェクト ID>
export GOOGLE_CLOUD_LOCATION=us-central1
export GEMINI_LIVE_MODEL=gemini-3.8-live
uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8080
```

クライアントは、サーバーを動かす PC の LAN 上の IP アドレスで `ws://<PC の IP>:8080/v1/ws` に接続する。詳しい手順は `../server/docs/runbook.md`。

## 制限事項

- Gemini Live の接続先は、検証した範囲では `us-central1` に限られる。日本からは往復の遅延が加わる(§4.3)。
- 接続の寿命は約 10 分で、再開ハンドルによる再接続で会話を続ける。再接続の間(約 2〜6 秒)に届いた音声・映像は破棄する(§4.3)。
- `gemini-live-2.5-flash-native-audio` への切り替え時の機能差は、未検証。
- `audio_stream_end` の効果と、再接続の前の `function_call.id` の扱いは、未確認。
- 通信は平文の HTTP / WebSocket(`ws://`)。LAN 内での利用を前提とする。プレビューページの合言葉(HTTP Basic)も平文で流れる。
- 会話中のデバイスが無言で消えると、切断の検出か `idle_timeout` まで、同じグループの他のデバイスは `busy` になる(§4.8)。
