// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_AUDIO_PACKET_RING_H_
#define MAIN_AUDIO_PACKET_RING_H_

// 固定長スロットのパケットキュー(下りの Opus パケットなど)。ヒープを使わない。
// スレッドセーフではない。複数のタスクから使うときは、呼び出し側でロックする。
// 大きなキューは、PSRAM に置く(EXT_RAM_BSS_ATTR をつけた静的変数にする)。

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace agent {

template <size_t kSlots, size_t kSlotBytes>
class PacketRing {
 public:
  // 満杯、または大きすぎるときは、捨てて false(dropped を数える)。
  bool Push(const uint8_t* data, size_t len) {
    if (len > kSlotBytes || count_ == kSlots) {
      ++dropped_;
      return false;
    }
    const size_t slot = (head_ + count_) % kSlots;
    std::memcpy(slots_[slot], data, len);
    lengths_[slot] = static_cast<uint16_t>(len);
    ++count_;
    return true;
  }

  // 先頭のパケットを out に取り出し、長さを返す。空、または out が小さいときは -1(パケットは残す)。
  int Pop(uint8_t* out, size_t out_capacity) {
    if (count_ == 0 || lengths_[head_] > out_capacity) return -1;
    const size_t len = lengths_[head_];
    std::memcpy(out, slots_[head_], len);
    head_ = (head_ + 1) % kSlots;
    --count_;
    return static_cast<int>(len);
  }

  void Clear() {
    head_ = 0;
    count_ = 0;
  }

  bool empty() const { return count_ == 0; }
  size_t size() const { return count_; }
  uint32_t dropped() const { return dropped_; }

 private:
  uint8_t slots_[kSlots][kSlotBytes];
  uint16_t lengths_[kSlots];
  size_t head_ = 0;
  size_t count_ = 0;
  uint32_t dropped_ = 0;
};

}  // namespace agent

#endif  // MAIN_AUDIO_PACKET_RING_H_
