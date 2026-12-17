// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "net/disconnect_classifier.h"

namespace agent {
namespace {
constexpr int kHttpUnauthorized = 401;
constexpr int kCloseCodeAuthFailed = 4001;
constexpr int kCloseCodeReplaced = 4009;
}  // namespace

DisconnectReason ClassifyDisconnect(int handshake_status, int close_code) {
  if (handshake_status == kHttpUnauthorized || close_code == kCloseCodeAuthFailed) {
    return DisconnectReason::kAuthFailed;
  }
  if (close_code == kCloseCodeReplaced) return DisconnectReason::kReplaced;
  if (close_code != 0) return DisconnectReason::kServerClose;
  return DisconnectReason::kTransport;
}

}  // namespace agent
