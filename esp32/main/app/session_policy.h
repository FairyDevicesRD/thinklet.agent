// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_SESSION_POLICY_H_
#define MAIN_APP_SESSION_POLICY_H_

// Application の判断を、副作用のない関数にしたもの(host テストで検証する)。
// 「いまの状態 +
// 起きたこと」から、「次に何をするか」を返す。実際の状態の変更、表示、通信は、Application が行う。

#include <string_view>

#include "app/device_state.h"
#include "net/agent_protocol.h"
#include "net/message_codec.h"

namespace agent {

// ---- WebSocket の切断 ----
enum class DisconnectAction {
  kNone,                 // 何もしない(エラーの表示中など)
  kReconnectFromIdle,    // 待機中の切断: Connecting に戻って、再接続を予約する
  kReconnectKeepState,   // 接続中、または SessionError の表示中: 状態は変えず、再接続を予約する
  kShowAuthError,        // 認証失敗(E-AUTH)。再接続しない
  kShowReplacedError,    // 同じ ID の別の端末に置き換えられた(E-DUP)。再接続しない
  kShowServerFatalError  // error(fatal) の後の切断。表示して、再接続しない
};

struct DisconnectDecision {
  bool enter_session_error = false;  // 会話中だった: 会話を終えて、先に SessionError にする
  DisconnectAction action = DisconnectAction::kNone;
};

DisconnectDecision DecideOnDisconnect(DeviceState state, DisconnectReason reason,
                                      bool has_fatal_error);

// ---- サーバーの error ----
enum class ServerErrorAction {
  kIgnore,
  kStopAndIdleWithError,  // conversation.stop を送り、会話を終えて、Idle に戻る(エラーを表示)
  kSessionError,          // 会話を終えて、SessionError
  kIdleWithBusyNotice,    // busy: conversation.start の拒否。stop は送らず、Idle
                          // に戻り「使用中」を知らせる
  kRememberFatal          // 会話の外の fatal: 覚えておき、この後の切断で ConnectionError にする
};

ServerErrorAction DecideOnServerError(DeviceState state, bool fatal, std::string_view code);

// ---- conversation.ended ----
enum class EndedAction {
  kIgnore,                // 会話の外(すでに待機に戻っている)
  kIdleWithEndSound,      // 待機に戻り、終了の音を鳴らす
  kIdleWithPreemptNotice  // 待機に戻る。音は鳴らさず、「他のデバイスが会話を始めました」を出す
};

EndedAction DecideOnConversationEnded(DeviceState state, EndedReason reason);

// ---- hello.ack ----
enum class HelloAckAction { kGoIdle, kStay, kUnsupportedAudio };

// audio_down のサンプルレートとフレーム長(省略は 0)が、想定(24000Hz、60ms)かを確かめる。
HelloAckAction DecideOnHelloAck(DeviceState state, int sample_rate_hz, int frame_ms);

// ---- サーバーの state ----
// 会話中(開始待ちを除く)なら、その state に従う。それ以外は、いまの状態のまま。
DeviceState NextStateFor(DeviceState state, ServerState server_state);

}  // namespace agent

#endif  // MAIN_APP_SESSION_POLICY_H_
