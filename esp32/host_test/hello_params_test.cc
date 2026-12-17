// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// hello に載せる内容(ツール一式を含む)。ツール定義と hello が、食い違わないようにする。
#include "net/hello_params.h"

#include <gtest/gtest.h>

#include <memory>

#include "cJSON.h"
#include "net/message_codec.h"
#include "tools/tool_registry.h"

namespace {

struct JsonDeleter {
  void operator()(cJSON* p) const { cJSON_Delete(p); }
};

TEST(HelloParams, Esp32Identity) {
  const auto p = agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0");
  EXPECT_EQ(p.device_id, "aa:bb:cc:dd:ee:ff");
  EXPECT_EQ(p.device_type, "esp32");
  EXPECT_EQ(p.duplex, "half");
  EXPECT_EQ(p.sample_rate_hz, 24000);
  EXPECT_EQ(p.frame_ms, 60);
}

TEST(HelloParams, CamModelStreamsVideoAtTheSensorMaximum) {
  // AtomS3R Cam(GC0308): 長辺は 640(640x480)まで。JPEG はデバイスで作る。
  const auto p = agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0");
  EXPECT_EQ(p.video, "stream");
  EXPECT_EQ(p.camera_max_edge, 640);
  EXPECT_EQ(p.model, "AtomS3R-Cam+EchoBase");
}

TEST(HelloParams, OffersTakeSnapshotAsALocalOnlyTool) {
  const auto p = agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0");
  bool found = false;
  for (const auto& t : p.tools) {
    if (t.name != "take_snapshot") continue;
    found = true;
    EXPECT_FALSE(t.remote) << "他のデバイスからは撮らせない(カメラは会話中だけ使う)";
  }
  EXPECT_TRUE(found);
}

TEST(HelloParams, WithoutCameraAdvertisesNoVideoAndNoSnapshotTool) {
  // カメラの初期化に失敗したら、映像なしの機器として名乗る(ストリームも snapshot も、できない)
  const auto p =
      agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0", /*camera_available=*/false);
  EXPECT_EQ(p.video, "none");
  EXPECT_EQ(p.camera_max_edge, 0);
  EXPECT_EQ(p.tools.size(), agent::ToolSpecs().size() - 2);
  for (const auto& t : p.tools) {
    EXPECT_NE(t.name, "take_snapshot");
    EXPECT_NE(t.name, "take_photo") << "カメラがなければ、撮れない";
    EXPECT_FALSE(t.image);
  }
}

TEST(HelloParams, WithoutCameraBuiltHelloHasNoCameraCapability) {
  const std::string json = agent::BuildHello(
      agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0", /*camera_available=*/false));
  EXPECT_EQ(json.find("\"camera\""), std::string::npos) << json;
  EXPECT_EQ(json.find("take_snapshot"), std::string::npos) << json;
  EXPECT_EQ(json.find("take_photo"), std::string::npos) << json;
}

TEST(HelloParams, AdvertisesEveryTool) {
  const auto p = agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0");
  const auto specs = agent::ToolSpecs();
  ASSERT_EQ(p.tools.size(), specs.size());
  for (size_t i = 0; i < specs.size(); ++i) EXPECT_EQ(p.tools[i].name, specs[i].name);
}

TEST(HelloParams, OffersTakePhotoAsARemoteImageTool) {
  const std::string json =
      agent::BuildHello(agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0"));
  std::unique_ptr<cJSON, JsonDeleter> root(cJSON_Parse(json.c_str()));
  ASSERT_TRUE(root) << json;
  bool found = false;
  const cJSON* tool = nullptr;
  cJSON_ArrayForEach(tool, cJSON_GetObjectItemCaseSensitive(root.get(), "tools")) {
    const cJSON* name = cJSON_GetObjectItemCaseSensitive(tool, "name");
    const cJSON* image = cJSON_GetObjectItemCaseSensitive(tool, "image");
    if (std::string(name->valuestring) == "take_photo") {
      found = true;
      EXPECT_TRUE(cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(tool, "remote")));
      EXPECT_TRUE(cJSON_IsTrue(image));
    } else {
      EXPECT_EQ(image, nullptr) << "image は、必要なツールだけに付ける(take_snapshot は暗黙)";
    }
  }
  EXPECT_TRUE(found);
}

TEST(HelloParams, BuiltHelloJsonListsAllToolsAsRemote) {
  const std::string json =
      agent::BuildHello(agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0"));
  std::unique_ptr<cJSON, JsonDeleter> root(cJSON_Parse(json.c_str()));
  ASSERT_TRUE(root) << json;
  const cJSON* tools = cJSON_GetObjectItemCaseSensitive(root.get(), "tools");
  ASSERT_TRUE(cJSON_IsArray(tools));
  EXPECT_EQ(cJSON_GetArraySize(tools), 6);
  const cJSON* tool = nullptr;
  cJSON_ArrayForEach(tool, tools) {
    const cJSON* name = cJSON_GetObjectItemCaseSensitive(tool, "name");
    const bool snapshot = name && std::string(name->valuestring) == "take_snapshot";
    EXPECT_EQ(cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(tool, "remote")), !snapshot);
  }
}

}  // namespace
