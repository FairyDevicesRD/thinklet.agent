// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// Application の判断(どのイベントで、どの状態・表示・再接続にするか)を、純粋な関数で検証する。
#include "app/session_policy.h"

#include <gtest/gtest.h>

namespace {

using agent::DeviceState;
using agent::DisconnectAction;
using agent::DisconnectReason;
using agent::EndedAction;
using agent::EndedReason;
using agent::HelloAckAction;
using agent::ServerErrorAction;
using agent::ServerState;

// ---- 切断 ----
TEST(SessionPolicyDisconnect, IdleTransportDropReconnectsFromIdle) {
  const auto d = agent::DecideOnDisconnect(DeviceState::kIdle, DisconnectReason::kTransport, false);
  EXPECT_FALSE(d.enter_session_error);
  EXPECT_EQ(d.action, DisconnectAction::kReconnectFromIdle);
}

TEST(SessionPolicyDisconnect, ConnectingFailureKeepsStateAndSchedulesRetry) {
  const auto d =
      agent::DecideOnDisconnect(DeviceState::kConnecting, DisconnectReason::kTransport, false);
  EXPECT_FALSE(d.enter_session_error);
  EXPECT_EQ(d.action, DisconnectAction::kReconnectKeepState);
}

TEST(SessionPolicyDisconnect, DropDuringConversationShowsSessionErrorAndReconnectsQuietly) {
  for (DeviceState s : {DeviceState::kConversationStarting, DeviceState::kListening,
                        DeviceState::kThinking, DeviceState::kSpeaking}) {
    const auto d = agent::DecideOnDisconnect(s, DisconnectReason::kTransport, false);
    EXPECT_TRUE(d.enter_session_error) << static_cast<int>(s);
    EXPECT_EQ(d.action, DisconnectAction::kReconnectKeepState) << static_cast<int>(s);
  }
}

TEST(SessionPolicyDisconnect, AuthFailureAndReplacementDoNotReconnect) {
  EXPECT_EQ(
      agent::DecideOnDisconnect(DeviceState::kConnecting, DisconnectReason::kAuthFailed, false)
          .action,
      DisconnectAction::kShowAuthError);
  EXPECT_EQ(
      agent::DecideOnDisconnect(DeviceState::kIdle, DisconnectReason::kReplaced, false).action,
      DisconnectAction::kShowReplacedError);
  // 会話中でも、同じ(SessionError を経て ConnectionError)
  const auto d =
      agent::DecideOnDisconnect(DeviceState::kSpeaking, DisconnectReason::kAuthFailed, false);
  EXPECT_TRUE(d.enter_session_error);
  EXPECT_EQ(d.action, DisconnectAction::kShowAuthError);
}

TEST(SessionPolicyDisconnect, FatalErrorBeforeDisconnectShowsServerError) {
  const auto d =
      agent::DecideOnDisconnect(DeviceState::kIdle, DisconnectReason::kServerClose, true);
  EXPECT_EQ(d.action, DisconnectAction::kShowServerFatalError);
}

TEST(SessionPolicyDisconnect, AuthWinsOverRememberedFatalError) {
  EXPECT_EQ(
      agent::DecideOnDisconnect(DeviceState::kIdle, DisconnectReason::kAuthFailed, true).action,
      DisconnectAction::kShowAuthError);
}

TEST(SessionPolicyDisconnect, ErrorStatesDoNotScheduleReconnect) {
  EXPECT_EQ(
      agent::DecideOnDisconnect(DeviceState::kConnectionError, DisconnectReason::kTransport, false)
          .action,
      DisconnectAction::kNone);
}

// ---- サーバーの error ----
TEST(SessionPolicyServerError, RejectionOrFatalErrorWhileStartingReturnsToIdle) {
  EXPECT_EQ(
      agent::DecideOnServerError(DeviceState::kConversationStarting, false, "live_unavailable"),
      ServerErrorAction::kStopAndIdleWithError);
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kConversationStarting, true, "bad_request"),
            ServerErrorAction::kStopAndIdleWithError);
}

TEST(SessionPolicyServerError, UnknownNonFatalErrorWhileStartingIsIgnored) {
  // protocol §3.2: 未知の code は、fatal でなければログだけ(開始待ちのタイマーは止めない)
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kConversationStarting, false, "something_new"),
            ServerErrorAction::kIgnore);
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kConversationStarting, false, "tool_timeout"),
            ServerErrorAction::kIgnore);
}

TEST(SessionPolicyServerError, BusyWhileStartingReturnsToIdleWithoutStop) {
  // protocol §3.2: busy は conversation.start の拒否。stop は送らず、Standby
  // に戻って「使用中」を知らせる
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kConversationStarting, false, "busy"),
            ServerErrorAction::kIdleWithBusyNotice);
}

TEST(SessionPolicyServerError, BusyOutsideStartingIsIgnored) {
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kIdle, false, "busy"),
            ServerErrorAction::kIgnore);
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kListening, false, "busy"),
            ServerErrorAction::kIgnore);
}

TEST(SessionPolicyServerError, LiveUnavailableDuringConversationEndsIt) {
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kListening, false, "live_unavailable"),
            ServerErrorAction::kStopAndIdleWithError);
}

TEST(SessionPolicyServerError, FatalDuringConversationIsSessionError) {
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kSpeaking, true, "internal"),
            ServerErrorAction::kSessionError);
}

TEST(SessionPolicyServerError, NonFatalOtherErrorsAreIgnoredDuringConversation) {
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kThinking, false, "tool_timeout"),
            ServerErrorAction::kIgnore);
}

TEST(SessionPolicyServerError, FatalWhileIdleIsRememberedForTheDisconnect) {
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kIdle, true, "unsupported"),
            ServerErrorAction::kRememberFatal);
  EXPECT_EQ(agent::DecideOnServerError(DeviceState::kIdle, false, "bad_request"),
            ServerErrorAction::kIgnore);
}

// ---- 会話の終了 ----
TEST(SessionPolicyEnded, ServerSideEndPlaysEndSound) {
  EXPECT_EQ(agent::DecideOnConversationEnded(DeviceState::kListening, EndedReason::kIdleTimeout),
            EndedAction::kIdleWithEndSound);
  EXPECT_EQ(agent::DecideOnConversationEnded(DeviceState::kSpeaking, EndedReason::kError),
            EndedAction::kIdleWithEndSound);
}

TEST(SessionPolicyEnded, PreemptedIsSilentWithNotice) {
  // 他のデバイスのマイクに、終了の音が入らないようにする
  EXPECT_EQ(agent::DecideOnConversationEnded(DeviceState::kSpeaking, EndedReason::kPreempted),
            EndedAction::kIdleWithPreemptNotice);
}

TEST(SessionPolicyEnded, EndedOutsideConversationIsIgnored) {
  // conversation.stop への確認応答(すでに待機に戻っている)など
  EXPECT_EQ(agent::DecideOnConversationEnded(DeviceState::kIdle, EndedReason::kClientRequest),
            EndedAction::kIgnore);
  EXPECT_EQ(agent::DecideOnConversationEnded(DeviceState::kIdle, EndedReason::kPreempted),
            EndedAction::kIgnore);
}

// ---- hello.ack ----
TEST(SessionPolicyHelloAck, ConnectingGoesIdle) {
  EXPECT_EQ(agent::DecideOnHelloAck(DeviceState::kConnecting, 24000, 60), HelloAckAction::kGoIdle);
}

TEST(SessionPolicyHelloAck, SessionErrorKeepsItsDisplay) {
  EXPECT_EQ(agent::DecideOnHelloAck(DeviceState::kSessionError, 24000, 60), HelloAckAction::kStay);
}

TEST(SessionPolicyHelloAck, UnsupportedAudioIsAnError) {
  EXPECT_EQ(agent::DecideOnHelloAck(DeviceState::kConnecting, 16000, 60),
            HelloAckAction::kUnsupportedAudio);
  EXPECT_EQ(agent::DecideOnHelloAck(DeviceState::kConnecting, 24000, 20),
            HelloAckAction::kUnsupportedAudio);
  EXPECT_EQ(agent::DecideOnHelloAck(DeviceState::kConnecting, 24000, 0),
            HelloAckAction::kGoIdle);  // frame_ms 省略
}

// ---- サーバーの state ----
TEST(SessionPolicyServerState, FollowsTheLastStateDuringConversation) {
  EXPECT_EQ(agent::NextStateFor(DeviceState::kListening, ServerState::kSpeaking),
            DeviceState::kSpeaking);
  EXPECT_EQ(agent::NextStateFor(DeviceState::kSpeaking, ServerState::kListening),
            DeviceState::kListening);
  EXPECT_EQ(agent::NextStateFor(DeviceState::kListening, ServerState::kThinking),
            DeviceState::kThinking);
}

TEST(SessionPolicyServerState, IgnoredOutsideConversationAndWhileStarting) {
  EXPECT_EQ(agent::NextStateFor(DeviceState::kIdle, ServerState::kSpeaking), DeviceState::kIdle);
  EXPECT_EQ(agent::NextStateFor(DeviceState::kConversationStarting, ServerState::kSpeaking),
            DeviceState::kConversationStarting);
  EXPECT_EQ(agent::NextStateFor(DeviceState::kSessionError, ServerState::kListening),
            DeviceState::kSessionError);
}

}  // namespace
