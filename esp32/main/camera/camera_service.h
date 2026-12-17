// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_CAMERA_CAMERA_SERVICE_H_
#define MAIN_CAMERA_CAMERA_SERVICE_H_

// カメラ(GC0308)の電源・取り込み・JPEG の作成・送出(protocol §2、§5.3)。
//   - 電源は、会話中だけ入れる(VideoGate の規則。app/video_gate.h)。準備は、専用のタスクで行う。
//   - ストリーム(0x03): conversation.started の後、サーバーの fps で、最新のフレームを JPEG
//   にして送る。
//   - スナップショット(0x04): take_snapshot で 1 枚撮り、同じ呼び出しの中で送る(その後に
//   tool_result)。
// JPEG の作成は esp_new_jpeg(S0 の実測: 640x480 で 65〜93ms)。バッファは、起動時に PSRAM へ確保し、
// 使い回す(フレームごとに確保しない)。
//   - 写真(0x04): take_photo。会話の外でも、電源を入れて 1 枚撮って送り、電源を切る(RequestPhoto)。
//     撮影の一連は、カメラのタスクが持つ(呼び出し側を止めない)。期限は 5 秒。
// 他のタスクから呼べるのは、OnXxx / SetVideoParams / TakeSnapshot / RequestPhoto(内部で排他する)。

#include <atomic>
#include <functional>
#include <memory>
#include <mutex>
#include <string>

#include "app/video_gate.h"

namespace agent {

class CameraService {
 public:
  // JPEG 1 枚の送信先。buf[0] は、先頭の種別バイト(0x03/0x04)のために空けてあり、buf[1..jpeg_len]
  // が JPEG。送信できたら true。
  using FrameSink = std::function<bool(bool snapshot, uint8_t* buf, size_t jpeg_len)>;

  // 写真の完了通知(カメラのタスクから呼ばれる。0x04 を送った後)。ok=false のとき、error に理由。
  using PhotoDone = std::function<void(bool ok, const std::string& error)>;
  // シャッター音を鳴らす(撮影の直前に、カメラのタスクから呼ぶ)。
  using ShutterHook = std::function<void()>;

  CameraService();
  ~CameraService();  // Hw を、ここで完全な型にしないため、.cc で定義する

  // バッファの確保とタスクの起動。カメラの電源は、まだ入れない。失敗したら
  // false(映像なしで続ける)。
  bool Init(FrameSink sink, ShutterHook shutter);

  // hello.ack の
  // video(fps、max_edge、jpeg_quality)。次の会話から有効になる(電源を入れるときに反映)。
  void SetVideoParams(int fps, int max_edge, int jpeg_quality);

  void OnConversationStart();    // conversation.start を送った(電源を入れ始める)
  void OnConversationStarted();  // conversation.started を受けた(ストリームを始める)
  // 会話が終わった/開始に失敗した(電源を切る)。ゲートを閉じ、送信中のフレームの完了を待つ。
  // conversation.stop を送る前に呼ぶ(stop の後に映像が届かないように)。
  void OnConversationEnded();

  // 1 枚撮って 0x04 で送る。会話中で、カメラの準備ができていなければ、false(error に理由)。
  bool TakeSnapshot(std::string* error);

  // 写真の撮影を頼む(非同期)。受け付けたら true。撮影中の 2 件目は false("camera busy")。
  // 受け付けたら、done が、成功・失敗・期限切れのどれでも、1 回だけ呼ばれる(切断を除く)。
  bool RequestPhoto(PhotoDone done, std::string* error);
  // 切断した。保留中の写真を捨てる(done は呼ばない。tool_result を送る先が無い)。
  void OnDisconnected();

 private:
  struct Hw;  // esp32-camera と esp_new_jpeg のハンドル(ESP-IDF のヘッダを、ここに出さない)

  static void TaskEntry(void* self);
  void Loop();
  // タスクから。猶予 → GPIO18 を Low → 約 0.5 秒待つ → 初期化。各段階の前に、会話が続いているかを
  // 確認する(power_up_sequence.h)。準備できたら true。
  bool PowerOn();
  bool InitCameraAndEncoder(const FrameSize& size, int quality);  // カメラとエンコーダを開く
  void PowerOff();                                                // タスクから
  // 最新のフレームを JPEG にして送る。camera_mutex_ を持った状態で呼ぶ。
  enum class Kind { kStream, kSnapshot, kPhoto };
  bool CaptureAndSend(Kind kind, bool fresh, std::string* error);
  // 写真の処理(Loop から)。保留中の写真があれば、撮る・期限切れ・失敗の通知をする。
  void ServicePhoto();
  // seq の要求がまだ保留中のときだけ完了する(切断をまたいで、別の要求を終わらせない)。
  void FinishPhoto(uint32_t seq, bool ok, const std::string& error);
  void Wake();

  FrameSink sink_;
  ShutterHook shutter_;
  void* task_ = nullptr;  // TaskHandle_t

  std::mutex state_mutex_;  // gate_ と、次の会話の設定
  VideoGate gate_;
  PhotoDone photo_done_;  // 保留中の写真の完了通知(state_mutex_ で守る)
  uint32_t photo_deadline_ms_ = 0;
  uint32_t photo_requested_ms_ = 0;  // 要求を受けた時刻(所要時間のログ用)
  uint32_t photo_seq_ = 0;           // 要求ごとの連番(state_mutex_ で守る)
  uint32_t active_photo_seq_ = 0;    // カメラのタスクが処理中の要求(タスクだけが書く)
  int fps_ = 1;
  int max_edge_ = 640;
  int jpeg_quality_ = 70;

  // ゲートの確認から送信の完了までを直列にする。OnConversationEnded() は、ゲートを閉じた後に、
  // これを取って放す(送信中のフレームの完了を待つ)ので、その後に 0x03 / 0x04 は出ない。
  std::mutex send_mutex_;
  std::mutex camera_mutex_;  // カメラ、エンコーダ、バッファの使用(ストリームと snapshot の排他)
  bool powered_ = false;     // タスクだけが書く
  FrameSize frame_size_;
  std::unique_ptr<Hw> hw_;
};

}  // namespace agent

#endif  // MAIN_CAMERA_CAMERA_SERVICE_H_
