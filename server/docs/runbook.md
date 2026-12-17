# 運用手順書(サーバー)

実機での動作確認や運用で、サーバー(`thinklet.agent.server`)を動かす人のための手順。**資格情報(トークン、ADC)と実際の IP は、この文書に書かない**(例は `<IP>`、`192.168.x.x`)。
プロトコルは `protocol/01-protocol.md`、モックサーバーは `docs/mock-server.md`。

## 1. 構成とポート

| 何 | 場所 | ポート | 用途 |
|---|---|---|---|
| **実サーバー**(Gemini Live に接続) | この Mac | **8081** | 通常の運用。THINKLET と ESP32 が接続する |
| **モックサーバー**(Gemini なし) | この Mac | 8080 | クライアントの開発・Gemini が使えないときの代替。固定の台本で応答する(`docs/mock-server.md`) |

- クライアントの接続先: `ws://<IP>:8081/v1/ws`(THINKLET と ESP32 は、この Mac と同じ Wi-Fi。ESP32 は 2.4GHz)。
- 認証は `Device-Id` と `Authorization: Bearer <token>` の組(`config/devices.yaml` の `id` と `token`)。

## 2. 起動

### 2.1 事前の準備(初回、または環境を変えたとき)

```bash
cd thinklet.agent.server
uv sync
brew install opus                        # Opus に必要なシステムライブラリ(Mac)
cp config/devices.example.yaml config/devices.yaml    # すでにあれば不要。id と token を実機に合わせる
cp .env.example .env                     # すでにあれば不要。GOOGLE_CLOUD_PROJECT などを書く
```

- `config/devices.yaml`(**コミットしない**)には、実機の `id`(THINKLET は `thinklet-001`、ESP32 は MAC アドレス)と `token`、呼び名(`name` / `aliases`)、`group` を書く。`name` と `aliases` は、グループ内で一意(全角半角・大文字小文字は区別しない)。重複すると、起動時にエラーで止まる。
- `.env`(**コミットしない**)の `GOOGLE_CLOUD_PROJECT` は、Vertex AI のプロジェクト。`GOOGLE_CLOUD_LOCATION` は `us-central1`(検証済みはここだけ)。

### 2.2 ADC(Vertex AI の認証)を確認する

```bash
gcloud auth application-default print-access-token > /dev/null && echo "ADC OK"
```

- **トークンの内容は表示しない**(`> /dev/null`)。`ADC OK` が出なければ、人が `gcloud auth application-default login` を実行する(ブラウザでの認証が要る)。期限切れは、ここで気づける。
- 実サーバーだけが ADC を使う。クライアントや他のエージェントには渡さない。

### 2.3 実サーバー(8081)

```bash
cd thinklet.agent.server
GOOGLE_CLOUD_PROJECT=<プロジェクトID> GOOGLE_CLOUD_LOCATION=us-central1 \
  uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8081
```

- `.env` に書いてあれば、環境変数は省略できる(`.env` も読む)。
- 起動できたら: `curl -s localhost:8081/healthz` → `{"status":"ok","protocol_revision":"...","sessions":0}`。
- 省略可能な環境変数: `TOOL_TIMEOUT_MS`(既定 15000)、`CONVERSATION_IDLE_TIMEOUT_MS`(既定 120000)、`AUDIT_LOG_ARGS=true`(デバイス間操作の監査ログに引数を出す)、`LOG_LEVEL`。
- **プレビュー**: `PREVIEW_TOKEN`(16 文字以上)を設定して起動すると、`http://<IP>:8081/preview` で、会話中の映像が見える(ユーザー名は任意、パスワードがトークン)。未設定なら 404。LAN 内だけで使う(平文の HTTP)。
- **写真**: ESP32 の `take_photo` の写真は、`PHOTO_DIR`(既定 `photos/<デバイス名>/<UTC の日時>.jpg`)に保存される。自動では消えないので、容量を見て手で整理する。
- バックグラウンドで動かすなら `nohup ... > server.log 2>&1 &`。

### 2.4 モックサーバー(8080)

**初回だけ、音声アセットを生成する**(約10秒。リポジトリには含めていない。macOS の `say` / `afconvert` と、`ffmpeg`(`brew install ffmpeg`)が必要。macOS 以外では、macOS で作った `scripts/mock_assets/` をコピーする):

```bash
uv run python scripts/make_mock_assets.py
```

アセットがないままモックを起動すると、「`make_mock_assets.py` を先に実行」というエラーで終わる。**起動中のモックは、アセットを読んで使う**ので、`scripts/mock_assets/` を消したり移動したりしない。

```bash
uv run python scripts/mock_server.py --port 8080
```

### 2.5 この Mac の LAN の IP を調べる

```bash
ipconfig getifaddr en0        # Wi-Fi。空なら en1 を試す。有線のときは route get default で確認
```

クライアントの設定(THINKLET の `local.properties`、ESP32 の `sdkconfig.defaults.local`)の `ws://<IP>:8081/v1/ws` を、この IP に合わせる。**Wi-Fi が変わると IP も変わる**ので、そのつど確認する。

### 2.6 エージェントの声を選ぶ・変える

**サンプルの設定**: 声は **Kore**(はっきりした声。騒がしい場所や小さなスピーカーでも聞き取りやすい見込み)、話し方は「明るく、はきはきと、親しみのある丁寧語」(システムプロンプト。既存の「短く、作業の邪魔にならない口調」は維持)。`.env` に `GEMINI_LIVE_VOICE=Kore`。ほかの候補は、下の 12 声。

Gemini の声は、環境変数 **`GEMINI_LIVE_VOICE`**(`.env`)で選ぶ(Gemini の prebuilt の名前)。**未設定なら、モデルの既定の声**。クライアント(THINKLET、ESP32)の変更は要らない。

1. **聴き比べ**: `uv run python scripts/voice_samples.py` で、候補の声ごとに、同じ日本語の文を読み上げた WAV が、`voice_samples/<声の名前>.wav` にできる(実 Gemini を使う。ADC が要る。`.gitignore` 済み)。macOS では `afplay voice_samples/Aoede.wav` で聴く。声を絞って作る: `scripts/voice_samples.py Aoede Kore`。
   - 2026-10 の確認(`gemini-3.8-live`、Vertex AI、`us-central1`): 女性とされる候補のうち、Aoede、**Kore(現在)**、Leda、Zephyr、Autonoe、Callirrhoe、Despina、Erinome、Laomedeia、Achernar、Gacrux、Vindemiatrix、Sulafat が使えた。**Pulcherrima は、音声が返らず、使えなかった**。
2. **設定**: `.env` に `GEMINI_LIVE_VOICE=<声の名前>` を書く(例: `GEMINI_LIVE_VOICE=Aoede`)。
3. **反映**: サーバーを再起動する(§3。**会話中でないときに**。ログを退避してから。約5秒の断で、クライアントは自動再接続)。声は、**新しく始めた会話から**変わる(会話中の声は変わらない)。
4. **確認**: 1回、話しかけて、声を確かめる。モデルの既定の声に戻すなら、`.env` の `GEMINI_LIVE_VOICE` の行を消して(または空にして)、再起動する。別の声にするなら、行の値を替えて、再起動する(声の名前は、上の 12 声から)。話し方を変えるなら、`src/thinklet_agent_server/live/config_builder.py` の `COMMON_RULES` の「明るく、はきはきと…」の行を替える(コードの変更なので、テストを通して、再起動する)。

## 3. 停止と再起動

- 停止: 起動したターミナルで Ctrl+C。バックグラウンドなら `pkill -f "uvicorn thinklet_agent_server.main:app"`(モックは `pkill -f "mock_server.py"`)。
- **再起動の前に、ログを退避する**(`cp server.log server.$(date +%H%M).log`。リダイレクトの `>` は、ファイルを上書きして、通しの記録が消える。追記なら `>>`)。
- **再起動の断は約5秒**。クライアントは、切断を検知して**指数バックオフ(1秒 → 最大10秒)で自動再接続**する(`protocol/01-protocol.md` §1)。THINKLET と ESP32 は、再起動後、数秒〜10秒ほどで `sessions` が戻る。
- **会話中に再起動すると、その会話は切れる**(`conversation.ended` は届かず、接続が切れる)。クライアントは Standby に戻って再接続する。再起動は、会話していないときに行う。
- コードを更新して再起動するときは、接続しているクライアントの使い手に、事前に知らせる。
- ESP32 を書き込み・リセットしたあと、古い接続はクローズなしで消える。サーバーは、同じ Device-Id の新しい接続を、古い接続の後始末を待たずに受け付ける(`hello.ack` は数十 ms で返る)。

## 4. ログの見方

サーバーのログ(標準出力)。`[<device_id>/<session_id>]` が付く。音声・映像の内容は出さない。文字起こしは `LOG_LEVEL=DEBUG` のときだけ。

| ログ | 意味 |
|---|---|
| `接続(Client-Id=...)` / `hello: type=... tools=[...]` | 接続と、クライアントが宣言したツールの名前 |
| `Live に接続しました` | Gemini との接続が確立(`conversation.start` から**約2〜3秒**) |
| `会話を開始しました(mode=...)` / `会話を終了しました(reason=...)` | `client_request` / `idle_timeout` / `preempted`(`exclusive_policy: latest` のとき)/ `error` |
| `WebSocket 切断 code=... reason=... 接続から N 秒` | クライアントとの接続が切れた。`1000` / `1001` は正常(クローズのフレームあり)。**`1005` は、クローズのフレームなしで切れた**: クライアントが先に閉じた・消えた(再起動、電源、Wi-Fi の断)場合と、**サーバーが ping の無応答で閉じた**場合(クライアントには `1011 keepalive ping timeout` が見える)の、**どちらにも `1005` と出る**(実測)。見分けは、`接続から N 秒`: ping の無応答なら、最後の通信から約 20 秒の ping + 20 秒の待ちの後。**ちょうど 20.0 秒**のように、決まった長さで切れるときは、クライアントの手順(再起動の操作など)を疑う |
| `イベントループが N 秒遅れました` | **WARNING**。サーバー側のブロッキング処理の疑い(ping の応答が遅れる原因になる)。出ていなければ、サーバーは詰まっていない |
| `Live の受信が終了` / `Live に再接続しました(N 回目)` | Gemini 側の切断と復帰。約 10 分ごとに `go_away` → 再接続(所要 2〜6 秒)は正常 |
| `再接続に失敗` → `error(session_limit)` | 復帰できなかった(会話が終わる)。ADC の期限切れやネットワークを確認 |
| `tool_result: call_id=... name=... ok=... (N ms)` | ツールの実行時間 |
| `tool_result がタイムアウト` | クライアントが `tool_timeout_ms`(15 秒)以内に応答しなかった |
| `thinklet_agent_server.audit call_device_tool ...` | **デバイス間操作の監査ログ**(呼び出し元、宛先、ツール、結果 `code=`、所要時間)。引数は、`AUDIT_LOG_ARGS=true` のときだけ。`code=target_offline` などで失敗の理由が分かる |
| `0x.. のフレームを破棄します: ...` | 宣言と違う映像、JPEG でない、大きすぎる、など |
| `同じ Device-Id の古い接続を閉じます(4009)` | 同じ ID の再接続による置き換え(正常) |

管理用の確認: `curl -s localhost:8081/healthz`(`sessions` は、接続中のデバイス数)。

## 5. よくあるトラブルと対処

| 症状 | 原因の候補 | 対処 |
|---|---|---|
| `conversation.start` の後、`error(live_unavailable)` が出る / 会話が始まらない | **ADC の期限切れ**、プロジェクトの設定、ネットワーク | `ADC OK` を確認(§2.2)。切れていたら、人が `gcloud auth application-default login`。サーバーのログに `Live を確立できません: ...` が出る |
| 会話の開始に少し時間がかかる | Gemini の接続に**約2〜3秒**かかる(`us-central1`、日本からの往復) | 正常。クライアントは、`conversation.started` を最大 10 秒待つ。ボタンを押してから話し始めるまで、一呼吸おく |
| デバイスが繋がらない(HTTP 401) | `Device-Id` と `token` の組が、`devices.yaml` と違う | クライアントの設定と `config/devices.yaml` を合わせる。ログに `認証失敗: Device-Id=...` |
| デバイスが繋がらない(接続できない / タイムアウト) | Wi-Fi が違う、IP が変わった、ファイアウォール | §2.5 で IP を再確認。ESP32 は 2.4GHz。同じネットワークか確認 |
| 接続が切れて、約1秒で戻る | クライアントが 20 秒、ping に応答しなかった(サーバーが閉じた。クライアントには `1011 keepalive ping timeout`)、または、クライアントが閉じた | `WebSocket 切断 code= ... 接続から N 秒` を確認(`1005` は、どちらにも出る)。`イベントループが ... 遅れました` が無ければ、サーバーではなく Wi-Fi・クライアント側。繰り返すなら、起動に `--ws-ping-timeout 40` を付ける(コード変更なし) |
| ESP32 の接続が、再接続のあと**ちょうど 20 秒**で閉じる(`code=1005`) | **ESP32 の操作の副作用**(シリアルポートを開くと、実機が再起動する。ポートを開く → 約10秒 → `set server` → `reboot` の手順だと、最初の接続が、再起動でクローズなしに消える)。ファームの不具合ではない | 実機のシリアルコンソールで操作したあとは、`reboot` の後に 15 秒以上あける。会話の確認中は、シリアルを触らない |
| 「4009 で閉じられた」 | 同じ Device-Id が、もう1本接続した(実機とテストクライアントなど) | 正常な置き換え。**実機が繋がっているサーバーに、同じ ID のテストクライアントを繋ぐと、実機が切られる**(`demo_check.py` は、既定で別のサーバーを起動する) |
| 会話が突然終わる(`preempted`) | **`exclusive_policy: latest` のグループで、別のデバイスが会話を始めた**(後から始めた方が優先される) | 正常(既定の `first` では、こうならず、後から始めた方が `busy` になる。下の行)。片方の会話を終えてから、もう片方を始める |
| 会話を始められない(`error(busy)`。ボタンを押しても「使用中」になる) | **同じグループで、別のデバイスが会話している**(`exclusive_policy: first`(既定)。先に会話している方が優先され、後からは断られる) | 正常。先の会話を終える(または `idle_timeout` を待つ)と、始められる。自動では再試行しないので、もう一度ボタンを押す。後から始めた方を優先したいときは、`devices.yaml` に `exclusive_policy: latest`(その場合は、先の会話が `preempted` で終わる) |
| 会話が突然終わる(`idle_timeout`) | 120 秒(既定)、ユーザーの発話もエージェントの発話もなかった | 正常。話し直すには、もう一度ボタンを押す |
| 「ほかのデバイスの操作」が失敗する | 宛先が接続していない(`target_offline`)、呼び名が違う(`target_not_found`)、ツールが `remote: true` でない(`target_forbidden`)、宛先が応答しない(`target_timeout`) | 監査ログの `code=` を見る。エージェントは、失敗の理由を声で伝える。宛先デバイスが接続しているか(`healthz` の `sessions`)、呼び名(`devices.yaml` の `name` / `aliases`)を確認 |
| 「電池残量は?」などでツールが呼ばれない | クライアントの `hello.tools` の説明が曖昧 | ログの `hello: ... tools=[...]` でツール名を確認。説明に、聞かれる内容(電池残量、音量、充電中か)を具体的に書く |
| 他のデバイスに「撮影して見せて」と言っても、映像が見えない | **他のデバイスの映像を見ることはできない**。`take_snapshot` は、そのデバイス自身の会話でだけ使える(`remote` ではない)ので、他のデバイスから呼ぶと `target_forbidden` になる。`take_photo` のように `remote: true` のツールなら撮影できる。**THINKLET の写真は端末に保存**され、**ESP32 の写真はサーバーの `PHOTO_DIR` に保存**される(ESP32 はシャッター音が鳴る)。どちらも、画像は呼び出し元に返らない | 仕様どおり。「撮影して」(保存)と、「いま何が見える?」(そのデバイス自身の映像)を、言い分ける。ログの `code=target_forbidden` は、この拒否 |
| 「いま何が見える?」に古い映像で答える | 映像ストリームは、少し前の様子(文脈づくり用) | 「写真を撮って」と言うと、`take_snapshot` で最新を撮って答える |
| ESP32 が、話し終わる前にマイクが開く | (修正済み)ツールの応答が速いとき、`listening` が早く出ていた | 最新のサーバーを使っているか確認(`git log -1`、サーバーの再起動) |
| サーバーが起動しない | `devices.yaml` が無い・呼び名が重複、`libopus` が無い | 起動時のエラーを読む。`brew install opus`。`config/devices.yaml` を確認 |

## 6. 運用前のチェックリスト

**事前に**
- [ ] `git log -1` が、使うコミット(`uv run pytest -q` と `uv run ruff check .` が通る)
- [ ] `config/devices.yaml` に、実機の `id`(THINKLET、ESP32 の MAC)と `token`、呼び名が入っている
- [ ] `brew install opus` 済み。モックも使うなら、`scripts/make_mock_assets.py` で音声アセットを生成済み(`scripts/mock_assets/manifest.json` がある)
- [ ] 通しの確認(§7)の `scripted` が全部成功、`live` も成功

**起動のとき**
- [ ] ADC: `gcloud auth application-default print-access-token > /dev/null && echo "ADC OK"`
- [ ] **時刻が合っている**(Mac の時計。認証トークンの検証に影響する)
- [ ] この Mac の IP を確認し(§2.5)、THINKLET と ESP32 の接続先をその IP に(Wi-Fi が変わったとき)
- [ ] 実サーバーを起動: `curl -s localhost:8081/healthz` が `status: ok`
- [ ] THINKLET と ESP32 を起動して、**`sessions` が 2**(`healthz` で確認)。ログに `hello: type=thinklet ...` と `hello: type=esp32 ...`
- [ ] 通しの試し(§7 の `live`)、または、各デバイスで1往復
- [ ] 必要なら、モック(8080)も起動しておく(Gemini が使えないとき、クライアントの接続先をモックに切り替えられる)
- [ ] ログを別のターミナルで流しておく(`イベントループが ... 遅れました` や `WebSocket 切断 code=` を見られるように)

## 7. 通しの確認(`scripts/demo_check.py`)

シナリオ(THINKLET → ESP32 → デバイス間操作)を、テストクライアントを複数接続して再現し、期待する `tool_call` / `state` / `transcript` / `target_offline` / `busy`(先勝ち)/ 4009 を自動で検証する。結果(成功・失敗、各ステップの時間)を出力する。

```bash
uv run python scripts/demo_check.py                          # scripted(Gemini なし。ADC 不要。数秒)
uv run python scripts/demo_check.py --mode live              # 実 Gemini(ADC が要る。約2分。macOS の say で発話を作る)
uv run python scripts/demo_check.py --mode live --report r.md  # レポートをファイルにも出す
```

- どちらも、**この中で別のサーバーを起動する**ので、実機が接続している 8081 は影響を受けない。
- `--url ws://<IP>:8081/v1/ws --allow-replace` で、起動済みのサーバーに接続することもできる。ただし、同じ `Device-Id` の**実機の接続を 4009 で置き換える**ので、実機が繋がっていないときだけ使う。
- `live` は、ADC が無いとき(`live_unavailable`)、そのステップをスキップして、理由を出す。モデルの応答は揺れるので、`live` の検証は「期待するツールが呼ばれたか」「state の順序」「音声が届いたか」が中心。応答の内容(『アトムは接続していません』と言ったか、など)は、人が聞いて確認する。
- `scripted` が失敗したら、サーバーのコードの問題(プロトコルの規則)。`live` だけが失敗したら、Gemini の挙動・ADC・ネットワークを疑う。

## 8. Wi-Fi が使えないとき: スマホのテザリングに切り替える

Mac、THINKLET、ESP32 の3台を、**同じスマホのテザリング**に接続する(ESP32 は 2.4GHz)。**IP が変わる**ので、接続先を3台とも書き換える。**使う前に、テザリングで通しを1回確認する**(8.6)。2.4GHz の選び方などは、スマホの機種ごとに違うので、機種の説明を確認する。

### 8.1 全体の流れと所要時間の目安

| 順 | 対象 | 作業 | 所要の目安 |
|---|---|---|---|
| 1 | 利用者 | スマホのテザリングを入れる(2.4GHz を使える設定。ESP32 が接続できるように) | 1分 |
| 2 | サーバー | Mac をテザリングに接続し、IP を確認する(8.2) | 2分 |
| 3 | THINKLET | THINKLET の Wi-Fi をテザリングに切り替え、接続先を更新する(8.3) | 環境による |
| 4 | ESP32 | ESP32 の Wi-Fi と接続先を設定して、再起動する(8.4) | 環境による |
| 5 | サーバー | 疎通を確認する(8.5。`sessions` が 2) | 1分 |

合計は、環境によるが、おおむね数分。

### 8.2 server(Mac)

1. Mac の Wi-Fi を、スマホのテザリングに接続する。
2. IP を確認する: `ipconfig getifaddr en0`(空なら `en1`)。**この値を、THINKLET と ESP32 の設定に入れる**(`<IP>`)。
3. **サーバーの再起動は不要**。実サーバー(8081)とモック(8080)は、`0.0.0.0` で待ち受けているので、IP が変わっても、そのまま接続を受ける。
4. **Gemini には、スマホの回線で接続する**(Mac は、テザリング経由でインターネットに出る)。ADC のトークンの更新にも、回線が要る。先に `gcloud auth application-default print-access-token > /dev/null && echo "ADC OK"` で確認する(§2.2)。
5. Mac の**ファイアウォール**が、着信を止めていないか確認する(止めていると、デバイスが接続できない): `/usr/libexec/ApplicationFirewall/socketfilterfw --getglobalstate`(`disabled` なら問題なし。有効なら、Python の着信を許可する。ダイアログが出たら「許可」)。
6. スマホの回線は、通信量とバッテリーを使う(音声と、THINKLET の映像 1fps)。使っている間、スマホは充電しておく。

### 8.3 thinklet(THINKLET)

THINKLET 側の設定は、`thinklet.app.agent` リポジトリの手順書に従う。サーバーに必要なのは、次の2つ: 接続先 `ws://<IP>:8081/v1/ws`(`agent_config.json`)と、`Device-Id` / `token`(変わらない)。

1. THINKLET の Wi-Fi を、テザリングに切り替える(`adb` で)。
2. `agent_config.json` の接続先を `<IP>` に更新して、`adb push` する。
3. アプリを再接続させる(再起動、または、自動再接続を待つ)。

### 8.4 esp32(ESP32)

ESP32 側の設定は、`thinklet.agent.esp32` リポジトリの手順書に従う。**資格情報(SSID・パスワード)は、この文書にも、ログにも書かない**。

1. `set wifi`(テザリングの SSID・パスワード。**2.4GHz** であることを確認する)。
2. `set server`(`ws://<IP>:8081/v1/ws`)。
3. `reboot`。

### 8.5 疎通の確認(server)

```bash
curl -s http://<IP>:8081/healthz        # 別の機器(スマホのブラウザなど)から開いてもよい
```

- `sessions` が **2** になる(THINKLET と ESP32 の両方が `hello` を終えた)。ログに `hello: type=thinklet ...` と `hello: type=esp32 ...` が出る。
- 繋がらないとき: IP の取り違え、3台が違うネットワーク(ESP32 が 5GHz のテザリングに繋げない)、ファイアウォール(8.2 の 5)、サーバーが `0.0.0.0` で起動していない(`--host 0.0.0.0`)。
- **ESP32 を再起動した直後の再接続**は、`hello.ack` が数十 ms で返る(古い接続の後始末を待たない)。
- 通しの確認(§7)は、別のサーバーを起動するので、実機が繋がっていても使える。

### 8.6 切り替えた後の確認

- [ ] テザリングで、Mac・THINKLET・ESP32 が接続し、`sessions` が 2
- [ ] 通しの3シナリオ(`scripts/demo_check.py`。THINKLET、ESP32、デバイス間操作)が、1回、成功する
- [ ] 会話の開始から応答まで、Wi-Fi のときと比べて、遅くないか(Gemini の接続は、Wi-Fi で約2〜3秒)

## 9. 関連文書

- `docs/mock-server.md` — モックサーバー
- `protocol/01-protocol.md` — プロトコルの仕様(再接続、中断、デバイス間操作を含む)
