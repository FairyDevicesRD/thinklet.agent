# docs

システム全体の設計書。個々のコンポーネントの運用手順書は、各ディレクトリの `docs/` にある。

| 文書 | 内容 |
|---|---|
| [`00-overview.md`](00-overview.md) | システム全体の設計(目的、構成、通信方式、デバイス間操作、方針) |
| [`01-protocol.md`](01-protocol.md) | WebSocket プロトコルの仕様(正本)。JSON Schema と golden JSON は、ルートの [`protocol/`](../protocol/) |
| [`02-server-design.md`](02-server-design.md) | サーバー(`server/`)の設計 |
| [`03-client-design.md`](03-client-design.md) | THINKLET アプリ(`thinklet/`)の設計 |
| [`04-actuator-reference.md`](04-actuator-reference.md) | 参考にした別のアプリ(Actuator)の実装の整理 |
| [`05-esp32-firmware-design.md`](05-esp32-firmware-design.md) | ESP32 ファームウェア(`esp32/`)の設計 |

- 運用手順書: [`../server/docs/runbook.md`](../server/docs/runbook.md)、[`../thinklet/docs/06-operations.md`](../thinklet/docs/06-operations.md)、[`../esp32/docs/demo-runbook.md`](../esp32/docs/demo-runbook.md)。
