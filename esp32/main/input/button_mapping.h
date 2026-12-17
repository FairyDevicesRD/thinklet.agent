// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_INPUT_BUTTON_MAPPING_H_
#define MAIN_INPUT_BUTTON_MAPPING_H_

#include "app/device_state.h"

namespace agent {

// ボタンの操作(ボードごとに決める)。
enum class ButtonGesture { kSingle, kLong };

// ボタンに依存しない入力イベント。将来、ボタンが複数ある機種に対応するため。
enum class InputEvent {
  kNone,
  kStartConversation,  // 会話開始(再接続中なら、接続が済むのを待ってから)
  kInterrupt,          // エージェントの発話を中断
  kEnd,                // 会話終了
  kRetry,              // 接続を再試行
  kDismiss,            // エラー表示を閉じて Idle へ
};

InputEvent MapButton(DeviceState state, ButtonGesture gesture);

}  // namespace agent

#endif  // MAIN_INPUT_BUTTON_MAPPING_H_
