// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

// 設定のシリアルコンソールのコマンド。
#include "settings/console_commands.h"

#include <gtest/gtest.h>

namespace {

using agent::CommandKind;
using agent::ParseCommand;
using agent::Tokenize;

TEST(ConsoleTokenize, SplitsOnWhitespace) {
  const auto t = Tokenize("  set   wifi ssid  pass ");
  ASSERT_EQ(t.size(), 4u);
  EXPECT_EQ(t[0], "set");
  EXPECT_EQ(t[3], "pass");
}

TEST(ConsoleTokenize, QuotedArgumentKeepsSpaces) {
  const auto t = Tokenize(R"(set wifi "my home wifi" "p w")");
  ASSERT_EQ(t.size(), 4u);
  EXPECT_EQ(t[2], "my home wifi");
  EXPECT_EQ(t[3], "p w");
}

TEST(ConsoleTokenize, BackslashEscapesInsideQuotes) {
  const auto t = Tokenize(R"(set wifi a "pa\"ss\\x")");
  ASSERT_EQ(t.size(), 4u);
  EXPECT_EQ(t[3], R"(pa"ss\x)");
}

TEST(ConsoleTokenize, EmptyLineHasNoTokens) {
  EXPECT_TRUE(Tokenize("").empty());
  EXPECT_TRUE(Tokenize("   \t ").empty());
}

TEST(ConsoleTokenize, UnterminatedQuoteTakesRestOfLine) {
  const auto t = Tokenize(R"(set token "abc def)");
  ASSERT_EQ(t.size(), 3u);
  EXPECT_EQ(t[2], "abc def");
}

TEST(ConsoleParse, TalkAndEndStandInForTheButton) {
  // ボタンがなくても、コンソールで会話を操作できる(単押し = talk、長押し = end)
  EXPECT_EQ(ParseCommand("talk").kind, CommandKind::kTalk);
  EXPECT_EQ(ParseCommand("end").kind, CommandKind::kEnd);
}

TEST(ConsoleParse, SetWifiWithPassword) {
  auto c = ParseCommand("set wifi MySsid secret");
  ASSERT_EQ(c.kind, CommandKind::kSetWifi) << c.error;
  EXPECT_EQ(c.arg1, "MySsid");
  EXPECT_EQ(c.arg2, "secret");
}

TEST(ConsoleParse, SetWifiOpenNetworkHasEmptyPassword) {
  auto c = ParseCommand("set wifi OpenNet");
  ASSERT_EQ(c.kind, CommandKind::kSetWifi) << c.error;
  EXPECT_EQ(c.arg2, "");
}

TEST(ConsoleParse, SetWifiNeedsSsid) {
  EXPECT_EQ(ParseCommand("set wifi").kind, CommandKind::kInvalid);
}

TEST(ConsoleParse, SetServerAcceptsWsAndWss) {
  EXPECT_EQ(ParseCommand("set server ws://192.0.2.10:8080/v1/ws").kind, CommandKind::kSetServer);
  EXPECT_EQ(ParseCommand("set server wss://example.com/v1/ws").kind, CommandKind::kSetServer);
}

TEST(ConsoleParse, SetServerRejectsOtherSchemes) {
  auto c = ParseCommand("set server http://example.com");
  EXPECT_EQ(c.kind, CommandKind::kInvalid);
  EXPECT_FALSE(c.error.empty());
  EXPECT_EQ(ParseCommand("set server").kind, CommandKind::kInvalid);
}

TEST(ConsoleParse, SetToken) {
  auto c = ParseCommand("set token abc123");
  ASSERT_EQ(c.kind, CommandKind::kSetToken) << c.error;
  EXPECT_EQ(c.arg1, "abc123");
  EXPECT_EQ(ParseCommand("set token").kind, CommandKind::kInvalid);
}

TEST(ConsoleParse, SimpleCommands) {
  EXPECT_EQ(ParseCommand("show").kind, CommandKind::kShow);
  EXPECT_EQ(ParseCommand("reboot").kind, CommandKind::kReboot);
  EXPECT_EQ(ParseCommand("help").kind, CommandKind::kHelp);
}

TEST(ConsoleParse, AgentHelpIsAnAliasOfHelp) {
  // esp_console 自身の help と区別するため、実機では agent_help として登録する
  EXPECT_EQ(ParseCommand("agent_help").kind, CommandKind::kHelp);
}

TEST(ConsoleParse, RejectsValuesThatDoNotFit) {
  // Wi-Fi の SSID は 32 バイト、パスワードは 63 バイトまで。NVS の値は 255 バイトまで。
  EXPECT_EQ(ParseCommand("set wifi " + std::string(33, 'a')).kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("set wifi " + std::string(32, 'a')).kind, CommandKind::kSetWifi);
  EXPECT_EQ(ParseCommand("set wifi ssid " + std::string(64, 'p')).kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("set wifi ssid " + std::string(63, 'p')).kind, CommandKind::kSetWifi);
  EXPECT_EQ(ParseCommand("set token " + std::string(256, 't')).kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("set token " + std::string(255, 't')).kind, CommandKind::kSetToken);
  EXPECT_EQ(ParseCommand("set server ws://" + std::string(260, 'h')).kind, CommandKind::kInvalid);
}

TEST(ConsoleParse, DiagWifiOffTakesSeconds) {
  // Wi-Fi の切断からの復帰を、実機で試すための診断コマンド(秒数を、1〜120 に制限する)
  auto c = ParseCommand("diag wifi_off 20");
  ASSERT_EQ(c.kind, CommandKind::kDiagWifiOff) << c.error;
  EXPECT_EQ(c.arg1, "20");
  EXPECT_EQ(ParseCommand("diag wifi_off 0").kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("diag wifi_off 121").kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("diag wifi_off abc").kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("diag wifi_off").kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("diag unknown 5").kind, CommandKind::kInvalid);
  EXPECT_EQ(ParseCommand("diag").kind, CommandKind::kInvalid);
}

TEST(ConsoleParse, UnknownCommandIsInvalid) {
  auto c = ParseCommand("format disk");
  EXPECT_EQ(c.kind, CommandKind::kInvalid);
  EXPECT_FALSE(c.error.empty());
  EXPECT_EQ(ParseCommand("set unknown x").kind, CommandKind::kInvalid);
}

TEST(ConsoleParse, EmptyLineIsNoOp) { EXPECT_EQ(ParseCommand("  ").kind, CommandKind::kNone); }

TEST(ConsoleMask, HidesSecretsButShowsLength) {
  EXPECT_EQ(agent::MaskSecret(""), "(not set)");
  EXPECT_EQ(agent::MaskSecret("abcd"), "****");
  EXPECT_EQ(agent::MaskSecret("change-me-too"), "ch***(13 chars)");
}

}  // namespace
