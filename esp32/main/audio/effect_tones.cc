// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "audio/effect_tones.h"

#include <cmath>
#include <cstring>

namespace agent {
namespace {

constexpr int kSampleRateHz = 24000;
constexpr size_t kSamplesPerMs = kSampleRateHz / 1000;
constexpr size_t kFadeSamples = 5 * kSamplesPerMs;  // 5ms
constexpr float kPi = 3.14159265f;

struct Segment {
  int freq_hz;  // 0 は無音
  int duration_ms;
};

// 開始: 上がる 2 音。終了: 下がる 2 音。エラー: 低い 2 音。使用中: 中くらいの高さの短い 2 連。
constexpr Segment kStartSegments[] = {{880, 80}, {0, 30}, {1320, 100}};
constexpr Segment kEndSegments[] = {{1320, 80}, {0, 30}, {880, 100}};
constexpr Segment kErrorSegments[] = {{330, 120}, {0, 40}, {330, 120}};
// 使用中(同じグループの別のデバイスが会話中): 短い 2 連(THINKLET の Cue.Busy と同じ 587Hz)。
constexpr Segment kBusySegments[] = {{587, 70}, {0, 50}, {587, 70}};

// 接続: 上がる 3 つの短い音。切断: 下がる 3 つの短い音(エラーの低い 2 音、終了の 2
// 音と聞き分ける)。
constexpr Segment kConnectedSegments[] = {{660, 60}, {0, 20}, {880, 60}, {0, 20}, {1100, 60}};
constexpr Segment kDisconnectedSegments[] = {{1100, 60}, {0, 20}, {880, 60}, {0, 20}, {660, 60}};

// シャッター(take_photo): 高く短い 2 つの音(「カシャ」)。他の音(上がる/下がる 2 音、3 音、低い 2
// 音、587Hz の 2 連)より高く、短い。
constexpr Segment kShutterSegments[] = {{2400, 15}, {0, 35}, {1600, 40}};

template <size_t N>
size_t TotalSamples(const Segment (&segs)[N]) {
  size_t total = 0;
  for (const Segment& s : segs) total += s.duration_ms * kSamplesPerMs;
  return total;
}

template <size_t N>
int16_t SampleAt(const Segment (&segs)[N], size_t index) {
  size_t start = 0;
  for (const Segment& s : segs) {
    const size_t len = s.duration_ms * kSamplesPerMs;
    if (index < start + len) {
      if (s.freq_hz == 0) return 0;
      const size_t i = index - start;
      float envelope = 1.0f;
      if (i < kFadeSamples) envelope = static_cast<float>(i) / kFadeSamples;
      if (len - 1 - i < kFadeSamples) envelope = static_cast<float>(len - 1 - i) / kFadeSamples;
      const float phase = 2.0f * kPi * s.freq_hz * i / kSampleRateHz;
      return static_cast<int16_t>(kEffectAmplitude * envelope * std::sin(phase));
    }
    start += len;
  }
  return 0;
}

template <size_t N>
size_t Render(const Segment (&segs)[N], size_t offset, int16_t* out, size_t n) {
  const size_t total = TotalSamples(segs);
  size_t written = 0;
  for (size_t k = 0; k < n; ++k) {
    const size_t idx = offset + k;
    if (idx < total) {
      out[k] = SampleAt(segs, idx);
      ++written;
    } else {
      out[k] = 0;
    }
  }
  return written;
}

}  // namespace

size_t EffectLengthSamples(Effect effect) {
  switch (effect) {
    case Effect::kStart:
      return TotalSamples(kStartSegments);
    case Effect::kEnd:
      return TotalSamples(kEndSegments);
    case Effect::kError:
      return TotalSamples(kErrorSegments);
    case Effect::kBusy:
      return TotalSamples(kBusySegments);
    case Effect::kConnected:
      return TotalSamples(kConnectedSegments);
    case Effect::kDisconnected:
      return TotalSamples(kDisconnectedSegments);
    case Effect::kShutter:
      return TotalSamples(kShutterSegments);
  }
  return 0;
}

size_t RenderEffect(Effect effect, size_t offset_samples, int16_t* out, size_t n) {
  switch (effect) {
    case Effect::kStart:
      return Render(kStartSegments, offset_samples, out, n);
    case Effect::kEnd:
      return Render(kEndSegments, offset_samples, out, n);
    case Effect::kError:
      return Render(kErrorSegments, offset_samples, out, n);
    case Effect::kBusy:
      return Render(kBusySegments, offset_samples, out, n);
    case Effect::kConnected:
      return Render(kConnectedSegments, offset_samples, out, n);
    case Effect::kDisconnected:
      return Render(kDisconnectedSegments, offset_samples, out, n);
    case Effect::kShutter:
      return Render(kShutterSegments, offset_samples, out, n);
  }
  std::memset(out, 0, n * sizeof(int16_t));
  return 0;
}

}  // namespace agent
