// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 映像(カメラ)の送出の規則(protocol §2、§3.2、§5.3、§7)。
#include "app/video_gate.h"

#include <gtest/gtest.h>

namespace {

using agent::ChooseFrameSize;
using agent::FrameIntervalMs;
using agent::FrameSize;
using agent::VideoGate;

TEST(VideoGate, StartsOff) {
  VideoGate g;
  EXPECT_FALSE(g.WantCameraOn());
  EXPECT_FALSE(g.StreamAllowed());
  EXPECT_FALSE(g.SnapshotAllowed());
}

TEST(VideoGate, StartingAConversationPowersTheCameraButSendsNothingYet) {
  // conversation.start を送ったら、カメラの電源を入れる(started までの間に準備を済ませる)。
  VideoGate g;
  g.OnConversationStart();
  EXPECT_TRUE(g.WantCameraOn());
  g.OnCameraReady(true);
  EXPECT_FALSE(g.StreamAllowed()) << "conversation.started の前は、0x03 を送らない";
  EXPECT_FALSE(g.SnapshotAllowed());
}

TEST(VideoGate, StreamsOnlyAfterStartedAndWhenTheCameraIsReady) {
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  EXPECT_FALSE(g.StreamAllowed()) << "カメラの準備が、まだ";
  g.OnCameraReady(true);
  EXPECT_TRUE(g.StreamAllowed());
  EXPECT_TRUE(g.SnapshotAllowed());
}

// ---- 単発の撮影(take_photo。会話の外でも、他のデバイスから撮れる) ----

TEST(VideoGate, PhotoRequestPowersTheCameraWithoutAConversation) {
  VideoGate g;
  EXPECT_TRUE(g.OnPhotoRequested());
  EXPECT_TRUE(g.WantCameraOn());
  EXPECT_FALSE(g.PhotoAllowed()) << "カメラの準備が、まだ";
  g.OnCameraReady(true);
  EXPECT_TRUE(g.PhotoAllowed());
  EXPECT_FALSE(g.StreamAllowed()) << "写真のために、ストリームは流さない";
  EXPECT_FALSE(g.SnapshotAllowed()) << "take_snapshot は、会話中だけ";
}

TEST(VideoGate, PhotoDoneTurnsTheCameraOffWhenNoConversation) {
  VideoGate g;
  g.OnPhotoRequested();
  g.OnCameraReady(true);
  g.OnPhotoDone();
  EXPECT_FALSE(g.WantCameraOn());
  EXPECT_FALSE(g.PhotoAllowed());
}

TEST(VideoGate, SecondPhotoWhilePendingIsRejected) {
  VideoGate g;
  EXPECT_TRUE(g.OnPhotoRequested());
  EXPECT_FALSE(g.OnPhotoRequested()) << "camera busy";
  g.OnPhotoDone();
  EXPECT_TRUE(g.OnPhotoRequested()) << "終わった後は、また受け付ける";
}

TEST(VideoGate, PhotoRequestResetsThePowerAttempt) {
  // 会話を 1 回した後の待機中の撮影で、電源が入らず期限切れになる不具合の再発防止
  VideoGate g;
  g.OnConversationStart();
  EXPECT_TRUE(g.ShouldPowerOn(/*powered=*/false));
  g.OnPowerAttempted();
  EXPECT_FALSE(g.ShouldPowerOn(false)) << "同じ会話の中では、失敗しても繰り返さない";
  g.OnCameraReady(false);
  g.OnConversationEnded();
  EXPECT_FALSE(g.ShouldPowerOn(false));
  EXPECT_TRUE(g.OnPhotoRequested());
  EXPECT_TRUE(g.ShouldPowerOn(false)) << "撮影の要求で、試みを戻す";
}

TEST(VideoGate, PowerFailureLeavesPhotoNotAllowedAndDoneClearsIt) {
  VideoGate g;
  g.OnPhotoRequested();
  g.OnPowerAttempted();
  g.OnCameraReady(false);
  EXPECT_FALSE(g.ShouldPowerOn(false));
  EXPECT_FALSE(g.PhotoAllowed());
  g.OnPhotoDone();
  EXPECT_FALSE(g.WantCameraOn());
}

TEST(VideoGate, ShouldNotPowerOnWhenAlreadyPoweredOrNotWanted) {
  VideoGate g;
  EXPECT_FALSE(g.ShouldPowerOn(false));
  g.OnPhotoRequested();
  EXPECT_FALSE(g.ShouldPowerOn(/*powered=*/true));
}

TEST(VideoGate, ConversationStartsDuringAPhotoKeepsThePhotoAndSharesTheCamera) {
  VideoGate g;
  g.OnPhotoRequested();
  g.OnCameraReady(true);
  g.OnConversationStart();
  g.OnConversationStarted();
  EXPECT_TRUE(g.PhotoAllowed());
  EXPECT_TRUE(g.StreamAllowed());
  g.OnPhotoDone();
  EXPECT_TRUE(g.WantCameraOn()) << "会話が続くので、電源は残す";
  EXPECT_TRUE(g.StreamAllowed());
}

TEST(VideoGate, ConversationEndsDuringAPhotoDoesNotDropThePhoto) {
  // 写真は、呼び出し元(他のデバイス)のためのもの。宛先の会話の終わりでは捨てない
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  g.OnCameraReady(true);
  ASSERT_TRUE(g.OnPhotoRequested());
  g.OnConversationEnded();
  EXPECT_TRUE(g.PhotoAllowed());
  EXPECT_TRUE(g.WantCameraOn()) << "撮影が終わるまで、電源は残す";
  EXPECT_FALSE(g.StreamAllowed());
  g.OnPhotoDone();
  EXPECT_FALSE(g.WantCameraOn());
}

TEST(VideoGate, PhotoDuringConversationSharesTheRunningCamera) {
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  g.OnCameraReady(true);
  ASSERT_TRUE(g.OnPhotoRequested());
  EXPECT_TRUE(g.PhotoAllowed()) << "動いているカメラを共用する";
  EXPECT_FALSE(g.ShouldPowerOn(/*powered=*/true));
}

TEST(VideoGate, PhotoPendingWhenConversationStartsResetsThePowerAttempt) {
  VideoGate g;
  g.OnPhotoRequested();
  g.OnPowerAttempted();
  g.OnConversationStart();
  EXPECT_TRUE(g.ShouldPowerOn(false));
}

TEST(VideoGate, PhotoRequestRetriesAfterAConversationPowerFailure) {
  VideoGate g;
  g.OnConversationStart();
  g.OnPowerAttempted();
  g.OnCameraReady(false);
  EXPECT_FALSE(g.ShouldPowerOn(false));
  g.OnPhotoRequested();
  EXPECT_TRUE(g.ShouldPowerOn(false));
}

TEST(VideoGate, DisconnectKeepsTheConversationState) {
  // 会話の終わりは、別の経路(OnConversationEnded)。切断は、写真の保留だけを捨てる
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  g.OnCameraReady(true);
  g.OnPhotoRequested();
  g.OnDisconnected();
  EXPECT_TRUE(g.WantCameraOn());
  EXPECT_TRUE(g.StreamAllowed());
  EXPECT_FALSE(g.PhotoAllowed());
  EXPECT_FALSE(g.PhotoPending());
}

TEST(VideoGate, DisconnectDropsThePendingPhoto) {
  VideoGate g;
  g.OnPhotoRequested();
  g.OnCameraReady(true);
  g.OnDisconnected();
  EXPECT_FALSE(g.PhotoAllowed());
  EXPECT_FALSE(g.WantCameraOn());
  EXPECT_TRUE(g.OnPhotoRequested()) << "切断の後に、保留が残らない";
}

TEST(VideoGate, EndingTheConversationStopsEverything) {
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  g.OnCameraReady(true);
  g.OnConversationEnded();
  EXPECT_FALSE(g.WantCameraOn()) << "Standby ではカメラを止める";
  EXPECT_FALSE(g.StreamAllowed());
  EXPECT_FALSE(g.SnapshotAllowed());
}

TEST(VideoGate, FailedStartReleasesTheCamera) {
  // busy や live_unavailable、開始のタイムアウト: started は来ない。ended
  // と同じ扱いで、電源を切る。
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationEnded();
  EXPECT_FALSE(g.WantCameraOn());
}

TEST(VideoGate, NextConversationNeedsANewStarted) {
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  g.OnConversationEnded();
  g.OnConversationStart();
  g.OnCameraReady(true);
  EXPECT_FALSE(g.StreamAllowed());
}

TEST(VideoGate, CameraPowerLossStopsTheStream) {
  VideoGate g;
  g.OnConversationStart();
  g.OnConversationStarted();
  g.OnCameraReady(true);
  g.OnCameraReady(false);
  EXPECT_FALSE(g.StreamAllowed());
}

TEST(FrameInterval, FollowsTheServerFps) {
  EXPECT_EQ(FrameIntervalMs(1), 1000u);
  EXPECT_EQ(FrameIntervalMs(2), 500u);
}

TEST(FrameInterval, DefaultsToOneFpsWhenUnknownAndCapsTheRate) {
  EXPECT_EQ(FrameIntervalMs(0), 1000u);
  EXPECT_EQ(FrameIntervalMs(-3), 1000u);
  EXPECT_EQ(FrameIntervalMs(30), 200u) << "上限は 5 fps(JPEG と送信の負荷を抑える)";
}

TEST(FrameSizeChoice, UsesTheSensorMaximumWhenAllowed) {
  // GC0308 は 640x480 まで。長辺 1280 の許可でも、640x480 で送る(protocol: 小さい方以下)。
  EXPECT_EQ(ChooseFrameSize(1280).width, 640);
  EXPECT_EQ(ChooseFrameSize(1280).height, 480);
  EXPECT_EQ(ChooseFrameSize(640).width, 640);
}

TEST(FrameSizeChoice, StepsDownWhenTheServerLimitIsSmaller) {
  const FrameSize half = ChooseFrameSize(480);
  EXPECT_EQ(half.width, 320);
  EXPECT_EQ(half.height, 240);
  const FrameSize quarter = ChooseFrameSize(200);
  EXPECT_EQ(quarter.width, 160);
  EXPECT_EQ(quarter.height, 120);
}

TEST(FrameSizeChoice, UnknownLimitUsesTheDefault) { EXPECT_EQ(ChooseFrameSize(0).width, 640); }

}  // namespace
