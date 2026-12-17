# server/

FastAPI のサーバー。デバイスと WebSocket(`/v1/ws`)でつなぎ、Gemini Live(Vertex AI)との間を仲立ちする。ルートの `CLAUDE.md` も読む。

- 実サーバーの起動: `uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8081`(`GOOGLE_CLOUD_PROJECT` などが要る。`README.md` の「動かしてみる」)。
- モック(Gemini なし): 初回に `uv run python scripts/make_mock_assets.py`(macOS の `say` と `ffmpeg`)、続けて `uv run python scripts/mock_server.py --port 8080`。アセットがないと、モックのテストはスキップされる。
- 認証は ADC。API キーは使わない。`devices.yaml` と `.env` はコミットしない(サンプルは `config/devices.example.yaml`、`.env.example`)。
- `ROOT` は `server/`、`protocol/` は `ROOT.parent / "protocol"`。ruff は `spikes/` を除外する。
- Gemini の挙動は、`spikes/gemini-live/README.md` の実測が前提。
- 設計書は `../docs/02-server-design.md`(セッション、Gemini Live、ツールの橋渡し、デバイス間操作)。プロトコルは `../docs/01-protocol.md`。
- コードの構成は、`README.md` の「ディレクトリ」を参照。運用は `docs/runbook.md`、モックは `docs/mock-server.md`。
