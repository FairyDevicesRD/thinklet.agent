# 第三者のソフトウェアと素材

このリポジトリが使っている、第三者のソフトウェア・素材と、そのライセンス。
パッケージのバージョンとライセンスは、`uv.lock` の版を `importlib.metadata` で確認した値(2026-10-27。2026-12-15 に、`uv.lock` と一致することを再確認した)。各パッケージの全文のライセンスは、それぞれの配布元を参照。

このリポジトリには、第三者のソースコードと、第三者のソフトウェアが生成した音声を、**含めていない**。依存パッケージは、`uv sync` が、配布元から取得する。

## 実行時の依存(`pyproject.toml` の `dependencies` と、その推移的な依存)

直接の依存:

| パッケージ | 版 | ライセンス | 用途 |
|---|---|---|---|
| FastAPI | 0.162.0 | MIT | WebSocket と HTTP |
| Uvicorn(`standard`) | 0.54.0 | BSD-3-Clause | ASGI サーバー |
| google-genai | 2.33.0 | Apache-2.0 | Gemini Live API(Vertex AI)のクライアント |
| Pydantic | 2.14.1 | MIT | メッセージのモデル |
| PyYAML | 6.0.3 | MIT | `devices.yaml` の読み込み |
| opuslib-next | 1.3.1 | BSD-3-Clause | libopus の Python バインディング(Opus のエンコード/デコード) |

主な推移的な依存:

| パッケージ | 版 | ライセンス |
|---|---|---|
| Starlette | 1.10.0 | BSD-3-Clause |
| websockets | 17.3 | BSD-3-Clause |
| pydantic-core | 2.50.1 | MIT |
| annotated-types / annotated-doc | 0.8.0 / 0.0.5 | MIT |
| typing-extensions | 4.16.0 | PSF-2.0 |
| typing-inspection | 0.4.4 | MIT |
| anyio / sniffio | 4.15.1 / 1.3.1 | MIT / MIT OR Apache-2.0 |
| h11 / httpcore / httpx | 0.16.0 / 1.0.9 / 0.28.1 | MIT / BSD-3-Clause / BSD-3-Clause |
| click | 8.5.0 | BSD-3-Clause |
| httptools / uvloop / watchfiles | 0.9.0 / 0.23.0 / 1.3.0 | MIT |
| python-dotenv | 1.2.4 | BSD-3-Clause |
| google-auth | 2.62.0 | Apache-2.0 |
| cryptography | 50.0.2 | Apache-2.0 OR BSD-3-Clause |
| cffi / pycparser | 2.1.1 / 3.12 | MIT-0 / BSD-3-Clause |
| pyasn1 / pyasn1-modules | 0.6.4 / 0.4.2 | BSD-2-Clause / BSD |
| requests / urllib3 / idna / charset-normalizer | 2.34.2 / 2.8.0 / 3.20 / 3.5.2 | Apache-2.0 / MIT / BSD-3-Clause / MIT |
| certifi | 2026.10.23 | MPL-2.0 |
| tenacity | 9.1.4 | Apache-2.0 |
| distro | 1.9.0 | Apache-2.0 |
| opentelemetry-api | 1.45.1 | Apache-2.0 |

`certifi` は MPL-2.0。ソースを改変せずに、そのまま使っている。

## システムライブラリ

| ライブラリ | ライセンス | 用途 |
|---|---|---|
| libopus(Opus コーデック。Xiph.Org Foundation ほか) | BSD-3-Clause | `opuslib-next` が、システムにインストールされたものを読み込む(Mac は `brew install opus`、Debian 系は `libopus0`)。**このリポジトリには同梱しない** |

## 開発・テストの依存(`dependency-groups.dev`)

| パッケージ | 版 | ライセンス |
|---|---|---|
| pytest | 9.1.1 | MIT |
| pytest-asyncio | 1.4.1 | Apache-2.0 |
| Ruff | 0.17.2 | MIT |
| jsonschema | 4.26.0 | MIT |
| httpx | 0.28.1 | BSD-3-Clause |

開発・テストの推移的な依存(`uv.lock` の版。ライセンスは `importlib.metadata` で確認。colorama は Windows 用で、この環境にはインストールされていないため、配布元の表示による):

| パッケージ | 版 | ライセンス |
|---|---|---|
| attrs | 26.1.0 | MIT |
| colorama | 0.4.6 | BSD-3-Clause |
| iniconfig | 2.3.1 | MIT |
| jsonschema-specifications | 2025.9.1 | MIT |
| packaging | 26.3 | Apache-2.0 OR BSD-2-Clause |
| pluggy | 1.7.0 | MIT |
| Pygments | 2.21.0 | BSD-2-Clause |
| referencing | 0.37.0 | MIT |
| rpds-py | 2026.9.1 | MIT |

`spikes/gemini-live/`(Gemini Live の検証コード)は、別の `pyproject.toml` で、`google-genai`(Apache-2.0)と Pillow(HPND。MIT-CMU。画像の生成)を使う。

## 外部のサービス

| サービス | 条件 |
|---|---|
| Gemini Live API(Google Cloud の Vertex AI) | Google Cloud の利用規約に従う。認証は ADC(Application Default Credentials)で、資格情報はこのリポジトリに含めない。サービスは配布していない |

## 配布物について

### モックサーバーの音声アセット(`scripts/mock_assets/`)は、リポジトリに含めない

- モックサーバーが返す、短い日本語の応答音声は、**このリポジトリに含めず、利用者が生成する**(`scripts/make_mock_assets.py`。`.gitignore` 済み)。
- 生成には、**macOS の `say`(音声合成。声は「Kyoko」)**と、`ffmpeg`(音声の変換)を使う。どちらも、利用者の環境にあるものを使い、このリポジトリには含めない。生成した音声の扱いは、Apple のソフトウェア使用許諾契約に従う。
- 過去のコミットには、生成済みの音声ファイルが含まれている(履歴は書き換えていない)。

### プロトコルの設計

- `protocol/01-protocol.md` の付録 A は、xiaozhi-esp32 / xiaozhi-esp32-server のプロトコルとの対応と相違点を、**設計の参考として比較している**。それらのソースコードは、このリポジトリに含めていない(互換アダプタも作らない)。

## フォント・画像・その他の素材

このリポジトリには、フォントと画像の素材は含まれない。
