# esp32/

ESP32-S3(M5Stack AtomS3R Cam + Atomic Echo Base)のファームウェア(ESP-IDF v5.5.3、C++)。画面なし、外付けボタン 1 つ。ルートの `CLAUDE.md` も読む。

- 初回は `bash scripts/setup_esp_idf.sh`(`.esp-idf/` に展開。数 GB。git 管理外)。`scripts/idf.sh` は `idf.py` のラッパー、ほかのコマンドは `scripts/with_idf_env.sh` 経由。ビルドと書き込みの手順は `README.md`。
- 設計書は `../docs/05-esp32-firmware-design.md`。プロトコルは `../docs/01-protocol.md`。
- ビルドは、初回に `scripts/idf.sh -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.atoms3r-cam-echo-base;sdkconfig.defaults.local" set-target esp32s3`、その後 `scripts/idf.sh build`(`README.md` の「ビルドと書き込み」)。
- 新しいロジックは、`host_test/` に先にテストを書く(GoogleTest、ESP-IDF 不要)。`scripts/host_test.sh` の初回は、ネットワークが要る。
- 整形は `.clang-format` に従う(`main/` と `host_test/`)。
- golden JSON は、ルートの `protocol/examples/`(`host_test/CMakeLists.txt` の `PROTOCOL_EXAMPLES_DIR`)。
- Wi-Fi の資格情報は `sdkconfig.defaults.local`(gitignore 済み)に書く。サンプルは `sdkconfig.defaults.local.example`。
- 実機の動作(Wi-Fi、音声、映像、ボタン)は、書き込んで、シリアルログとサーバーのログで確かめる。運用は `docs/demo-runbook.md`。
