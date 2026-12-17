// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "input/button_mapping.h"

namespace agent {

InputEvent MapButton(DeviceState state, ButtonGesture gesture) {
  const bool single = gesture == ButtonGesture::kSingle;
  switch (state) {
    case DeviceState::kIdle:
    case DeviceState::kConnecting:
      return single ? InputEvent::kStartConversation : InputEvent::kNone;
    case DeviceState::kConversationStarting:
    case DeviceState::kListening:
    case DeviceState::kThinking:
      return single ? InputEvent::kNone : InputEvent::kEnd;
    case DeviceState::kSpeaking:
      return single ? InputEvent::kInterrupt : InputEvent::kEnd;
    case DeviceState::kConnectionError:
      return single ? InputEvent::kRetry : InputEvent::kDismiss;
    case DeviceState::kSessionError:
      return InputEvent::kDismiss;
    case DeviceState::kStarting:
    case DeviceState::kWifiConfiguring:
    case DeviceState::kFatalError:
      return InputEvent::kNone;
  }
  return InputEvent::kNone;
}

}  // namespace agent
