// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "camera/power_up_sequence.h"

#include <gtest/gtest.h>

#include <string>
#include <vector>

namespace {
using agent::PowerUpResult;
using agent::PowerUpSteps;
using agent::RunPowerUp;

constexpr uint32_t kGraceMs = 200;
constexpr uint32_t kSettleMs = 500;

// 呼ばれた順序を記録する。cancel_at: その呼び出しの後で、会話を終わらせる(例: "wait:200")。
struct Fake {
  std::vector<std::string> log;
  bool active = true;
  bool init_ok = true;
  std::string cancel_after;

  void Note(const std::string& s) {
    log.push_back(s);
    if (s == cancel_after) active = false;
  }
  PowerUpSteps Steps() {
    PowerUpSteps s;
    s.conversation_active = [this] { return active; };
    s.wait_ms = [this](uint32_t ms) { Note("wait:" + std::to_string(ms)); };
    s.power_on = [this] { Note("on"); };
    s.power_off = [this] { Note("off"); };
    s.init = [this] {
      Note("init");
      return init_ok;
    };
    s.deinit = [this] { Note("deinit"); };
    return s;
  }
  bool Did(const std::string& s) const {
    for (const auto& l : log)
      if (l == s) return true;
    return false;
  }
};

TEST(PowerUpSequence, NormalStartPowersOnInitializesAndIsReady) {
  Fake f;
  EXPECT_EQ(RunPowerUp(f.Steps(), kGraceMs, kSettleMs), PowerUpResult::kReady);
  const std::vector<std::string> want = {"wait:200", "on", "wait:500", "init"};
  EXPECT_EQ(f.log, want);
}

TEST(PowerUpSequence, BusyRightAfterStartNeverPowersOn) {
  Fake f;
  f.cancel_after = "wait:200";  // 猶予の間に、busy で会話が終わった
  EXPECT_EQ(RunPowerUp(f.Steps(), kGraceMs, kSettleMs), PowerUpResult::kSkippedBeforePower);
  EXPECT_FALSE(f.Did("on"));
  EXPECT_FALSE(f.Did("init"));
}

TEST(PowerUpSequence, EndedDuringSettleSkipsInitAndPowersOff) {
  Fake f;
  f.cancel_after = "wait:500";
  EXPECT_EQ(RunPowerUp(f.Steps(), kGraceMs, kSettleMs), PowerUpResult::kAbortedAfterPower);
  EXPECT_FALSE(f.Did("init"));
  EXPECT_EQ(f.log.back(), "off");
}

TEST(PowerUpSequence, EndedDuringInitCleansUpAndPowersOff) {
  Fake f;
  f.cancel_after = "init";
  EXPECT_EQ(RunPowerUp(f.Steps(), kGraceMs, kSettleMs), PowerUpResult::kAbortedAfterInit);
  const std::vector<std::string> tail = {"init", "deinit", "off"};
  EXPECT_EQ(std::vector<std::string>(f.log.end() - 3, f.log.end()), tail);
}

TEST(PowerUpSequence, InitFailurePowersOff) {
  Fake f;
  f.init_ok = false;
  EXPECT_EQ(RunPowerUp(f.Steps(), kGraceMs, kSettleMs), PowerUpResult::kInitFailed);
  EXPECT_EQ(f.log.back(), "off");
  EXPECT_FALSE(f.Did("deinit"));
}

TEST(PowerUpSequence, AlreadyEndedBeforeStartingDoesNothingButWait) {
  Fake f;
  f.active = false;
  EXPECT_EQ(RunPowerUp(f.Steps(), kGraceMs, kSettleMs), PowerUpResult::kSkippedBeforePower);
  EXPECT_FALSE(f.Did("on"));
}
}  // namespace
