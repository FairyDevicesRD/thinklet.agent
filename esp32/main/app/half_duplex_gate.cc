// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/half_duplex_gate.h"

namespace agent {

void HalfDuplexGate::OnConversationStarted(uint32_t now_ms, bool playback_active) {
  in_conversation_ = true;
  muted_ = playback_active;  // 再生中なら、閉じた状態で始める(listening は、すでに受けた扱い)
  listening_received_ = true;
  queue_empty_ = !playback_active;
  queue_empty_since_ms_ = now_ms;
}

void HalfDuplexGate::OnConversationEnded() {
  in_conversation_ = false;
  muted_ = false;
}

void HalfDuplexGate::OnServerState(ServerState state, uint32_t /*now_ms*/) {
  if (!in_conversation_) return;
  switch (state) {
    case ServerState::kSpeaking:
      muted_ = true;
      listening_received_ = false;
      break;
    case ServerState::kListening:
      listening_received_ = true;
      break;
    case ServerState::kThinking:
      break;  // 表示だけに使う。マイクの開閉には影響させない
  }
}

void HalfDuplexGate::OnDownlinkAudio(uint32_t /*now_ms*/) {
  if (!in_conversation_) return;
  muted_ = true;
  listening_received_ = false;
  queue_empty_ =
      false;  // 受けた音声は、再生キューに入る。空になったら OnPlaybackQueueEmpty で知らせる
}

void HalfDuplexGate::OnPlaybackQueueEmpty(bool empty, uint32_t now_ms) {
  if (empty && !queue_empty_) queue_empty_since_ms_ = now_ms;
  queue_empty_ = empty;
}

bool HalfDuplexGate::MicOpen(uint32_t now_ms) const {
  if (!in_conversation_) return false;
  if (!muted_) return true;
  if (!listening_received_ || !queue_empty_) return false;
  return static_cast<uint32_t>(now_ms - queue_empty_since_ms_) >= guard_ms_;
}

}  // namespace agent
