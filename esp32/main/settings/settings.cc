// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "settings/settings.h"

#include <algorithm>
#include <cstdio>

#include "esp_log.h"
#include "esp_random.h"
#include "nvs.h"
#include "nvs_flash.h"

namespace agent {
namespace {

constexpr char kTag[] = "settings";
constexpr char kNamespace[] = "agent";
constexpr char kKeyWifiSsid[] = "wifi_ssid";
constexpr char kKeyWifiPass[] = "wifi_pass";
constexpr char kKeyServerUrl[] = "server_url";
constexpr char kKeyDeviceToken[] = "device_token";
constexpr char kKeyClientId[] = "client_id";
constexpr char kKeyVolume[] = "volume";
constexpr int kDefaultVolume = 60;
constexpr int kVolumeMin = 0;
constexpr int kVolumeMax = 100;
constexpr size_t kMaxValueBytes = 256;

// RAII の NVS ハンドル
class Nvs {
 public:
  explicit Nvs(nvs_open_mode_t mode) { err_ = nvs_open(kNamespace, mode, &handle_); }
  ~Nvs() {
    if (err_ == ESP_OK) nvs_close(handle_);
  }
  Nvs(const Nvs&) = delete;
  Nvs& operator=(const Nvs&) = delete;
  bool ok() const { return err_ == ESP_OK; }
  nvs_handle_t handle() const { return handle_; }

 private:
  nvs_handle_t handle_ = 0;
  esp_err_t err_ = ESP_FAIL;
};

bool GetString(const Nvs& nvs, const char* key, std::string* out) {
  if (!nvs.ok()) return false;
  char buf[kMaxValueBytes];
  size_t len = sizeof(buf);
  const esp_err_t err = nvs_get_str(nvs.handle(), key, buf, &len);
  if (err == ESP_ERR_NVS_INVALID_LENGTH) {
    ESP_LOGW(kTag, "%s is too long to load; using the build default", key);
    return false;
  }
  if (err != ESP_OK) return false;
  *out = buf;
  return true;
}

std::string NewUuid() {
  uint8_t b[16];
  esp_fill_random(b, sizeof(b));
  b[6] = (b[6] & 0x0F) | 0x40;  // version 4
  b[8] = (b[8] & 0x3F) | 0x80;  // variant
  char buf[37];
  std::snprintf(buf, sizeof(buf),
                "%02x%02x%02x%02x-%02x%02x-%02x%02x-%02x%02x-%02x%02x%02x%02x%02x%02x", b[0], b[1],
                b[2], b[3], b[4], b[5], b[6], b[7], b[8], b[9], b[10], b[11], b[12], b[13], b[14],
                b[15]);
  return buf;
}

}  // namespace

void Settings::InitStorage() {
  esp_err_t err = nvs_flash_init();
  if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
    ESP_ERROR_CHECK(nvs_flash_erase());
    err = nvs_flash_init();
  }
  if (err != ESP_OK) {
    // NVS が壊れているとき(上の 2
    // つ以外)も、起動を止めない。消去して、初期化し直す(設定は失われる)。
    ESP_LOGE(kTag, "nvs_flash_init failed: %s; erasing", esp_err_to_name(err));
    ESP_ERROR_CHECK(nvs_flash_erase());
    err = nvs_flash_init();
  }
  ESP_ERROR_CHECK(err);
}

void Settings::Load() {
  std::lock_guard<std::mutex> lock(mutex_);
  // ビルド時の既定値(sdkconfig.defaults.local)
  wifi_ssid_ = CONFIG_AGENT_WIFI_SSID;
  wifi_password_ = CONFIG_AGENT_WIFI_PASSWORD;
  server_url_ = CONFIG_AGENT_SERVER_URL;
  device_token_ = CONFIG_AGENT_DEVICE_TOKEN;
  volume_ = kDefaultVolume;

  Nvs nvs(NVS_READONLY);
  GetString(nvs, kKeyWifiSsid, &wifi_ssid_);
  GetString(nvs, kKeyWifiPass, &wifi_password_);
  GetString(nvs, kKeyServerUrl, &server_url_);
  GetString(nvs, kKeyDeviceToken, &device_token_);
  GetString(nvs, kKeyClientId, &client_id_);
  if (nvs.ok()) {
    int32_t v = 0;
    if (nvs_get_i32(nvs.handle(), kKeyVolume, &v) == ESP_OK) {
      volume_ =
          std::clamp(static_cast<int>(v), kVolumeMin, kVolumeMax);  // 壊れた値を、そのまま使わない
    }
  }
  if (client_id_.empty()) {
    client_id_ = NewUuid();
    Put(kKeyClientId, client_id_);
  }
  ESP_LOGI(kTag, "loaded: ssid=%s server=%s volume=%d client_id=%s", wifi_ssid_.c_str(),
           server_url_.c_str(), volume_, client_id_.c_str());
}

bool Settings::Put(const char* key, const std::string& value) {
  Nvs nvs(NVS_READWRITE);
  if (!nvs.ok() || nvs_set_str(nvs.handle(), key, value.c_str()) != ESP_OK) return false;
  return nvs_commit(nvs.handle()) == ESP_OK;
}

std::string Settings::wifi_ssid() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return wifi_ssid_;
}
std::string Settings::wifi_password() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return wifi_password_;
}
std::string Settings::server_url() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return server_url_;
}
std::string Settings::device_token() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return device_token_;
}
std::string Settings::client_id() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return client_id_;
}
int Settings::volume() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return volume_;
}

bool Settings::SetWifi(const std::string& ssid, const std::string& password) {
  if (!Put(kKeyWifiSsid, ssid) || !Put(kKeyWifiPass, password)) return false;
  std::lock_guard<std::mutex> lock(mutex_);
  wifi_ssid_ = ssid;
  wifi_password_ = password;
  return true;
}

bool Settings::SetServerUrl(const std::string& url) {
  if (!Put(kKeyServerUrl, url)) return false;
  std::lock_guard<std::mutex> lock(mutex_);
  server_url_ = url;
  return true;
}

bool Settings::SetDeviceToken(const std::string& token) {
  if (!Put(kKeyDeviceToken, token)) return false;
  std::lock_guard<std::mutex> lock(mutex_);
  device_token_ = token;
  return true;
}

bool Settings::SetVolume(int volume) {
  Nvs nvs(NVS_READWRITE);
  if (!nvs.ok() || nvs_set_i32(nvs.handle(), kKeyVolume, volume) != ESP_OK) return false;
  if (nvs_commit(nvs.handle()) != ESP_OK) return false;
  std::lock_guard<std::mutex> lock(mutex_);
  volume_ = volume;
  return true;
}

}  // namespace agent
