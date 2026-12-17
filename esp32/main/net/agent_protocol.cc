// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "net/agent_protocol.h"

#include <cstring>

#include "esp_log.h"
#include "esp_websocket_client.h"
#include "net/disconnect_classifier.h"
#include "net/ws_message_assembler.h"

namespace agent {
namespace {

constexpr char kTag[] = "agent_protocol";

constexpr uint8_t kFrameUplinkAudio = 0x01;
constexpr uint8_t kFrameDownlinkAudio = 0x02;
constexpr uint8_t kFrameUplinkVideo = 0x03;
constexpr uint8_t kFrameUplinkSnapshot = 0x04;
constexpr uint8_t kOpText = 0x1;
constexpr uint8_t kOpBinary = 0x2;
constexpr uint8_t kOpContinuation = 0x0;
constexpr uint8_t kOpClose = 0x8;

constexpr size_t kMaxMessageBytes = 8192;    // hello.ack、大きな tool_call でも収まる大きさ
constexpr size_t kUplinkBufferBytes = 1500;  // 上りの 1 フレーム(0x01 + Opus パケット)の最大
constexpr int kReceiveBufferBytes = 2048;
constexpr int kTaskStackBytes = 8192;
constexpr int kTaskPriority = 5;
constexpr size_t kPingIntervalSec = 20;  // サーバーの ping(20秒)と整合させる
constexpr int kPongTimeoutSec = 60;
constexpr int kNetworkTimeoutMs = 10000;
constexpr int kSendTimeoutMs = 2000;
constexpr size_t kCloseCodeBytes = 2;

}  // namespace

struct AgentProtocol::Impl {
  esp_websocket_client_handle_t client = nullptr;
  ProtocolCallbacks callbacks;
  std::string headers;
  std::string uri;
  WsMessageAssembler<kMaxMessageBytes> assembler;
  uint8_t uplink[1 + kUplinkBufferBytes];
  int last_close_code = 0;
  int handshake_status = 0;

  static void OnEvent(void* arg, esp_event_base_t, int32_t event_id, void* event_data) {
    static_cast<Impl*>(arg)->Handle(event_id, static_cast<esp_websocket_event_data_t*>(event_data));
  }

  void Handle(int32_t event_id, esp_websocket_event_data_t* data) {
    switch (event_id) {
      case WEBSOCKET_EVENT_CONNECTED:
        last_close_code = 0;
        handshake_status = 0;
        if (callbacks.on_connected) callbacks.on_connected();
        break;
      case WEBSOCKET_EVENT_ERROR:
        // error_type が NONE のままでも、ハンドシェイクの HTTP ステータス(401 など)が入ることがある
        if (data->error_handle.esp_ws_handshake_status_code != 0) {
          handshake_status = data->error_handle.esp_ws_handshake_status_code;
        }
        ESP_LOGW(kTag, "ws error type=%d handshake_status=%d errno=%d",
                 data->error_handle.error_type, data->error_handle.esp_ws_handshake_status_code,
                 data->error_handle.esp_transport_sock_errno);
        break;
      case WEBSOCKET_EVENT_DISCONNECTED:
      case WEBSOCKET_EVENT_CLOSED:
        if (callbacks.on_disconnected) callbacks.on_disconnected(DisconnectReasonNow());
        break;
      case WEBSOCKET_EVENT_DATA:
        HandleData(data);
        break;
      default:
        break;
    }
  }

  DisconnectReason DisconnectReasonNow() const {
    return ClassifyDisconnect(handshake_status, last_close_code);
  }

  void HandleData(esp_websocket_event_data_t* d) {
    if (d->op_code == kOpClose) {
      if (d->data_len >= static_cast<int>(kCloseCodeBytes)) {
        last_close_code =
            (static_cast<uint8_t>(d->data_ptr[0]) << 8) | static_cast<uint8_t>(d->data_ptr[1]);
        ESP_LOGW(kTag, "close frame code=%d", last_close_code);
      }
      return;
    }
    if (d->op_code != kOpText && d->op_code != kOpBinary)
      return;  // ping/pong/継続は、ライブラリが処理する
    using Result = WsMessageAssembler<kMaxMessageBytes>::Result;
    const Result r = assembler.Feed(d->op_code, reinterpret_cast<const uint8_t*>(d->data_ptr),
                                    d->data_len, d->payload_len, d->payload_offset);
    if (r == Result::kTooLarge) {
      ESP_LOGE(kTag, "message too large: %d bytes (dropped)", d->payload_len);
    } else if (r == Result::kError) {
      ESP_LOGE(kTag, "fragment error (offset=%d len=%d payload=%d)", d->payload_offset, d->data_len,
               d->payload_len);
    }
    if (r != Result::kComplete) return;

    if (assembler.op_code() == kOpText) {
      if (callbacks.on_text) {
        callbacks.on_text(
            std::string_view(reinterpret_cast<const char*>(assembler.data()), assembler.size()));
      }
    } else if (assembler.size() >= 1 && assembler.data()[0] == kFrameDownlinkAudio) {
      if (callbacks.on_downlink_audio)
        callbacks.on_downlink_audio(assembler.data() + 1, assembler.size() - 1);
    } else if (assembler.size() >= 1) {
      ESP_LOGW(kTag, "unknown binary frame type 0x%02x", assembler.data()[0]);
    }
  }
};

AgentProtocol::AgentProtocol() : impl_(std::make_unique<Impl>()) {}

AgentProtocol::~AgentProtocol() { Stop(); }

bool AgentProtocol::Start(const ProtocolConfig& config, ProtocolCallbacks callbacks) {
  std::lock_guard<std::mutex> lock(mutex_);
  StopLocked();
  impl_->callbacks = std::move(callbacks);
  impl_->uri = config.url;
  impl_->headers = "Authorization: Bearer " + config.token + "\r\nDevice-Id: " + config.device_id +
                   "\r\nProtocol-Version: 1\r\n";
  if (!config.client_id.empty()) impl_->headers += "Client-Id: " + config.client_id + "\r\n";
  impl_->last_close_code = 0;
  impl_->handshake_status = 0;

  esp_websocket_client_config_t cfg = {};
  cfg.uri = impl_->uri.c_str();
  cfg.headers = impl_->headers.c_str();
  cfg.disable_auto_reconnect = true;  // 再接続は Application のバックオフで行う
  cfg.buffer_size = kReceiveBufferBytes;
  cfg.task_stack = kTaskStackBytes;
  cfg.task_prio = kTaskPriority;
  cfg.ping_interval_sec = kPingIntervalSec;
  cfg.pingpong_timeout_sec = kPongTimeoutSec;
  cfg.network_timeout_ms = kNetworkTimeoutMs;
  impl_->client = esp_websocket_client_init(&cfg);
  if (impl_->client == nullptr) {
    ESP_LOGE(kTag, "esp_websocket_client_init failed");
    return false;
  }
  ESP_ERROR_CHECK(esp_websocket_register_events(impl_->client, WEBSOCKET_EVENT_ANY, &Impl::OnEvent,
                                                impl_.get()));
  const esp_err_t err = esp_websocket_client_start(impl_->client);
  if (err != ESP_OK) {
    ESP_LOGE(kTag, "esp_websocket_client_start failed: %s", esp_err_to_name(err));
    StopLocked();
    return false;
  }
  return true;
}

void AgentProtocol::Stop() {
  std::lock_guard<std::mutex> lock(mutex_);
  StopLocked();
}

void AgentProtocol::StopLocked() {
  if (impl_->client == nullptr) return;
  esp_websocket_client_stop(impl_->client);
  esp_websocket_client_destroy(impl_->client);
  impl_->client = nullptr;
}

bool AgentProtocol::connected() const {
  std::lock_guard<std::mutex> lock(mutex_);
  return impl_->client != nullptr && esp_websocket_client_is_connected(impl_->client);
}

bool AgentProtocol::SendText(const std::string& json) {
  std::lock_guard<std::mutex> lock(mutex_);
  if (impl_->client == nullptr || !esp_websocket_client_is_connected(impl_->client)) return false;
  const int sent = esp_websocket_client_send_text(
      impl_->client, json.data(), static_cast<int>(json.size()), pdMS_TO_TICKS(kSendTimeoutMs));
  return sent == static_cast<int>(json.size());
}

bool AgentProtocol::SendAudio(const uint8_t* opus, size_t len) {
  std::lock_guard<std::mutex> lock(mutex_);
  if (impl_->client == nullptr || !esp_websocket_client_is_connected(impl_->client) ||
      len > kUplinkBufferBytes) {
    return false;
  }
  impl_->uplink[0] = kFrameUplinkAudio;
  std::memcpy(impl_->uplink + 1, opus, len);
  const int total = static_cast<int>(len + 1);
  const int sent =
      esp_websocket_client_send_bin(impl_->client, reinterpret_cast<const char*>(impl_->uplink),
                                    total, pdMS_TO_TICKS(kSendTimeoutMs));
  return sent == total;
}

bool AgentProtocol::SendVideoFrame(bool snapshot, uint8_t* buf, size_t jpeg_len) {
  std::lock_guard<std::mutex> lock(mutex_);
  if (impl_->client == nullptr || !esp_websocket_client_is_connected(impl_->client)) return false;
  buf[0] = snapshot ? kFrameUplinkSnapshot : kFrameUplinkVideo;
  const int total = static_cast<int>(jpeg_len + 1);
  const int sent = esp_websocket_client_send_bin(impl_->client, reinterpret_cast<const char*>(buf),
                                                 total, pdMS_TO_TICKS(kSendTimeoutMs));
  return sent == total;
}

}  // namespace agent
