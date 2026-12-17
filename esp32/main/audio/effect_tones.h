// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_EFFECT_TONES_H_
#define MAIN_AUDIO_EFFECT_TONES_H_

// 効果音(会話の開始・終了・エラーなど)。短い音を、コードから合成する。ESP-IDF
// に依存しない。 24kHz・mono・16bit。クリックノイズを避けるため、各音の両端はフェードする。

#include <cstddef>
#include <cstdint>

namespace agent {

enum class Effect { kStart, kEnd, kError, kBusy, kConnected, kDisconnected, kShutter };

constexpr int kEffectAmplitude = 7000;  // 振幅(最大 32767)。音量は、出力ゲインで決まる

// 効果音の長さ(サンプル数)。
size_t EffectLengthSamples(Effect effect);

// 効果音の offset_samples から、最大 n サンプルを out に書く(残りは 0 で埋める)。戻り値:
// 効果音の音を書いた数。
size_t RenderEffect(Effect effect, size_t offset_samples, int16_t* out, size_t n);

}  // namespace agent

#endif  // MAIN_AUDIO_EFFECT_TONES_H_
