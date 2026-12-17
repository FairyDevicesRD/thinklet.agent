// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/connection_cue.h"

#include <gtest/gtest.h>

namespace {
using agent::ConnectionCue;
using agent::ConnectionCuePolicy;

TEST(ConnectionCue, FirstConnectionAfterBootSounds) {
  ConnectionCuePolicy p;
  EXPECT_EQ(p.OnConnected(), ConnectionCue::kConnected);
}

TEST(ConnectionCue, DisconnectSoundsOnceAndRecoverySounds) {
  ConnectionCuePolicy p;
  p.OnConnected();
  EXPECT_EQ(p.OnDisconnected(false), ConnectionCue::kDisconnected);
  EXPECT_EQ(p.OnDisconnected(false), ConnectionCue::kNone) << "再接続に失敗し続けても、鳴らさない";
  EXPECT_EQ(p.OnConnected(), ConnectionCue::kConnected);
}

TEST(ConnectionCue, FailuresBeforeFirstConnectionAreSilent) {
  ConnectionCuePolicy p;
  EXPECT_EQ(p.OnDisconnected(false), ConnectionCue::kNone);
  EXPECT_EQ(p.OnConnected(), ConnectionCue::kConnected);
}

TEST(ConnectionCue, ErrorSoundSuppressesDisconnectButRecoverySounds) {
  ConnectionCuePolicy p;
  p.OnConnected();
  EXPECT_EQ(p.OnDisconnected(true), ConnectionCue::kNone);
  EXPECT_EQ(p.OnConnected(), ConnectionCue::kConnected);
}

TEST(ConnectionCue, FlappingDoesNotAnnounceEveryCycleTwice) {
  ConnectionCuePolicy p;
  p.OnConnected();
  EXPECT_EQ(p.OnDisconnected(false), ConnectionCue::kDisconnected);
  EXPECT_EQ(p.OnConnected(), ConnectionCue::kConnected);
  EXPECT_EQ(p.OnDisconnected(false), ConnectionCue::kDisconnected);
}
}  // namespace
