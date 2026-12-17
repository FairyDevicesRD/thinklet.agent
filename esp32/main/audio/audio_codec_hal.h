// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_AUDIO_CODEC_HAL_H_
#define MAIN_AUDIO_AUDIO_CODEC_HAL_H_

// Atomic Echo Base の ES8311(I2C 0x18)と、PI4IOE(スピーカーのミュート、I2C 0x43)。
// I2S は 24kHz・mono・16bit の全二重(MCLK なし)。

#include <cstddef>
#include <cstdint>

namespace agent {

class AudioCodecHal {
 public:
  // Echo Base を検出し、PI4IOE のミュートを解除して、ES8311 を初期化する。
  // 戻り値: 成功したか。Echo Base が見つからないときは false(呼び出し側が FatalError にする)。
  bool Init();

  // samples 個の PCM を読む/書く(ブロックする)。成功したら true。
  bool Read(int16_t* dest, size_t samples);
  bool Write(const int16_t* src, size_t samples);

  void SetOutputVolume(int volume_0_to_100);

 private:
  void* i2c_bus_ = nullptr;  // i2c_master_bus_handle_t
  void* tx_ = nullptr;       // i2s_chan_handle_t
  void* rx_ = nullptr;
  void* dev_ = nullptr;  // esp_codec_dev_handle_t
};

}  // namespace agent

#endif  // MAIN_AUDIO_AUDIO_CODEC_HAL_H_
