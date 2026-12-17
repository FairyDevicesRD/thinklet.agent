// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 効果音。短い音を、コードから合成する(データを持たない)。
#include "audio/effect_tones.h"

#include <gtest/gtest.h>

#include <cstdlib>
#include <vector>

namespace {

using agent::Effect;
using agent::EffectLengthSamples;
using agent::RenderEffect;

std::vector<int16_t> RenderAll(Effect e) {
  std::vector<int16_t> pcm(EffectLengthSamples(e));
  EXPECT_EQ(RenderEffect(e, 0, pcm.data(), pcm.size()), pcm.size());
  return pcm;
}

TEST(EffectTones, LengthIsSumOfSegmentsAt24kHz) {
  // 開始: 80ms + 無音 30ms + 100ms = 210ms
  EXPECT_EQ(EffectLengthSamples(Effect::kStart), 210u * 24);
  EXPECT_GT(EffectLengthSamples(Effect::kEnd), 0u);
  EXPECT_GT(EffectLengthSamples(Effect::kError), 0u);
  // 使用中: 587Hz の短い 2 連(70ms + 無音 50ms + 70ms)
  EXPECT_EQ(EffectLengthSamples(Effect::kBusy), 190u * 24);
  // 接続・切断: 60ms の音 3 つ + 無音 20ms を 2 つ = 220ms
  EXPECT_EQ(EffectLengthSamples(Effect::kConnected), 220u * 24);
  EXPECT_EQ(EffectLengthSamples(Effect::kDisconnected), 220u * 24);
  EXPECT_EQ(EffectLengthSamples(Effect::kShutter), 90u * 24);
}

TEST(EffectTones, AmplitudeIsBounded) {
  for (Effect e : {Effect::kStart, Effect::kEnd, Effect::kError, Effect::kBusy, Effect::kConnected,
                   Effect::kDisconnected, Effect::kShutter}) {
    int peak = 0;
    for (int16_t s : RenderAll(e)) peak = std::max(peak, std::abs(static_cast<int>(s)));
    EXPECT_GT(peak, 1000) << "audible";
    EXPECT_LE(peak, agent::kEffectAmplitude);
  }
}

TEST(EffectTones, StartsAndEndsSilentToAvoidClicks) {
  for (Effect e : {Effect::kStart, Effect::kEnd, Effect::kError, Effect::kBusy, Effect::kConnected,
                   Effect::kDisconnected, Effect::kShutter}) {
    const auto pcm = RenderAll(e);
    EXPECT_EQ(pcm.front(), 0);
    EXPECT_LT(std::abs(static_cast<int>(pcm.back())), 200);
  }
}

TEST(EffectTones, GapBetweenTonesIsSilent) {
  const auto pcm = RenderAll(Effect::kStart);
  // 80ms 〜 110ms は無音
  for (size_t i = 80 * 24 + 1; i < 110 * 24 - 1; ++i) ASSERT_EQ(pcm[i], 0) << i;
}

TEST(EffectTones, RenderingInChunksEqualsRenderingAtOnce) {
  const auto whole = RenderAll(Effect::kEnd);
  std::vector<int16_t> chunked;
  constexpr size_t kChunk = 1440;
  for (size_t off = 0; off < whole.size(); off += kChunk) {
    std::vector<int16_t> buf(kChunk, 77);
    const size_t n = RenderEffect(Effect::kEnd, off, buf.data(), kChunk);
    chunked.insert(chunked.end(), buf.begin(), buf.begin() + n);
    for (size_t i = n; i < kChunk; ++i) EXPECT_EQ(buf[i], 0) << "tail is zero-filled";
  }
  EXPECT_EQ(chunked, whole);
}

TEST(EffectTones, OffsetPastTheEndReturnsZero) {
  int16_t buf[4] = {1, 2, 3, 4};
  EXPECT_EQ(RenderEffect(Effect::kStart, EffectLengthSamples(Effect::kStart), buf, 4), 0u);
  EXPECT_EQ(buf[0], 0);
}

}  // namespace
