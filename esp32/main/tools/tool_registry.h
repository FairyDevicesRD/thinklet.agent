// Copyright (c) 2026 Fairy Devices
// SPDX-License-Identifier: MIT

#ifndef MAIN_TOOLS_TOOL_REGISTRY_H_
#define MAIN_TOOLS_TOOL_REGISTRY_H_

// 端末操作ツール。take_snapshot 以外は、マイク・カメラを使わず、音も出さない
// (デバイス間操作の対象。他のデバイスから呼ばれても、確認音は鳴らさない。protocol §3.2 tool_call)。
// take_snapshot は、この端末の会話専用(remote: false。カメラは会話中だけ使う)。
// take_photo(remote: true、image: true)は、カメラで 1 枚撮って、サーバーに保存する(0x04 の後に
// tool_result)。約 1 秒の電源投入があるので、非同期(Application が処理する。ExecuteTool
// では実行しない)。他のデバイスから呼ばれても、シャッター音を鳴らす(撮られたことを周囲に知らせるため)。
// ESP-IDF に依存しない。端末の操作は DeviceControl を通すので、host で検証できる。

#include <string>
#include <string_view>
#include <vector>

#include "net/message_codec.h"

namespace agent {

constexpr int kVolumeStep = 10;  // volume_up / volume_down の 1 段階
constexpr int kLevelMin = 0;
constexpr int kLevelMax = 100;

struct DeviceStatus {
  int volume = 0;
  int wifi_rssi_dbm = 0;
  int uptime_s = 0;
  int free_heap_bytes = 0;
};

// 端末の操作。実機では Application が実装する。
class DeviceControl {
 public:
  virtual ~DeviceControl() = default;
  virtual int volume() const = 0;
  virtual void SetVolume(int level) = 0;  // 0〜100
  virtual DeviceStatus Status() const = 0;
  // カメラで 1 枚撮り、スナップショット(0x04)として送る。送れたら true。失敗したら false にして、
  // 理由を error に入れる(tool_result の error になる)。
  virtual bool TakeSnapshot(std::string* error) = 0;
};

struct ToolResult {
  bool ok = false;
  std::string result_json;  // ok のとき
  std::string error;        // !ok のとき
};

constexpr char kTakePhotoTool[] = "take_photo";

// hello.tools に載せる定義(take_snapshot 以外は remote: true)。
std::vector<ToolSpec> ToolSpecs();

ToolResult ExecuteTool(DeviceControl& device, std::string_view name, std::string_view args_json);

}  // namespace agent

#endif  // MAIN_TOOLS_TOOL_REGISTRY_H_
