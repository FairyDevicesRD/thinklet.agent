// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_SETTINGS_SETTINGS_H_
#define MAIN_SETTINGS_SETTINGS_H_

// 設定(NVS)。NVS に値がなければ、ビルド時の既定値(sdkconfig.defaults.local の
// CONFIG_AGENT_*)を使う。値を書き換えたら、再起動で反映する(Wi-Fi、サーバー)。

#include <mutex>
#include <string>

namespace agent {

class Settings {
 public:
  // nvs_flash_init(必要なら消去して再初期化)。Wi-Fi の前に、一度だけ呼ぶ。
  static void InitStorage();

  // NVS を開いて読み込む(nvs_flash_init は、先に済んでいること)。client_id がなければ、UUID
  // を生成して保存する。
  void Load();

  // 読み書きは、複数のタスク(main、シリアルコンソール)から行うので、ロックして、コピーを返す。
  std::string wifi_ssid() const;
  std::string wifi_password() const;
  std::string server_url() const;
  std::string device_token() const;
  std::string client_id() const;
  int volume() const;

  // 保存する(NVS)。成功したら true。
  bool SetWifi(const std::string& ssid, const std::string& password);
  bool SetServerUrl(const std::string& url);
  bool SetDeviceToken(const std::string& token);
  bool SetVolume(int volume);

 private:
  bool Put(const char* key, const std::string& value);

  mutable std::mutex mutex_;

  std::string wifi_ssid_;
  std::string wifi_password_;
  std::string server_url_;
  std::string device_token_;
  std::string client_id_;
  int volume_ = 60;
};

}  // namespace agent

#endif  // MAIN_SETTINGS_SETTINGS_H_
