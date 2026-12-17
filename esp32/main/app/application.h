// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_APPLICATION_H_
#define MAIN_APP_APPLICATION_H_

// 全体の調停。状態機械、入力、通信、音声、UI を、イベントで結ぶ。
// 各モジュールは互いを直接呼ばず、イベント(キュー + 通知)で main タスクへ渡す。
// 例外: 音声の順序を守るため、audio.flush と state だけは、WebSocket のタスクで AudioService
// へ直接伝える (下りの音声と、同じ順序で処理するため)。

#include <atomic>
#include <deque>
#include <mutex>
#include <string>

#include "app/connection_cue.h"
#include "app/deadline.h"
#include "app/device_state_machine.h"
#include "app/reconnect_backoff.h"
#include "audio/audio_service.h"
#include "camera/camera_service.h"
#include "input/button_mapping.h"
#include "input/button_service.h"
#include "net/agent_protocol.h"
#include "net/message_codec.h"
#include "net/wifi_manager.h"
#include "settings/settings.h"
#include "tools/tool_registry.h"

namespace agent {

class Application : private DeviceControl {
 public:
  Application();
  // 初期化して、イベントループを回す(戻らない)。
  void Run();

 private:
  enum class EventType { kWsConnected, kWsDisconnected, kServerMessage, kButton, kPhotoDone };

  struct Event {
    EventType type = EventType::kButton;
    DisconnectReason reason = DisconnectReason::kTransport;
    uint32_t generation = 0;  // どの接続のイベントか(古い接続のイベントは、無視する)
    ServerMessage message;
    ButtonGesture gesture = ButtonGesture::kSingle;
    uint32_t posted_ms = 0;  // kButton: 押された時刻(古い入力を捨てるため)
    // kPhotoDone: 写真の完了(0x04 を送った後)。main が tool_result を送る(0x04 が先、結果が後)。
    std::string call_id;
    bool photo_ok = false;
    std::string photo_error;
  };

  // DeviceControl(端末操作ツールが使う)
  int volume() const override { return volume_; }
  void SetVolume(int level) override;
  DeviceStatus Status() const override;
  bool TakeSnapshot(std::string* error) override;

  void Post(Event event);

  // 状態
  void SetState(DeviceState state, const std::string& detail = "");
  void ConnectWebSocket();
  void StopWebSocket();
  void ScheduleReconnect();
  void StartConversation();
  // conversation.stop を送って、会話を終える。映像のゲートを、stop の前に閉じる(stop の後に、
  // 0x03 / 0x04 が届かないように)。
  void StopConversation();
  void EndConversationLocally();

  // イベント
  void HandleEvent(const Event& event);
  void HandleWsConnected();
  void PlayConnectionCue(ConnectionCue cue);
  void HandleWsDisconnected(DisconnectReason reason);
  void HandleServerMessage(const ServerMessage& m);
  void HandleToolCall(const ServerMessage& m);
  // take_photo(非同期)。カメラのタスクに頼み、完了は kPhotoDone で main へ戻る。
  void StartPhotoToolCall(const ServerMessage& m);
  void HandleInput(InputEvent input);
  void HandleTimers(uint32_t now_ms);

  DeviceStateMachine state_machine_;
  Settings settings_;
  WifiManager wifi_;
  AudioService audio_;
  CameraService camera_;
  ConnectionCuePolicy connection_cue_;
  ButtonService button_;  // 外付けボタン(HY2.0 の GPIO2)
  AgentProtocol protocol_;
  std::string device_id_;

  std::mutex queue_mutex_;
  std::deque<Event> queue_;
  void* main_task_ = nullptr;  // TaskHandle_t

  // タイマー(main のイベントループで判定する)
  Deadline reconnect_deadline_;
  Deadline hello_deadline_;
  Deadline start_deadline_;
  ReconnectBackoff reconnect_backoff_;
  Deadline
      health_deadline_;  // 一定間隔で、メモリと接続の状況をログに出す(長時間の安定性の確認。R23)
  uint32_t disconnect_count_ = 0;
  uint32_t ws_generation_ = 0;
  bool ws_active_ = false;  // 接続を開始していて、まだ切断を処理していない
  // conversation.start を送ってから、conversation.started を受けるまで。WebSocket のタスクが、
  // started を、音声や state と同じ順序で AudioService へ伝えるために使う。
  std::atomic<bool> start_pending_{false};
  std::string last_fatal_error_;  // 待機中に受けた error(fatal)。切断の後、再接続せずに表示する
  uint32_t start_after_connect_ms_ = 0;
  bool start_after_connect_ = false;  // 再接続中に単押しされた。接続が済んだら会話を始める
  int volume_ = 60;
  bool audio_ready_ = false;
  bool camera_available_ =
      false;  // camera_.Init() が成功した(hello の video / take_snapshot に反映)
};

}  // namespace agent

#endif  // MAIN_APP_APPLICATION_H_
