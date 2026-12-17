// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_AUDIO_SERVICE_H_
#define MAIN_AUDIO_AUDIO_SERVICE_H_

// 入力(マイク → Opus → 送信)、下りの再生(受信 → Opus のデコード →
// スピーカー)、半二重のマイクの開閉。
// つのタスク(audio_input、audio_output)を持つ。 他のタスクから呼べるのは、OnXxx / PushDownlinkOpus
// / FlushPlayback / SetVolume(内部でロックする)。

#include <atomic>
#include <functional>

#include "app/half_duplex_gate.h"
#include "audio/audio_codec_hal.h"
#include "audio/effect_queue.h"
#include "audio/effect_tones.h"
#include "net/message_codec.h"

namespace agent {

class AudioService {
 public:
  // 上りのパケット(Opus 1 つ)を、送信する先。audio_input タスクから呼ばれる。
  using UplinkSink = std::function<void(const uint8_t*, size_t)>;

  AudioService();

  // ES8311 と Opus を開き、タスクを起動する。Echo Base が見つからなければ false。
  bool Init(UplinkSink uplink_sink);

  void OnConversationStarted();
  void OnConversationEnded();
  void OnServerState(ServerState state);
  // 下りの Opus パケット(先頭の 0x02 を除く)を、再生キューに入れる。WebSocket
  // のタスクから呼ばれる。
  void PushDownlinkOpus(const uint8_t* packet, size_t len);
  // 再生キューを破棄する(audio.flush、割り込み)。
  void FlushPlayback();
  // 効果音を鳴らす(出力タスクが、再生キューより先に再生する)。他のデバイスからの操作(origin
  // 付き)では、 呼ばないこと(protocol §3.2)。開始の効果音は、conversation.start
  // を送るときに鳴らす。
  // 会話の開始(OnConversationStarted)のとき、効果音がまだ再生中なら、鳴り終わるまでマイクを開かない。
  void PlayEffect(Effect effect);
  void SetVolume(int volume_0_to_100) { hal_.SetOutputVolume(volume_0_to_100); }

  // 診断用
  uint32_t uplink_packets() const { return uplink_packets_; }
  uint32_t mic_closed_frames() const { return mic_closed_frames_; }

 private:
  static void InputTaskEntry(void* self);
  static void OutputTaskEntry(void* self);
  void InputLoop();
  void OutputLoop();

  AudioCodecHal hal_;
  UplinkSink uplink_sink_;
  HalfDuplexGate gate_;
  std::atomic<bool> in_conversation_{false};  // 書き込みは mutex_ 内。ロック外の読み取りがある
  volatile bool discard_next_read_ = false;
  EffectQueue pending_effects_;  // 再生待ちの効果音
  bool effect_active_ =
      false;  // 効果音が、再生待ちまたは再生中(鳴り終わってから、DMA が空になるまで含む)
  bool playing_ = false;  // 出力タスクが、再生中(最後の書き込みから、DMA が空になるまで含む)
  uint32_t last_write_ms_ = 0;
  uint32_t uplink_packets_ = 0;
  uint32_t mic_closed_frames_ = 0;
  void* mutex_ = nullptr;  // SemaphoreHandle_t。gate_ と再生キューを守る
};

}  // namespace agent

#endif  // MAIN_AUDIO_AUDIO_SERVICE_H_
