# CLAUDE.md

THINKLET / ESP32 の AI 対話エージェントシステムのモノレポ。デバイス(THINKLET、ESP32)が WebSocket でサーバーにつながり、サーバーが Gemini Live との間を仲立ちする。

## 構成

| ディレクトリ | 内容 | スタック |
|---|---|---|
| `protocol/` | WebSocket プロトコルの JSON Schema と golden JSON(仕様の正本は `docs/01-protocol.md`) | JSON |
| `server/` | サーバー(FastAPI、Gemini Live、モックサーバー) | Python 3.12+、uv、ruff、pytest |
| `thinklet/` | THINKLET(Android 8.1 相当)のクライアントアプリ | Kotlin、Gradle、Hilt、spotless + ktfmt |
| `esp32/` | ESP32-S3(AtomS3R Cam + Atomic Echo Base)のファームウェア | ESP-IDF v5.5.3、C++、GoogleTest |

作業するディレクトリの `CLAUDE.md` と `README.md` も読む。設計書は `docs/`(索引は `docs/README.md`。全体は `00-overview.md`、プロトコルは `01-protocol.md`)。コマンドは、そのディレクトリで実行する。全体の説明は `README.md`、脆弱性の報告と運用上の注意は `SECURITY.md`。

## コマンド(コミットの前に、変更したディレクトリの分を実行する)

- server: `uv sync` / `uv run ruff check .` / `uv run ruff format --check .` / `uv run pytest` / `uv run python scripts/demo_check.py`
- thinklet: `./gradlew spotlessApply` / `./gradlew spotlessCheck test lint` / `./gradlew assembleDebug`
- esp32: `esp32/scripts/host_test.sh`(ESP-IDF 不要)/ `esp32/scripts/idf.sh build`(初回は `bash esp32/scripts/setup_esp_idf.sh` と `set-target`。手順は `esp32/README.md`)
- Gemini なしで、クライアント(THINKLET・ESP32)を試す: `server/` で `uv run python scripts/mock_server.py --port 8080`(`server/docs/mock-server.md`)

## プロトコルを変えるとき(3 つに波及する)

`protocol/` は 1 つだけで、3 つのテストが `protocol/examples/` を読む。変更は 1 つの PR にまとめる。

1. `docs/01-protocol.md` を変える。
2. `protocol/schemas/` と `protocol/examples/`(valid と invalid)を更新する。
3. `protocol/PROTOCOL_REVISION` を上げ、`server/src/thinklet_agent_server/main.py` の `PROTOCOL_REVISION` を同じ値にする。
4. server、thinklet、esp32 の実装とテストを合わせ、3 つのテストを通す。

## 規約

- `main` からブランチを切る。1 コミット 1 目的。メッセージは日本語で、`add:` / `mod:` / `fix:` / `docs:` で始める。
- push 済みのブランチを rebase しない。force push をしない。`main` へは PR の merge commit で入れる(squash / rebase merge はしない)。
- 認証情報とローカルの設定をコミットしない: `server/.env`、`server/config/devices.yaml`、`thinklet/local.properties`、`agent_config.json`、`esp32/sdkconfig.defaults.local`。サンプル(`*.example*`)だけを置く。
- 文書やコードに、個人のパス(`/Users/...`)、LAN の IP、トークンを書かない(`server/tests/test_no_internal_info.py` が、追跡しているファイルを検査する)。
- CI で自動で動くのは、gitleaks(全履歴)と spotless(`thinklet/**`)だけ。ビルドとテストの CI は手動(`workflow_dispatch`)。
- 新しい依存を足したら、そのディレクトリの `THIRD_PARTY_NOTICES.md` を更新する。
- README は日本語と英語の両方を直す(`README.md` と `README.en.md`)。
- 識別子の旧名(Gradle の `rootProject.name`、pyproject の `name`、FastAPI の `title`、`protocol/schemas` の `$id`、Kotlin のパッケージ名 `ai.fd.thinklet.app.agent`)は、変えない。
- `docs/` は、他の開発者が読む設計書として書く(作業メモ、進捗、検討の経過は書かない)。経過や実測のメモは、`internal/`(gitignore 済み)に置く。
- 個人用の指示は、`CLAUDE.local.md`(gitignore 済み。各ディレクトリにも置ける)に書く。あれば、最初に読む。
