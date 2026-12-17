// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// Atomic Echo Base のピン配置と I2C アドレスは、xiaozhi-esp32 を参考にした。
// xiaozhi-esp32: Copyright (c) 2025 Shenzhen Xinzhi Future Technology Co., Ltd.,
// Copyright (c) 2025 Project Contributors (MIT License)。全文は THIRD_PARTY_NOTICES.md。

#ifndef MAIN_BOARD_ATOMS3R_CAM_ECHO_BASE_H_
#define MAIN_BOARD_ATOMS3R_CAM_ECHO_BASE_H_

// M5Stack AtomS3R Cam(GC0308)+ Atomic Echo Base のピンと I2C アドレス。
// 出典: M5Stack のドキュメント(AtomS3R Cam、AtomS3R-CAM AI Chatbot)と、実機での確認(2026-12-14)。
// 画面とユーザーボタンは、ない(リセットボタンのみ)。

#include <cstdint>

#include "driver/gpio.h"

namespace board {

// 音声(Echo Base 側。AtomS3R と同じピン)
constexpr gpio_num_t kI2sWsGpio = GPIO_NUM_6;
constexpr gpio_num_t kI2sBclkGpio = GPIO_NUM_8;
constexpr gpio_num_t kI2sDinGpio = GPIO_NUM_7;
constexpr gpio_num_t kI2sDoutGpio = GPIO_NUM_5;
constexpr gpio_num_t kAudioI2cSdaGpio = GPIO_NUM_38;
constexpr gpio_num_t kAudioI2cSclGpio = GPIO_NUM_39;
constexpr uint8_t kEs8311I2cAddr = 0x18;
constexpr uint8_t kPi4ioeI2cAddr = 0x43;
constexpr int kAudioSampleRateHz = 24000;

// I2C のコントローラは 2 つしかない(ESP32-S3)。音声は I2C_NUM_0。カメラの SCCB は、esp32-camera が
// 既定の I2C_NUM_1 に自分で作る。IMU(下)を使うときは、どちらかのバスを空けて使う。
constexpr int kAudioI2cPort = 0;

// カメラ GC0308(640x480、JPEG は出ない)
constexpr gpio_num_t kCamPowerNGpio = GPIO_NUM_18;  // Low でカメラの電源が入る(電源 LED も点く)
constexpr gpio_num_t kCamXclkGpio = GPIO_NUM_21;
constexpr gpio_num_t kCamSccbSdaGpio = GPIO_NUM_12;
constexpr gpio_num_t kCamSccbSclGpio = GPIO_NUM_9;
constexpr gpio_num_t kCamVsyncGpio = GPIO_NUM_10;
constexpr gpio_num_t kCamHrefGpio = GPIO_NUM_14;
constexpr gpio_num_t kCamPclkGpio = GPIO_NUM_40;
// データ線 Y2〜Y9(D0〜D7)
constexpr gpio_num_t kCamD0Gpio = GPIO_NUM_3;
constexpr gpio_num_t kCamD1Gpio = GPIO_NUM_42;
constexpr gpio_num_t kCamD2Gpio = GPIO_NUM_46;
constexpr gpio_num_t kCamD3Gpio = GPIO_NUM_48;
constexpr gpio_num_t kCamD4Gpio = GPIO_NUM_4;
constexpr gpio_num_t kCamD5Gpio = GPIO_NUM_17;
constexpr gpio_num_t kCamD6Gpio = GPIO_NUM_11;
constexpr gpio_num_t kCamD7Gpio = GPIO_NUM_13;
constexpr int kCamXclkHz = 20000000;  // GC0308 で安定する上限

// 外付けボタン(HY2.0 ポートの GPIO2)。Seeed の Grove LED Button(Red)を Grove ケーブルでつなぐと、
// ボタン(SIG2。プルアップ、押すと Low)の信号が GPIO2 に来る(実測。2026-12-15。GPIO1 は
// 押しても変化しなかった)。ESP32 側でも内蔵のプルアップを使う。IR LED の G47 は避ける。
constexpr gpio_num_t kButtonGpio = GPIO_NUM_2;

// IMU BMI270(I2C 0x68。S4 で入力に使うかを決める)
constexpr gpio_num_t kImuSdaGpio = GPIO_NUM_45;
constexpr gpio_num_t kImuSclGpio = GPIO_NUM_0;
constexpr uint8_t kBmi270I2cAddr = 0x68;

}  // namespace board

#endif  // MAIN_BOARD_ATOMS3R_CAM_ECHO_BASE_H_
