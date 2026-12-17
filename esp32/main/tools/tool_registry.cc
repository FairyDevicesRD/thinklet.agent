// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "tools/tool_registry.h"

#include <algorithm>
#include <cstdlib>
#include <memory>

#include "cJSON.h"

namespace agent {
namespace {

struct JsonDeleter {
  void operator()(cJSON* p) const { cJSON_Delete(p); }
};
using JsonPtr = std::unique_ptr<cJSON, JsonDeleter>;

constexpr char kLevelSchema[] =
    R"({"type":"object","properties":{"level":{"type":"integer","minimum":0,"maximum":100}},"required":["level"]})";
constexpr char kNoArgsSchema[] = R"({"type":"object","properties":{}})";

ToolResult Ok(std::string json) {
  ToolResult r;
  r.ok = true;
  r.result_json = std::move(json);
  return r;
}

ToolResult Fail(std::string error) {
  ToolResult r;
  r.error = std::move(error);
  return r;
}

std::string LevelJson(int level) { return "{\"level\":" + std::to_string(level) + "}"; }

// args の level(数値)を取り出して、0〜100 に丸める。
bool ParseLevel(std::string_view args_json, int* level, std::string* error) {
  JsonPtr args(cJSON_ParseWithLength(args_json.data(), args_json.size()));
  const cJSON* item = args ? cJSON_GetObjectItemCaseSensitive(args.get(), "level") : nullptr;
  if (!cJSON_IsNumber(item)) {
    *error = "level (integer 0-100) is required";
    return false;
  }
  // double のまま丸めてから int にする(1e300 のような値を、先に int にすると未定義動作)
  *level = static_cast<int>(std::clamp(item->valuedouble, static_cast<double>(kLevelMin),
                                       static_cast<double>(kLevelMax)));
  return true;
}

std::string StatusJson(const DeviceStatus& s) {
  JsonPtr root(cJSON_CreateObject());
  cJSON_AddNumberToObject(root.get(), "volume", s.volume);
  cJSON_AddNumberToObject(root.get(), "wifi_rssi_dbm", s.wifi_rssi_dbm);
  cJSON_AddNumberToObject(root.get(), "uptime_s", s.uptime_s);
  cJSON_AddNumberToObject(root.get(), "free_heap_bytes", s.free_heap_bytes);
  char* printed = cJSON_PrintUnformatted(root.get());
  std::string out = printed ? printed : "{}";
  cJSON_free(printed);
  return out;
}

}  // namespace

std::vector<ToolSpec> ToolSpecs() {
  return {
      {"set_volume", "音量を0〜100%で設定する", true, kLevelSchema},
      {"volume_up", "音量を1段階上げる", true, kNoArgsSchema},
      {"volume_down", "音量を1段階下げる", true, kNoArgsSchema},
      {"get_device_status", "音量・電波強度・稼働時間・空きメモリを返す", true, kNoArgsSchema},
      // 写真は、サーバーに保存する(AI には見せない)。他のデバイスからも呼べる(remote)。
      {"take_photo", "カメラで写真を1枚撮って、サーバーに保存する", true, kNoArgsSchema, true},
      {"take_snapshot", "カメラで1枚撮影して、AIに見せる", false, kNoArgsSchema, false},
  };
}

ToolResult ExecuteTool(DeviceControl& device, std::string_view name, std::string_view args_json) {
  int level = 0;
  std::string error;
  if (name == "set_volume") {
    if (!ParseLevel(args_json, &level, &error)) return Fail(error);
    device.SetVolume(level);
    return Ok(LevelJson(device.volume()));
  }
  if (name == "volume_up" || name == "volume_down") {
    const int delta = name == "volume_up" ? kVolumeStep : -kVolumeStep;
    device.SetVolume(std::clamp(device.volume() + delta, kLevelMin, kLevelMax));
    return Ok(LevelJson(device.volume()));
  }
  if (name == "get_device_status") return Ok(StatusJson(device.Status()));
  if (name == "take_snapshot") {
    // 0x04 を送った後に tool_result を返す(protocol §5.3)。撮れなければ、ok: false。
    if (!device.TakeSnapshot(&error)) return Fail(error);
    return Ok("{}");
  }
  if (name == kTakePhotoTool)
    return Fail("take_photo is asynchronous (handled by the application)");
  return Fail("unknown tool: " + std::string(name));
}

}  // namespace agent
