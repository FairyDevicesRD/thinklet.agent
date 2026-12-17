// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/error_presentation.h"

namespace agent {

ErrorInfo ErrorFor(DisconnectReason reason) {
  switch (reason) {
    case DisconnectReason::kAuthFailed:
      return {"E-AUTH", "認証に失敗しました", "Auth failed"};
    case DisconnectReason::kReplaced:
      // 同じ MAC アドレスの端末が、複数ないか確認させる
      return {"E-DUP", "別の端末が同じIDで接続しました", "Replaced by another device"};
    case DisconnectReason::kTransport:
      return {"E-NET", "サーバーに接続できません", "Cannot reach server"};
    case DisconnectReason::kServerClose:
      return {"E-SRV", "サーバーが接続を閉じました", "Server closed connection"};
  }
  return {"E-NET", "サーバーに接続できません", "Cannot reach server"};
}

ErrorInfo ErrorFor(AppError error) {
  switch (error) {
    case AppError::kWifiNotConfigured:
      return {"E-CFG", "Wi-Fiの設定が必要です", "Wi-Fi not configured"};
    case AppError::kWifiFailed:
      return {"E-WIFI", "Wi-Fiに接続できません", "Wi-Fi connection failed"};
    case AppError::kHelloTimeout:
      return {"E-HELLO", "サーバーが応答しません", "Server not responding"};
    case AppError::kUnsupportedAudio:
      return {"E-AUDIO", "音声の形式に対応していません", "Unsupported audio format"};
  }
  return {"E-CFG", "設定が必要です", "Setup needed"};
}

std::string FormatError(const ErrorInfo& info, bool japanese) {
  return std::string(japanese ? info.ja : info.en) + (japanese ? "(" : " (") + info.code + ")";
}

std::string FormatServerError(std::string_view server_code, bool japanese) {
  return std::string(japanese ? "サーバーのエラー: " : "Server error: ") +
         std::string(server_code) + (japanese ? "(" : " (") + "E-SRV)";
}

}  // namespace agent
