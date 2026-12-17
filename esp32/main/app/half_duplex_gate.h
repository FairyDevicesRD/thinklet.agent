// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_HALF_DUPLEX_GATE_H_
#define MAIN_APP_HALF_DUPLEX_GATE_H_

#include <cstdint>

#include "net/message_codec.h"

namespace agent {

// 半二重のマイクの開閉(protocol/01-protocol.md §3.3)。
// speaking の間は、マイクを止める(0x01 を送らない)。再開の条件は、次の3つがすべて成立したとき。
//   1. サーバーから state: listening を受けた
//   2. ローカルの再生キューが空になった(一瞬空になっただけでは、1. がなければ開かない)
//   3. キューが空になってから、ガード時間が経った(エコーの尾)
// 時刻は呼び出し側が渡す(単位 ms、uint32_t。桁あふれしても正しく比較する)ので、host で検証できる。
class HalfDuplexGate {
 public:
  explicit HalfDuplexGate(uint32_t guard_ms) : guard_ms_(guard_ms) {}

  // conversation.started
  // を受けた(ここからマイクを開く)。開始の効果音が、まだ再生中(playback_active)なら、
  // 再生が終わって(OnPlaybackQueueEmpty)、ガード時間が経つまで、マイクを開かない。
  void OnConversationStarted(uint32_t now_ms, bool playback_active = false);
  void OnConversationEnded();
  void OnServerState(ServerState state, uint32_t now_ms);
  // 下りの音声(0x02)を受けた(再生キューに入る)。state: speaking より先に届いても、マイクを閉じる。
  void OnDownlinkAudio(uint32_t now_ms);
  // 再生キューの空・非空が変わった(割り込みでキューを破棄したときも、空として通知する)。
  void OnPlaybackQueueEmpty(bool empty, uint32_t now_ms);

  bool MicOpen(uint32_t now_ms) const;

 private:
  uint32_t guard_ms_;
  bool in_conversation_ = false;
  bool muted_ = false;               // speaking または下り音声を受けて、閉じている
  bool listening_received_ = false;  // muted_ の後に、state: listening を受けた
  bool queue_empty_ = true;
  uint32_t queue_empty_since_ms_ = 0;
};

}  // namespace agent

#endif  // MAIN_APP_HALF_DUPLEX_GATE_H_
