// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_AUDIO_CONSTANTS_H_
#define MAIN_AUDIO_AUDIO_CONSTANTS_H_

// 音声の固定パラメータ(protocol/01-protocol.md §6)。実機の動作を確認した値。

#include <cstddef>
#include <cstdint>

namespace agent {

constexpr int kAudioSampleRateHz = 24000;
constexpr int kOpusFrameMs = 60;
constexpr size_t kFrameSamples = kAudioSampleRateHz / 1000 * kOpusFrameMs;  // 1440(60ms)
constexpr int kOpusBitrateBps = 24000;       // 24〜32 kbps の固定(AUTO は使わない)
constexpr int kOpusComplexity = 1;           // 0〜2
constexpr size_t kMaxOpusPacketBytes = 400;  // protocol §6: 1パケットの最大サイズの目安

}  // namespace agent

#endif  // MAIN_AUDIO_AUDIO_CONSTANTS_H_
