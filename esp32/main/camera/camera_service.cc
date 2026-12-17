// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "camera/camera_service.h"

#include <algorithm>
#include <memory>

#include "board/atoms3r_cam_echo_base.h"
#include "camera/power_up_sequence.h"
#include "driver/gpio.h"
#include "esp_camera.h"
#include "esp_heap_caps.h"
#include "esp_jpeg_enc.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace agent {
namespace {

constexpr char kTag[] = "camera";

constexpr uint8_t kPriority = 4;
constexpr uint32_t kStackBytes = 12288;
// busy などは、start
// を送った直後に来る。電源を入れる前に、これだけ待って、会話が続いているかを確認する
// (conversation.started までは通常 1 秒以上かかるので、準備の完了は間に合う)。
constexpr uint32_t kPowerGraceMs = 200;
constexpr uint32_t kPowerSettleMs = 500;  // POWER_N を Low にしてから、カメラの初期化まで(公式の例)
constexpr size_t kFrameBufferHeaderBytes = 1;  // 先頭の種別バイト(0x03/0x04)
constexpr size_t kJpegMaxBytes = 96 * 1024;  // 640x480 の JPEG(S0 の実測 11〜26KB)に、十分な大きさ
constexpr uint32_t kIdleWaitMs = 500;
constexpr uint32_t kMinWaitMs = 10;
constexpr uint32_t kPhotoPollMs = 50;  // 写真の保留中に、状態を見る間隔
constexpr int kFrameBufferCount = 2;
// take_photo の期限(サーバーの tool_timeout_ms 15 秒より、十分短い)。過ぎたら 0x04 を送らない
// (遅れて届いた 0x04 が、次の呼び出しに付かないように。protocol §5.3)。
constexpr uint32_t kPhotoTimeoutMs = 5000;
// 電源投入の直後は、露出が安定していない。捨てるフレーム数(実機で調整する)。
constexpr int kPhotoDiscardFrames = 3;

struct FreeDeleter {
  void operator()(void* p) const { heap_caps_free(p); }
};

uint32_t NowMs() { return static_cast<uint32_t>(esp_timer_get_time() / 1000); }

framesize_t SensorFrameSize(const FrameSize& size) {
  if (size.width >= 640) return FRAMESIZE_VGA;
  if (size.width >= 320) return FRAMESIZE_QVGA;
  return FRAMESIZE_QQVGA;
}

}  // namespace

struct CameraService::Hw {
  jpeg_enc_handle_t encoder = nullptr;
  std::unique_ptr<uint8_t, FreeDeleter> out;  // [種別 1 バイト][JPEG]
};

CameraService::CameraService() = default;
CameraService::~CameraService() = default;

bool CameraService::Init(FrameSink sink, ShutterHook shutter) {
  sink_ = std::move(sink);
  shutter_ = std::move(shutter);
  hw_ = std::make_unique<Hw>();  // 起動時に 1 回だけ(プログラムの間、生かす)
  hw_->out.reset(static_cast<uint8_t*>(
      heap_caps_malloc(kFrameBufferHeaderBytes + kJpegMaxBytes, MALLOC_CAP_SPIRAM)));
  if (!hw_->out) {
    ESP_LOGE(kTag, "out buffer allocation failed");
    return false;
  }
  // カメラの電源は、既定で切っておく(GPIO18 = High)。
  gpio_config_t io = {};
  io.pin_bit_mask = 1ULL << board::kCamPowerNGpio;
  io.mode = GPIO_MODE_OUTPUT;
  ESP_ERROR_CHECK(gpio_config(&io));
  ESP_ERROR_CHECK(gpio_set_level(board::kCamPowerNGpio, 1));
  TaskHandle_t handle = nullptr;
  xTaskCreate(&CameraService::TaskEntry, "camera", kStackBytes, this, kPriority, &handle);
  task_ = handle;
  return task_ != nullptr;
}

void CameraService::SetVideoParams(int fps, int max_edge, int jpeg_quality) {
  std::lock_guard<std::mutex> lock(state_mutex_);
  if (fps > 0) fps_ = fps;
  if (max_edge > 0) max_edge_ = max_edge;
  if (jpeg_quality > 0) jpeg_quality_ = std::min(jpeg_quality, 100);
}

void CameraService::Wake() {
  if (task_ != nullptr) xTaskNotifyGive(static_cast<TaskHandle_t>(task_));
}

void CameraService::OnConversationStart() {
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    gate_.OnConversationStart();
  }
  Wake();
}

void CameraService::OnConversationStarted() {
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    gate_.OnConversationStarted();
  }
  Wake();
}

void CameraService::OnConversationEnded() {
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    gate_.OnConversationEnded();
  }
  Wake();
  // 送信中のフレームがあれば、その完了を待つ(以後の確認は、閉じたゲートで、すべて拒否される)。
  std::lock_guard<std::mutex> barrier(send_mutex_);
}

void CameraService::TaskEntry(void* self) { static_cast<CameraService*>(self)->Loop(); }

void CameraService::Loop() {
  uint32_t next_frame_ms = 0;
  while (true) {
    bool want_on;
    bool stream;
    bool should_power_on;
    bool photo_pending;
    uint32_t photo_seq;
    uint32_t interval_ms;
    {
      std::lock_guard<std::mutex> lock(state_mutex_);
      want_on = gate_.WantCameraOn();
      stream = gate_.StreamAllowed();
      should_power_on = gate_.ShouldPowerOn(powered_);
      photo_pending = gate_.PhotoPending();
      photo_seq = photo_seq_;
      interval_ms = FrameIntervalMs(fps_);
    }
    if (should_power_on) {
      if (photo_pending) {
        ESP_LOGI(kTag, "photo #%u: powering on the camera", static_cast<unsigned>(photo_seq));
      }
      {
        std::lock_guard<std::mutex> lock(state_mutex_);
        gate_.OnPowerAttempted();
      }
      const bool ok = PowerOn();
      std::lock_guard<std::mutex> lock(state_mutex_);
      gate_.OnCameraReady(ok);
      continue;  // 準備の間に、会話が終わったかもしれない。状態を読み直す
    }
    if (photo_pending) {
      ServicePhoto();  // 撮れる・期限切れ・電源の失敗のどれかを、ここで処理する
    }
    if (!want_on && powered_) {
      {
        std::lock_guard<std::mutex> lock(state_mutex_);
        gate_.OnCameraReady(false);  // 先に、使えないことにする(スナップショットを止める)
      }
      PowerOff();
      continue;
    }
    uint32_t wait_ms = kIdleWaitMs;
    if (photo_pending) wait_ms = kPhotoPollMs;  // 写真の準備(電源投入など)を、短い間隔で見る
    if (powered_ && stream) {
      const uint32_t now = NowMs();
      if (static_cast<int32_t>(now - next_frame_ms) >= 0) {
        std::string error;
        std::lock_guard<std::mutex> lock(camera_mutex_);
        if (!CaptureAndSend(Kind::kStream, /*fresh=*/false, &error)) {
          ESP_LOGW(kTag, "stream frame dropped: %s", error.c_str());
        }
        next_frame_ms = NowMs() + interval_ms;
      }
      wait_ms = std::max<uint32_t>(kMinWaitMs, next_frame_ms - NowMs());
    }
    ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(wait_ms));
  }
}

bool CameraService::PowerOn() {
  FrameSize size;
  int quality;
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    size = ChooseFrameSize(max_edge_);
    quality = jpeg_quality_;
  }
  std::lock_guard<std::mutex> lock(camera_mutex_);
  const int64_t t0 = esp_timer_get_time();

  // 順序と、会話の状態の再確認は、RunPowerUp(host テスト済み)。会話の外に、電源を入れない。
  PowerUpSteps steps;
  steps.conversation_active = [this] {
    std::lock_guard<std::mutex> state_lock(state_mutex_);
    return gate_.WantCameraOn();
  };
  steps.wait_ms = [](uint32_t ms) { vTaskDelay(pdMS_TO_TICKS(ms)); };
  steps.power_on = [] {
    ESP_ERROR_CHECK(gpio_set_level(board::kCamPowerNGpio, 0));  // Low でカメラの電源が入る
  };
  steps.power_off = [] { ESP_ERROR_CHECK(gpio_set_level(board::kCamPowerNGpio, 1)); };
  steps.deinit = [this] {
    jpeg_enc_close(hw_->encoder);
    hw_->encoder = nullptr;
    esp_camera_deinit();
  };
  steps.init = [this, size, quality] { return InitCameraAndEncoder(size, quality); };
  const PowerUpResult result = RunPowerUp(steps, kPowerGraceMs, kPowerSettleMs);
  if (result != PowerUpResult::kReady) {
    ESP_LOGI(kTag, "power up not completed (%d)", static_cast<int>(result));
    return false;
  }
  frame_size_ = size;
  powered_ = true;
  ESP_LOGI(kTag, "camera ready %dx%d q%d (%lld ms)", size.width, size.height, quality,
           static_cast<long long>((esp_timer_get_time() - t0) / 1000));
  return true;
}

bool CameraService::InitCameraAndEncoder(const FrameSize& size, int quality) {
  camera_config_t c = {};
  c.pin_pwdn = -1;
  c.pin_reset = -1;
  c.pin_xclk = board::kCamXclkGpio;
  c.pin_sccb_sda = board::kCamSccbSdaGpio;
  c.pin_sccb_scl = board::kCamSccbSclGpio;
  c.pin_d0 = board::kCamD0Gpio;
  c.pin_d1 = board::kCamD1Gpio;
  c.pin_d2 = board::kCamD2Gpio;
  c.pin_d3 = board::kCamD3Gpio;
  c.pin_d4 = board::kCamD4Gpio;
  c.pin_d5 = board::kCamD5Gpio;
  c.pin_d6 = board::kCamD6Gpio;
  c.pin_d7 = board::kCamD7Gpio;
  c.pin_vsync = board::kCamVsyncGpio;
  c.pin_href = board::kCamHrefGpio;
  c.pin_pclk = board::kCamPclkGpio;
  c.xclk_freq_hz = board::kCamXclkHz;
  c.ledc_timer = LEDC_TIMER_0;
  c.ledc_channel = LEDC_CHANNEL_0;
  c.pixel_format =
      PIXFORMAT_YUV422;  // GC0308 は JPEG を出せない。YUV422 を、esp_new_jpeg で変換する
  c.frame_size = SensorFrameSize(size);
  c.jpeg_quality = 12;  // 使わない(センサーの JPEG は使わない)
  c.fb_count = kFrameBufferCount;
  c.fb_location = CAMERA_FB_IN_PSRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  // SCCB は、esp32-camera が I2C_NUM_1 に自分で作る(音声は I2C_NUM_0)。
  const esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    ESP_LOGE(kTag, "esp_camera_init failed: %s", esp_err_to_name(err));
    return false;
  }
  jpeg_enc_config_t jc = DEFAULT_JPEG_ENC_CONFIG();
  jc.width = size.width;
  jc.height = size.height;
  jc.src_type = JPEG_PIXEL_FORMAT_YCbYCr;  // YUV422(YUYV)
  jc.subsampling = JPEG_SUBSAMPLE_420;
  jc.quality = static_cast<uint8_t>(quality);
  jc.rotate = JPEG_ROTATE_0D;
  jc.task_enable = false;
  if (jpeg_enc_open(&jc, &hw_->encoder) != JPEG_ERR_OK) {
    ESP_LOGE(kTag, "jpeg_enc_open failed");
    esp_camera_deinit();
    return false;
  }
  return true;
}

void CameraService::PowerOff() {
  std::lock_guard<std::mutex> lock(camera_mutex_);
  if (!powered_) return;
  if (hw_->encoder != nullptr) {
    jpeg_enc_close(hw_->encoder);
    hw_->encoder = nullptr;
  }
  esp_camera_deinit();
  ESP_ERROR_CHECK(gpio_set_level(board::kCamPowerNGpio, 1));
  powered_ = false;
  ESP_LOGI(kTag, "camera off");
}

bool CameraService::CaptureAndSend(Kind kind, bool fresh, std::string* error) {
  if (!powered_ || hw_->encoder == nullptr) {
    *error = "camera not ready";
    return false;
  }
  camera_fb_t* fb = esp_camera_fb_get();
  // スナップショット・写真は、呼ばれた後の新しいフレームを使う。写真は、電源投入の直後の露出が
  // 安定していないので、数枚捨てる。
  const int discard = kind == Kind::kPhoto ? kPhotoDiscardFrames : (fresh ? 1 : 0);
  for (int i = 0; fb != nullptr && i < discard; ++i) {
    esp_camera_fb_return(fb);
    fb = esp_camera_fb_get();
  }
  if (fb == nullptr) {
    *error = "camera capture failed";
    return false;
  }
  uint8_t* out = hw_->out.get();
  int jpeg_len = 0;
  const uint32_t encode_start_ms = NowMs();
  const jpeg_error_t je =
      jpeg_enc_process(hw_->encoder, fb->buf, static_cast<int>(fb->len),
                       out + kFrameBufferHeaderBytes, static_cast<int>(kJpegMaxBytes), &jpeg_len);
  esp_camera_fb_return(fb);
  if (je != JPEG_ERR_OK || jpeg_len <= 0) {
    *error = "jpeg encode failed";
    return false;
  }
  if (kind == Kind::kPhoto) {
    ESP_LOGI(kTag, "photo #%u captured: %d bytes JPEG (discarded %d frames, encode %u ms)",
             static_cast<unsigned>(active_photo_seq_), jpeg_len, kPhotoDiscardFrames,
             static_cast<unsigned>(NowMs() - encode_start_ms));
  }
  // エンコード中に会話が終わったら、送らずに捨てる。確認から送信の完了まで send_mutex_
  // を持つので、OnConversationEnded() の後に、フレームは送られない。
  std::lock_guard<std::mutex> send_lock(send_mutex_);
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    bool allowed = false;
    switch (kind) {
      case Kind::kStream:
        allowed = gate_.StreamAllowed();
        break;
      case Kind::kSnapshot:
        allowed = gate_.SnapshotAllowed();
        break;
      case Kind::kPhoto:
        // 処理中の要求が、まだ保留中の要求であること(切断をまたいで、別の要求に付けない)
        allowed = gate_.PhotoAllowed() && photo_seq_ == active_photo_seq_;
        // 期限を過ぎたら送らない(遅れた 0x04 が、次の呼び出しに付かないように)
        if (allowed && static_cast<int32_t>(NowMs() - photo_deadline_ms_) > 0) {
          *error = "photo timed out";
          return false;
        }
        break;
    }
    if (!allowed) {
      *error = kind == Kind::kPhoto ? "photo cancelled" : "conversation ended";
      return false;
    }
  }
  const uint32_t send_start_ms = NowMs();
  if (!sink_ || !sink_(kind != Kind::kStream, out, static_cast<size_t>(jpeg_len))) {
    *error = "send failed";
    return false;
  }
  if (kind == Kind::kPhoto) {
    ESP_LOGI(kTag, "photo #%u 0x04 sent: %d bytes (send %u ms)",
             static_cast<unsigned>(active_photo_seq_), jpeg_len,
             static_cast<unsigned>(NowMs() - send_start_ms));
  }
  return true;
}

bool CameraService::TakeSnapshot(std::string* error) {
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    if (!gate_.SnapshotAllowed()) {
      *error = "camera not ready";
      return false;
    }
  }
  std::lock_guard<std::mutex> lock(camera_mutex_);
  return CaptureAndSend(Kind::kSnapshot, /*fresh=*/true, error);
}

bool CameraService::RequestPhoto(PhotoDone done, std::string* error) {
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    if (!gate_.OnPhotoRequested()) {
      *error = "camera busy";
      ESP_LOGW(kTag, "photo rejected: camera busy (request #%u still pending)",
               static_cast<unsigned>(photo_seq_));
      return false;
    }
    photo_done_ = std::move(done);
    ++photo_seq_;
    photo_requested_ms_ = NowMs();
    photo_deadline_ms_ = photo_requested_ms_ + kPhotoTimeoutMs;
    ESP_LOGI(kTag, "photo #%u accepted (deadline %u ms)", static_cast<unsigned>(photo_seq_),
             static_cast<unsigned>(kPhotoTimeoutMs));
  }
  Wake();
  return true;
}

void CameraService::OnDisconnected() {
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    if (gate_.PhotoPending()) {
      ESP_LOGW(kTag, "photo #%u dropped: disconnected", static_cast<unsigned>(photo_seq_));
    }
    gate_.OnDisconnected();
    photo_done_ = nullptr;  // 結果を送る先が無い。done は呼ばない
  }
  Wake();
  std::lock_guard<std::mutex> barrier(send_mutex_);  // 送信中の写真の完了を待つ
}

void CameraService::FinishPhoto(uint32_t seq, bool ok, const std::string& error) {
  PhotoDone done;
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    if (seq != photo_seq_ || !gate_.PhotoPending()) return;  // 切断などで、すでに捨てられた
    done = std::move(photo_done_);
    photo_done_ = nullptr;
    gate_.OnPhotoDone();  // 成功・失敗・期限切れのどれでも、必ず戻す
    const unsigned total_ms = static_cast<unsigned>(NowMs() - photo_requested_ms_);
    if (ok) {
      ESP_LOGI(kTag, "photo #%u done ok (%u ms since request)", static_cast<unsigned>(seq),
               total_ms);
    } else {
      ESP_LOGW(kTag, "photo #%u failed: %s (%u ms since request)", static_cast<unsigned>(seq),
               error.c_str(), total_ms);
    }
  }
  if (done) done(ok, error);
}

void CameraService::ServicePhoto() {
  bool allowed;
  bool attempted;
  bool expired;
  uint32_t seq;
  {
    std::lock_guard<std::mutex> lock(state_mutex_);
    if (!gate_.PhotoPending()) return;  // 切断で、捨てられた
    seq = photo_seq_;
    active_photo_seq_ = seq;
    allowed = gate_.PhotoAllowed();
    attempted = gate_.PowerAttempted();
    expired = static_cast<int32_t>(NowMs() - photo_deadline_ms_) > 0;
  }
  if (expired) {
    FinishPhoto(seq, false, "photo timed out");
    return;
  }
  if (!allowed) {
    // 電源投入を試みて、準備できなかった(失敗しても、繰り返さない)
    if (attempted && !powered_) FinishPhoto(seq, false, "camera not ready");
    return;
  }
  ESP_LOGI(kTag, "photo #%u: shutter", static_cast<unsigned>(seq));
  if (shutter_) shutter_();  // 撮影の直前に、シャッター音(他のデバイスからでも鳴らす)
  std::string error;
  bool ok;
  {
    std::lock_guard<std::mutex> lock(camera_mutex_);
    ok = CaptureAndSend(Kind::kPhoto, /*fresh=*/true, &error);
  }
  FinishPhoto(seq, ok, error);
}

}  // namespace agent
