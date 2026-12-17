// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_OPUS_CODEC_H_
#define MAIN_AUDIO_OPUS_CODEC_H_

// esp_audio_codec の Opus(24kHz・mono・60ms・AUDIO・固定ビットレート・DTX と FEC なし)。
// エンコードとデコードは、それぞれ 1 つのタスクからだけ使う。

#include <cstddef>
#include <cstdint>

namespace agent {

class OpusEncoder {
 public:
  ~OpusEncoder();
  bool Open();
  // kFrameSamples 個の PCM を、1 パケットにする。戻り値: パケットの長さ(失敗は 0)。
  size_t Encode(const int16_t* pcm, uint8_t* out, size_t out_capacity);

 private:
  void* handle_ = nullptr;
};

class OpusDecoder {
 public:
  ~OpusDecoder();
  bool Open();
  // 1 パケットを PCM にする。戻り値: サンプル数(失敗は 0)。
  size_t Decode(const uint8_t* packet, size_t len, int16_t* pcm, size_t pcm_capacity_samples);

 private:
  void* handle_ = nullptr;
};

}  // namespace agent

#endif  // MAIN_AUDIO_OPUS_CODEC_H_
