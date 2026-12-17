// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "audio/opus_codec.h"

#include "audio/audio_constants.h"
#include "esp_audio_dec.h"
#include "esp_audio_enc.h"
#include "esp_log.h"
#include "esp_opus_dec.h"
#include "esp_opus_enc.h"

namespace agent {
namespace {
constexpr char kTag[] = "opus_codec";
}

OpusEncoder::~OpusEncoder() {
  if (handle_ != nullptr) esp_opus_enc_close(handle_);
}

bool OpusEncoder::Open() {
  esp_opus_enc_config_t cfg = {};
  cfg.sample_rate = kAudioSampleRateHz;
  cfg.channel = 1;
  cfg.bits_per_sample = 16;
  cfg.bitrate = kOpusBitrateBps;
  cfg.frame_duration = ESP_OPUS_ENC_FRAME_DURATION_60_MS;
  cfg.application_mode = ESP_OPUS_ENC_APPLICATION_AUDIO;
  cfg.complexity = kOpusComplexity;
  cfg.enable_fec = false;
  cfg.enable_dtx = false;
  cfg.enable_vbr = false;
  const esp_audio_err_t err = esp_opus_enc_open(&cfg, sizeof(cfg), &handle_);
  if (err != ESP_AUDIO_ERR_OK) {
    ESP_LOGE(kTag, "esp_opus_enc_open failed: %d", err);
    handle_ = nullptr;
    return false;
  }
  return true;
}

size_t OpusEncoder::Encode(const int16_t* pcm, uint8_t* out, size_t out_capacity) {
  esp_audio_enc_in_frame_t in = {};
  in.buffer = const_cast<uint8_t*>(reinterpret_cast<const uint8_t*>(pcm));
  in.len = kFrameSamples * sizeof(int16_t);
  esp_audio_enc_out_frame_t frame = {};
  frame.buffer = out;
  frame.len = static_cast<uint32_t>(out_capacity);
  if (esp_opus_enc_process(handle_, &in, &frame) != ESP_AUDIO_ERR_OK) return 0;
  return frame.encoded_bytes;
}

OpusDecoder::~OpusDecoder() {
  if (handle_ != nullptr) esp_opus_dec_close(handle_);
}

bool OpusDecoder::Open() {
  esp_opus_dec_cfg_t cfg = ESP_OPUS_DEC_CONFIG_DEFAULT();
  cfg.sample_rate = kAudioSampleRateHz;
  cfg.channel = ESP_AUDIO_MONO;
  cfg.frame_duration = ESP_OPUS_DEC_FRAME_DURATION_60_MS;
  const esp_audio_err_t err = esp_opus_dec_open(&cfg, sizeof(cfg), &handle_);
  if (err != ESP_AUDIO_ERR_OK) {
    ESP_LOGE(kTag, "esp_opus_dec_open failed: %d", err);
    handle_ = nullptr;
    return false;
  }
  return true;
}

size_t OpusDecoder::Decode(const uint8_t* packet, size_t len, int16_t* pcm,
                           size_t pcm_capacity_samples) {
  esp_audio_dec_in_raw_t raw = {};
  raw.buffer = const_cast<uint8_t*>(packet);
  raw.len = static_cast<uint32_t>(len);
  esp_audio_dec_out_frame_t out = {};
  out.buffer = reinterpret_cast<uint8_t*>(pcm);
  out.len = static_cast<uint32_t>(pcm_capacity_samples * sizeof(int16_t));
  esp_audio_dec_info_t info = {};
  if (esp_opus_dec_decode(handle_, &raw, &out, &info) != ESP_AUDIO_ERR_OK) return 0;
  return out.decoded_size / sizeof(int16_t);
}

}  // namespace agent
