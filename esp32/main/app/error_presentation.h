// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_ERROR_PRESENTATION_H_
#define MAIN_APP_ERROR_PRESENTATION_H_

// エラー表示の文言と、短いコード。ESP-IDF に依存しない。
// 日本語の文字は、フォントの文字セットに含まれるものだけを使う。

#include <string>
#include <string_view>

#include "net/agent_protocol.h"

namespace agent {

struct ErrorInfo {
  const char* code;  // 例: "E-AUTH"
  const char* ja;
  const char* en;
};

// デバイス自身が検出するエラー(切断以外)。
enum class AppError { kWifiNotConfigured, kWifiFailed, kHelloTimeout, kUnsupportedAudio };

ErrorInfo ErrorFor(DisconnectReason reason);
ErrorInfo ErrorFor(AppError error);

// 「(文言)(コード)」の形に整える。
std::string FormatError(const ErrorInfo& info, bool japanese);

// サーバーが返した error の code(live_unavailable など)の表示。
std::string FormatServerError(std::string_view server_code, bool japanese);

}  // namespace agent

#endif  // MAIN_APP_ERROR_PRESENTATION_H_
