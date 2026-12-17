// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 半二重(protocol/01-protocol.md §3.3)のマイクの開閉。
#include "app/half_duplex_gate.h"

#include <gtest/gtest.h>

namespace {

using agent::HalfDuplexGate;
using agent::ServerState;

constexpr uint32_t kGuardMs = 200;

class HalfDuplexGateTest : public ::testing::Test {
 protected:
  HalfDuplexGate gate_{kGuardMs};
};

TEST_F(HalfDuplexGateTest, ClosedBeforeConversationStarted) { EXPECT_FALSE(gate_.MicOpen(0)); }

TEST_F(HalfDuplexGateTest, OpenWhenConversationStarts) {
  gate_.OnConversationStarted(1000);
  EXPECT_TRUE(gate_.MicOpen(1000));
}

TEST_F(HalfDuplexGateTest, ThinkingKeepsMicOpen) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kThinking, 100);
  EXPECT_TRUE(gate_.MicOpen(100));
}

TEST_F(HalfDuplexGateTest, SpeakingClosesMic) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  EXPECT_FALSE(gate_.MicOpen(100));
}

TEST_F(HalfDuplexGateTest, ListeningAloneDoesNotReopenWhilePlaybackQueued) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  gate_.OnDownlinkAudio(110);
  gate_.OnServerState(ServerState::kListening, 500);
  EXPECT_FALSE(gate_.MicOpen(10000));  // 再生キューが空にならない限り、開かない
}

TEST_F(HalfDuplexGateTest, QueueEmptyAloneDoesNotReopen) {
  // 再生キューが一瞬空になっても、listening を受けるまで開かない(発話の途中のエコーを防ぐ)
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  gate_.OnDownlinkAudio(110);
  gate_.OnPlaybackQueueEmpty(true, 300);
  EXPECT_FALSE(gate_.MicOpen(10000));
}

TEST_F(HalfDuplexGateTest, ReopensAfterListeningQueueEmptyAndGuard) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  gate_.OnDownlinkAudio(110);
  gate_.OnPlaybackQueueEmpty(false, 110);
  gate_.OnServerState(ServerState::kListening, 900);
  gate_.OnPlaybackQueueEmpty(true, 1000);
  EXPECT_FALSE(gate_.MicOpen(1000));
  EXPECT_FALSE(gate_.MicOpen(1000 + kGuardMs - 1));
  EXPECT_TRUE(gate_.MicOpen(1000 + kGuardMs));
}

TEST_F(HalfDuplexGateTest, GuardIsMeasuredFromQueueEmptyEvenIfListeningArrivesLater) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  gate_.OnDownlinkAudio(110);
  gate_.OnPlaybackQueueEmpty(true, 1000);
  gate_.OnServerState(ServerState::kListening, 1500);
  EXPECT_TRUE(gate_.MicOpen(1500));  // 空になってから 500ms 経っている
}

TEST_F(HalfDuplexGateTest, InterruptFlowReopensAfterFlushAndListening) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  gate_.OnDownlinkAudio(110);
  // 割り込み: 再生キューを破棄 → 空。サーバーは listening を返す。
  gate_.OnPlaybackQueueEmpty(true, 2000);
  gate_.OnServerState(ServerState::kListening, 2050);
  EXPECT_FALSE(gate_.MicOpen(2100));
  EXPECT_TRUE(gate_.MicOpen(2000 + kGuardMs));
}

TEST_F(HalfDuplexGateTest, DownlinkAudioAfterListeningMutesAgain) {
  gate_.OnConversationStarted(0);
  gate_.OnServerState(ServerState::kSpeaking, 100);
  gate_.OnDownlinkAudio(110);
  gate_.OnPlaybackQueueEmpty(true, 200);
  gate_.OnServerState(ServerState::kListening, 300);
  ASSERT_TRUE(gate_.MicOpen(1000));
  gate_.OnDownlinkAudio(1100);  // 次のターンの音声(state: speaking より先に届いても、閉じる)
  EXPECT_FALSE(gate_.MicOpen(1100));
}

TEST_F(HalfDuplexGateTest, StartEffectStillPlayingKeepsMicClosedUntilItEndsPlusGuard) {
  // 開始の効果音を、マイクが拾わないようにする
  gate_.OnConversationStarted(1000, /*playback_active=*/true);
  EXPECT_FALSE(gate_.MicOpen(1100));
  gate_.OnPlaybackQueueEmpty(true, 1200);  // 効果音が出終わった
  EXPECT_FALSE(gate_.MicOpen(1200 + kGuardMs - 1));
  EXPECT_TRUE(gate_.MicOpen(1200 + kGuardMs));
}

TEST_F(HalfDuplexGateTest, StartEffectThenAgentSpeechKeepsMicClosedThroughListening) {
  // 開始の効果音の再生中に started を受け、すぐに speaking と音声が続く(挨拶など)
  gate_.OnConversationStarted(1000, /*playback_active=*/true);
  gate_.OnServerState(ServerState::kSpeaking, 1010);
  gate_.OnDownlinkAudio(1020);
  gate_.OnPlaybackQueueEmpty(true, 1100);  // 効果音が出終わった(音声は、まだキューにある扱いのまま)
  gate_.OnPlaybackQueueEmpty(false, 1101);
  gate_.OnServerState(ServerState::kListening, 2000);
  EXPECT_FALSE(gate_.MicOpen(2000));  // キューが空になるまで開かない
  gate_.OnPlaybackQueueEmpty(true, 2500);
  EXPECT_TRUE(gate_.MicOpen(2500 + kGuardMs));
}

TEST_F(HalfDuplexGateTest, StartWithoutPlaybackOpensImmediately) {
  gate_.OnConversationStarted(1000, /*playback_active=*/false);
  EXPECT_TRUE(gate_.MicOpen(1000));
}

TEST_F(HalfDuplexGateTest, ClosedAfterConversationEnded) {
  gate_.OnConversationStarted(0);
  gate_.OnConversationEnded();
  EXPECT_FALSE(gate_.MicOpen(5000));
}

TEST_F(HalfDuplexGateTest, HandlesTimerWraparound) {
  constexpr uint32_t kNearWrap = 0xFFFFFF00u;
  gate_.OnConversationStarted(kNearWrap);
  gate_.OnServerState(ServerState::kSpeaking, kNearWrap + 10);
  gate_.OnDownlinkAudio(kNearWrap + 20);
  gate_.OnServerState(ServerState::kListening, kNearWrap + 30);
  gate_.OnPlaybackQueueEmpty(true, kNearWrap + 100);
  EXPECT_FALSE(gate_.MicOpen(kNearWrap + 100 + kGuardMs - 1));
  EXPECT_TRUE(gate_.MicOpen(kNearWrap + 100 +
                            kGuardMs));  // 0xFFFFFF00 + 300 は、桁あふれして小さい値になる
}

}  // namespace
