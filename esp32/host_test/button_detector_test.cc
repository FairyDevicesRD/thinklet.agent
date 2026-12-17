// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 外付けボタンの検出(デバウンス、短押し、長押し)。時刻は注入するので、ハードウェアなしで検証できる。
#include "input/button_detector.h"

#include <gtest/gtest.h>

#include <optional>

namespace {

using agent::ButtonDetector;
using agent::ButtonGesture;

constexpr uint32_t kDebounceMs = 30;
constexpr uint32_t kLongMs = 1000;
constexpr uint32_t kPollMs = 10;

// 時刻を進めながら、raw の状態を渡す。最初に出たイベントを返す。
class Driver {
 public:
  Driver() : detector_(kDebounceMs, kLongMs) {}

  // duration_ms の間、raw を渡し続ける。途中で出たイベントを、events_ に貯める。
  void Hold(bool pressed, uint32_t duration_ms) {
    for (uint32_t t = 0; t < duration_ms; t += kPollMs) {
      if (auto e = detector_.Update(pressed, now_)) events_.push_back(*e);
      now_ += kPollMs;
    }
  }

  ButtonDetector detector_;
  uint32_t now_ = 1000;
  std::vector<ButtonGesture> events_;
};

TEST(ButtonDetector, ShortPressEmitsSingleOnRelease) {
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, 200);
  EXPECT_TRUE(d.events_.empty()) << "離すまで、短押しかは分からない";
  d.Hold(false, 100);
  ASSERT_EQ(d.events_.size(), 1u);
  EXPECT_EQ(d.events_[0], ButtonGesture::kSingle);
}

TEST(ButtonDetector, LongPressEmitsLongOnceWhileStillPressedAndNoSingleOnRelease) {
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, 1500);
  ASSERT_EQ(d.events_.size(), 1u) << "長押しは、押している間に 1 回だけ";
  EXPECT_EQ(d.events_[0], ButtonGesture::kLong);
  d.Hold(false, 200);
  EXPECT_EQ(d.events_.size(), 1u) << "離したときに、単押しは出さない";
}

TEST(ButtonDetector, LongPressFiresAtTheThreshold) {
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, kLongMs - kPollMs * 3);
  EXPECT_TRUE(d.events_.empty());
  d.Hold(true, kPollMs * 6);
  EXPECT_EQ(d.events_.size(), 1u);
}

TEST(ButtonDetector, ContactBounceIsIgnored) {
  // 押した直後・離した直後の、数 ms のばたつき(デバウンス時間より短い)は、1 回の押下として扱う
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, 10);
  d.Hold(false, 10);
  d.Hold(true, 10);
  d.Hold(false, 10);
  d.Hold(true, 200);
  d.Hold(false, 10);
  d.Hold(true, 10);
  d.Hold(false, 200);
  ASSERT_EQ(d.events_.size(), 1u);
  EXPECT_EQ(d.events_[0], ButtonGesture::kSingle);
}

TEST(ButtonDetector, NoiseShorterThanDebounceNeverPresses) {
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, 20);
  d.Hold(false, 300);
  EXPECT_TRUE(d.events_.empty());
}

TEST(ButtonDetector, TwoSeparatePressesEmitTwoSingles) {
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, 150);
  d.Hold(false, 150);
  d.Hold(true, 150);
  d.Hold(false, 150);
  ASSERT_EQ(d.events_.size(), 2u);
  EXPECT_EQ(d.events_[1], ButtonGesture::kSingle);
}

TEST(ButtonDetector, ButtonHeldAtStartupIsIgnoredUntilReleased) {
  // 配線の不良や、起動時から押されたままのボタンで、開始や終了を起こさない
  Driver d;
  d.Hold(true, 3000);
  EXPECT_TRUE(d.events_.empty());
  d.Hold(false, 200);
  EXPECT_TRUE(d.events_.empty()) << "離したときにも、出さない";
  d.Hold(true, 150);
  d.Hold(false, 100);
  ASSERT_EQ(d.events_.size(), 1u) << "その後は、普通に動く";
}

TEST(ButtonDetector, ShortNoiseAtStartupDoesNotSwallowTheFirstRealPress) {
  Driver d;
  d.Hold(true, 10);
  d.Hold(false, 500);
  d.Hold(true, 150);
  d.Hold(false, 100);
  ASSERT_EQ(d.events_.size(), 1u);
  EXPECT_EQ(d.events_[0], ButtonGesture::kSingle);
}

TEST(ButtonDetector, BounceAfterLongPressReleaseEmitsNothing) {
  Driver d;
  d.Hold(false, 100);
  d.Hold(true, 1200);
  d.Hold(false, 10);
  d.Hold(true, 10);
  d.Hold(false, 300);
  ASSERT_EQ(d.events_.size(), 1u);
  EXPECT_EQ(d.events_[0], ButtonGesture::kLong);
}

TEST(ButtonDetector, WorksAcrossTimerWraparound) {
  ButtonDetector det(kDebounceMs, kLongMs);
  uint32_t now = 0xFFFFFFFFu - 500;  // 約 0.5 秒後に、uint32_t が一周する
  std::optional<ButtonGesture> got;
  for (int i = 0; i < 20; ++i, now += kPollMs) det.Update(false, now);
  for (int i = 0; i < 20; ++i, now += kPollMs) {
    if (auto e = det.Update(true, now)) got = e;
  }
  for (int i = 0; i < 20; ++i, now += kPollMs) {
    if (auto e = det.Update(false, now)) got = e;
  }
  ASSERT_TRUE(got.has_value());
  EXPECT_EQ(*got, ButtonGesture::kSingle);
}

TEST(ButtonDetector, LongPressAcrossWraparound) {
  ButtonDetector det(kDebounceMs, kLongMs);
  uint32_t now = 0xFFFFFFFFu - 300;
  for (int i = 0; i < 10; ++i, now += kPollMs) det.Update(false, now);
  int longs = 0;
  for (int i = 0; i < 150; ++i, now += kPollMs) {
    if (auto e = det.Update(true, now)) longs += (*e == ButtonGesture::kLong);
  }
  EXPECT_EQ(longs, 1);
}

}  // namespace
