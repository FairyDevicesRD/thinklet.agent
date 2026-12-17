# セキュリティ

[English](#security-policy)

## 脆弱性の報告

脆弱性を見つけたときは、**公開の Issue には書かず**、GitHub の **Private vulnerability reporting**(リポジトリの「Security」タブ → 「Report a vulnerability」)で報告してください。再現の手順、影響の範囲、使っているバージョン(コミット、または `protocol/PROTOCOL_REVISION`)を添えてもらえると助かります。

## 運用上の注意

- **認証情報をコミットしない**: Wi-Fi のパスワード、サーバーの URL、デバイスのトークンは、`sdkconfig.defaults.local` に書くか、シリアルコンソールで設定する(NVS に保存される)。`sdkconfig.defaults.local` は `.gitignore` 済み。サンプル(`sdkconfig.defaults.local.example`)の値は、ダミー。
- **平文の通信**: 既定の接続は `ws://` で、暗号化されない。デバイスのトークンも、音声・映像も、平文で流れる。**信頼できる LAN の中だけで使う**。インターネットに出すときは、サーバー側に、TLS を終端するリバースプロキシを置いて `wss://` で公開する。ただし、このファームウェアでの `wss://`(証明書の検証を含む)は、動作を確認していない。インターネット越しの利用は、想定していない。
- **カメラとマイク**: この機器は、カメラとマイクを持つ。マイクは会話中だけ、カメラは会話中と `take_photo`(写真)の撮影中だけ動く(カメラの電源 LED が点く)。設置する場所と、映像・音声を扱うサーバーの管理に、注意する。
- **写真の保存**: `take_photo` の写真は、サーバー側(`PHOTO_DIR`)に保存され、自動では消えない。容量と、保存先のアクセス権は、サーバーの運用で管理する(サーバーの `SECURITY.md` も参照)。
- **端末に物理的に触れる人**: シリアルコンソール(USB)に、認証はない。Wi-Fi のパスワードとトークンは、フラッシュの NVS に、暗号化せずに保存される(フラッシュ暗号化とセキュアブートは、有効にしていない)。`show` コマンドは、秘密を一部だけ表示するが、USB で接続できる人は、設定の書き換えや、フラッシュの読み出しができる。**物理的に信頼できない場所には、置かない**。
- **ファームウェアの更新**: OTA(無線の更新)は無い。更新は、USB で書き込む(`scripts/idf.sh ... flash`)。

---

# Security Policy

## Reporting a vulnerability

Please do **not** open a public issue for security problems. Report them privately through GitHub's **"Report a vulnerability"** button (the repository's **Security** tab). Please include the affected version (commit or `protocol/PROTOCOL_REVISION`), steps to reproduce, and the expected impact.

## Operational notes

- **Never commit credentials.** The Wi-Fi password, server URL and device token go in `sdkconfig.defaults.local` (already in `.gitignore`) or are set over the serial console (stored in NVS). Values in `sdkconfig.defaults.local.example` are dummies.
- **Plaintext by default.** The connection uses `ws://`, which is **not encrypted**: the device token, audio and video travel in the clear. Use it only on a **trusted local network**. To expose the server to the internet, terminate TLS in a reverse proxy on the server side and use `wss://`. However, `wss://` on this firmware (including certificate verification) has **not been verified**; use over the internet is not an intended setup.
- **Camera and microphone.** The device has both. The microphone is active only during a conversation; the camera only during a conversation and while taking a photo (`take_photo`; the camera's power LED lights up). Mind where you place the device and how the server that handles the audio and video is administered.
- **Photo storage.** Photos from `take_photo` are saved on the server (`PHOTO_DIR`) and are not deleted automatically. Manage disk space and access permissions as part of running the server (see the server's `SECURITY.md`).
- **Physical access.** The serial console (USB) has no authentication. The Wi-Fi password and token are stored unencrypted in NVS (flash encryption and secure boot are not enabled). `show` masks secrets partially, but anyone with USB access can change settings or read the flash. Do not place the device where it is physically untrusted.
- **Firmware updates.** There is no OTA; update by flashing over USB.
