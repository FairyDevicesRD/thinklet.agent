// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_EFFECT_QUEUE_H_
#define MAIN_AUDIO_EFFECT_QUEUE_H_

// 再生待ちの効果音の、小さな FIFO。後から積んだ音で、先の音が上書きされない(失われない)。
// 同じ音の連続は、1つにまとめる。満杯のときは、新しい方を捨てる。ヒープを使わない。
// スレッドセーフではない(呼び出し側でロックする)。

#include <cstddef>

#include "audio/effect_tones.h"

namespace agent {

class EffectQueue {
 public:
  static constexpr size_t kCapacity = 3;

  void Push(Effect effect) {
    if (count_ > 0 && items_[(head_ + count_ - 1) % kCapacity] == effect) return;
    if (count_ == kCapacity) return;
    items_[(head_ + count_) % kCapacity] = effect;
    ++count_;
  }

  bool Pop(Effect* out) {
    if (count_ == 0) return false;
    *out = items_[head_];
    head_ = (head_ + 1) % kCapacity;
    --count_;
    return true;
  }

  bool empty() const { return count_ == 0; }

 private:
  Effect items_[kCapacity] = {};
  size_t head_ = 0;
  size_t count_ = 0;
};

}  // namespace agent

#endif  // MAIN_AUDIO_EFFECT_QUEUE_H_
