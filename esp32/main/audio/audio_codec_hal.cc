// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 一部(ES8311 と I2S の設定値、PI4IOE のレジスタ操作)は、xiaozhi-esp32 を参考にした。
// xiaozhi-esp32: Copyright (c) 2025 Shenzhen Xinzhi Future Technology Co., Ltd.,
// Copyright (c) 2025 Project Contributors (MIT License)。全文は THIRD_PARTY_NOTICES.md。

#include "audio/audio_codec_hal.h"

#include "audio/audio_constants.h"
#include "board/atoms3r_cam_echo_base.h"
#include "driver/i2c_master.h"
#include "driver/i2s_std.h"
#include "esp_codec_dev.h"
#include "esp_codec_dev_defaults.h"
#include "esp_log.h"

namespace agent {
namespace {

constexpr char kTag[] = "audio_codec_hal";

constexpr int kI2cProbeTimeoutMs = 200;
constexpr uint32_t kI2cClockHz = 100000;
constexpr int kI2sDmaDescNum = 6;
constexpr int kI2sDmaFrameNum = 240;
constexpr int kInputGainDb = 30;
constexpr int kDefaultOutputVolume = 60;

// PI4IOE(スピーカーのミュート制御)。上流 xiaozhi-esp32 の実装に従う。
constexpr uint8_t kPi4ioeRegIoPp = 0x07;
constexpr uint8_t kPi4ioeRegIoDir = 0x03;
constexpr uint8_t kPi4ioeRegIoOut = 0x05;
constexpr uint8_t kPi4ioeRegIoPullup = 0x0D;

void Pi4ioeWrite(i2c_master_dev_handle_t dev, uint8_t reg, uint8_t value) {
  const uint8_t buf[2] = {reg, value};
  ESP_ERROR_CHECK_WITHOUT_ABORT(i2c_master_transmit(dev, buf, sizeof(buf), kI2cProbeTimeoutMs));
}

}  // namespace

bool AudioCodecHal::Init() {
  i2c_master_bus_config_t bus_cfg = {};
  bus_cfg.i2c_port = static_cast<i2c_port_t>(board::kAudioI2cPort);
  bus_cfg.sda_io_num = board::kAudioI2cSdaGpio;
  bus_cfg.scl_io_num = board::kAudioI2cSclGpio;
  bus_cfg.clk_source = I2C_CLK_SRC_DEFAULT;
  bus_cfg.glitch_ignore_cnt = 7;
  bus_cfg.flags.enable_internal_pullup = 1;
  i2c_master_bus_handle_t bus = nullptr;
  ESP_ERROR_CHECK(i2c_new_master_bus(&bus_cfg, &bus));
  i2c_bus_ = bus;

  // Echo Base の検出(0x18 と 0x43)。見つからなければ、給電(Echo Base 側の USB-C)を確認させる。
  const bool es8311 = i2c_master_probe(bus, board::kEs8311I2cAddr, kI2cProbeTimeoutMs) == ESP_OK;
  const bool pi4ioe = i2c_master_probe(bus, board::kPi4ioeI2cAddr, kI2cProbeTimeoutMs) == ESP_OK;
  if (!es8311 || !pi4ioe) {
    ESP_LOGE(kTag, "Echo Base not found (es8311=%d pi4ioe=%d)", es8311, pi4ioe);
    return false;
  }

  i2c_device_config_t pi_cfg = {};
  pi_cfg.dev_addr_length = I2C_ADDR_BIT_LEN_7;
  pi_cfg.device_address = board::kPi4ioeI2cAddr;
  pi_cfg.scl_speed_hz = kI2cClockHz;
  i2c_master_dev_handle_t pi = nullptr;
  ESP_ERROR_CHECK(i2c_master_bus_add_device(bus, &pi_cfg, &pi));
  Pi4ioeWrite(pi, kPi4ioeRegIoPp, 0x00);
  Pi4ioeWrite(pi, kPi4ioeRegIoPullup, 0xFF);
  Pi4ioeWrite(pi, kPi4ioeRegIoDir, 0x6E);
  Pi4ioeWrite(pi, kPi4ioeRegIoOut, 0xFF);  // スピーカーのミュート解除

  i2s_chan_config_t chan_cfg = {};
  chan_cfg.id = I2S_NUM_0;
  chan_cfg.role = I2S_ROLE_MASTER;
  chan_cfg.dma_desc_num = kI2sDmaDescNum;
  chan_cfg.dma_frame_num = kI2sDmaFrameNum;
  chan_cfg.auto_clear_after_cb = true;
  i2s_chan_handle_t tx = nullptr;
  i2s_chan_handle_t rx = nullptr;
  ESP_ERROR_CHECK(i2s_new_channel(&chan_cfg, &tx, &rx));
  tx_ = tx;
  rx_ = rx;

  i2s_std_config_t std_cfg = {};
  std_cfg.clk_cfg.sample_rate_hz = kAudioSampleRateHz;
  std_cfg.clk_cfg.clk_src = I2S_CLK_SRC_DEFAULT;
  std_cfg.clk_cfg.mclk_multiple = I2S_MCLK_MULTIPLE_256;
  std_cfg.slot_cfg.data_bit_width = I2S_DATA_BIT_WIDTH_16BIT;
  std_cfg.slot_cfg.slot_bit_width = I2S_SLOT_BIT_WIDTH_AUTO;
  std_cfg.slot_cfg.slot_mode = I2S_SLOT_MODE_STEREO;
  std_cfg.slot_cfg.slot_mask = I2S_STD_SLOT_BOTH;
  std_cfg.slot_cfg.ws_width = I2S_DATA_BIT_WIDTH_16BIT;
  std_cfg.slot_cfg.ws_pol = false;
  std_cfg.slot_cfg.bit_shift = true;
  std_cfg.slot_cfg.left_align = true;
  std_cfg.gpio_cfg.mclk = I2S_GPIO_UNUSED;  // Echo Base は MCLK なし
  std_cfg.gpio_cfg.bclk = board::kI2sBclkGpio;
  std_cfg.gpio_cfg.ws = board::kI2sWsGpio;
  std_cfg.gpio_cfg.dout = board::kI2sDoutGpio;
  std_cfg.gpio_cfg.din = board::kI2sDinGpio;
  ESP_ERROR_CHECK(i2s_channel_init_std_mode(tx, &std_cfg));
  ESP_ERROR_CHECK(i2s_channel_init_std_mode(rx, &std_cfg));
  ESP_ERROR_CHECK(i2s_channel_enable(tx));
  ESP_ERROR_CHECK(i2s_channel_enable(rx));

  audio_codec_i2s_cfg_t i2s_cfg = {};
  i2s_cfg.port = I2S_NUM_0;
  i2s_cfg.rx_handle = rx;
  i2s_cfg.tx_handle = tx;
  const audio_codec_data_if_t* data_if = audio_codec_new_i2s_data(&i2s_cfg);

  audio_codec_i2c_cfg_t i2c_cfg = {};
  i2c_cfg.port = board::kAudioI2cPort;
  i2c_cfg.addr = board::kEs8311I2cAddr << 1;  // esp_codec_dev は 8bit 形式
  i2c_cfg.bus_handle = bus;
  const audio_codec_ctrl_if_t* ctrl_if = audio_codec_new_i2c_ctrl(&i2c_cfg);
  const audio_codec_gpio_if_t* gpio_if = audio_codec_new_gpio();

  es8311_codec_cfg_t es_cfg = {};
  es_cfg.ctrl_if = ctrl_if;
  es_cfg.gpio_if = gpio_if;
  es_cfg.codec_mode = ESP_CODEC_DEV_WORK_MODE_BOTH;
  es_cfg.pa_pin = -1;
  es_cfg.use_mclk = false;
  es_cfg.hw_gain.pa_voltage = 5.0;
  es_cfg.hw_gain.codec_dac_voltage = 3.3;
  const audio_codec_if_t* codec_if = es8311_codec_new(&es_cfg);
  if (data_if == nullptr || ctrl_if == nullptr || codec_if == nullptr) {
    ESP_LOGE(kTag, "codec interfaces: data=%p ctrl=%p codec=%p", data_if, ctrl_if, codec_if);
    return false;
  }

  esp_codec_dev_cfg_t dev_cfg = {};
  dev_cfg.dev_type = ESP_CODEC_DEV_TYPE_IN_OUT;
  dev_cfg.codec_if = codec_if;
  dev_cfg.data_if = data_if;
  esp_codec_dev_handle_t dev = esp_codec_dev_new(&dev_cfg);
  esp_codec_dev_sample_info_t fs = {};
  fs.bits_per_sample = 16;
  fs.channel = 1;
  fs.sample_rate = kAudioSampleRateHz;
  if (dev == nullptr || esp_codec_dev_open(dev, &fs) != ESP_CODEC_DEV_OK) {
    ESP_LOGE(kTag, "esp_codec_dev_open failed");
    return false;
  }
  dev_ = dev;
  esp_codec_dev_set_in_gain(dev, kInputGainDb);
  esp_codec_dev_set_out_vol(dev, kDefaultOutputVolume);
  return true;
}

bool AudioCodecHal::Read(int16_t* dest, size_t samples) {
  return esp_codec_dev_read(static_cast<esp_codec_dev_handle_t>(dev_), dest,
                            samples * sizeof(int16_t)) == ESP_CODEC_DEV_OK;
}

bool AudioCodecHal::Write(const int16_t* src, size_t samples) {
  return esp_codec_dev_write(static_cast<esp_codec_dev_handle_t>(dev_), const_cast<int16_t*>(src),
                             samples * sizeof(int16_t)) == ESP_CODEC_DEV_OK;
}

void AudioCodecHal::SetOutputVolume(int volume_0_to_100) {
  esp_codec_dev_set_out_vol(static_cast<esp_codec_dev_handle_t>(dev_), volume_0_to_100);
}

}  // namespace agent
