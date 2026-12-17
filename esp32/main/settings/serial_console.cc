// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#include "settings/serial_console.h"

#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "esp_console.h"
#include "esp_log.h"
#include "esp_system.h"
#include "settings/console_commands.h"

namespace agent {
namespace {

constexpr char kTag[] = "serial_console";
constexpr char kPrompt[] = "agent> ";
constexpr size_t kMaxCommandLineBytes = 512;

Settings* g_settings = nullptr;
std::function<void(int)> g_wifi_off;
std::function<void(ButtonGesture)> g_on_gesture;

void PrintHelp() {
  std::printf(
      "commands:\n"
      "  set wifi <ssid> [password]   Wi-Fi (2.4GHz). reboot to apply\n"
      "  set server <ws://host:port/v1/ws>\n"
      "  set token <device token>\n"
      "  talk                         start a conversation / interrupt / retry (single press)\n"
      "  end                          end the conversation / dismiss an error (long press)\n"
      "  show                         current settings (secrets are masked)\n"
      "  reboot\n");
}

void PrintSettings() {
  std::printf(
      "wifi ssid : %s\nwifi pass : %s\nserver    : %s\ntoken     : %s\nclient id : %s\nvolume    : "
      "%d\n",
      g_settings->wifi_ssid().c_str(), MaskSecret(g_settings->wifi_password()).c_str(),
      g_settings->server_url().c_str(), MaskSecret(g_settings->device_token()).c_str(),
      g_settings->client_id().c_str(), g_settings->volume());
}

void Execute(const Command& c) {
  switch (c.kind) {
    case CommandKind::kNone:
      break;
    case CommandKind::kHelp:
      PrintHelp();
      break;
    case CommandKind::kShow:
      PrintSettings();
      break;
    case CommandKind::kSetWifi:
      std::printf(g_settings->SetWifi(c.arg1, c.arg2) ? "ok (reboot to apply)\n"
                                                      : "error: could not save\n");
      break;
    case CommandKind::kSetServer:
      std::printf(g_settings->SetServerUrl(c.arg1) ? "ok (reboot to apply)\n"
                                                   : "error: could not save\n");
      break;
    case CommandKind::kSetToken:
      std::printf(g_settings->SetDeviceToken(c.arg1) ? "ok (reboot to apply)\n"
                                                     : "error: could not save\n");
      break;
    case CommandKind::kTalk:
      if (g_on_gesture) g_on_gesture(ButtonGesture::kSingle);
      break;
    case CommandKind::kEnd:
      if (g_on_gesture) g_on_gesture(ButtonGesture::kLong);
      break;
    case CommandKind::kReboot:
      std::printf("rebooting...\n");
      esp_restart();
      break;
    case CommandKind::kDiagWifiOff:
      std::printf("wifi off for %s s...\n", c.arg1.c_str());
      if (g_wifi_off) g_wifi_off(std::atoi(c.arg1.c_str()));
      break;
    case CommandKind::kInvalid:
      std::printf("error: %s\n", c.error.c_str());
      break;
  }
}

// esp_console のコマンド。argv を、host でテストしているパーサーに渡す。
int CommandHandler(int argc, char** argv) {
  std::vector<std::string> tokens(argv, argv + argc);
  Execute(ParseTokens(tokens));
  return 0;
}

void Register(const char* name, const char* help) {
  esp_console_cmd_t cmd = {};
  cmd.command = name;
  cmd.help = help;
  cmd.func = &CommandHandler;
  ESP_ERROR_CHECK(esp_console_cmd_register(&cmd));
}

}  // namespace

void StartSerialConsole(Settings* settings, std::function<void(int)> wifi_off,
                        std::function<void(ButtonGesture)> on_gesture) {
  g_settings = settings;
  g_wifi_off = std::move(wifi_off);
  g_on_gesture = std::move(on_gesture);
  esp_console_repl_t* repl = nullptr;
  esp_console_repl_config_t repl_cfg = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
  repl_cfg.prompt = kPrompt;
  repl_cfg.max_cmdline_length = kMaxCommandLineBytes;
  esp_console_dev_usb_serial_jtag_config_t dev_cfg =
      ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
  ESP_ERROR_CHECK(esp_console_new_repl_usb_serial_jtag(&dev_cfg, &repl_cfg, &repl));
  Register("set", "set wifi <ssid> [password] | server <url> | token <token>");
  Register("talk", "start a conversation / interrupt / retry (same as a single press)");
  Register("end", "end the conversation / dismiss an error (same as a long press)");
  Register("show", "show the settings");
  Register("reboot", "reboot");
  Register("diag", "diag wifi_off <seconds>: turn Wi-Fi off, then on (test recovery)");
  Register("agent_help", "show the commands");
  ESP_ERROR_CHECK(esp_console_start_repl(repl));
  ESP_LOGI(kTag, "serial console ready (type 'agent_help')");
}

}  // namespace agent
