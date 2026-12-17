// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_SETTINGS_SERIAL_CONSOLE_H_
#define MAIN_SETTINGS_SERIAL_CONSOLE_H_

// 設定のシリアルコンソール(USB Serial/JTAG)。
//   set wifi <ssid> [password]   set server <ws://...>   set token <token>   show   reboot   help
// ログと同じ USB に出るので、ログの合間にコマンドを打つ。

#include <functional>

#include "input/button_mapping.h"
#include "settings/settings.h"

namespace agent {

// REPL を起動する(別タスクで動く)。settings は、呼び出し側が、プログラムの間、生かしておく。
// wifi_off: `diag wifi_off <秒>` で呼ばれる(Wi-Fi を止めて復帰を試す。診断用)。
// on_gesture: `talk`(単押し)と `end`(長押し)で呼ばれる。ボタンの代わり。
void StartSerialConsole(Settings* settings, std::function<void(int)> wifi_off,
                        std::function<void(ButtonGesture)> on_gesture);

}  // namespace agent

#endif  // MAIN_SETTINGS_SERIAL_CONSOLE_H_
