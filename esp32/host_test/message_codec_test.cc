// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// message_codec のテスト。protocol/examples の golden JSON を使って、
// メッセージの組み立て(client→server)と解析(server→client)が、仕様どおりに往復できることを確認する。
#include "net/message_codec.h"

#include <gtest/gtest.h>

#include <fstream>
#include <memory>
#include <sstream>
#include <string>

#include "cJSON.h"
#include "net/hello_params.h"

namespace {

using agent::ConversationMode;
using agent::EndedReason;
using agent::MessageType;
using agent::ServerMessage;
using agent::ServerState;
using agent::TranscriptRole;

std::string ReadExample(const std::string& relative) {
  std::ifstream in(std::string(PROTOCOL_EXAMPLES_DIR) + "/" + relative);
  EXPECT_TRUE(in.good()) << relative;
  std::stringstream ss;
  ss << in.rdbuf();
  return ss.str();
}

struct CJsonDeleter {
  void operator()(cJSON* p) const { cJSON_Delete(p); }
};
using JsonPtr = std::unique_ptr<cJSON, CJsonDeleter>;

// 2つの JSON が、キーの順序や空白を除いて同じか。
void ExpectSameJson(const std::string& actual, const std::string& golden) {
  JsonPtr a(cJSON_Parse(actual.c_str()));
  JsonPtr g(cJSON_Parse(golden.c_str()));
  ASSERT_TRUE(a) << actual;
  ASSERT_TRUE(g) << golden;
  EXPECT_TRUE(cJSON_Compare(a.get(), g.get(), /*case_sensitive=*/true))
      << "actual: " << actual << "\ngolden: " << golden;
}

agent::HelloParams Esp32HelloParams() {
  agent::HelloParams p;
  p.device_id = "aa:bb:cc:dd:ee:ff";
  p.device_type = "esp32";
  p.model = "AtomS3R+EchoBase";
  p.app_version = "0.1.0";
  p.sample_rate_hz = 24000;
  p.frame_ms = 60;
  p.duplex = "half";
  p.tools.push_back(
      {"set_volume", "音量を0〜100%で設定する", true,
       R"({"type":"object","properties":{"level":{"type":"integer"}},"required":["level"]})"});
  return p;
}

// ---- 組み立て(client → server) ----

TEST(MessageCodecBuild, HelloMatchesGolden) {
  // 実際に送る hello(MakeEsp32HelloParams)と、共有の golden が一致する。ツールの description は、
  // モデルに見せる自由な文なので、比べない(name、remote、parameters は比べる)。
  JsonPtr actual(cJSON_Parse(
      agent::BuildHello(agent::MakeEsp32HelloParams("aa:bb:cc:dd:ee:ff", "0.1.0")).c_str()));
  JsonPtr golden(cJSON_Parse(ReadExample("valid/hello-esp32.json").c_str()));
  ASSERT_TRUE(actual);
  ASSERT_TRUE(golden);
  for (cJSON* root : {actual.get(), golden.get()}) {
    const cJSON* tool = nullptr;
    cJSON_ArrayForEach(tool, cJSON_GetObjectItemCaseSensitive(root, "tools")) {
      cJSON_DeleteItemFromObjectCaseSensitive(const_cast<cJSON*>(tool), "description");
    }
  }
  char* a = cJSON_PrintUnformatted(actual.get());
  char* g = cJSON_PrintUnformatted(golden.get());
  ExpectSameJson(a, g);
  cJSON_free(a);
  cJSON_free(g);
}

TEST(MessageCodecBuild, HelloWithVideoDeclaresStreamAndCameraMaxEdge) {
  agent::HelloParams p = Esp32HelloParams();
  p.video = "stream";
  p.camera_max_edge = 640;
  JsonPtr root(cJSON_Parse(agent::BuildHello(p).c_str()));
  ASSERT_TRUE(root);
  const cJSON* caps = cJSON_GetObjectItemCaseSensitive(root.get(), "capabilities");
  EXPECT_STREQ(cJSON_GetObjectItemCaseSensitive(caps, "video")->valuestring, "stream");
  EXPECT_STREQ(cJSON_GetObjectItemCaseSensitive(caps, "duplex")->valuestring, "half");
  const cJSON* camera = cJSON_GetObjectItemCaseSensitive(caps, "camera");
  ASSERT_TRUE(cJSON_IsObject(camera));
  EXPECT_EQ(cJSON_GetObjectItemCaseSensitive(camera, "max_edge")->valueint, 640);
}

TEST(MessageCodecBuild, HelloWithoutVideoHasNoCameraEntry) {
  JsonPtr root(cJSON_Parse(agent::BuildHello(Esp32HelloParams()).c_str()));
  const cJSON* caps = cJSON_GetObjectItemCaseSensitive(root.get(), "capabilities");
  EXPECT_FALSE(cJSON_GetObjectItemCaseSensitive(caps, "camera"));
}

TEST(MessageCodecBuild, ConversationStartDefaultOmitsMode) {
  ExpectSameJson(agent::BuildConversationStart(ConversationMode::kDefault),
                 ReadExample("valid/conversation.start-default.json"));
}

TEST(MessageCodecBuild, ConversationStartHalfDuplex) {
  ExpectSameJson(agent::BuildConversationStart(ConversationMode::kHalfDuplex),
                 ReadExample("valid/conversation.start-half.json"));
}

TEST(MessageCodecBuild, ConversationStop) {
  ExpectSameJson(agent::BuildConversationStop(),
                 ReadExample("valid/conversation.stop-default.json"));
}

TEST(MessageCodecBuild, Interrupt) {
  ExpectSameJson(agent::BuildInterrupt(), ReadExample("valid/interrupt-default.json"));
}

TEST(MessageCodecBuild, ToolResultOk) {
  ExpectSameJson(agent::BuildToolResultOk("c-123", R"({"level":30})"),
                 ReadExample("valid/tool_result-ok.json"));
}

TEST(MessageCodecBuild, ToolResultError) {
  ExpectSameJson(agent::BuildToolResultError("c-123", "camera busy"),
                 ReadExample("valid/tool_result-error.json"));
}

TEST(MessageCodecBuild, EscapesSpecialCharacters) {
  std::string json = agent::BuildToolResultError("c-1", "say \"hi\"\n");
  JsonPtr root(cJSON_Parse(json.c_str()));
  ASSERT_TRUE(root) << json;
  EXPECT_STREQ(cJSON_GetObjectItem(root.get(), "error")->valuestring, "say \"hi\"\n");
}

// ---- 解析(server → client) ----

TEST(MessageCodecParse, HelloAck) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/hello.ack-esp32.json"));
  ASSERT_EQ(m.type, MessageType::kHelloAck) << m.error;
  EXPECT_EQ(m.session_id, "s-def");
  EXPECT_EQ(m.audio_down_sample_rate_hz, 24000);
  EXPECT_EQ(m.audio_down_frame_ms, 60);
  EXPECT_EQ(m.tool_timeout_ms, 15000);
  EXPECT_EQ(m.conversation_idle_timeout_ms, 120000);
}

TEST(MessageCodecParse, HelloAckVideoParameters) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/hello.ack-thinklet.json"));
  ASSERT_EQ(m.type, MessageType::kHelloAck) << m.error;
  EXPECT_TRUE(m.has_video);
  EXPECT_EQ(m.video_fps, 1);
  EXPECT_EQ(m.video_max_edge, 640);
  EXPECT_EQ(m.video_snapshot_max_edge, 1280);
  EXPECT_EQ(m.video_jpeg_quality, 70);
}

TEST(MessageCodecParse, HelloAckWithoutVideoHasNoVideoParameters) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/hello.ack-esp32.json"));
  ASSERT_EQ(m.type, MessageType::kHelloAck) << m.error;
  EXPECT_FALSE(m.has_video);
}

TEST(MessageCodecParse, ConversationStarted) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/conversation.started-half.json"));
  ASSERT_EQ(m.type, MessageType::kConversationStarted) << m.error;
  EXPECT_EQ(m.mode, ConversationMode::kHalfDuplex);
}

TEST(MessageCodecParse, States) {
  struct Case {
    const char* file;
    ServerState state;
  } cases[] = {{"valid/state-listening.json", ServerState::kListening},
               {"valid/state-thinking.json", ServerState::kThinking},
               {"valid/state-speaking.json", ServerState::kSpeaking}};
  for (const auto& c : cases) {
    ServerMessage m = agent::ParseServerMessage(ReadExample(c.file));
    ASSERT_EQ(m.type, MessageType::kState) << c.file << ": " << m.error;
    EXPECT_EQ(m.state, c.state) << c.file;
  }
}

TEST(MessageCodecParse, TranscriptAgent) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/transcript-agent.json"));
  ASSERT_EQ(m.type, MessageType::kTranscript) << m.error;
  EXPECT_EQ(m.turn_id, 1);
  EXPECT_EQ(m.role, TranscriptRole::kAgent);
  EXPECT_EQ(m.text, "はい、下げます");
  EXPECT_FALSE(m.final);
}

TEST(MessageCodecParse, TranscriptUser) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/transcript-user.json"));
  ASSERT_EQ(m.type, MessageType::kTranscript) << m.error;
  EXPECT_EQ(m.role, TranscriptRole::kUser);
}

TEST(MessageCodecParse, AudioFlush) {
  EXPECT_EQ(agent::ParseServerMessage(ReadExample("valid/audio.flush-default.json")).type,
            MessageType::kAudioFlush);
}

TEST(MessageCodecParse, ToolCallLocalHasNoOrigin) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/tool_call-local.json"));
  ASSERT_EQ(m.type, MessageType::kToolCall) << m.error;
  EXPECT_EQ(m.call_id, "c-123");
  EXPECT_EQ(m.tool_name, "set_volume");
  EXPECT_EQ(m.tool_args_json, R"({"level":30})");
  EXPECT_FALSE(m.has_origin);
}

TEST(MessageCodecParse, ToolCallRemoteHasOrigin) {
  ServerMessage m = agent::ParseServerMessage(ReadExample("valid/tool_call-remote.json"));
  ASSERT_EQ(m.type, MessageType::kToolCall) << m.error;
  EXPECT_TRUE(m.has_origin);
  EXPECT_EQ(m.origin_device_id, "thinklet-001");
  EXPECT_EQ(m.origin_name, "シンクレット");
}

TEST(MessageCodecParse, ErrorFatalAndNonFatal) {
  ServerMessage fatal = agent::ParseServerMessage(ReadExample("valid/error-fatal.json"));
  ASSERT_EQ(fatal.type, MessageType::kError) << fatal.error;
  EXPECT_EQ(fatal.error_code, "bad_request");
  EXPECT_EQ(fatal.error_message, "device id mismatch");
  EXPECT_TRUE(fatal.fatal);
  ServerMessage nonfatal = agent::ParseServerMessage(ReadExample("valid/error-nonfatal.json"));
  ASSERT_EQ(nonfatal.type, MessageType::kError) << nonfatal.error;
  EXPECT_FALSE(nonfatal.fatal);
}

TEST(MessageCodecParse, ConversationEndedReasons) {
  ServerMessage preempted =
      agent::ParseServerMessage(ReadExample("valid/conversation.ended-preempted.json"));
  ASSERT_EQ(preempted.type, MessageType::kConversationEnded) << preempted.error;
  EXPECT_EQ(preempted.ended_reason, EndedReason::kPreempted);
  ServerMessage client =
      agent::ParseServerMessage(ReadExample("valid/conversation.ended-client.json"));
  ASSERT_EQ(client.type, MessageType::kConversationEnded) << client.error;
  EXPECT_EQ(client.ended_reason, EndedReason::kClientRequest);
}

TEST(MessageCodecParse, UnknownTypeIsIgnorableNotInvalid) {
  ServerMessage m = agent::ParseServerMessage(R"({"type":"announce","text":"x"})");
  EXPECT_EQ(m.type, MessageType::kUnknown);
}

TEST(MessageCodecParse, NotJsonIsInvalid) {
  EXPECT_EQ(agent::ParseServerMessage("not json").type, MessageType::kInvalid);
  EXPECT_EQ(agent::ParseServerMessage(R"({"no_type":1})").type, MessageType::kInvalid);
}

// protocol/examples/invalid のうち、server→client のメッセージは、解析で拒否する。
// (hello、conversation.start、tool_result の invalid
// は、client→server。組み立て側で作れない形なので、
//  ここでは対象外。)
TEST(MessageCodecParse, RejectsInvalidExamples) {
  for (const char* file :
       {"invalid/conversation.ended-unknown-reason.json",
        "invalid/hello.ack-without-session_id.json", "invalid/state-standby.json",
        "invalid/transcript-without-turn_id.json"}) {
    ServerMessage m = agent::ParseServerMessage(ReadExample(file));
    EXPECT_EQ(m.type, MessageType::kInvalid) << file;
    EXPECT_FALSE(m.error.empty()) << file;
  }
}

}  // namespace
