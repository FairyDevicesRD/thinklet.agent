// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_INPUT_BUTTON_SERVICE_H_
#define MAIN_INPUT_BUTTON_SERVICE_H_

// 外付けボタン(HY2.0 ポートの GPIO2。Grove 形式のボタン)を、一定間隔で読むタスク。
// 判定は ButtonDetector(host テスト済み)。出たイベントは、コールバックで Application へ渡す。
// ボタンは、押すと GND に落ちる(内蔵のプルアップを使う。アクティブ Low)。

#include <functional>

#include "input/button_mapping.h"

namespace agent {

class ButtonService {
 public:
  using Handler = std::function<void(ButtonGesture)>;

  // タスクを起動する。ボタンがつながっていなくても、プルアップで「押されていない」になるだけで、
  // 何も起きない。handler は、このタスクから呼ばれる(重い処理はせず、イベントで渡すこと)。
  bool Start(Handler handler);

 private:
  static void TaskEntry(void* self);
  void Loop();

  Handler handler_;
};

}  // namespace agent

#endif  // MAIN_INPUT_BUTTON_SERVICE_H_
