// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "audio/audio_service.h"

#include "audio/audio_constants.h"
#include "audio/opus_codec.h"
#include "audio/packet_ring.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

namespace agent {
namespace {

constexpr char kTag[] = "audio_service";

constexpr uint32_t kGuardTimeMs =
    200;  // 再生キューが空になってから、マイクを開くまで(R15。実機で調整する)
constexpr uint32_t kPlaybackDrainMs = 60;  // I2S の DMA(6 x 240 サンプル)が空になるまで
constexpr size_t kDownlinkQueueSeconds = 12;
constexpr size_t kDownlinkSlots = kDownlinkQueueSeconds * 1000 / kOpusFrameMs;  // 10 秒分以上
constexpr size_t kDownlinkSlotBytes = 512;
constexpr size_t kDecodedMaxSamples = kFrameSamples * 2;  // 120ms まで
constexpr int kInputTaskStackBytes = 24 * 1024;           // Opus のエンコード(上流は約24KB)
constexpr int kOutputTaskStackBytes = 24 * 1024;
constexpr int kInputTaskPriority = 6;
constexpr int kOutputTaskPriority = 6;
constexpr int kIdlePollMs = 20;
constexpr int kOutputIdlePollMs = 10;

uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

// 再生キューは、PSRAM に置く(12秒 x 512 バイト = 約 100KB)。
EXT_RAM_BSS_ATTR PacketRing<kDownlinkSlots, kDownlinkSlotBytes> g_downlink;

// 音声フレームのバッファ(ホットパスで確保しない)
int16_t g_mic_pcm[kFrameSamples];
uint8_t g_uplink_packet[kMaxOpusPacketBytes];
uint8_t g_downlink_packet[kDownlinkSlotBytes];
int16_t g_decoded_pcm[kDecodedMaxSamples];
int16_t g_effect_pcm[kFrameSamples];

OpusEncoder g_encoder;
OpusDecoder g_decoder;

class Lock {
 public:
  explicit Lock(void* mutex) : mutex_(static_cast<SemaphoreHandle_t>(mutex)) {
    xSemaphoreTake(mutex_, portMAX_DELAY);
  }
  ~Lock() { xSemaphoreGive(mutex_); }

 private:
  SemaphoreHandle_t mutex_;
};

}  // namespace

AudioService::AudioService() : gate_(kGuardTimeMs) {}

bool AudioService::Init(UplinkSink uplink_sink) {
  uplink_sink_ = std::move(uplink_sink);
  mutex_ = xSemaphoreCreateMutex();
  if (!hal_.Init()) return false;
  if (!g_encoder.Open() || !g_decoder.Open()) return false;
  xTaskCreate(&AudioService::InputTaskEntry, "audio_input", kInputTaskStackBytes, this,
              kInputTaskPriority, nullptr);
  xTaskCreate(&AudioService::OutputTaskEntry, "audio_output", kOutputTaskStackBytes, this,
              kOutputTaskPriority, nullptr);
  return true;
}

void AudioService::OnConversationStarted() {
  Lock lock(mutex_);
  gate_.OnConversationStarted(NowMs(), effect_active_);
  discard_next_read_ = true;  // 開始前から溜まっていた入力は、捨てる
  in_conversation_ = true;
}

void AudioService::PlayEffect(Effect effect) {
  Lock lock(mutex_);
  pending_effects_.Push(effect);  // 先に積んだ音を、上書きしない
  effect_active_ = true;
}

void AudioService::OnConversationEnded() {
  Lock lock(mutex_);
  in_conversation_ = false;
  gate_.OnConversationEnded();
}

void AudioService::OnServerState(ServerState state) {
  Lock lock(mutex_);
  gate_.OnServerState(state, NowMs());
}

void AudioService::PushDownlinkOpus(const uint8_t* packet, size_t len) {
  Lock lock(mutex_);
  if (!in_conversation_) return;  // 会話の外で届いた音声は、再生しない
  if (g_downlink.Push(packet, len)) gate_.OnDownlinkAudio(NowMs());
}

void AudioService::FlushPlayback() {
  Lock lock(mutex_);
  g_downlink.Clear();
  // 出力タスクが再生中なら、DMA が空になるのを待って、空と報告する。そうでなければ、いま報告する。
  if (!playing_) gate_.OnPlaybackQueueEmpty(true, NowMs());
}

void AudioService::InputTaskEntry(void* self) { static_cast<AudioService*>(self)->InputLoop(); }
void AudioService::OutputTaskEntry(void* self) { static_cast<AudioService*>(self)->OutputLoop(); }

void AudioService::InputLoop() {
  while (true) {
    if (!in_conversation_) {  // 会話の外では、マイクを読まない(protocol §6)
      vTaskDelay(pdMS_TO_TICKS(kIdlePollMs));
      continue;
    }
    if (!hal_.Read(g_mic_pcm, kFrameSamples)) {
      vTaskDelay(pdMS_TO_TICKS(kIdlePollMs));
      continue;
    }
    bool open;
    {
      Lock lock(mutex_);
      if (discard_next_read_) {
        discard_next_read_ = false;
        continue;
      }
      open = in_conversation_ && gate_.MicOpen(NowMs());
    }
    if (!open) {
      ++mic_closed_frames_;
      continue;
    }
    const size_t len = g_encoder.Encode(g_mic_pcm, g_uplink_packet, sizeof(g_uplink_packet));
    if (len == 0) continue;
    {
      // エンコード中に、speaking や会話終了でゲートが閉じていたら、このパケットは捨てる。
      Lock lock(mutex_);
      if (!in_conversation_ || !gate_.MicOpen(NowMs())) {
        ++mic_closed_frames_;
        continue;
      }
    }
    ++uplink_packets_;
    if (uplink_sink_) uplink_sink_(g_uplink_packet, len);
  }
}

void AudioService::OutputLoop() {
  while (true) {
    int len = -1;
    Effect effect = Effect::kStart;
    bool has_effect = false;
    {
      Lock lock(mutex_);
      has_effect = pending_effects_.Pop(&effect);
      if (!has_effect) len = g_downlink.Pop(g_downlink_packet, sizeof(g_downlink_packet));
      if (!has_effect && len < 0 && playing_ &&
          static_cast<uint32_t>(NowMs() - last_write_ms_) >= kPlaybackDrainMs) {
        playing_ = false;
        effect_active_ = !pending_effects_.empty();
        gate_.OnPlaybackQueueEmpty(true, NowMs());  // 最後の音が出終わった
      }
      if (len >= 0 || has_effect) playing_ = true;
    }

    if (has_effect) {
      const size_t total = EffectLengthSamples(effect);
      for (size_t offset = 0; offset < total; offset += kFrameSamples) {
        RenderEffect(effect, offset, g_effect_pcm, kFrameSamples);
        hal_.Write(g_effect_pcm, kFrameSamples);
      }
      Lock lock(mutex_);
      last_write_ms_ = NowMs();
      continue;
    }
    if (len < 0) {
      vTaskDelay(pdMS_TO_TICKS(kOutputIdlePollMs));
      continue;
    }
    const size_t samples = g_decoder.Decode(g_downlink_packet, static_cast<size_t>(len),
                                            g_decoded_pcm, kDecodedMaxSamples);
    if (samples == 0) {
      ESP_LOGW(kTag, "opus decode failed (len=%d)", len);
      continue;
    }
    hal_.Write(g_decoded_pcm, samples);
    Lock lock(mutex_);
    last_write_ms_ = NowMs();
  }
}

}  // namespace agent
