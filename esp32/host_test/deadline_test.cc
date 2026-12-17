// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 締め切り(ms)。タイマーが桁あふれしても、正しく判定する。
#include "app/deadline.h"

#include <gtest/gtest.h>

namespace {

using agent::Deadline;

TEST(Deadline, InactiveByDefault) {
  Deadline d;
  EXPECT_FALSE(d.active());
  EXPECT_FALSE(d.Due(1000000));
}

TEST(Deadline, DueAtAndAfterTheTime) {
  Deadline d;
  d.Set(1000, 500);
  EXPECT_TRUE(d.active());
  EXPECT_FALSE(d.Due(1499));
  EXPECT_TRUE(d.Due(1500));
  EXPECT_TRUE(d.Due(9000));
}

TEST(Deadline, CancelDisables) {
  Deadline d;
  d.Set(0, 10);
  d.Cancel();
  EXPECT_FALSE(d.active());
  EXPECT_FALSE(d.Due(100));
}

TEST(Deadline, WorksAcrossTimerWraparound) {
  Deadline d;
  d.Set(0xFFFFFF00u, 500);  // 締め切りは、桁あふれして小さい値になる
  EXPECT_FALSE(d.Due(0xFFFFFF00u + 499));
  EXPECT_TRUE(d.Due(0xFFFFFF00u + 500));
}

TEST(Deadline, RemainingMs) {
  Deadline d;
  d.Set(1000, 500);
  EXPECT_EQ(d.RemainingMs(1200), 300u);
  EXPECT_EQ(d.RemainingMs(1600), 0u);
}

}  // namespace
