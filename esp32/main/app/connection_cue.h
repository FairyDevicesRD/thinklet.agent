// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_APP_CONNECTION_CUE_H_
#define MAIN_APP_CONNECTION_CUE_H_

// 接続・切断の音を、いつ鳴らすかの判断(純粋なロジック。host テストで検証)。
// 画面も LED もないので、つながった/切れたは、音で知らせる。ただし、不安定な Wi-Fi で、再接続の
// たびに鳴り続けないように、次のようにする。
//   - 接続の音: 起動後の最初の接続、または、切断の音を鳴らした後の接続(復帰)だけ
//   - 切断の音: 接続できていた状態からの、最初の切断だけ(再接続に失敗し続けても、鳴らさない)
// 会話中の切断(SessionError)や、認証エラーなどの「エラーの音」は、別に鳴る(重ねて鳴らさない)
// ので、呼び出し側が error_sounded=true を渡す。

namespace agent {

enum class ConnectionCue { kNone, kConnected, kDisconnected };

class ConnectionCuePolicy {
 public:
  // hello.ack を受けて、つながったとき。
  ConnectionCue OnConnected() {
    const bool announce = !announced_connected_ || disconnect_announced_;
    announced_connected_ = true;
    disconnect_announced_ = false;
    was_connected_ = true;
    return announce ? ConnectionCue::kConnected : ConnectionCue::kNone;
  }

  // つながっていた接続が切れたとき。error_sounded: この切断で、エラーの音がすでに鳴る。
  ConnectionCue OnDisconnected(bool error_sounded) {
    if (!was_connected_) return ConnectionCue::kNone;  // つながる前の失敗の繰り返し
    was_connected_ = false;
    if (error_sounded) {
      disconnect_announced_ = true;  // エラーの音で知らせた。復帰したら、接続の音を鳴らす
      return ConnectionCue::kNone;
    }
    disconnect_announced_ = true;
    return ConnectionCue::kDisconnected;
  }

 private:
  bool announced_connected_ = false;
  bool disconnect_announced_ = false;
  bool was_connected_ = false;
};

}  // namespace agent

#endif  // MAIN_APP_CONNECTION_CUE_H_
