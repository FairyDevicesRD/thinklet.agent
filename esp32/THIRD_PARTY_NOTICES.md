# THIRD_PARTY_NOTICES

このファームウェア(`thinklet.agent.esp32`)は、新規に開発したもので、構造と、ごく一部のコード・設定値を、下記のプロジェクトから参考・流用している。
使っている OSS とライセンス、流用したコード、フォントの帰属を、ここに記載する。

## 1. 流用したコード

### xiaozhi-esp32

- https://github.com/78/xiaozhi-esp32
- ライセンス: MIT License
- 著作権表示: Copyright (c) 2025 Shenzhen Xinzhi Future Technology Co., Ltd. / Copyright (c) 2025 Project Contributors
- 流用した箇所(MIT License の表示は、下記のとおり):
  - `main/audio/audio_codec_hal.cc`、`main/board/atoms3r_cam_echo_base.h`: Atomic Echo Base のピン配置、PI4IOE のレジスタ操作、ES8311 と I2S の設定値(元: AtomS3R + Atomic Echo Base のボードの `config.h`、`main/audio/codecs/es8311_audio_codec.cc`)
  - 構造(音声サービスのタスクとキュー、半二重の考え方、状態機械)は、参考にして、新規に実装した。

```
MIT License

Copyright (c) 2025 Shenzhen Xinzhi Future Technology Co., Ltd.
Copyright (c) 2025 Project Contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

### Fairy Devices の別のファームウェア(非公開)

- コードは、コピーしていない。開発規約(Google C++ Style、TDD、メモリの方針)と、ESP-IDF v5.5.3 の部品の組み合わせ、`esp_websocket_client` の使い方(自動再接続の無効化、分割受信の組み立て)を、参考にした。

## 2. 実行時に使う OSS(ファームウェアに含まれる)

`main/idf_component.yml` と `dependencies.lock` で、版を固定している。

| 部品 | 版 | ライセンス |
|---|---|---|
| ESP-IDF(FreeRTOS、lwIP、mbedTLS、cJSON、esp_console など) | v5.5.3 | Apache-2.0(各部品に、別のライセンスの同梱物がある。ESP-IDF の `LICENSE` と、各部品を参照) |
| `espressif/esp_codec_dev` | 1.5.3 | Apache-2.0 |
| `espressif/esp_audio_codec`(Opus のエンコード・デコード) | 2.4.1 | Espressif Modified MIT License(**Espressif の製品での使用に限る**。この部品は、ESP32-S3 専用のファームウェアでだけ使う。第三者の著作権表示: https://docs.espressif.com/projects/esp-adf/en/latest/COPYRIGHT.html) |
| `espressif/esp_websocket_client` | 1.8.0 | Apache-2.0 |
| `espressif/esp32-camera` | 2.2.0 | Apache-2.0 |
| `espressif/esp_new_jpeg`(JPEG のエンコード) | 0.6.1 | Espressif MIT License(Espressif の製品での使用に限る。この部品は、ESP32-S3 専用のファームウェアでだけ使う。著作権表示: Copyright (c) 2024 ESPRESSIF SYSTEMS (SHANGHAI) CO., LTD) |
| `espressif/esp_jpeg`(`esp32-camera` が使う) | 1.3.2 | Apache-2.0 |

## 3. 日本語フォント

AtomS3R Cam 化(画面の廃止)で、日本語フォント(Noto Sans JP 由来の `fonts/ja16.bin`)と LVGL は、リポジトリから削除した。
過去のコミットには残っている(SIL Open Font License 1.1。ライセンス文は、その時点の `fonts/LICENSE-OFL-NotoSansJP.txt`)。

## 4. 開発・試験だけで使うもの(ファームウェアには含まれない)

| 名前 | 用途 | ライセンス |
|---|---|---|
| GoogleTest 1.15.2 | host 単体テスト(`scripts/host_test.sh` が取得) | BSD-3-Clause |
| cJSON 1.7.18 | host 単体テストで、JSON を扱う(ESP-IDF の `json` コンポーネントと同じ API) | MIT |

## 5. 音声と TTS に関する帰属

- THINKLET アプリ(`thinklet.app.agent`)の側に、記載している。
