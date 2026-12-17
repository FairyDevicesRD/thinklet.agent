// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/video_gate.h"

namespace agent {
namespace {

constexpr int kMaxFps = 5;
constexpr uint32_t kMsPerSecond = 1000;
constexpr FrameSize kSizes[] = {{640, 480}, {320, 240}, {160, 120}};

}  // namespace

void VideoGate::OnConversationStart() {
  in_conversation_ = true;
  started_ = false;
  power_attempted_ = false;
}

void VideoGate::OnConversationStarted() {
  if (in_conversation_) started_ = true;
}

void VideoGate::OnConversationEnded() {
  in_conversation_ = false;
  started_ = false;
}

void VideoGate::OnCameraReady(bool ready) { camera_ready_ = ready; }

bool VideoGate::OnPhotoRequested() {
  if (photo_pending_) return false;
  photo_pending_ = true;
  power_attempted_ = false;
  return true;
}

void VideoGate::OnPhotoDone() { photo_pending_ = false; }

void VideoGate::OnDisconnected() { photo_pending_ = false; }

uint32_t FrameIntervalMs(int fps) {
  if (fps <= 0) fps = 1;
  if (fps > kMaxFps) fps = kMaxFps;
  return kMsPerSecond / static_cast<uint32_t>(fps);
}

FrameSize ChooseFrameSize(int max_edge) {
  if (max_edge <= 0) return kSizes[0];
  for (const FrameSize& size : kSizes) {
    if (size.width <= max_edge) return size;
  }
  return kSizes[sizeof(kSizes) / sizeof(kSizes[0]) - 1];
}

}  // namespace agent
