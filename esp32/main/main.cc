// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/application.h"
#include "esp_log.h"

namespace {
constexpr char kTag[] = "main";
}  // namespace

extern "C" void app_main(void) {
  ESP_LOGI(kTag, "thinklet.agent.esp32");
  static agent::Application app;  // 戻らない。静的に確保する(スタックを使わない)
  app.Run();
}
