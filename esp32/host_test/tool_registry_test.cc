// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 端末操作ツール。
#include "tools/tool_registry.h"

#include <gtest/gtest.h>

#include <memory>
#include <string>

#include "cJSON.h"

namespace {

using agent::DeviceControl;
using agent::DeviceStatus;
using agent::ExecuteTool;
using agent::ToolResult;

class FakeDevice : public DeviceControl {
 public:
  int volume() const override { return volume_; }
  void SetVolume(int level) override { volume_ = level; }
  DeviceStatus Status() const override {
    DeviceStatus s;
    s.volume = volume_;
    s.wifi_rssi_dbm = -50;
    s.uptime_s = 123;
    s.free_heap_bytes = 4096;
    return s;
  }
  bool TakeSnapshot(std::string* error) override {
    if (!snapshot_error_.empty()) {
      *error = snapshot_error_;
      return false;
    }
    ++snapshots_;
    return true;
  }
  int volume_ = 60;
  int snapshots_ = 0;
  std::string snapshot_error_;
};

struct JsonDeleter {
  void operator()(cJSON* p) const { cJSON_Delete(p); }
};

int IntField(const std::string& json, const char* key) {
  std::unique_ptr<cJSON, JsonDeleter> root(cJSON_Parse(json.c_str()));
  EXPECT_TRUE(root) << json;
  const cJSON* item = cJSON_GetObjectItemCaseSensitive(root.get(), key);
  EXPECT_TRUE(cJSON_IsNumber(item)) << json;
  return item ? static_cast<int>(item->valuedouble) : -1;
}

TEST(ToolRegistry, SetVolume) {
  FakeDevice dev;
  ToolResult r = ExecuteTool(dev, "set_volume", R"({"level":30})");
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_EQ(dev.volume_, 30);
  EXPECT_EQ(IntField(r.result_json, "level"), 30);
}

TEST(ToolRegistry, SetVolumeClampsToRange) {
  FakeDevice dev;
  EXPECT_TRUE(ExecuteTool(dev, "set_volume", R"({"level":250})").ok);
  EXPECT_EQ(dev.volume_, 100);
  EXPECT_TRUE(ExecuteTool(dev, "set_volume", R"({"level":-5})").ok);
  EXPECT_EQ(dev.volume_, 0);
}

TEST(ToolRegistry, SetVolumeHandlesHugeAndFractionalNumbers) {
  FakeDevice dev;
  EXPECT_TRUE(ExecuteTool(dev, "set_volume", R"({"level":1e300})").ok);
  EXPECT_EQ(dev.volume_, 100);
  EXPECT_TRUE(ExecuteTool(dev, "set_volume", R"({"level":-1e300})").ok);
  EXPECT_EQ(dev.volume_, 0);
  EXPECT_TRUE(ExecuteTool(dev, "set_volume", R"({"level":42.7})").ok);
  EXPECT_EQ(dev.volume_, 42);
}

TEST(ToolRegistry, SetVolumeRequiresNumericLevel) {
  FakeDevice dev;
  for (const char* args : {"{}", R"({"level":"loud"})", "not json", R"({"level":null})"}) {
    ToolResult r = ExecuteTool(dev, "set_volume", args);
    EXPECT_FALSE(r.ok) << args;
    EXPECT_FALSE(r.error.empty()) << args;
  }
  EXPECT_EQ(dev.volume_, 60);  // 失敗したときは、変えない
}

TEST(ToolRegistry, VolumeUpAndDownByOneStep) {
  FakeDevice dev;
  ASSERT_TRUE(ExecuteTool(dev, "volume_up", "{}").ok);
  EXPECT_EQ(dev.volume_, 60 + agent::kVolumeStep);
  ASSERT_TRUE(ExecuteTool(dev, "volume_down", "{}").ok);
  ASSERT_TRUE(ExecuteTool(dev, "volume_down", "{}").ok);
  EXPECT_EQ(dev.volume_, 60 - agent::kVolumeStep);
}

TEST(ToolRegistry, VolumeStepStopsAtLimits) {
  FakeDevice dev;
  dev.volume_ = 95;
  ASSERT_TRUE(ExecuteTool(dev, "volume_up", "{}").ok);
  EXPECT_EQ(dev.volume_, 100);
  dev.volume_ = 3;
  ASSERT_TRUE(ExecuteTool(dev, "volume_down", "{}").ok);
  EXPECT_EQ(dev.volume_, 0);
}

TEST(ToolRegistry, VolumeUpAcceptsMissingArgs) {
  FakeDevice dev;
  EXPECT_TRUE(ExecuteTool(dev, "volume_up", "").ok);
}

TEST(ToolRegistry, GetDeviceStatus) {
  FakeDevice dev;
  ToolResult r = ExecuteTool(dev, "get_device_status", "{}");
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_EQ(IntField(r.result_json, "volume"), 60);
  EXPECT_EQ(IntField(r.result_json, "wifi_rssi_dbm"), -50);
  EXPECT_EQ(IntField(r.result_json, "uptime_s"), 123);
  EXPECT_EQ(IntField(r.result_json, "free_heap_bytes"), 4096);
}

TEST(ToolRegistry, UnknownToolFails) {
  FakeDevice dev;
  ToolResult r = ExecuteTool(dev, "no_such_tool", "{}");
  EXPECT_FALSE(r.ok);
  EXPECT_NE(r.error.find("no_such_tool"), std::string::npos);
}

TEST(ToolRegistry, TakeSnapshotSendsAFrameThenReportsOk) {
  FakeDevice dev;
  ToolResult r = ExecuteTool(dev, "take_snapshot", "{}");
  ASSERT_TRUE(r.ok) << r.error;
  EXPECT_EQ(dev.snapshots_, 1);
  EXPECT_EQ(r.result_json, "{}");
}

TEST(ToolRegistry, TakeSnapshotFailureIsReportedAsAnError) {
  // 撮れなかったときは、0x04 を送らずに tool_result(ok: false)を返す(サーバーは Gemini
  // にエラーを返す)
  FakeDevice dev;
  dev.snapshot_error_ = "camera not ready";
  ToolResult r = ExecuteTool(dev, "take_snapshot", "{}");
  EXPECT_FALSE(r.ok);
  EXPECT_EQ(r.error, "camera not ready");
}

TEST(ToolRegistry, TakePhotoIsNotExecutedSynchronously) {
  // 非同期(Application が、カメラのタスクに頼んで、完了を待たずに進める)。ExecuteTool は撮らない
  FakeDevice dev;
  ToolResult r = ExecuteTool(dev, agent::kTakePhotoTool, "{}");
  EXPECT_FALSE(r.ok);
  EXPECT_EQ(dev.snapshots_, 0);
}

TEST(ToolRegistry, HelloSpecsListTheTools) {
  const auto specs = agent::ToolSpecs();
  ASSERT_EQ(specs.size(), 6u);  // 画面がないので、set_screen_brightness はない
  for (const auto& s : specs) {
    // デバイス間操作の対象(マイク・カメラ・音を使わない)。take_snapshot だけは、この端末の会話専用
    EXPECT_EQ(s.remote, s.name != "take_snapshot") << s.name;
    EXPECT_EQ(s.image, s.name == "take_photo") << s.name << "(take_snapshot の image は暗黙)";
    EXPECT_FALSE(s.description.empty()) << s.name;
    std::unique_ptr<cJSON, JsonDeleter> params(cJSON_Parse(s.parameters_json.c_str()));
    EXPECT_TRUE(params) << s.name;
  }
  EXPECT_EQ(specs[0].name, "set_volume");
}

}  // namespace
