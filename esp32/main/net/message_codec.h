// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_NET_MESSAGE_CODEC_H_
#define MAIN_NET_MESSAGE_CODEC_H_

// WebSocket の制御メッセージ(JSON、protocol/01-protocol.md §3)の組み立てと解析。
// ESP-IDF に依存しない(cJSON だけ)ので、host テストで検証する。
// 制御メッセージは頻度が低いので std::string を使う。音声フレームのホットパスでは使わない。

#include <string>
#include <string_view>
#include <vector>

namespace agent {

enum class ConversationMode {
  kDefault,  // mode を省略(capabilities.duplex から、サーバーが決める)
  kHalfDuplex,
  kOpen,
};

enum class ServerState { kListening, kThinking, kSpeaking };
enum class TranscriptRole { kUser, kAgent };
enum class EndedReason { kIdleTimeout, kError, kClientRequest, kPreempted };

struct ToolSpec {
  std::string name;
  std::string description;
  bool remote = false;
  std::string parameters_json;  // JSON Schema(オブジェクト)
  // true: tool_result の前に 0x04 を 1 枚送る(protocol 1.0-rev4。take_snapshot は暗黙に image)。
  bool image = false;
};

struct HelloParams {
  std::string device_id;  // Device-Id ヘッダと同じ値(MAC アドレス)
  std::string device_type;
  std::string model;
  std::string app_version;
  int sample_rate_hz = 24000;
  int frame_ms = 60;
  std::string duplex;          // "half" / "full"
  std::string video = "none";  // "none" / "snapshot" / "stream"
  int camera_max_edge = 0;     // capabilities.camera.max_edge(video が none のときは不要)
  std::vector<ToolSpec> tools;
};

// ---- client → server ----
std::string BuildHello(const HelloParams& params);
std::string BuildConversationStart(ConversationMode mode);
std::string BuildConversationStop();
std::string BuildInterrupt();
// result_json は JSON として解析できなければ {} にする。
std::string BuildToolResultOk(std::string_view call_id, std::string_view result_json);
std::string BuildToolResultError(std::string_view call_id, std::string_view error);

// ---- server → client ----
enum class MessageType {
  kInvalid,  // JSON でない、type がない、必須項目がない、値が仕様外(error に理由)
  kUnknown,  // 未知の type(前方互換のため、無視してログに残す)
  kHelloAck,
  kConversationStarted,
  kState,
  kTranscript,
  kAudioFlush,
  kToolCall,
  kError,
  kConversationEnded,
};

struct ServerMessage {
  MessageType type = MessageType::kInvalid;
  std::string error;  // kInvalid のときの理由

  // hello.ack
  std::string session_id;
  int audio_down_sample_rate_hz = 0;
  int audio_down_frame_ms = 0;
  int tool_timeout_ms = 0;
  int conversation_idle_timeout_ms = 0;
  bool has_video = false;  // video は、capabilities.video が none でないときだけ付く
  int video_fps = 0;
  int video_max_edge = 0;           // ストリーム(0x03)の長辺の上限
  int video_snapshot_max_edge = 0;  // スナップショット(0x04)の長辺の上限
  int video_jpeg_quality = 0;

  // conversation.started
  ConversationMode mode = ConversationMode::kDefault;

  // state
  ServerState state = ServerState::kListening;

  // transcript(text は、そのターンの先頭からの累積)
  int turn_id = 0;
  TranscriptRole role = TranscriptRole::kAgent;
  std::string text;
  bool final = false;

  // tool_call
  std::string call_id;
  std::string tool_name;
  std::string tool_args_json;
  bool has_origin = false;
  std::string origin_device_id;
  std::string origin_name;

  // error
  std::string error_code;
  std::string error_message;
  bool fatal = false;

  // conversation.ended
  EndedReason ended_reason = EndedReason::kError;
};

ServerMessage ParseServerMessage(std::string_view text);

}  // namespace agent

#endif  // MAIN_NET_MESSAGE_CODEC_H_
