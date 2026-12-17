// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_DEVICE_STATE_MACHINE_H_
#define MAIN_APP_DEVICE_STATE_MACHINE_H_

#include <functional>

#include "app/device_state.h"

namespace agent {

// 遷移表を持ち、不正な遷移を拒否する。状態の変化は、リスナーで通知する。
// スレッドセーフではない。main(イベントループ)のタスクだけから呼ぶ。
class DeviceStateMachine {
 public:
  using Listener = std::function<void(DeviceState from, DeviceState to)>;

  DeviceState state() const { return state_; }
  void SetListener(Listener listener) { listener_ = std::move(listener); }

  // 遷移できれば true。同じ状態への遷移は、何もせず true(通知しない)。不正なら
  // false(状態は変えない)。
  bool Transition(DeviceState to);

  static bool IsValid(DeviceState from, DeviceState to);

 private:
  DeviceState state_ = DeviceState::kStarting;
  Listener listener_;
};

}  // namespace agent

#endif  // MAIN_APP_DEVICE_STATE_MACHINE_H_
