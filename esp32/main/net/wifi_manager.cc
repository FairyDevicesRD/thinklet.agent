// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "net/wifi_manager.h"

#include <algorithm>
#include <cstdio>
#include <cstring>

#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "nvs_flash.h"

namespace agent {
namespace {

constexpr char kTag[] = "wifi_manager";
constexpr int kConnectedBit = BIT0;

EventGroupHandle_t g_events = nullptr;

void OnWifiEvent(void*, esp_event_base_t base, int32_t id, void* data) {
  if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
    esp_wifi_connect();
  } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
    xEventGroupClearBits(g_events, kConnectedBit);
    auto* ev = static_cast<wifi_event_sta_disconnected_t*>(data);
    ESP_LOGW(kTag, "disconnected reason=%d (reconnecting)", ev->reason);
    esp_wifi_connect();
  } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
    auto* ev = static_cast<ip_event_got_ip_t*>(data);
    ESP_LOGI(kTag, "got ip " IPSTR, IP2STR(&ev->ip_info.ip));
    xEventGroupSetBits(g_events, kConnectedBit);
  }
}

}  // namespace

bool WifiManager::Start(const std::string& ssid, const std::string& password) {
  if (g_events != nullptr) return true;  // 初期化済み。切断時の再接続は、イベントハンドラが行う
  if (ssid.empty()) {
    ESP_LOGW(kTag,
             "Wi-Fi SSID is empty (set it with the serial console: set wifi <ssid> <password>)");
    return false;
  }
  ESP_ERROR_CHECK(esp_netif_init());
  ESP_ERROR_CHECK(esp_event_loop_create_default());
  esp_netif_create_default_wifi_sta();
  g_events = xEventGroupCreate();

  wifi_init_config_t init_cfg = WIFI_INIT_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(esp_wifi_init(&init_cfg));
  ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, OnWifiEvent, nullptr));
  ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, OnWifiEvent, nullptr));

  wifi_config_t cfg = {};
  // SSID は、32 バイトのときは終端を持たない(cfg はゼロ初期化済み)。32
  // バイトを使い切れるように、strlcpy は使わない。
  const size_t ssid_len = std::min(ssid.size(), sizeof(cfg.sta.ssid));
  memcpy(cfg.sta.ssid, ssid.data(), ssid_len);
  strlcpy(reinterpret_cast<char*>(cfg.sta.password), password.c_str(), sizeof(cfg.sta.password));
  ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
  ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &cfg));
  ESP_ERROR_CHECK(esp_wifi_start());
  ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));  // R23: 待機中の接続維持と tool_call の遅延のため
  return true;
}

bool WifiManager::WaitConnected(int timeout_ms) {
  if (g_events == nullptr) return false;
  const EventBits_t bits =
      xEventGroupWaitBits(g_events, kConnectedBit, pdFALSE, pdFALSE, pdMS_TO_TICKS(timeout_ms));
  return (bits & kConnectedBit) != 0;
}

bool WifiManager::connected() const {
  return g_events != nullptr && (xEventGroupGetBits(g_events) & kConnectedBit) != 0;
}

void WifiManager::SimulateOutage(int seconds) {
  if (g_events == nullptr) return;
  ESP_LOGW(kTag, "DIAG: Wi-Fi off for %d s", seconds);
  esp_wifi_stop();  // 接続は、すべて切れる
  xEventGroupClearBits(g_events, kConnectedBit);
  vTaskDelay(pdMS_TO_TICKS(seconds * 1000));
  ESP_LOGW(kTag, "DIAG: Wi-Fi on");
  esp_wifi_start();  // STA_START で、自動で接続し直す
}

int WifiManager::rssi_dbm() const {
  wifi_ap_record_t ap = {};
  return esp_wifi_sta_get_ap_info(&ap) == ESP_OK ? ap.rssi : 0;
}

std::string WifiManager::MacAddress() {
  uint8_t mac[6] = {};
  esp_read_mac(mac, ESP_MAC_WIFI_STA);
  char buf[18];
  std::snprintf(buf, sizeof(buf), "%02x:%02x:%02x:%02x:%02x:%02x", mac[0], mac[1], mac[2], mac[3],
                mac[4], mac[5]);
  return buf;
}

}  // namespace agent
