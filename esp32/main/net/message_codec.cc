// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "net/message_codec.h"

#include <cstdlib>
#include <memory>

#include "cJSON.h"

namespace agent {
namespace {

constexpr int kProtocolVersion = 1;
constexpr int kChannelsMono = 1;

struct CJsonDeleter {
  void operator()(cJSON* p) const { cJSON_Delete(p); }
};
using JsonPtr = std::unique_ptr<cJSON, CJsonDeleter>;

struct CFreeDeleter {
  void operator()(char* p) const { cJSON_free(p); }
};

std::string Print(cJSON* root) {
  std::unique_ptr<char, CFreeDeleter> printed(cJSON_PrintUnformatted(root));
  return printed ? std::string(printed.get()) : std::string();
}

JsonPtr NewTyped(const char* type) {
  JsonPtr root(cJSON_CreateObject());
  cJSON_AddStringToObject(root.get(), "type", type);
  return root;
}

const char* ModeName(ConversationMode mode) {
  switch (mode) {
    case ConversationMode::kHalfDuplex:
      return "half_duplex";
    case ConversationMode::kOpen:
      return "open";
    case ConversationMode::kDefault:
      break;
  }
  return nullptr;
}

// ---- 解析のヘルパー ----
const cJSON* Get(const cJSON* obj, const char* key) {
  return cJSON_GetObjectItemCaseSensitive(obj, key);
}

bool GetString(const cJSON* obj, const char* key, std::string* out) {
  const cJSON* item = Get(obj, key);
  if (!cJSON_IsString(item) || item->valuestring == nullptr) return false;
  *out = item->valuestring;
  return true;
}

bool GetInt(const cJSON* obj, const char* key, int* out) {
  const cJSON* item = Get(obj, key);
  if (!cJSON_IsNumber(item)) return false;
  *out = static_cast<int>(item->valuedouble);
  return true;
}

bool GetBool(const cJSON* obj, const char* key, bool* out) {
  const cJSON* item = Get(obj, key);
  if (!cJSON_IsBool(item)) return false;
  *out = cJSON_IsTrue(item);
  return true;
}

ServerMessage Invalid(std::string reason) {
  ServerMessage m;
  m.type = MessageType::kInvalid;
  m.error = std::move(reason);
  return m;
}

ServerMessage ParseHelloAck(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kHelloAck;
  if (!GetString(root, "session_id", &m.session_id)) return Invalid("hello.ack: session_id がない");
  const cJSON* down = Get(root, "audio_down");
  if (!cJSON_IsObject(down)) return Invalid("hello.ack: audio_down がない");
  if (!GetInt(down, "sample_rate", &m.audio_down_sample_rate_hz)) {
    return Invalid("hello.ack: audio_down.sample_rate がない");
  }
  GetInt(down, "frame_ms", &m.audio_down_frame_ms);  // opus のときだけ
  GetInt(root, "tool_timeout_ms", &m.tool_timeout_ms);
  GetInt(root, "conversation_idle_timeout_ms", &m.conversation_idle_timeout_ms);
  const cJSON* video = Get(root, "video");
  if (cJSON_IsObject(video)) {
    m.has_video = true;
    GetInt(video, "fps", &m.video_fps);
    GetInt(video, "max_edge", &m.video_max_edge);
    GetInt(video, "snapshot_max_edge", &m.video_snapshot_max_edge);
    GetInt(video, "jpeg_quality", &m.video_jpeg_quality);
  }
  return m;
}

ServerMessage ParseConversationStarted(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kConversationStarted;
  std::string mode;
  if (!GetString(root, "mode", &mode)) return Invalid("conversation.started: mode がない");
  if (mode == "half_duplex") {
    m.mode = ConversationMode::kHalfDuplex;
  } else if (mode == "open") {
    m.mode = ConversationMode::kOpen;
  } else {
    return Invalid("conversation.started: 未知の mode: " + mode);
  }
  return m;
}

ServerMessage ParseState(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kState;
  std::string state;
  if (!GetString(root, "state", &state)) return Invalid("state: state がない");
  if (state == "listening") {
    m.state = ServerState::kListening;
  } else if (state == "thinking") {
    m.state = ServerState::kThinking;
  } else if (state == "speaking") {
    m.state = ServerState::kSpeaking;
  } else {
    return Invalid("state: 未知の state: " + state);
  }
  return m;
}

ServerMessage ParseTranscript(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kTranscript;
  if (!GetInt(root, "turn_id", &m.turn_id)) return Invalid("transcript: turn_id がない");
  std::string role;
  if (!GetString(root, "role", &role)) return Invalid("transcript: role がない");
  if (role == "user") {
    m.role = TranscriptRole::kUser;
  } else if (role == "agent") {
    m.role = TranscriptRole::kAgent;
  } else {
    return Invalid("transcript: 未知の role: " + role);
  }
  if (!GetString(root, "text", &m.text)) return Invalid("transcript: text がない");
  if (!GetBool(root, "final", &m.final)) return Invalid("transcript: final がない");
  return m;
}

ServerMessage ParseToolCall(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kToolCall;
  if (!GetString(root, "call_id", &m.call_id)) return Invalid("tool_call: call_id がない");
  if (!GetString(root, "name", &m.tool_name)) return Invalid("tool_call: name がない");
  const cJSON* args = Get(root, "args");
  if (args == nullptr) {
    m.tool_args_json = "{}";
  } else {
    std::unique_ptr<char, CFreeDeleter> printed(cJSON_PrintUnformatted(args));
    m.tool_args_json = printed ? printed.get() : "{}";
  }
  const cJSON* origin = Get(root, "origin");
  if (cJSON_IsObject(origin)) {
    m.has_origin = true;
    GetString(origin, "device_id", &m.origin_device_id);
    GetString(origin, "name", &m.origin_name);
  }
  return m;
}

ServerMessage ParseError(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kError;
  if (!GetString(root, "code", &m.error_code)) return Invalid("error: code がない");
  GetString(root, "message", &m.error_message);
  GetBool(root, "fatal", &m.fatal);
  return m;
}

ServerMessage ParseConversationEnded(const cJSON* root) {
  ServerMessage m;
  m.type = MessageType::kConversationEnded;
  std::string reason;
  if (!GetString(root, "reason", &reason)) return Invalid("conversation.ended: reason がない");
  if (reason == "idle_timeout") {
    m.ended_reason = EndedReason::kIdleTimeout;
  } else if (reason == "error") {
    m.ended_reason = EndedReason::kError;
  } else if (reason == "client_request") {
    m.ended_reason = EndedReason::kClientRequest;
  } else if (reason == "preempted") {
    m.ended_reason = EndedReason::kPreempted;
  } else {
    return Invalid("conversation.ended: 未知の reason: " + reason);
  }
  return m;
}

}  // namespace

std::string BuildHello(const HelloParams& p) {
  JsonPtr root = NewTyped("hello");
  cJSON_AddNumberToObject(root.get(), "protocol_version", kProtocolVersion);

  cJSON* device = cJSON_AddObjectToObject(root.get(), "device");
  cJSON_AddStringToObject(device, "id", p.device_id.c_str());
  cJSON_AddStringToObject(device, "type", p.device_type.c_str());
  cJSON_AddStringToObject(device, "model", p.model.c_str());
  cJSON_AddStringToObject(device, "app_version", p.app_version.c_str());

  cJSON* audio = cJSON_AddObjectToObject(root.get(), "audio");
  cJSON_AddStringToObject(audio, "codec", "opus");
  cJSON_AddNumberToObject(audio, "sample_rate", p.sample_rate_hz);
  cJSON_AddNumberToObject(audio, "channels", kChannelsMono);
  cJSON_AddNumberToObject(audio, "frame_ms", p.frame_ms);  // opus のとき必須

  cJSON* caps = cJSON_AddObjectToObject(root.get(), "capabilities");
  cJSON_AddStringToObject(caps, "video", p.video.c_str());
  cJSON_AddStringToObject(caps, "duplex", p.duplex.c_str());
  if (p.video != "none" && p.camera_max_edge > 0) {
    cJSON* camera = cJSON_AddObjectToObject(caps, "camera");
    cJSON_AddNumberToObject(camera, "max_edge", p.camera_max_edge);
  }

  cJSON* tools = cJSON_AddArrayToObject(root.get(), "tools");
  for (const ToolSpec& t : p.tools) {
    cJSON* tool = cJSON_CreateObject();
    cJSON_AddStringToObject(tool, "name", t.name.c_str());
    cJSON_AddStringToObject(tool, "description", t.description.c_str());
    cJSON_AddBoolToObject(tool, "remote", t.remote);
    if (t.image) cJSON_AddBoolToObject(tool, "image", true);
    cJSON* params = cJSON_Parse(t.parameters_json.c_str());
    if (params == nullptr) params = cJSON_CreateObject();
    cJSON_AddItemToObject(tool, "parameters", params);
    cJSON_AddItemToArray(tools, tool);
  }
  return Print(root.get());
}

std::string BuildConversationStart(ConversationMode mode) {
  JsonPtr root = NewTyped("conversation.start");
  if (const char* name = ModeName(mode)) cJSON_AddStringToObject(root.get(), "mode", name);
  return Print(root.get());
}

std::string BuildConversationStop() {
  JsonPtr root = NewTyped("conversation.stop");
  return Print(root.get());
}

std::string BuildInterrupt() {
  JsonPtr root = NewTyped("interrupt");
  return Print(root.get());
}

std::string BuildToolResultOk(std::string_view call_id, std::string_view result_json) {
  JsonPtr root = NewTyped("tool_result");
  cJSON_AddStringToObject(root.get(), "call_id", std::string(call_id).c_str());
  cJSON_AddBoolToObject(root.get(), "ok", true);
  cJSON* result = cJSON_Parse(std::string(result_json).c_str());
  if (result == nullptr) result = cJSON_CreateObject();
  cJSON_AddItemToObject(root.get(), "result", result);
  return Print(root.get());
}

std::string BuildToolResultError(std::string_view call_id, std::string_view error) {
  JsonPtr root = NewTyped("tool_result");
  cJSON_AddStringToObject(root.get(), "call_id", std::string(call_id).c_str());
  cJSON_AddBoolToObject(root.get(), "ok", false);
  cJSON_AddStringToObject(root.get(), "error", std::string(error).c_str());
  return Print(root.get());
}

ServerMessage ParseServerMessage(std::string_view text) {
  JsonPtr root(cJSON_ParseWithLength(text.data(), text.size()));
  if (!root || !cJSON_IsObject(root.get())) return Invalid("JSON として解析できない");
  std::string type;
  if (!GetString(root.get(), "type", &type)) return Invalid("type がない");

  if (type == "hello.ack") return ParseHelloAck(root.get());
  if (type == "conversation.started") return ParseConversationStarted(root.get());
  if (type == "state") return ParseState(root.get());
  if (type == "transcript") return ParseTranscript(root.get());
  if (type == "audio.flush") {
    ServerMessage m;
    m.type = MessageType::kAudioFlush;
    return m;
  }
  if (type == "tool_call") return ParseToolCall(root.get());
  if (type == "error") return ParseError(root.get());
  if (type == "conversation.ended") return ParseConversationEnded(root.get());

  ServerMessage m;
  m.type = MessageType::kUnknown;
  m.error = type;  // 無視してログに残すための、type の名前
  return m;
}

}  // namespace agent
