// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_VIDEO_GATE_H_
#define MAIN_APP_VIDEO_GATE_H_

// 映像(カメラ)を、いつ送ってよいかの規則(protocol/01-protocol.md §2、§3.2、§5.3、§7)。
//   - カメラの電源は、会話中だけ入れる(conversation.start を送ったときから、会話が終わるまで)。
//     準備(電源 + 初期化。約 0.8 秒)を、conversation.start から conversation.started
//     までの間に済ませる。
//   - 0x03(ストリーム)は、conversation.started を受けてから、カメラが準備できている間だけ送る。
//   - 0x04(take_snapshot の応答)も、同じ条件(会話中で、カメラが準備できている)。
//   - Standby では、カメラを止める。映像も送らない。
//   - take_photo(単発の撮影)は、会話の外でも、カメラの電源を入れて 1 枚撮り、0x04 で送る。
// ESP-IDF に依存しない(host テストで検証する)。スレッドの排他は、呼び出し側(CameraService)が行う。

#include <cstdint>

namespace agent {

class VideoGate {
 public:
  // conversation.start を送った(カメラの電源を入れ始める)。
  void OnConversationStart();
  // conversation.started を受けた(ここから 0x03 を送ってよい)。
  void OnConversationStarted();
  // 会話が終わった、または開始に失敗した(busy、live_unavailable、タイムアウト、切断など)。
  void OnConversationEnded();
  // カメラの準備ができた/電源を切った。
  void OnCameraReady(bool ready);

  // 単発の撮影(take_photo)。会話の外でも、他のデバイスから撮れる。撮影中の 2 件目は拒否
  // (false。"camera busy")。電源の試みも戻す(会話の後の待機中でも、電源を入れ直せるように)。
  bool OnPhotoRequested();
  // 成功・失敗・期限切れ・切断のどれでも、必ず呼ぶ(photo_pending_ を残さない)。
  void OnPhotoDone();
  // 切断した。保留中の撮影を捨てる(会話の終わりでは捨てない。切断だけ)。
  void OnDisconnected();

  // 電源を入れる試みの管理。会話の開始と撮影の要求で戻る。失敗しても、同じ間は繰り返さない。
  bool ShouldPowerOn(bool powered) const { return WantCameraOn() && !powered && !power_attempted_; }
  void OnPowerAttempted() { power_attempted_ = true; }
  bool PowerAttempted() const { return power_attempted_; }
  bool PhotoPending() const { return photo_pending_; }

  bool WantCameraOn() const { return in_conversation_ || photo_pending_; }
  bool StreamAllowed() const { return in_conversation_ && started_ && camera_ready_; }
  bool SnapshotAllowed() const { return StreamAllowed(); }
  // 写真の送信条件。会話とは無関係(カメラの準備ができていて、撮影が保留中)。
  bool PhotoAllowed() const { return photo_pending_ && camera_ready_; }

 private:
  bool in_conversation_ = false;  // conversation.start を送ってから、終わるまで
  bool started_ = false;          // conversation.started を受けた
  bool camera_ready_ = false;
  bool photo_pending_ = false;    // take_photo の撮影が進行中
  bool power_attempted_ = false;  // 今回、電源を入れる試みをした
};

// ストリームの送出の間隔(ms)。サーバーの fps(hello.ack.video.fps)に従う。0 以下は 1 fps。
// JPEG の作成と送信の負荷を抑えるため、上限は 5 fps。
uint32_t FrameIntervalMs(int fps);

struct FrameSize {
  int width = 640;
  int height = 480;
};

// GC0308 が出せる大きさ(640x480、320x240、160x120)から、長辺が max_edge 以下で最大のものを選ぶ。
// max_edge が 0 以下(不明)なら、640x480。160 より小さい上限でも、160x120(最小)を返す。
FrameSize ChooseFrameSize(int max_edge);

}  // namespace agent

#endif  // MAIN_APP_VIDEO_GATE_H_
