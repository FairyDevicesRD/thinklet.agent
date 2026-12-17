# thinklet/

THINKLET(Android 8.1 相当、画面なし)のクライアントアプリ。ルートの `CLAUDE.md` も読む。

- THINKLET SDK は GitHub Packages にある。`local.properties`(`USERNAME` / `TOKEN`)か、環境変数が要る(`local.properties.example` を参照)。`spotlessCheck` は SDK を取得しない。
- 層は `ui/` → `domain/` → `data/`。依存性の注入は Hilt(`di/`)。状態機械(`domain/statemachine/`)は、副作用を持たない純粋な関数で、実行は `AgentController`(`data/service/`)が行う。
- 日本語の KDoc は、要約の行、空行、段落を 1 行で書く(ktfmt が行を結合するため)。整形は `./gradlew spotlessApply`。
- 設計書は `../docs/03-client-design.md`。プロトコルは `../docs/01-protocol.md`。他アプリの起動情報などの参考資料は `../docs/04-actuator-reference.md`。
- golden JSON は、ルートの `protocol/examples/`(`app/build.gradle.kts` の `protocol.dir`)。
- 実機が要るテストは書かない。画面がないので、権限は `adb shell pm grant`。運用は `docs/operations.md`。
