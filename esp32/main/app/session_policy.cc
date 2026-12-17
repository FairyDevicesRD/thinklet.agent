// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/session_policy.h"

#include "audio/audio_constants.h"

namespace agent {

DisconnectDecision DecideOnDisconnect(DeviceState state, DisconnectReason reason,
                                      bool has_fatal_error) {
  DisconnectDecision d;
  d.enter_session_error = IsConversation(state);
  // 会話中なら、先に SessionError になるものとして、その後の状態で判断する
  const DeviceState after = d.enter_session_error ? DeviceState::kSessionError : state;

  switch (reason) {
    case DisconnectReason::kAuthFailed:
      d.action = DisconnectAction::kShowAuthError;
      return d;
    case DisconnectReason::kReplaced:
      d.action = DisconnectAction::kShowReplacedError;
      return d;
    case DisconnectReason::kTransport:
    case DisconnectReason::kServerClose:
      break;
  }
  if (has_fatal_error) {
    d.action = DisconnectAction::kShowServerFatalError;
  } else if (after == DeviceState::kIdle) {
    d.action = DisconnectAction::kReconnectFromIdle;
  } else if (after == DeviceState::kConnecting || after == DeviceState::kSessionError) {
    d.action = DisconnectAction::kReconnectKeepState;
  }
  return d;
}

ServerErrorAction DecideOnServerError(DeviceState state, bool fatal, std::string_view code) {
  // busy は conversation.start の拒否(protocol §3.2)。started も ended も来ない。接続は維持される。
  if (code == "busy") {
    return state == DeviceState::kConversationStarting ? ServerErrorAction::kIdleWithBusyNotice
                                                       : ServerErrorAction::kIgnore;
  }
  if (state == DeviceState::kConversationStarting) {
    // 開始の拒否(live_unavailable)と fatal だけが、開始の失敗。未知の code などは、ログだけで
    // 開始待ちを続ける(protocol §3.2)。
    return (fatal || code == "live_unavailable") ? ServerErrorAction::kStopAndIdleWithError
                                                 : ServerErrorAction::kIgnore;
  }
  if (IsConversation(state)) {
    if (fatal) return ServerErrorAction::kSessionError;
    if (code == "live_unavailable")
      return ServerErrorAction::kStopAndIdleWithError;  // protocol §3.2
    return ServerErrorAction::kIgnore;
  }
  return fatal ? ServerErrorAction::kRememberFatal : ServerErrorAction::kIgnore;
}

EndedAction DecideOnConversationEnded(DeviceState state, EndedReason reason) {
  if (!IsConversation(state)) return EndedAction::kIgnore;
  return reason == EndedReason::kPreempted ? EndedAction::kIdleWithPreemptNotice
                                           : EndedAction::kIdleWithEndSound;
}

HelloAckAction DecideOnHelloAck(DeviceState state, int sample_rate_hz, int frame_ms) {
  if (sample_rate_hz != kAudioSampleRateHz || (frame_ms != 0 && frame_ms != kOpusFrameMs)) {
    return HelloAckAction::kUnsupportedAudio;
  }
  return state == DeviceState::kConnecting ? HelloAckAction::kGoIdle : HelloAckAction::kStay;
}

DeviceState NextStateFor(DeviceState state, ServerState server_state) {
  if (!IsConversation(state) || state == DeviceState::kConversationStarting) return state;
  switch (server_state) {
    case ServerState::kListening:
      return DeviceState::kListening;
    case ServerState::kThinking:
      return DeviceState::kThinking;
    case ServerState::kSpeaking:
      return DeviceState::kSpeaking;
  }
  return state;
}

}  // namespace agent
