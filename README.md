# thinklet.agent

[English](README.en.md) | 日本語

**THINKLET と ESP32 の小型デバイスを、Gemini Live API の音声対話につなぐ、AI 対話エージェントのシステム一式。**
デバイスのボタンを押して話しかけると、サーバーを通して Gemini と日本語で会話できる。カメラに映ったものについて聞いたり、「音量を下げて」「写真を撮って」と頼んだり、別のデバイスを操作したりできる。

このリポジトリは、次の 3 つのプログラムと、それらが共有する通信プロトコルを、1 つにまとめている。

| ディレクトリ | 内容 | スタック |
| --- | --- | --- |
| [`server/`](server/) | 対話サーバー(Gemini Live との仲立ち、デバイス間操作の管理、モックサーバー) | Python、FastAPI、uv |
| [`thinklet/`](thinklet/) | THINKLET(画面のない首掛け端末。AOSP ベースの Fairy OS で、Android アプリと互換。Android 8.1 相当)のクライアントアプリ | Kotlin、Jetpack Compose、Hilt |
| [`esp32/`](esp32/) | ESP32-S3(M5Stack AtomS3R Cam + Atomic Echo Base)のクライアントファームウェア | ESP-IDF、C++ |
| [`protocol/`](protocol/) | 3 つの間の WebSocket プロトコルの JSON Schema と golden JSON(仕様の正本は [`docs/01-protocol.md`](docs/01-protocol.md)) | JSON |

```mermaid
flowchart LR
    T["THINKLET<br/>thinklet/"] <-- "WebSocket<br/>(protocol/)" --> S["サーバー<br/>server/"]
    E["ESP32<br/>esp32/"] <-- "WebSocket<br/>(protocol/)" --> S
    S <--> G["Gemini Live API<br/>(Vertex AI)"]
```

## 動かす順番

1. **サーバー**: [`server/README.md`](server/README.md) の「動かしてみる」。Gemini なしで試せるモックサーバーもある。
2. **THINKLET**: [`thinklet/README.md`](thinklet/README.md) の「動かす」。サーバーの URL とデバイスのトークンを設定する。
3. **ESP32**(任意): [`esp32/README.md`](esp32/README.md) の「ビルドと書き込み」。

各ディレクトリの README に、必要なもの、設定、テストが書いてある。

## ドキュメント

設計、リスクと実測、実測の記録は [`docs/`](docs/README.md)。

## プロトコルを変えるとき

`protocol/` は 1 つだけで、3 つのテストが `protocol/examples/` を読む。プロトコルを変えるときは、3 つの実装とテストを合わせて、1 つの PR にまとめる。手順は [`protocol/README.md`](protocol/README.md)。

## セキュリティ

脆弱性の報告方法と、運用上の注意は [`SECURITY.md`](SECURITY.md)。通信は、既定で暗号化されない(`ws://`)ので、信頼できる LAN の中で使う。

## ライセンス

[MIT License](LICENSE)。同梱・依存するソフトウェアのライセンスは、各ディレクトリの `THIRD_PARTY_NOTICES.md` を参照。
