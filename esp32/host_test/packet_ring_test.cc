// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 固定長スロットのパケットキュー(下りの Opus パケット、上りの送信キュー)。ヒープを使わない。
#include "audio/packet_ring.h"

#include <gtest/gtest.h>

#include <cstdint>
#include <cstring>

namespace {

using Ring = agent::PacketRing<4, 8>;  // 4スロット、各 8 バイトまで

TEST(PacketRing, StartsEmpty) {
  Ring r;
  EXPECT_TRUE(r.empty());
  EXPECT_EQ(r.size(), 0u);
  uint8_t out[8];
  EXPECT_EQ(r.Pop(out, sizeof(out)), -1);
}

TEST(PacketRing, FifoOrderAndLength) {
  Ring r;
  const uint8_t a[] = {1, 2, 3};
  const uint8_t b[] = {9};
  ASSERT_TRUE(r.Push(a, 3));
  ASSERT_TRUE(r.Push(b, 1));
  EXPECT_EQ(r.size(), 2u);
  uint8_t out[8];
  ASSERT_EQ(r.Pop(out, sizeof(out)), 3);
  EXPECT_EQ(std::memcmp(out, a, 3), 0);
  ASSERT_EQ(r.Pop(out, sizeof(out)), 1);
  EXPECT_EQ(out[0], 9);
  EXPECT_TRUE(r.empty());
}

TEST(PacketRing, RejectsWhenFullWithoutOverwriting) {
  Ring r;
  const uint8_t d[] = {7};
  for (int i = 0; i < 4; ++i) ASSERT_TRUE(r.Push(d, 1));
  EXPECT_FALSE(r.Push(d, 1));
  EXPECT_EQ(r.size(), 4u);
  EXPECT_EQ(r.dropped(), 1u);
}

TEST(PacketRing, RejectsOversizedPacket) {
  Ring r;
  const uint8_t big[9] = {};
  EXPECT_FALSE(r.Push(big, 9));
  EXPECT_TRUE(r.empty());
  EXPECT_EQ(r.dropped(), 1u);
}

TEST(PacketRing, WrapsAround) {
  Ring r;
  uint8_t out[8];
  for (uint8_t round = 0; round < 10; ++round) {
    const uint8_t d[] = {round, static_cast<uint8_t>(round + 1)};
    ASSERT_TRUE(r.Push(d, 2));
    ASSERT_EQ(r.Pop(out, sizeof(out)), 2);
    EXPECT_EQ(out[0], round);
  }
}

TEST(PacketRing, ClearDiscardsEverything) {
  Ring r;
  const uint8_t d[] = {1};
  r.Push(d, 1);
  r.Push(d, 1);
  r.Clear();
  EXPECT_TRUE(r.empty());
  uint8_t out[8];
  EXPECT_EQ(r.Pop(out, sizeof(out)), -1);
  EXPECT_TRUE(r.Push(d, 1));  // 破棄の後も使える
}

TEST(PacketRing, PopIntoTooSmallBufferFailsAndKeepsPacket) {
  Ring r;
  const uint8_t d[] = {1, 2, 3, 4};
  r.Push(d, 4);
  uint8_t small[2];
  EXPECT_EQ(r.Pop(small, sizeof(small)), -1);
  EXPECT_EQ(r.size(), 1u);
}

}  // namespace
