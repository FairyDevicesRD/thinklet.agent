// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_DEVICE_STATE_H_
#define MAIN_APP_DEVICE_STATE_H_

namespace agent {

// 端末の状態。
enum class DeviceState {
  kStarting,              // 起動、Echo Base の検出、Wi-Fi 接続
  kWifiConfiguring,       // 設定が必要
  kConnecting,            // WebSocket の接続と hello(起動時、切断後の再接続時)
  kIdle,                  // 待機。WebSocket は接続したまま、マイクは停止
  kConversationStarting,  // conversation.start を送り、conversation.started を待っている
  kListening,             // マイク送信中
  kThinking,              // サーバーの state: thinking
  kSpeaking,              // サーバーの state: speaking(マイクは停止)
  kConnectionError,       // 接続に失敗した
  kSessionError,          // error(fatal) または会話中の切断
  kFatalError,            // 起動時に Echo Base が見つからない等。再起動まで復帰しない
};

// 会話中(conversation.start を送ってから、会話が終わるまで)の状態か。
constexpr bool IsConversation(DeviceState s) {
  return s == DeviceState::kConversationStarting || s == DeviceState::kListening ||
         s == DeviceState::kThinking || s == DeviceState::kSpeaking;
}

}  // namespace agent

#endif  // MAIN_APP_DEVICE_STATE_H_
