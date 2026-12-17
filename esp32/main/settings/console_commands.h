// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_SETTINGS_CONSOLE_COMMANDS_H_
#define MAIN_SETTINGS_CONSOLE_COMMANDS_H_

// 設定のシリアルコンソールのコマンドの解析。ESP-IDF に依存しない。
//   set wifi <ssid> [password]    set server <ws://...>    set token <token>
//   talk    end(ボタンがない機種で、会話を操作する)
//   show    reboot    help    diag wifi_off <秒>(診断: Wi-Fi を止めて、復帰を試す)

#include <string>
#include <string_view>
#include <vector>

namespace agent {

enum class CommandKind {
  kNone,
  kHelp,
  kShow,
  kSetWifi,
  kSetServer,
  kSetToken,
  kReboot,
  kDiagWifiOff,
  kTalk,  // 単押しの代わり: 会話を始める / エージェントの発話を中断する / 接続を再試行する
  kEnd,   // 長押しの代わり: 会話を終える / エラー表示を閉じる
  kInvalid
};

struct Command {
  CommandKind kind = CommandKind::kNone;
  std::string arg1;
  std::string arg2;
  std::string error;  // kInvalid のとき
};

// 空白で区切る。"..." で囲むと、空白を含められる(\" と \\ を使える)。閉じていない引用は、行末まで。
std::vector<std::string> Tokenize(std::string_view line);

Command ParseCommand(std::string_view line);
// すでに分割された引数(argv)から。t[0] がコマンド名。
Command ParseTokens(const std::vector<std::string>& tokens);

// 秘密の値の表示用。先頭の 2 文字と長さだけを見せる(短い値は、すべて隠す)。
std::string MaskSecret(std::string_view value);

}  // namespace agent

#endif  // MAIN_SETTINGS_CONSOLE_COMMANDS_H_
