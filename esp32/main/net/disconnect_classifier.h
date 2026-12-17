// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_NET_DISCONNECT_CLASSIFIER_H_
#define MAIN_NET_DISCONNECT_CLASSIFIER_H_

#include "net/agent_protocol.h"

namespace agent {

// 切断の理由を分類する。handshake_status: HTTP のステータス(なければ 0)、close_code:
// クローズフレームの コード(なければ 0)。HTTP 401 とクローズコード 4001 は認証失敗、4009
// は置き換え(再接続しない)。
DisconnectReason ClassifyDisconnect(int handshake_status, int close_code);

}  // namespace agent

#endif  // MAIN_NET_DISCONNECT_CLASSIFIER_H_
