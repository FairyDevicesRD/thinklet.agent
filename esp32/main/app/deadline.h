// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_DEADLINE_H_
#define MAIN_APP_DEADLINE_H_

#include <cstdint>

namespace agent {

// 締め切り(単位 ms、uint32_t)。時刻は呼び出し側が渡す。桁あふれしても、正しく比較する。
class Deadline {
 public:
  void Set(uint32_t now_ms, uint32_t after_ms) {
    at_ms_ = now_ms + after_ms;
    active_ = true;
  }
  void Cancel() { active_ = false; }
  bool active() const { return active_; }
  bool Due(uint32_t now_ms) const { return active_ && static_cast<int32_t>(now_ms - at_ms_) >= 0; }
  // 締め切りまでの残り(過ぎていれば 0)。無効なら 0。
  uint32_t RemainingMs(uint32_t now_ms) const {
    if (!active_ || Due(now_ms)) return 0;
    return at_ms_ - now_ms;
  }

 private:
  uint32_t at_ms_ = 0;
  bool active_ = false;
};

}  // namespace agent

#endif  // MAIN_APP_DEADLINE_H_
