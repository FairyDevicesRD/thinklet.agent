// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_NET_WIFI_MANAGER_H_
#define MAIN_NET_WIFI_MANAGER_H_

// Wi-Fi(2.4GHz、STA)の接続。省電力は切る(R23)。切断されたら、自動で再接続を試みる。

#include <string>

namespace agent {

class WifiManager {
 public:
  // netif、Wi-Fi を初期化して、接続を始める(NVS は、先に Settings::InitStorage()
  // で初期化しておく)。 SSID が空なら false。
  bool Start(const std::string& ssid, const std::string& password);
  // 接続して IP を得るまで待つ。
  bool WaitConnected(int timeout_ms);
  bool connected() const;
  // 診断用: Wi-Fi を seconds
  // 秒止めて、再開する(切断からの復帰を、実機で試す)。呼んだタスクは、その間ブロックする。
  static void SimulateOutage(int seconds);
  // 電波強度(dBm)。接続していなければ 0。
  int rssi_dbm() const;
  // Device-Id に使う MAC アドレス(小文字、コロン区切り)。
  static std::string MacAddress();
};

}  // namespace agent

#endif  // MAIN_NET_WIFI_MANAGER_H_
