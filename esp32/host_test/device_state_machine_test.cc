// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 状態機械の遷移表。
#include "app/device_state_machine.h"

#include <gtest/gtest.h>

#include <utility>
#include <vector>

namespace {

using agent::DeviceState;
using agent::DeviceStateMachine;

TEST(DeviceStateMachine, StartsInStarting) {
  DeviceStateMachine sm;
  EXPECT_EQ(sm.state(), DeviceState::kStarting);
}

TEST(DeviceStateMachine, NormalBootAndConversationFlow) {
  DeviceStateMachine sm;
  for (DeviceState next :
       {DeviceState::kConnecting, DeviceState::kIdle, DeviceState::kConversationStarting,
        DeviceState::kListening, DeviceState::kThinking, DeviceState::kSpeaking,
        DeviceState::kListening, DeviceState::kIdle}) {
    EXPECT_TRUE(sm.Transition(next)) << static_cast<int>(next);
    EXPECT_EQ(sm.state(), next);
  }
}

TEST(DeviceStateMachine, IdleCanEnterConnectionError) {
  // 待機中に、認証失敗(4009 など)や error(fatal) の後の切断を受けたとき、エラーを表示できる。
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  EXPECT_TRUE(sm.Transition(DeviceState::kConnectionError));
  EXPECT_EQ(sm.state(), DeviceState::kConnectionError);
}

TEST(DeviceStateMachine, ThinkingCanBeSkipped) {
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  sm.Transition(DeviceState::kConversationStarting);
  sm.Transition(DeviceState::kListening);
  EXPECT_TRUE(sm.Transition(DeviceState::kSpeaking));
}

TEST(DeviceStateMachine, ConversationSubstatesFollowLastServerState) {
  // サーバーの state は、どの順序で来ても受け入れる(protocol §3.4)
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  sm.Transition(DeviceState::kConversationStarting);
  sm.Transition(DeviceState::kListening);
  EXPECT_TRUE(sm.Transition(DeviceState::kSpeaking));
  EXPECT_TRUE(sm.Transition(DeviceState::kThinking));
  EXPECT_TRUE(sm.Transition(DeviceState::kListening));
}

TEST(DeviceStateMachine, RejectsInvalidTransitions) {
  DeviceStateMachine sm;
  EXPECT_FALSE(
      sm.Transition(DeviceState::kListening));  // Starting から、いきなり会話中にはならない
  EXPECT_EQ(sm.state(), DeviceState::kStarting);
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  EXPECT_FALSE(sm.Transition(DeviceState::kSpeaking));  // 会話を始めていない
  EXPECT_FALSE(sm.Transition(DeviceState::kStarting));
  EXPECT_EQ(sm.state(), DeviceState::kIdle);
}

TEST(DeviceStateMachine, SameStateIsNoOpWithoutNotification) {
  DeviceStateMachine sm;
  int notifications = 0;
  sm.SetListener([&](DeviceState, DeviceState) { ++notifications; });
  sm.Transition(DeviceState::kConnecting);
  EXPECT_EQ(notifications, 1);
  EXPECT_TRUE(sm.Transition(DeviceState::kConnecting));
  EXPECT_EQ(notifications, 1);
}

TEST(DeviceStateMachine, ListenerReceivesFromAndTo) {
  DeviceStateMachine sm;
  std::vector<std::pair<DeviceState, DeviceState>> seen;
  sm.SetListener([&](DeviceState from, DeviceState to) { seen.emplace_back(from, to); });
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  ASSERT_EQ(seen.size(), 2u);
  EXPECT_EQ(seen[1].first, DeviceState::kConnecting);
  EXPECT_EQ(seen[1].second, DeviceState::kIdle);
}

TEST(DeviceStateMachine, ConnectionErrorRecovery) {
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  EXPECT_TRUE(sm.Transition(DeviceState::kConnectionError));
  EXPECT_TRUE(sm.Transition(DeviceState::kConnecting));  // 短押しで再試行
  EXPECT_TRUE(sm.Transition(DeviceState::kConnectionError));
  EXPECT_TRUE(sm.Transition(DeviceState::kIdle));  // 長押しで Idle へ
}

TEST(DeviceStateMachine, DisconnectWhileIdleReconnects) {
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  EXPECT_TRUE(sm.Transition(DeviceState::kConnecting));  // 待機中の切断 → 再接続
  EXPECT_TRUE(sm.Transition(DeviceState::kIdle));
}

TEST(DeviceStateMachine, ConversationStartFailureReturnsToIdleOrError) {
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  sm.Transition(DeviceState::kConversationStarting);
  EXPECT_TRUE(
      sm.Transition(DeviceState::kConnectionError));  // 10秒待っても conversation.started が来ない
}

TEST(DeviceStateMachine, DisconnectDuringConversationGoesThroughSessionError) {
  for (DeviceState conv : {DeviceState::kConversationStarting, DeviceState::kListening,
                           DeviceState::kThinking, DeviceState::kSpeaking}) {
    DeviceStateMachine sm;
    sm.Transition(DeviceState::kConnecting);
    sm.Transition(DeviceState::kIdle);
    sm.Transition(DeviceState::kConversationStarting);
    if (conv != DeviceState::kConversationStarting) sm.Transition(DeviceState::kListening);
    if (conv == DeviceState::kThinking || conv == DeviceState::kSpeaking) sm.Transition(conv);
    EXPECT_FALSE(sm.Transition(DeviceState::kConnecting)) << static_cast<int>(conv);
    EXPECT_TRUE(sm.Transition(DeviceState::kSessionError)) << static_cast<int>(conv);
    EXPECT_TRUE(sm.Transition(DeviceState::kIdle));
  }
}

TEST(DeviceStateMachine, AuthFailureWhileInSessionErrorShowsConnectionError) {
  // 会話中の切断(SessionError)の後の再接続で、認証失敗・置き換えが分かったとき
  DeviceStateMachine sm;
  sm.Transition(DeviceState::kConnecting);
  sm.Transition(DeviceState::kIdle);
  sm.Transition(DeviceState::kConversationStarting);
  sm.Transition(DeviceState::kListening);
  sm.Transition(DeviceState::kSessionError);
  EXPECT_TRUE(sm.Transition(DeviceState::kConnectionError));
}

TEST(DeviceStateMachine, FatalErrorIsTerminal) {
  DeviceStateMachine sm;
  EXPECT_TRUE(sm.Transition(DeviceState::kFatalError));  // 起動時に Echo Base が見つからない
  for (DeviceState next : {DeviceState::kStarting, DeviceState::kConnecting, DeviceState::kIdle}) {
    EXPECT_FALSE(sm.Transition(next));
  }
  EXPECT_EQ(sm.state(), DeviceState::kFatalError);
}

TEST(DeviceStateMachine, WifiConfiguringPath) {
  DeviceStateMachine sm;
  EXPECT_TRUE(sm.Transition(DeviceState::kWifiConfiguring));
  EXPECT_TRUE(sm.Transition(DeviceState::kConnecting));
}

TEST(DeviceStateMachine, IsConversationHelper) {
  EXPECT_FALSE(agent::IsConversation(DeviceState::kIdle));
  EXPECT_TRUE(agent::IsConversation(DeviceState::kConversationStarting));
  EXPECT_TRUE(agent::IsConversation(DeviceState::kListening));
  EXPECT_TRUE(agent::IsConversation(DeviceState::kThinking));
  EXPECT_TRUE(agent::IsConversation(DeviceState::kSpeaking));
  EXPECT_FALSE(agent::IsConversation(DeviceState::kSessionError));
}

}  // namespace
