// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "input/button_service.h"

#include "board/atoms3r_cam_echo_base.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "input/button_detector.h"

namespace agent {
namespace {

constexpr char kTag[] = "button";

constexpr uint32_t kPollMs = 10;
constexpr uint32_t kDebounceMs = 30;
constexpr uint32_t kLongPressMs = 1000;  // AtomS3R の画面の押し込みと同じ(約 1 秒)
constexpr uint32_t kStackBytes = 4096;
constexpr uint8_t kPriority = 5;
constexpr int kPressedLevel = 0;  // 押すと GND

uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

}  // namespace

bool ButtonService::Start(Handler handler) {
  handler_ = std::move(handler);
  gpio_config_t io = {};
  io.pin_bit_mask = 1ULL << board::kButtonGpio;
  io.mode = GPIO_MODE_INPUT;
  io.pull_up_en = GPIO_PULLUP_ENABLE;
  if (gpio_config(&io) != ESP_OK) {
    ESP_LOGE(kTag, "gpio_config failed");
    return false;
  }
  return xTaskCreate(&ButtonService::TaskEntry, "button", kStackBytes, this, kPriority, nullptr) ==
         pdPASS;
}

void ButtonService::TaskEntry(void* self) { static_cast<ButtonService*>(self)->Loop(); }

void ButtonService::Loop() {
  ButtonDetector detector(kDebounceMs, kLongPressMs);
  int last_level = gpio_get_level(board::kButtonGpio);
  ESP_LOGI(kTag, "gpio%d level at start: %d (pressed=%d)", static_cast<int>(board::kButtonGpio),
           last_level, kPressedLevel);
  while (true) {
    const int level = gpio_get_level(board::kButtonGpio);
    if (level != last_level) {  // 配線の確認用(押す・離すで、値が変わるか)
      last_level = level;
      ESP_LOGI(kTag, "level %d", level);
    }
    const bool pressed = level == kPressedLevel;
    if (const auto gesture = detector.Update(pressed, NowMs())) {
      ESP_LOGI(kTag, "gesture %s", *gesture == ButtonGesture::kLong ? "long" : "single");
      if (handler_) handler_(*gesture);
    }
    vTaskDelay(pdMS_TO_TICKS(kPollMs));
  }
}

}  // namespace agent
