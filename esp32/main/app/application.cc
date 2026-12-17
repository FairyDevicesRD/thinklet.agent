// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "app/application.h"

#include <algorithm>

#include "app/error_presentation.h"
#include "app/session_policy.h"
#include "board/atoms3r_cam_echo_base.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "net/hello_params.h"
#include "settings/serial_console.h"

namespace agent {
namespace {

constexpr char kTag[] = "application";

constexpr uint32_t kHelloAckTimeoutMs = 10000;  // hello.ack を待つ時間
constexpr uint32_t kConversationStartTimeoutMs = 10000;
constexpr uint32_t kReconnectBackoffInitialMs = 1000;  // 指数バックオフ 1s → 最大 10s
constexpr uint32_t kReconnectBackoffMaxMs = 10000;
constexpr int kWifiConnectTimeoutMs = 20000;
constexpr uint32_t kMainLoopMaxWaitMs = 1000;
// 古いボタン入力は捨てる(main が長く止まっている間の押下を、後から解釈しない)。
constexpr uint32_t kStaleButtonMs = 2000;
// 再接続中の単押しで「接続したら開始」を覚えておく時間。過ぎたら、無かったことにする。
constexpr uint32_t kStartAfterConnectMs = 10000;
constexpr char kAppVersion[] = "0.1.0";
constexpr uint32_t kUsPerMs = 1000;
constexpr uint32_t kHealthLogIntervalMs = 60000;

uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

}  // namespace

Application::Application() = default;

void Application::SetVolume(int level) {
  const bool changed = level != volume_;
  volume_ = level;
  audio_.SetVolume(level);
  if (changed) settings_.SetVolume(level);  // 変化したときだけ NVS に書く(フラッシュの消耗を避ける)
}

bool Application::TakeSnapshot(std::string* error) { return camera_.TakeSnapshot(error); }

DeviceStatus Application::Status() const {
  DeviceStatus s;
  s.volume = volume_;
  s.wifi_rssi_dbm = wifi_.rssi_dbm();
  s.uptime_s = static_cast<int>(esp_timer_get_time() / kUsPerMs / 1000);
  s.free_heap_bytes = static_cast<int>(esp_get_free_heap_size());
  return s;
}

void Application::Post(Event event) {
  {
    std::lock_guard<std::mutex> lock(queue_mutex_);
    queue_.push_back(std::move(event));
  }
  if (main_task_ != nullptr) xTaskNotifyGive(static_cast<TaskHandle_t>(main_task_));
}

void Application::SetState(DeviceState state, const std::string& detail) {
  if (!state_machine_.Transition(state)) {
    ESP_LOGW(kTag, "invalid transition %d -> %d (ignored)",
             static_cast<int>(state_machine_.state()), static_cast<int>(state));
    return;
  }
  ESP_LOGI(kTag, "STATE %d %s", static_cast<int>(state), detail.c_str());
  if (state == DeviceState::kConnectionError) start_after_connect_ = false;
  if ((state == DeviceState::kConnectionError || state == DeviceState::kSessionError) &&
      audio_ready_) {
    audio_.PlayEffect(Effect::kError);
  }
}

void Application::Run() {
  main_task_ = xTaskGetCurrentTaskHandle();
  Settings::InitStorage();
  settings_.Load();
  volume_ = settings_.volume();
  // 入力は、どれも ButtonGesture(単押し/長押し)に揃えて、同じイベントで main へ渡す。
  // 状態機械は、入力の種類(外付けボタン、シリアルコンソール)を知らない。
  auto post_gesture = [this](ButtonGesture gesture) {
    Event e;
    e.type = EventType::kButton;
    e.gesture = gesture;
    e.posted_ms = NowMs();
    Post(std::move(e));
  };
  // シリアルコンソールの talk(単押し)と end(長押し)は、デバッグ用に残す。
  StartSerialConsole(
      &settings_, [](int seconds) { WifiManager::SimulateOutage(seconds); }, post_gesture);

  if (!audio_.Init(
          [this](const uint8_t* packet, size_t len) { protocol_.SendAudio(packet, len); })) {
    SetState(DeviceState::kFatalError, "Echo Base not found");
    while (true) vTaskDelay(pdMS_TO_TICKS(kMainLoopMaxWaitMs));
  }
  audio_ready_ = true;
  // カメラの電源は、会話中だけ入れる。JPEG は、ストリーム(0x03)とスナップショット(0x04)で送る。
  camera_available_ = camera_.Init(
      [this](bool snapshot, uint8_t* buf, size_t jpeg_len) {
        return protocol_.SendVideoFrame(snapshot, buf, jpeg_len);
      },
      // take_photo のシャッター音(撮影の直前。origin の有無にかかわらず鳴らす。
      // 撮られたことを周囲に知らせるため。会話中は、マイクに入りうる)
      [this]() { audio_.PlayEffect(Effect::kShutter); });
  if (!camera_available_) {
    ESP_LOGE(kTag, "camera init failed (continuing without video; hello says video: none)");
  }
  audio_.SetVolume(volume_);
  if (!button_.Start(post_gesture)) ESP_LOGE(kTag, "button start failed");
  device_id_ = WifiManager::MacAddress();
  ESP_LOGI(kTag, "device id %s", device_id_.c_str());

  SetState(DeviceState::kConnecting, "Wi-Fi");
  if (!wifi_.Start(settings_.wifi_ssid(), settings_.wifi_password())) {
    SetState(DeviceState::kConnectionError,
             FormatError(ErrorFor(AppError::kWifiNotConfigured), false));
  } else if (!wifi_.WaitConnected(kWifiConnectTimeoutMs)) {
    SetState(DeviceState::kConnectionError, FormatError(ErrorFor(AppError::kWifiFailed), false));
  } else {
    ConnectWebSocket();
  }

  health_deadline_.Set(NowMs(), kHealthLogIntervalMs);
  while (true) {
    const uint32_t now = NowMs();
    uint32_t wait_ms = kMainLoopMaxWaitMs;
    for (const Deadline* d :
         {&reconnect_deadline_, &hello_deadline_, &start_deadline_, &health_deadline_}) {
      if (d->active()) wait_ms = std::min(wait_ms, d->RemainingMs(now) + 1);
    }
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(wait_ms));

    while (true) {
      Event event;
      {
        std::lock_guard<std::mutex> lock(queue_mutex_);
        if (queue_.empty()) break;
        event = std::move(queue_.front());
        queue_.pop_front();
      }
      HandleEvent(event);
    }
    HandleTimers(NowMs());
  }
}

void Application::ConnectWebSocket() {
  camera_
      .OnDisconnected();  // 前の接続の写真を、新しい接続に持ち越さない(Stop を通らない経路もある)
  ProtocolConfig cfg;
  cfg.url = settings_.server_url();
  cfg.token = settings_.device_token();
  cfg.device_id = device_id_;
  cfg.client_id = settings_.client_id();
  const uint32_t generation = ++ws_generation_;
  ws_active_ = true;
  ProtocolCallbacks cb;
  cb.on_connected = [this, generation]() {
    Event e;
    e.type = EventType::kWsConnected;
    e.generation = generation;
    Post(std::move(e));
  };
  cb.on_disconnected = [this, generation](DisconnectReason reason) {
    Event e;
    e.type = EventType::kWsDisconnected;
    e.reason = reason;
    e.generation = generation;
    Post(std::move(e));
  };
  cb.on_text = [this](std::string_view text) {
    ServerMessage m = ParseServerMessage(text);
    // 音声と同じ順序で処理するため、audio.flush と state は、ここ(WebSocket のタスク)で
    // AudioService へ伝える。
    if (m.type == MessageType::kAudioFlush) audio_.FlushPlayback();
    if (m.type == MessageType::kState) audio_.OnServerState(m.state);
    // conversation.started の直後に state: speaking
    // と音声が続いても、取りこぼさないように、ここで開始を伝える。
    if (m.type == MessageType::kConversationStarted && start_pending_.exchange(false)) {
      audio_.OnConversationStarted();
      camera_.OnConversationStarted();  // ここから、ストリーム(0x03)を送ってよい
    }
    Event e;
    e.type = EventType::kServerMessage;
    e.message = std::move(m);
    Post(std::move(e));
  };
  cb.on_downlink_audio = [this](const uint8_t* packet, size_t len) {
    audio_.PushDownlinkOpus(packet, len);
  };
  if (state_machine_.state() != DeviceState::kConnecting)
    SetState(DeviceState::kConnecting, "Server");
  ESP_LOGI(kTag, "connecting to %s", settings_.server_url().c_str());
  if (!protocol_.Start(cfg, std::move(cb))) ScheduleReconnect();
}

void Application::StopWebSocket() {
  ws_active_ = false;
  camera_.OnDisconnected();  // 保留中の写真を捨てる(会話の終わりでは捨てない。接続を捨てるときだけ)
  protocol_.Stop();
}

void Application::ScheduleReconnect() {
  const uint32_t delay_ms = reconnect_backoff_.NextDelayMs();
  reconnect_deadline_.Set(NowMs(), delay_ms);
  ESP_LOGI(kTag, "reconnect in %u ms", static_cast<unsigned>(delay_ms));
}

void Application::StartConversation() {
  start_pending_ = true;
  audio_.PlayEffect(
      Effect::kStart);  // started が来る前に、鳴らし終える(鳴り終わるまで、マイクは開かない)
  // カメラの開始(電源と初期化。約 0.8 秒)は、送信の前に設定する。サーバーが速いと、
  // conversation.started が、WebSocket のタスクから、この関数の途中で処理されるため(on_text)。
  camera_.OnConversationStart();
  if (!protocol_.SendText(BuildConversationStart(ConversationMode::kDefault))) {
    start_pending_ = false;
    camera_.OnConversationEnded();
    ESP_LOGW(kTag,
             "conversation.start send failed");  // Idle のまま(切断なら、すぐに再接続の処理が走る)
    return;
  }
  SetState(DeviceState::kConversationStarting, "");
  start_deadline_.Set(NowMs(), kConversationStartTimeoutMs);
}

void Application::StopConversation() {
  camera_.OnConversationEnded();
  protocol_.SendText(BuildConversationStop());
  EndConversationLocally();
}

void Application::EndConversationLocally() {
  start_deadline_.Cancel();
  start_pending_ = false;
  camera_.OnConversationEnded();  // カメラの電源を切る(Standby では止める)
  audio_.OnConversationEnded();
  audio_.FlushPlayback();
}

void Application::HandleEvent(const Event& event) {
  switch (event.type) {
    case EventType::kWsConnected:
      if (event.generation == ws_generation_ && ws_active_) HandleWsConnected();
      break;
    case EventType::kWsDisconnected:
      // 古い接続のイベント(Stop() が出す CLOSED など)や、同じ切断の2回目のイベントは、無視する
      if (event.generation == ws_generation_ && ws_active_) HandleWsDisconnected(event.reason);
      break;
    case EventType::kServerMessage:
      // 切った接続(hello のタイムアウトなど)から、遅れて届いたメッセージは、処理しない
      if (ws_active_) HandleServerMessage(event.message);
      break;
    case EventType::kPhotoDone:
      // 切断して、別の接続になっていたら、送る先が無い(call_id は前の接続のもの)
      if (event.generation != ws_generation_ || !ws_active_) break;
      protocol_.SendText(event.photo_ok ? BuildToolResultOk(event.call_id, "{}")
                                        : BuildToolResultError(event.call_id, event.photo_error));
      break;
    case EventType::kButton:
      if (static_cast<uint32_t>(NowMs() - event.posted_ms) > kStaleButtonMs) {
        ESP_LOGW(kTag, "stale button event dropped");
        break;
      }
      HandleInput(MapButton(state_machine_.state(), event.gesture));
      break;
  }
}

void Application::HandleWsConnected() {
  ESP_LOGI(kTag, "ws connected; sending hello");
  protocol_.SendText(BuildHello(MakeEsp32HelloParams(device_id_, kAppVersion, camera_available_)));
  hello_deadline_.Set(NowMs(), kHelloAckTimeoutMs);
}

void Application::PlayConnectionCue(ConnectionCue cue) {
  if (!audio_ready_) return;
  if (cue == ConnectionCue::kConnected) audio_.PlayEffect(Effect::kConnected);
  if (cue == ConnectionCue::kDisconnected) audio_.PlayEffect(Effect::kDisconnected);
}

void Application::HandleWsDisconnected(DisconnectReason reason) {
  ESP_LOGW(kTag, "ws disconnected reason=%d", static_cast<int>(reason));
  ++disconnect_count_;
  hello_deadline_.Cancel();
  // どうするかは、session_policy(host テストで検証)が決める。ここは、その実行。
  const DisconnectDecision decision =
      DecideOnDisconnect(state_machine_.state(), reason, !last_fatal_error_.empty());
  if (decision.enter_session_error) {
    EndConversationLocally();
    SetState(DeviceState::kSessionError,
             FormatError(ErrorFor(DisconnectReason::kTransport), false));
  }
  StopWebSocket();
  // 切断の音: エラーの音が鳴る切断(会話中、認証・置き換え・サーバーの
  // fatal)では、重ねて鳴らさない。
  const bool error_sounded = decision.enter_session_error ||
                             decision.action == DisconnectAction::kShowAuthError ||
                             decision.action == DisconnectAction::kShowReplacedError ||
                             decision.action == DisconnectAction::kShowServerFatalError;
  PlayConnectionCue(connection_cue_.OnDisconnected(error_sounded));
  switch (decision.action) {
    case DisconnectAction::kShowAuthError:
      SetState(DeviceState::kConnectionError,
               FormatError(ErrorFor(DisconnectReason::kAuthFailed), false));
      break;
    case DisconnectAction::kShowReplacedError:
      SetState(DeviceState::kConnectionError,
               FormatError(ErrorFor(DisconnectReason::kReplaced), false));
      break;
    case DisconnectAction::kShowServerFatalError:
      // error(fatal) の後の切断(bad_request、unsupported など)。再接続しても直らない。
      SetState(DeviceState::kConnectionError, FormatServerError(last_fatal_error_, false));
      last_fatal_error_.clear();
      break;
    case DisconnectAction::kReconnectFromIdle:
      SetState(DeviceState::kConnecting, "Reconnecting");
      ScheduleReconnect();
      break;
    case DisconnectAction::kReconnectKeepState:
      // SessionError の間も、裏で再接続する(tool_call を受けられるように。表示は人が閉じるまで残す)
      ScheduleReconnect();
      break;
    case DisconnectAction::kNone:
      break;
  }
}

void Application::HandleServerMessage(const ServerMessage& m) {
  switch (m.type) {
    case MessageType::kHelloAck:
      hello_deadline_.Cancel();
      reconnect_backoff_.Reset();
      if (m.has_video) camera_.SetVideoParams(m.video_fps, m.video_max_edge, m.video_jpeg_quality);
      ESP_LOGI(kTag, "hello.ack session=%s down=%dHz/%dms", m.session_id.c_str(),
               m.audio_down_sample_rate_hz, m.audio_down_frame_ms);
      switch (DecideOnHelloAck(state_machine_.state(), m.audio_down_sample_rate_hz,
                               m.audio_down_frame_ms)) {
        case HelloAckAction::kUnsupportedAudio:
          StopWebSocket();
          SetState(DeviceState::kConnectionError,
                   FormatError(ErrorFor(AppError::kUnsupportedAudio), false));
          break;
        case HelloAckAction::kGoIdle:
          PlayConnectionCue(connection_cue_.OnConnected());
          SetState(DeviceState::kIdle, "Press to talk");
          if (start_after_connect_) {
            start_after_connect_ = false;
            if (static_cast<uint32_t>(NowMs() - start_after_connect_ms_) <= kStartAfterConnectMs) {
              StartConversation();
            }
          }
          break;
        case HelloAckAction::kStay:
          PlayConnectionCue(connection_cue_.OnConnected());
          break;  // SessionError の表示は、人が閉じるまで残す
      }
      break;
    case MessageType::kConversationStarted:
      // 音声の開始(AudioService)は、WebSocket のタスクで済んでいる。ここは、状態と表示だけ。
      if (state_machine_.state() != DeviceState::kConversationStarting) break;
      start_deadline_.Cancel();
      SetState(DeviceState::kListening, "");
      break;
    case MessageType::kState: {
      const DeviceState next = NextStateFor(state_machine_.state(), m.state);
      if (next != state_machine_.state()) SetState(next, "");
      break;
    }
    case MessageType::kTranscript:
      ESP_LOGI(kTag, "transcript turn=%d role=%s final=%d text=%s", m.turn_id,
               m.role == TranscriptRole::kAgent ? "agent" : "user", m.final, m.text.c_str());
      break;  // 画面がないので、字幕は出さない(ログだけ)
    case MessageType::kAudioFlush:
      break;  // WebSocket のタスクで処理済み
    case MessageType::kToolCall:
      HandleToolCall(m);
      break;
    case MessageType::kError: {
      ESP_LOGW(kTag, "server error code=%s fatal=%d msg=%s", m.error_code.c_str(), m.fatal,
               m.error_message.c_str());
      switch (DecideOnServerError(state_machine_.state(), m.fatal, m.error_code)) {
        case ServerErrorAction::kStopAndIdleWithError:
          StopConversation();
          SetState(DeviceState::kIdle, FormatServerError(m.error_code, false));
          break;
        case ServerErrorAction::kIdleWithBusyNotice:
          // stop は送らない。開始のタイマーを止めて、マイクは開かない。自動で再試行しない。
          EndConversationLocally();
          SetState(DeviceState::kIdle, "Busy");
          audio_.PlayEffect(Effect::kBusy);
          break;
        case ServerErrorAction::kSessionError:
          EndConversationLocally();
          SetState(DeviceState::kSessionError, FormatServerError(m.error_code, false));
          break;
        case ServerErrorAction::kRememberFatal:
          last_fatal_error_ = m.error_code;  // この後の切断で、ConnectionError にする
          break;
        case ServerErrorAction::kIgnore:
          break;
      }
      break;
    }
    case MessageType::kConversationEnded:
      ESP_LOGI(kTag, "conversation.ended reason=%d", static_cast<int>(m.ended_reason));
      switch (DecideOnConversationEnded(state_machine_.state(), m.ended_reason)) {
        case EndedAction::kIdleWithPreemptNotice:
          // 他のデバイスが会話を始めたときは、終了の音を鳴らさない(相手のマイクに入るため)。
          // 画面がないので、通知は出さない。
          EndConversationLocally();
          SetState(DeviceState::kIdle, "preempted by another device");
          break;
        case EndedAction::kIdleWithEndSound:
          EndConversationLocally();
          audio_.PlayEffect(Effect::kEnd);
          SetState(DeviceState::kIdle, "Press to talk");
          break;
        case EndedAction::kIgnore:
          break;
      }
      break;
    case MessageType::kUnknown:
      ESP_LOGW(kTag, "unknown message type: %s (ignored)", m.error.c_str());
      break;
    case MessageType::kInvalid:
      ESP_LOGW(kTag, "invalid message: %s", m.error.c_str());
      break;
  }
}

void Application::HandleToolCall(const ServerMessage& m) {
  // origin 付き(他のデバイスのエージェントからの操作)でも、通常は効果音を鳴らさない(protocol
  // §3.2)。例外は take_photo だけ(シャッター音。カメラのタスクが鳴らす。
  // 撮られたことを周囲に知らせるため)。それ以外のツールでは、ここで効果音の関数を呼ばないこと。
  ESP_LOGI(kTag, "tool_call %s args=%s origin=%s", m.tool_name.c_str(), m.tool_args_json.c_str(),
           m.has_origin ? m.origin_device_id.c_str() : "-");
  if (m.tool_name == kTakePhotoTool) {
    if (camera_available_) {
      StartPhotoToolCall(m);
    } else {
      protocol_.SendText(BuildToolResultError(m.call_id, "camera not available"));
    }
    return;
  }
  const ToolResult r = ExecuteTool(*this, m.tool_name, m.tool_args_json);
  // origin 付きでも、通知は出さない(音を鳴らさない規則を維持する。画面の代替もしない)。
  protocol_.SendText(r.ok ? BuildToolResultOk(m.call_id, r.result_json)
                          : BuildToolResultError(m.call_id, r.error));
}

void Application::StartPhotoToolCall(const ServerMessage& m) {
  // 約 1 秒の電源投入で、main のループ(ボタン)を止めない。完了は kPhotoDone で戻る。
  const uint32_t generation = ws_generation_;
  const std::string call_id = m.call_id;
  std::string error;
  const bool accepted = camera_.RequestPhoto(
      [this, generation, call_id](bool ok, const std::string& photo_error) {
        Event e;
        e.type = EventType::kPhotoDone;
        e.generation = generation;
        e.call_id = call_id;
        e.photo_ok = ok;
        e.photo_error = photo_error;
        Post(std::move(e));
      },
      &error);
  if (!accepted) protocol_.SendText(BuildToolResultError(m.call_id, error));
}

void Application::HandleInput(InputEvent input) {
  ESP_LOGI(kTag, "input %d (state %d)", static_cast<int>(input),
           static_cast<int>(state_machine_.state()));
  switch (input) {
    case InputEvent::kNone:
      break;
    case InputEvent::kStartConversation:
      if (state_machine_.state() == DeviceState::kIdle) {
        StartConversation();
      } else {
        start_after_connect_ = true;  // 再接続中。接続が済むのを待ってから始める(期限つき)
        start_after_connect_ms_ = NowMs();
      }
      break;
    case InputEvent::kInterrupt:
      audio_.FlushPlayback();  // 再生キューを破棄する(サーバーには interrupt を送る)
      protocol_.SendText(BuildInterrupt());
      break;
    case InputEvent::kEnd:
      StopConversation();
      audio_.PlayEffect(Effect::kEnd);
      SetState(DeviceState::kIdle, "Press to talk");
      break;
    case InputEvent::kRetry:
      StopWebSocket();
      reconnect_deadline_.Cancel();
      last_fatal_error_.clear();
      reconnect_backoff_.Reset();
      SetState(DeviceState::kConnecting, "Retry");
      if (!wifi_.connected()) {
        wifi_.Start(settings_.wifi_ssid(), settings_.wifi_password());
        wifi_.WaitConnected(kWifiConnectTimeoutMs);
      }
      ConnectWebSocket();
      break;
    case InputEvent::kDismiss:
      if (protocol_.connected()) {
        SetState(DeviceState::kIdle, "Press to talk");
      } else {
        reconnect_deadline_.Cancel();
        SetState(DeviceState::kConnecting, "Reconnecting");
        ConnectWebSocket();
      }
      break;
  }
}

void Application::HandleTimers(uint32_t now_ms) {
  if (reconnect_deadline_.Due(now_ms)) {
    reconnect_deadline_.Cancel();
    ConnectWebSocket();
  }
  if (health_deadline_.Due(now_ms)) {
    health_deadline_.Set(now_ms, kHealthLogIntervalMs);
    // 長時間の安定性(接続の切れた回数、空きメモリの推移)を、後から調べるための記録
    ESP_LOGI(kTag,
             "HEALTH uptime_s=%u state=%d disconnects=%u rssi=%d heap_free=%u internal_free=%u "
             "min_free=%u",
             static_cast<unsigned>(now_ms / 1000), static_cast<int>(state_machine_.state()),
             static_cast<unsigned>(disconnect_count_), wifi_.rssi_dbm(),
             static_cast<unsigned>(esp_get_free_heap_size()),
             static_cast<unsigned>(heap_caps_get_free_size(MALLOC_CAP_INTERNAL)),
             static_cast<unsigned>(esp_get_minimum_free_heap_size()));
  }
  if (hello_deadline_.Due(now_ms)) {
    hello_deadline_.Cancel();
    ESP_LOGW(kTag, "hello.ack timeout");
    StopWebSocket();
    SetState(DeviceState::kConnectionError, FormatError(ErrorFor(AppError::kHelloTimeout), false));
  }
  if (start_deadline_.Due(now_ms)) {
    start_deadline_.Cancel();
    ESP_LOGW(kTag, "conversation.started timeout");
    StopConversation();
    SetState(DeviceState::kIdle, "Start timeout");
  }
}

}  // namespace agent
