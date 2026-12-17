// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 切断の理由の分類。HTTP 401 とクローズコード 4001 / 4009 を、区別する。
#include "net/disconnect_classifier.h"

#include <gtest/gtest.h>

namespace {

using agent::ClassifyDisconnect;
using agent::DisconnectReason;

TEST(DisconnectClassifier, Http401IsAuthFailed) {
  EXPECT_EQ(ClassifyDisconnect(/*handshake_status=*/401, /*close_code=*/0),
            DisconnectReason::kAuthFailed);
}

TEST(DisconnectClassifier, CloseCode4001IsAuthFailed) {
  EXPECT_EQ(ClassifyDisconnect(0, 4001), DisconnectReason::kAuthFailed);
}

TEST(DisconnectClassifier, CloseCode4009IsReplaced) {
  EXPECT_EQ(ClassifyDisconnect(0, 4009), DisconnectReason::kReplaced);
}

TEST(DisconnectClassifier, OtherCloseCodesAreServerClose) {
  EXPECT_EQ(ClassifyDisconnect(0, 1000), DisconnectReason::kServerClose);
  EXPECT_EQ(ClassifyDisconnect(0, 1008), DisconnectReason::kServerClose);  // fatal error の後
}

TEST(DisconnectClassifier, NothingKnownIsTransport) {
  EXPECT_EQ(ClassifyDisconnect(0, 0), DisconnectReason::kTransport);
}

TEST(DisconnectClassifier, OtherHandshakeFailuresAreTransport) {
  EXPECT_EQ(ClassifyDisconnect(503, 0), DisconnectReason::kTransport);
}

TEST(DisconnectClassifier, AuthWinsOverCloseCode) {
  EXPECT_EQ(ClassifyDisconnect(401, 4009), DisconnectReason::kAuthFailed);
}

}  // namespace
