// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/device_state_machine.h"

namespace agent {

bool DeviceStateMachine::IsValid(DeviceState from, DeviceState to) {
  using S = DeviceState;
  switch (from) {
    case S::kStarting:
      return to == S::kWifiConfiguring || to == S::kConnecting || to == S::kFatalError;
    case S::kWifiConfiguring:
      return to == S::kConnecting || to == S::kFatalError;
    case S::kConnecting:
      return to == S::kIdle || to == S::kConnectionError;
    case S::kIdle:
      // 待機中の切断は、再接続(Connecting)へ。認証失敗・置き換え・error(fatal) 後の切断は、
      // 再接続しないので、ConnectionError。
      return to == S::kConversationStarting || to == S::kConnecting || to == S::kConnectionError;
    case S::kConversationStarting:
      // conversation.started が来た(Listening)、10秒来ない(ConnectionError)、
      // error や stop で Idle に戻る、切断(SessionError)。
      return to == S::kListening || to == S::kIdle || to == S::kConnectionError ||
             to == S::kSessionError;
    case S::kListening:
    case S::kThinking:
    case S::kSpeaking:
      // サーバーの state は、どの順序で来ても受け入れる(protocol §3.4)。会話の終了は Idle。
      return to == S::kListening || to == S::kThinking || to == S::kSpeaking || to == S::kIdle ||
             to == S::kSessionError;
    case S::kConnectionError:
      return to == S::kConnecting || to == S::kIdle;
    case S::kSessionError:
      // 再接続で、認証失敗・置き換えが分かったときは、ConnectionError。
      return to == S::kIdle || to == S::kConnecting || to == S::kConnectionError;
    case S::kFatalError:
      return false;
  }
  return false;
}

bool DeviceStateMachine::Transition(DeviceState to) {
  if (to == state_) return true;
  if (to == DeviceState::kFatalError && state_ != DeviceState::kFatalError) {
    // 起動時以外でも、設定が壊れた等で FatalError には、どの状態からも入れる。
  } else if (!IsValid(state_, to)) {
    return false;
  }
  const DeviceState from = state_;
  state_ = to;
  if (listener_) listener_(from, to);
  return true;
}

}  // namespace agent
