// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_CAMERA_POWER_UP_SEQUENCE_H_
#define MAIN_CAMERA_POWER_UP_SEQUENCE_H_

// カメラの準備(電源 ON → 待ち → 初期化)の順序と、会話の状態の再確認(ESP-IDF に依存しない。host
// テストで検証する)。会話の外にカメラの電源が入らないように、各段階の前に、会話が続いているかを
// 確認し、終わっていたら、そこで止めて、電源を切る。
//   - 猶予: busy などは、conversation.start を送った直後(数十 ms)に来る。電源を入れる前に、
//     少し待って確認すれば、電源 LED が点くことすら避けられる。
//     (conversation.started までは、通常 1 秒以上かかるので、準備の完了は間に合う)
//   - 電源を入れた後の待ち、初期化の後でも、会話が終わっていたら、初期化を省く/片付ける。

#include <cstdint>
#include <functional>

namespace agent {

struct PowerUpSteps {
  std::function<bool()> conversation_active;  // 会話の準備中(start を送ってから、終わるまで)
  std::function<void(uint32_t)> wait_ms;      // 待つ
  std::function<void()> power_on;             // POWER_N を Low にする
  std::function<void()> power_off;            // POWER_N を High にする
  std::function<bool()> init;                 // カメラとエンコーダーの初期化。成功なら true
  std::function<void()> deinit;               // init の後片付け
};

enum class PowerUpResult {
  kReady,               // 準備できた(電源 ON、初期化済み)
  kSkippedBeforePower,  // 猶予の間に会話が終わった。電源を入れていない
  kAbortedAfterPower,   // 電源の待ちの間に会話が終わった。初期化を省いて、電源を切った
  kInitFailed,          // 初期化に失敗した。電源を切った
  kAbortedAfterInit,    // 初期化の間に会話が終わった。片付けて、電源を切った
};

inline PowerUpResult RunPowerUp(const PowerUpSteps& s, uint32_t grace_ms, uint32_t settle_ms) {
  s.wait_ms(grace_ms);
  if (!s.conversation_active()) return PowerUpResult::kSkippedBeforePower;
  s.power_on();
  s.wait_ms(settle_ms);
  if (!s.conversation_active()) {
    s.power_off();
    return PowerUpResult::kAbortedAfterPower;
  }
  if (!s.init()) {
    s.power_off();
    return PowerUpResult::kInitFailed;
  }
  if (!s.conversation_active()) {
    s.deinit();
    s.power_off();
    return PowerUpResult::kAbortedAfterInit;
  }
  return PowerUpResult::kReady;
}

}  // namespace agent

#endif  // MAIN_CAMERA_POWER_UP_SEQUENCE_H_
