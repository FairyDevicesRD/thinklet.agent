// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 再生待ちの効果音のキュー。上書きで失われず、同じ音の連続は、1つにまとめる。
#include "audio/effect_queue.h"

#include <gtest/gtest.h>

namespace {

using agent::Effect;
using agent::EffectQueue;

TEST(EffectQueue, StartsEmpty) {
  EffectQueue q;
  EXPECT_TRUE(q.empty());
  Effect e;
  EXPECT_FALSE(q.Pop(&e));
}

TEST(EffectQueue, FifoOrder) {
  EffectQueue q;
  q.Push(Effect::kEnd);
  q.Push(Effect::kStart);
  Effect e;
  ASSERT_TRUE(q.Pop(&e));
  EXPECT_EQ(e, Effect::kEnd);  // 先に積んだ終了の音が、開始の音に上書きされない
  ASSERT_TRUE(q.Pop(&e));
  EXPECT_EQ(e, Effect::kStart);
  EXPECT_TRUE(q.empty());
}

TEST(EffectQueue, ConsecutiveSameEffectIsCollapsed) {
  EffectQueue q;
  q.Push(Effect::kError);
  q.Push(Effect::kError);
  Effect e;
  ASSERT_TRUE(q.Pop(&e));
  EXPECT_FALSE(q.Pop(&e));
}

TEST(EffectQueue, DropsNewestWhenFull) {
  EffectQueue q;
  for (int i = 0; i < 10; ++i) q.Push(i % 2 == 0 ? Effect::kStart : Effect::kEnd);
  int n = 0;
  Effect e;
  while (q.Pop(&e)) ++n;
  EXPECT_EQ(n, static_cast<int>(EffectQueue::kCapacity));
}

}  // namespace
