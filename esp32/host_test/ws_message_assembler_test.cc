// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// WebSocket の受信メッセージの組み立て(分割して届くメッセージを 1 つにつなぐ)。
// esp_websocket_client は、バッファ長を超えるメッセージを、複数の WEBSOCKET_EVENT_DATA に分割する
// (payload_offset / payload_len)。分割を組み立てて、1メッセージにする。
#include "net/ws_message_assembler.h"

#include <gtest/gtest.h>

#include <cstring>
#include <string>

namespace {

constexpr size_t kCapacity = 16;
using Assembler = agent::WsMessageAssembler<kCapacity>;
using Result = Assembler::Result;
constexpr uint8_t kText = 1;
constexpr uint8_t kBinary = 2;

std::string AsString(const Assembler& a) {
  return std::string(reinterpret_cast<const char*>(a.data()), a.size());
}

TEST(WsMessageAssembler, SingleChunkMessageIsCompleteAndNotCopied) {
  Assembler a;
  const char* msg = "hello";
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(msg), 5, 5, 0), Result::kComplete);
  EXPECT_EQ(a.size(), 5u);
  EXPECT_EQ(a.data(), reinterpret_cast<const uint8_t*>(msg));  // 分割なしは、コピーしない
  EXPECT_EQ(a.op_code(), kText);
}

TEST(WsMessageAssembler, MultiChunkMessageIsJoined) {
  Assembler a;
  const char* msg = "0123456789";
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(msg), 4, 10, 0), Result::kNeedMore);
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(msg + 4), 4, 10, 4), Result::kNeedMore);
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(msg + 8), 2, 10, 8), Result::kComplete);
  EXPECT_EQ(AsString(a), "0123456789");
}

TEST(WsMessageAssembler, BinaryOpCodeIsKept) {
  Assembler a;
  const uint8_t bytes[] = {0x02, 1, 2, 3};
  EXPECT_EQ(a.Feed(kBinary, bytes, 4, 4, 0), Result::kComplete);
  EXPECT_EQ(a.op_code(), kBinary);
}

TEST(WsMessageAssembler, MessageLargerThanCapacityIsDroppedUntilItsEnd) {
  Assembler a;
  const std::string big(40, 'x');
  const auto* p = reinterpret_cast<const uint8_t*>(big.data());
  EXPECT_EQ(a.Feed(kText, p, 20, 40, 0), Result::kTooLarge);
  EXPECT_EQ(a.Feed(kText, p + 20, 20, 40, 20), Result::kDropped);  // 残りは捨てる
  // 次のメッセージは、正常に組み立てる
  const char* ok = "ok";
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(ok), 2, 2, 0), Result::kComplete);
  EXPECT_EQ(AsString(a), "ok");
}

TEST(WsMessageAssembler, MissingChunkIsAnErrorAndResets) {
  Assembler a;
  const char* msg = "0123456789";
  a.Feed(kText, reinterpret_cast<const uint8_t*>(msg), 4, 10, 0);
  // offset 4 の分割が来ないまま、offset 8 が来た
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(msg + 8), 2, 10, 8), Result::kError);
  const char* next = "abc";
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(next), 3, 3, 0), Result::kComplete);
}

TEST(WsMessageAssembler, NewMessageStartingMidwayResetsPartial) {
  Assembler a;
  const char* msg = "0123456789";
  a.Feed(kText, reinterpret_cast<const uint8_t*>(msg), 4, 10, 0);
  const char* next = "abc";  // 前のメッセージの続きが来ずに、新しいメッセージが offset 0 で始まった
  EXPECT_EQ(a.Feed(kText, reinterpret_cast<const uint8_t*>(next), 3, 3, 0), Result::kComplete);
  EXPECT_EQ(AsString(a), "abc");
}

TEST(WsMessageAssembler, EmptyMessageIsComplete) {
  Assembler a;
  EXPECT_EQ(a.Feed(kText, nullptr, 0, 0, 0), Result::kComplete);
  EXPECT_EQ(a.size(), 0u);
}

TEST(WsMessageAssembler, ExactCapacityFits) {
  Assembler a;
  const std::string msg(kCapacity, 'y');
  const auto* p = reinterpret_cast<const uint8_t*>(msg.data());
  EXPECT_EQ(a.Feed(kText, p, 8, kCapacity, 0), Result::kNeedMore);
  EXPECT_EQ(a.Feed(kText, p + 8, 8, kCapacity, 8), Result::kComplete);
  EXPECT_EQ(a.size(), kCapacity);
}

}  // namespace
