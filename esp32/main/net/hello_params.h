// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_NET_HELLO_PARAMS_H_
#define MAIN_NET_HELLO_PARAMS_H_

// この機種(AtomS3R Cam + Atomic Echo Base)の hello の内容。ESP-IDF に依存しない。
// ツールは、tools/tool_registry の定義の全部(すべて remote: true)。

#include <string>

#include "net/message_codec.h"

namespace agent {

// camera_available が false(カメラの初期化に失敗)のときは、映像なし(video: none)で、
// take_snapshot も載せない。
HelloParams MakeEsp32HelloParams(const std::string& device_id, const std::string& app_version,
                                 bool camera_available = true);

}  // namespace agent

#endif  // MAIN_NET_HELLO_PARAMS_H_
