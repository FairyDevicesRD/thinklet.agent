# 第三者のソフトウェアの帰属表示

`thinklet/`(THINKLET アプリ)が使っている、第三者のソフトウェアの一覧と、そのライセンス。
バージョンは `gradle/libs.versions.toml` と `gradle/wrapper/gradle-wrapper.properties` に従う。ライセンスの全文は、各プロジェクトの公開ページを参照。

## 1. このアプリがビルド時に取り込むライブラリ(アプリに含まれる)

| ライブラリ | バージョン | ライセンス |
|---|---|---|
| Kotlin 標準ライブラリ(`org.jetbrains.kotlin`) | 2.1.10(Kotlin 2.1.0 の依存の解決結果) | Apache License 2.0 |
| kotlinx.coroutines(`kotlinx-coroutines-android`) | 1.9.0 | Apache License 2.0 |
| kotlinx.serialization(`kotlinx-serialization-json`) | 1.7.3 | Apache License 2.0 |
| AndroidX Core KTX | 1.15.0 | Apache License 2.0 |
| AndroidX Lifecycle(runtime、service、viewmodel-compose、runtime-compose) | 2.8.7 | Apache License 2.0 |
| AndroidX Activity Compose | 1.9.3 | Apache License 2.0 |
| Jetpack Compose(BOM、UI、Material3) | BOM 2025.01.00(UI 1.7.6、Material3 1.3.1) | Apache License 2.0 |
| AndroidX CameraX(core、camera2、lifecycle) | 1.4.0 | Apache License 2.0 |
| Dagger Hilt(`hilt-android`) | 2.56.2 | Apache License 2.0 |
| AndroidX Hilt Navigation Compose | 1.2.0 | Apache License 2.0 |
| OkHttp(WebSocket クライアント) | 4.12.0 | Apache License 2.0 |
| THINKLET SDK(`ai.fd.thinklet:sdk-audio`、`sdk-led`、およびその依存の `sdk-utils` 1.0.0。音量、カメラ LED の制御) | 0.1.6 | Fairy Devices 提供の SDK(GitHub Packages で配布。ライブラリ本体のライセンスは、配布元 <https://github.com/FairyDevicesRD/thinklet.app.sdk> に明記がない。配布元の README は、AAR を許可なく再配布・再利用してはいけないこと、ドキュメントで許可された用途以外の利用を禁止することを定めている。同じリポジトリのドキュメントは CC BY-SA 4.0、サンプルは MIT。このリポジトリには AAR を含めず、ビルド時に GitHub Packages から取得する)。提供元の条件に従う |

上のライブラリが、さらに取り込む主なもの(`./gradlew :app:dependencies --configuration releaseRuntimeClasspath` で確認した、解決後のバージョン):

| ライブラリ | バージョン | ライセンス |
|---|---|---|
| Okio(OkHttp の依存) | 3.6.0 | Apache License 2.0 |
| Dagger(Hilt の依存) | 2.56.2 | Apache License 2.0 |
| javax.inject | 1 | Apache License 2.0 |
| JetBrains Annotations | 23.0.0 | Apache License 2.0 |
| JSR 305(`com.google.code.findbugs:jsr305`) | 3.0.2 | Apache License 2.0 |
| AutoValue Annotations | 1.6.3 | Apache License 2.0 |
| Guava ListenableFuture | 1.0 | Apache License 2.0 |

Apache License 2.0: <https://www.apache.org/licenses/LICENSE-2.0>

## 2. ビルドとテストにだけ使うもの(アプリに含まれない)

| 名前 | バージョン | ライセンス |
|---|---|---|
| Android Gradle Plugin | 8.9.1 | Apache License 2.0 |
| KSP(Kotlin Symbol Processing) | 2.1.0-1.0.29 | Apache License 2.0 |
| Spotless(Gradle プラグイン。コードの整形の検査) | 7.2.1 | Apache License 2.0 |
| ktfmt(Spotless から使う、Kotlin の整形ツール) | 0.58 | Apache License 2.0 |
| Dagger Hilt コンパイラ(`hilt-android-compiler`。KSP で動く) | 2.56.2 | Apache License 2.0 |
| Compose UI Tooling(`ui-tooling`。debug ビルドだけ) | 1.7.6(BOM 2025.01.00) | Apache License 2.0 |
| Gradle(ラッパー `gradle/wrapper/gradle-wrapper.jar` を含む) | 8.11.1 | Apache License 2.0 |
| OkHttp MockWebServer(テスト) | 4.12.0 | Apache License 2.0 |
| kotlinx-coroutines-test(テスト) | 1.9.0 | Apache License 2.0 |
| JUnit 4(テスト) | 4.13.2 | Eclipse Public License 1.0(<https://www.eclipse.org/legal/epl-v10.html>) |

## 3. 実行時に使う、別のアプリ(このリポジトリには含まれない): Josee TTS

日本語の音声案内には、オフラインの Text-to-Speech エンジン **Josee TTS**(`FairyDevicesRD/droid.josee.tts`、Android の
`TextToSpeech` エンジンのアプリ)を、**別に**端末へ入れて使う(導入手順は `docs/06-operations.md` の §7)。
エンジンの APK(約 82MB)は、**このリポジトリに含めていない**。入っていなくても、本アプリは動く(効果音だけになる)。

Josee TTS が内部で使っているソフトウェアと、その帰属表示(Josee TTS の README による)。**利用者・配布先に、帰属表示が必要**。

| コンポーネント | 内容 | ライセンス | 著作権 |
|---|---|---|---|
| Josee TTS | Android の TTS エンジンのアプリ(コード) | MIT License | `droid.josee.tts` の LICENSE を参照 |
| OpenJTalk(<https://github.com/r9y9/open_jtalk>) | 日本語の音声合成 | Modified BSD License | Copyright (c) 2008-2016, Nagoya Institute of Technology, Department of Computer Science |
| HTS Engine API(<https://github.com/r9y9/hts_engine_API>) | HMM ベースの音声合成エンジン | Modified BSD License | Copyright (c) 2001-2014, Nagoya Institute of Technology, Department of Computer Science / Tokyo Institute of Technology |
| HTS Voice "Mei"(`mei_normal.htsvoice`、バージョン 1.5、MMDAgent プロジェクト <http://www.mmdagent.jp/>) | 日本語の女性音声モデル | **Creative Commons Attribution 3.0**(<https://creativecommons.org/licenses/by/3.0/>) | Copyright (c) 2009-2018, Nagoya Institute of Technology, Department of Computer Science |
| MeCab | 日本語の形態素解析 | Modified BSD License | Copyright (c) 2001-2008, Taku Kudo / Copyright (c) 2004-2008, Nippon Telegraph and Telephone Corporation |
| NAIST Japanese Dictionary(`open_jtalk_dic_utf_8`) | MeCab 用の辞書 | Modified BSD License(NAIST 部分と UniDic 部分) | Copyright (c) 2009, Nara Institute of Science and Technology / Copyright (c) 2011-2017, The UniDic Consortium |
| Flite(Festival Lite、<https://github.com/festvox/flite>) | 英語の音声合成 | BSD-style license | Copyright (c) 1999-2017, Language Technologies Institute, Carnegie Mellon University |
| CMU US CLB Voice(`cmu_us_clb.flitevox`) | 米国英語の女性音声 | BSD-style license | Copyright (c) 2005-2014, Language Technologies Institute, Carnegie Mellon University |

- 音声「Mei」は CC BY 3.0 のため、**クレジット(出典と著作権者)の表示**が必要。本アプリの利用者に見せる資料(デモの説明資料など)で、日本語の音声案内を使う場合は、
  「音声合成: Josee TTS(OpenJTalk、HTS Voice "Mei" © Nagoya Institute of Technology、CC BY 3.0)」のように記す。
- 各ライセンスの全文は、Josee TTS のアプリ内の「オープンソースライセンス」の画面にある。

## 4. 参照した設計・知見(コードのコピーではない)

- THINKLET の開発者ドキュメント(キーコンフィグ、scrcpy での画面ミラーリング、LED の制御)を参照した。
- 既存の THINKLET アプリ(Actuator、Camera Recorder など)の公開されている起動情報(パッケージ名・クラス名)を、`launch_app` の許可リストに使っている。
  それらのアプリのコードは、このリポジトリに含めていない。

## 5. 画像・フォント

- アプリのアイコン、フォントは、Android の標準のものだけを使っている(独自の画像・フォントは含めていない)。
- デモ表示の文字は、端末の標準の日本語フォントで描画される。
