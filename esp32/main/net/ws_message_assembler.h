// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_NET_WS_MESSAGE_ASSEMBLER_H_
#define MAIN_NET_WS_MESSAGE_ASSEMBLER_H_

// esp_websocket_client の受信メッセージの組み立て(分割して届くメッセージを 1 つにつなぐ)。
// バッファ長を超えるメッセージは、複数の WEBSOCKET_EVENT_DATA(payload_offset /
// payload_len)に分割される。
// 分割なしのメッセージは、コピーせずに、受け取ったポインタをそのまま返す。
// 固定容量の静的バッファを使う(ヒープを使わない)。容量を超えるメッセージは、最後まで読み捨てる。

#include <cstddef>
#include <cstdint>
#include <cstring>

namespace agent {

template <size_t kCapacityBytes>
class WsMessageAssembler {
 public:
  enum class Result {
    kNeedMore,  // 続きの分割を待つ
    kComplete,  // data() / size() / op_code() が、1メッセージ分
    kTooLarge,  // 容量を超える。このメッセージの残りは、捨てる
    kDropped,   // kTooLarge になったメッセージの残りの分割(捨てた)
    kError,     // 分割の抜け・順序の乱れ。組み立て中のものは捨てた
  };

  // data_len: このイベントのデータ長、payload_len: メッセージ全体の長さ、payload_offset:
  // このデータの位置。
  Result Feed(uint8_t op_code, const uint8_t* data, size_t data_len, size_t payload_len,
              size_t payload_offset) {
    if (payload_offset == 0) {
      // 新しいメッセージの先頭。組み立て中のものがあれば、捨てる。
      assembling_ = false;
      dropping_ = false;
      if (payload_len > kCapacityBytes) {
        dropping_ = payload_offset + data_len < payload_len;
        return Result::kTooLarge;
      }
      op_code_ = op_code;
      if (data_len == payload_len) {
        data_ = data;
        size_ = data_len;
        return Result::kComplete;
      }
      std::memcpy(buffer_, data, data_len);
      filled_ = data_len;
      assembling_ = true;
      return Result::kNeedMore;
    }

    if (dropping_) {
      if (payload_offset + data_len >= payload_len) dropping_ = false;
      return Result::kDropped;
    }
    if (!assembling_ || payload_offset != filled_ || payload_offset + data_len > payload_len ||
        payload_offset + data_len > kCapacityBytes) {
      assembling_ = false;
      return Result::kError;
    }
    std::memcpy(buffer_ + payload_offset, data, data_len);
    filled_ += data_len;
    if (filled_ < payload_len) return Result::kNeedMore;
    assembling_ = false;
    data_ = buffer_;
    size_ = filled_;
    return Result::kComplete;
  }

  const uint8_t* data() const { return data_; }
  size_t size() const { return size_; }
  uint8_t op_code() const { return op_code_; }

 private:
  uint8_t buffer_[kCapacityBytes];
  const uint8_t* data_ = nullptr;
  size_t size_ = 0;
  size_t filled_ = 0;
  uint8_t op_code_ = 0;
  bool assembling_ = false;
  bool dropping_ = false;
};

}  // namespace agent

#endif  // MAIN_NET_WS_MESSAGE_ASSEMBLER_H_
