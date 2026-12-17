// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_NET_AGENT_PROTOCOL_H_
#define MAIN_NET_AGENT_PROTOCOL_H_

// WebSocket の接続と、フレームの送受信(protocol/01-protocol.md §1、§2)。
// 呼び出し側(Application)には、「接続する/切る」「テキストを送る」「音声を送る」「受信のコールバック」だけを見せる。
// コールバックは、WebSocket のライブラリのタスクで呼ばれる。重い処理はせず、イベントで main
// へ渡すこと。 自動再接続は無効にしている。再接続は、Application が自前のバックオフで Stop() →
// Start() する。

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <string_view>

namespace agent {

enum class DisconnectReason {
  kTransport,   // TCP の切断、タイムアウト、pong が来ない
  kAuthFailed,  // HTTP 401(トークン不正。再試行しても直らない)
  kReplaced,    // クローズコード 4009(同じ Device-Id の新しい接続で置き換えられた。再接続しない)
  kServerClose  // その他の、サーバーからのクローズ
};

struct ProtocolConfig {
  std::string url;  // ws://host:port/v1/ws
  std::string token;
  std::string device_id;  // MAC アドレス
  std::string client_id;  // 初回起動で生成した UUID(NVS)。ログ用
};

struct ProtocolCallbacks {
  std::function<void()> on_connected;
  std::function<void(DisconnectReason)> on_disconnected;
  std::function<void(std::string_view)> on_text;  // 制御メッセージ(JSON)
  // 下りの音声(0x02)。引数は、先頭の 0x02 を除いた Opus パケット。
  std::function<void(const uint8_t*, size_t)> on_downlink_audio;
};

class AgentProtocol {
 public:
  AgentProtocol();
  ~AgentProtocol();
  AgentProtocol(const AgentProtocol&) = delete;
  AgentProtocol& operator=(const AgentProtocol&) = delete;

  // 接続を始める(非同期)。接続できたら on_connected。すでに開始済みなら、先に Stop() する。
  bool Start(const ProtocolConfig& config, ProtocolCallbacks callbacks);
  void Stop();

  bool connected() const;
  bool SendText(const std::string& json);
  // 上りの音声(0x01)。opus は 1 パケット。先頭の 0x01 は、この関数が付ける。
  // 1つのタスクからだけ呼ぶ(内部の送信バッファを使い回す)。
  bool SendAudio(const uint8_t* opus, size_t len);
  // 上りの映像。buf[0] は、先頭の種別バイト(ストリーム 0x03 / スナップショット
  // 0x04)のために空けてあり、 buf[1..jpeg_len] が JPEG 1 枚。この関数が buf[0]
  // を書いて、そのまま送る(コピーしない)。
  bool SendVideoFrame(bool snapshot, uint8_t* buf, size_t jpeg_len);

 private:
  struct Impl;
  void StopLocked();
  // PIMPL(ESP-IDF のヘッダを、このヘッダに出さない)。コンストラクタで一度だけ確保する。
  std::unique_ptr<Impl> impl_;
  // 送信(別のタスク)と Stop()(main)が、同時に client を使わないようにする。
  mutable std::mutex mutex_;
};

}  // namespace agent

#endif  // MAIN_NET_AGENT_PROTOCOL_H_
