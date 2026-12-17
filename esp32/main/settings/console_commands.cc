// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "settings/console_commands.h"

#include <cstdlib>

namespace agent {
namespace {

constexpr int kDiagWifiOffMinSec = 1;
constexpr int kDiagWifiOffMaxSec = 120;
constexpr size_t kMaskVisibleChars = 2;
constexpr size_t kMaxSsidBytes = 32;          // Wi-Fi の SSID
constexpr size_t kMaxWifiPasswordBytes = 63;  // WPA2 のパスフレーズ(8〜63 文字)
constexpr size_t kMaxValueBytes =
    255;  // NVS に保存する文字列(Settings の読み込みバッファは 256 バイト)
constexpr size_t kMaskMinLengthToReveal = 8;

Command Invalid(std::string error) {
  Command c;
  c.kind = CommandKind::kInvalid;
  c.error = std::move(error);
  return c;
}

bool StartsWith(std::string_view s, std::string_view prefix) {
  return s.substr(0, prefix.size()) == prefix;
}

}  // namespace

std::vector<std::string> Tokenize(std::string_view line) {
  std::vector<std::string> tokens;
  std::string current;
  bool in_token = false;
  bool in_quotes = false;
  for (size_t i = 0; i < line.size(); ++i) {
    const char ch = line[i];
    if (in_quotes) {
      if (ch == '\\' && i + 1 < line.size() && (line[i + 1] == '"' || line[i + 1] == '\\')) {
        current += line[++i];
      } else if (ch == '"') {
        in_quotes = false;
      } else {
        current += ch;
      }
    } else if (ch == '"') {
      in_quotes = true;
      in_token = true;
    } else if (ch == ' ' || ch == '\t' || ch == '\r' || ch == '\n') {
      if (in_token) tokens.push_back(std::move(current));
      current.clear();
      in_token = false;
    } else {
      current += ch;
      in_token = true;
    }
  }
  if (in_token) tokens.push_back(std::move(current));
  return tokens;
}

Command ParseCommand(std::string_view line) { return ParseTokens(Tokenize(line)); }

Command ParseTokens(const std::vector<std::string>& t) {
  Command c;
  if (t.empty()) return c;  // kNone
  const std::string& name = t[0];
  if (name == "help" || name == "agent_help") {  // agent_help: esp_console の help と区別する名前
    c.kind = CommandKind::kHelp;
  } else if (name == "show") {
    c.kind = CommandKind::kShow;
  } else if (name == "talk") {
    c.kind = CommandKind::kTalk;
  } else if (name == "end") {
    c.kind = CommandKind::kEnd;
  } else if (name == "reboot") {
    c.kind = CommandKind::kReboot;
  } else if (name == "diag") {
    if (t.size() < 3 || t[1] != "wifi_off") return Invalid("usage: diag wifi_off <seconds 1-120>");
    char* end = nullptr;
    const long sec = std::strtol(t[2].c_str(), &end, 10);
    if (end == t[2].c_str() || *end != '\0' || sec < kDiagWifiOffMinSec ||
        sec > kDiagWifiOffMaxSec) {
      return Invalid("seconds must be 1-120");
    }
    c.kind = CommandKind::kDiagWifiOff;
    c.arg1 = t[2];
  } else if (name == "set") {
    if (t.size() < 2) return Invalid("usage: set wifi|server|token ...");
    const std::string& what = t[1];
    if (what == "wifi") {
      if (t.size() < 3) return Invalid("usage: set wifi <ssid> [password]");
      if (t[2].size() > kMaxSsidBytes) return Invalid("ssid is too long (max 32 bytes)");
      if (t.size() > 3 && t[3].size() > kMaxWifiPasswordBytes) {
        return Invalid("password is too long (max 63 bytes)");
      }
      c.kind = CommandKind::kSetWifi;
      c.arg1 = t[2];
      c.arg2 = t.size() > 3 ? t[3] : "";
    } else if (what == "server") {
      if (t.size() < 3) return Invalid("usage: set server ws://host:port/v1/ws");
      if (!StartsWith(t[2], "ws://") && !StartsWith(t[2], "wss://")) {
        return Invalid("server url must start with ws:// or wss://");
      }
      if (t[2].size() > kMaxValueBytes) return Invalid("server url is too long (max 255 bytes)");
      c.kind = CommandKind::kSetServer;
      c.arg1 = t[2];
    } else if (what == "token") {
      if (t.size() < 3) return Invalid("usage: set token <token>");
      if (t[2].size() > kMaxValueBytes) return Invalid("token is too long (max 255 bytes)");
      c.kind = CommandKind::kSetToken;
      c.arg1 = t[2];
    } else {
      return Invalid("unknown setting: " + what);
    }
  } else {
    return Invalid("unknown command: " + name);
  }
  return c;
}

std::string MaskSecret(std::string_view value) {
  if (value.empty()) return "(not set)";
  if (value.size() < kMaskMinLengthToReveal) return std::string(value.size(), '*');
  return std::string(value.substr(0, kMaskVisibleChars)) + "***(" + std::to_string(value.size()) +
         " chars)";
}

}  // namespace agent
