// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_RECONNECT_BACKOFF_H_
#define MAIN_APP_RECONNECT_BACKOFF_H_

#include <algorithm>
#include <cstdint>

namespace agent {

// 再接続の指数バックオフ(1s → 2s → 4s → ... 最大 10s。protocol §1)。
class ReconnectBackoff {
 public:
  static constexpr uint32_t kInitialMs = 1000;
  static constexpr uint32_t kMaxMs = 10000;

  // 次に待つ時間。呼ぶたびに、倍にする(最大 kMaxMs)。
  uint32_t NextDelayMs() {
    current_ = current_ == 0 ? kInitialMs : std::min(current_ * 2, kMaxMs);
    return current_;
  }
  // 接続できたら、最初に戻す。
  void Reset() { current_ = 0; }

 private:
  uint32_t current_ = 0;
};

}  // namespace agent

#endif  // MAIN_APP_RECONNECT_BACKOFF_H_
