// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "net/hello_params.h"

#include <utility>

#include "tools/tool_registry.h"

namespace agent {

HelloParams MakeEsp32HelloParams(const std::string& device_id, const std::string& app_version,
                                 bool camera_available) {
  HelloParams p;
  p.device_id = device_id;
  p.device_type = "esp32";
  p.model = "AtomS3R-Cam+EchoBase";
  p.app_version = app_version;
  p.sample_rate_hz = 24000;
  p.frame_ms = 60;
  p.duplex = "half";  // 半二重(speaking の間は、マイクを止める)
  if (camera_available) {
    p.video = "stream";       // 低 fps のストリーム(0x03)と、スナップショット(0x04)
    p.camera_max_edge = 640;  // GC0308 は 640x480 まで(S0 の実機確認)
  }
  for (auto& tool : ToolSpecs()) {
    if (!camera_available && (tool.name == "take_snapshot" || tool.image)) continue;
    p.tools.push_back(std::move(tool));
  }
  return p;
}

}  // namespace agent
