// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "input/button_detector.h"

namespace agent {

std::optional<ButtonGesture> ButtonDetector::Update(bool pressed, uint32_t now_ms) {
  if (!started_) {
    started_ = true;
    raw_ = pressed;
    raw_since_ms_ = now_ms;
    stable_ = false;
    ignore_until_release_ = pressed;  // 起動時から押されている
    return std::nullopt;
  }
  if (!raw_ && !stable_ && ignore_until_release_ &&
      static_cast<uint32_t>(now_ms - raw_since_ms_) >= debounce_ms_) {
    ignore_until_release_ = false;  // 起動直後の押下は、短いノイズだった
  }
  if (pressed != raw_) {  // 変化したら、安定するまでの時間を数え直す
    raw_ = pressed;
    raw_since_ms_ = now_ms;
  }
  // デバウンス: raw が、debounce_ms の間、同じ値のままなら、採用する
  if (raw_ != stable_ && static_cast<uint32_t>(now_ms - raw_since_ms_) >= debounce_ms_) {
    stable_ = raw_;
    if (stable_) {
      pressed_at_ms_ = raw_since_ms_;  // 長押しは、押し始め(デバウンス前)から数える
      long_sent_ = false;
    } else {
      const bool was_ignored = ignore_until_release_;
      ignore_until_release_ = false;
      const bool was_long = long_sent_;
      long_sent_ = false;
      if (!was_ignored && !was_long) return ButtonGesture::kSingle;
      return std::nullopt;
    }
  }
  if (stable_ && !ignore_until_release_ && !long_sent_ &&
      static_cast<uint32_t>(now_ms - pressed_at_ms_) >= long_press_ms_) {
    long_sent_ = true;
    return ButtonGesture::kLong;
  }
  return std::nullopt;
}

}  // namespace agent
