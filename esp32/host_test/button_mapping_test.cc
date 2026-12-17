// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// ボタンの操作の割り当て。状態と操作(単押し・長押し)から、入力イベントを決める。
#include "input/button_mapping.h"

#include <gtest/gtest.h>

namespace {

using agent::ButtonGesture;
using agent::DeviceState;
using agent::InputEvent;
using agent::MapButton;

TEST(ButtonMapping, SingleInIdleStartsConversation) {
  EXPECT_EQ(MapButton(DeviceState::kIdle, ButtonGesture::kSingle), InputEvent::kStartConversation);
}

TEST(ButtonMapping, LongInIdleDoesNothing) {
  EXPECT_EQ(MapButton(DeviceState::kIdle, ButtonGesture::kLong), InputEvent::kNone);
}

TEST(ButtonMapping, SingleWhileReconnectingQueuesStart) {
  // 再接続中の単押しは、接続が済むのを待ってから会話を始める(Idle での単押しと同じ動作)
  EXPECT_EQ(MapButton(DeviceState::kConnecting, ButtonGesture::kSingle),
            InputEvent::kStartConversation);
}

TEST(ButtonMapping, SingleWhileListeningOrThinkingDoesNothing) {
  for (DeviceState s :
       {DeviceState::kListening, DeviceState::kThinking, DeviceState::kConversationStarting}) {
    EXPECT_EQ(MapButton(s, ButtonGesture::kSingle), InputEvent::kNone) << static_cast<int>(s);
  }
}

TEST(ButtonMapping, SingleWhileSpeakingInterrupts) {
  EXPECT_EQ(MapButton(DeviceState::kSpeaking, ButtonGesture::kSingle), InputEvent::kInterrupt);
}

TEST(ButtonMapping, LongDuringConversationEnds) {
  for (DeviceState s : {DeviceState::kConversationStarting, DeviceState::kListening,
                        DeviceState::kThinking, DeviceState::kSpeaking}) {
    EXPECT_EQ(MapButton(s, ButtonGesture::kLong), InputEvent::kEnd) << static_cast<int>(s);
  }
}

TEST(ButtonMapping, SingleInConnectionErrorRetries) {
  EXPECT_EQ(MapButton(DeviceState::kConnectionError, ButtonGesture::kSingle), InputEvent::kRetry);
}

TEST(ButtonMapping, SingleInSessionErrorDismisses) {
  EXPECT_EQ(MapButton(DeviceState::kSessionError, ButtonGesture::kSingle), InputEvent::kDismiss);
}

TEST(ButtonMapping, LongInErrorDismisses) {
  EXPECT_EQ(MapButton(DeviceState::kConnectionError, ButtonGesture::kLong), InputEvent::kDismiss);
  EXPECT_EQ(MapButton(DeviceState::kSessionError, ButtonGesture::kLong), InputEvent::kDismiss);
}

TEST(ButtonMapping, FatalErrorAndStartingIgnoreButtons) {
  for (ButtonGesture g : {ButtonGesture::kSingle, ButtonGesture::kLong}) {
    EXPECT_EQ(MapButton(DeviceState::kFatalError, g), InputEvent::kNone);
    EXPECT_EQ(MapButton(DeviceState::kStarting, g), InputEvent::kNone);
  }
}

}  // namespace
