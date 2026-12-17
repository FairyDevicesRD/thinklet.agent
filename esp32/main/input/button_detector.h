// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_INPUT_BUTTON_DETECTOR_H_
#define MAIN_INPUT_BUTTON_DETECTOR_H_

// 外付けボタン(HY2.0 ポート)の、デバウンスと、短押し・長押しの判定。
// 時刻と raw の状態は呼び出し側が渡す(単位 ms、uint32_t。桁あふれしても正しく比較する)ので、
// ハードウェアなしで、host テストで検証できる。出力は ButtonGesture で、IMU など別の入力も
// 同じイベントを出せば、会話の状態機械は、入力の種類を知らずに済む(input/button_mapping.h)。
//   - 単押し: 押して離したとき(離した時点で出る)
//   - 長押し: 押し続けて、閾値に達したとき(押している間に 1 回。離しても単押しは出ない)
//   - 起動時に、すでに押されているボタンは、いったん離されるまで無視する

#include <cstdint>
#include <optional>

#include "input/button_mapping.h"

namespace agent {

class ButtonDetector {
 public:
  ButtonDetector(uint32_t debounce_ms, uint32_t long_press_ms)
      : debounce_ms_(debounce_ms), long_press_ms_(long_press_ms) {}

  // 一定間隔(例: 10ms)で呼ぶ。pressed: ボタンが押されているか(論理。電気的な向きは呼び出し側)。
  std::optional<ButtonGesture> Update(bool pressed, uint32_t now_ms);

 private:
  uint32_t debounce_ms_;
  uint32_t long_press_ms_;
  bool started_ = false;
  bool raw_ = false;           // 直近の raw
  uint32_t raw_since_ms_ = 0;  // raw が、いまの値になった時刻
  bool stable_ = false;        // デバウンスを通した状態
  bool ignore_until_release_ = false;
  uint32_t pressed_at_ms_ = 0;  // stable_ が true になった時刻
  bool long_sent_ = false;
};

}  // namespace agent

#endif  // MAIN_INPUT_BUTTON_DETECTOR_H_
