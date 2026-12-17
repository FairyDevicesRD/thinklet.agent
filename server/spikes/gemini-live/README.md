# Gemini Live 単体の検証(spikes)

サーバーを作る前に、Python だけで、Gemini Live API の挙動を確かめた検証コード。

## 準備
1. `.env.example` を `.env` にコピーし、`GEMINI_API_KEY=` にキーを書く(チャットに貼らない)。
2. 日本語の音声サンプルは生成済み(`audio/`)。作り直すときは `prep_audio.py`(macOS の say)。
3. キーなしの確認: `python selftest.py`

## 実験(推奨順)
| 順 | コマンド | 確認すること |
|---|---|---|
| 1 | `python s0_smoke.py` | 疎通、system_instruction、メッセージの種類、文字起こしの累積/差分、finished、音声の速さ |
| 2 | `python s0_smoke.py --silence 20` | 応答後の無音で、勝手に話し出さないか(proactive audio) |
| 3 | `python s1_tools.py --behavior blocking` / `non_blocking` / `non_blocking --scheduling interrupt|when_idle|silent` | ツール実行中にモデルが話すか、scheduling の効き |
| 4 | `python s1_tools.py --behavior non_blocking --cancel` | tool_call_cancellation |
| 5 | `python s2_interrupt.py --method client_content` / `speech` / `none` | 手動中断 |
| 6 | `python s3_snapshot.py --mode stream_only` / `realtime` / `client_content` / `realtime --gap-ms 0` | スナップショットの渡し方と順序 |
| 7 | `python s5_rates_and_end.py rates` / `end` | 24kHz 直接入力、audioStreamEnd |
| 8 | `python s4_long.py --minutes 4 --compression on` | 圧縮とセッション再開(3分超) |
| 9 | `python s4_long.py --minutes 3 --compression off` | 圧縮なしだと約2分で切れるか |

結果は `results/*.jsonl`(イベントの時系列)と `.wav`(モデルの音声)に保存される。


## 結果
検証の結果(2026-10-27、Vertex AI + ADC、`us-central1`、`gemini-3.8-live`)の要点。サーバーの実装は、これを前提にしている(公式ドキュメントの記述より、実測を優先した)。

- Live API は、ツール呼び出しの時点で `turnComplete` を送ってくる。保留中のツール呼び出しがあるときは、「聞き取り中」にしない。
- スナップショットは、ツール応答の `parts`(画像)に載せたときだけ、モデルの応答に反映される(映像や `send_client_content` で別に送っても反映されない)。
- 手動の中断は、`send_client_content` のテキスト(`turn_complete=True`)で行う。空の `turn_complete` は使わない。
- 上りの音声は、クライアントのレート(24kHz)のまま送れる。
- 接続は約 10 分で切れる。`go_away` を受けたら、直近の再開ハンドルで再接続する。

ここのスクリプトは、仕様の再確認(モデルの更新時など)に使う。

- 認証は ADC。`.env` に `GOOGLE_CLOUD_PROJECT` と `GOOGLE_CLOUD_LOCATION` を書く(`.env.example` を参照)。
- まず `python s_models.py` で、使えるモデルとロケーションを確認する。
- `common.py` の `MicStream` は、実機のマイクに近い連続ストリーム(低いノイズ + 発話)を送る。ゼロだけの無音は、VAD に検出されない。
