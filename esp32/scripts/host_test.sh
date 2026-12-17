#!/usr/bin/env bash
#
# host_test.sh — A層(host 単体テスト)をビルドして実行する。ESP-IDF は不要。
# 初回は GoogleTest を取得するため、ネットワークが必要。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BUILD_DIR="${ROOT}/build-host"

EXTRA_ARGS=()
if [[ "$(uname)" == "Darwin" ]]; then
  # Command Line Tools の組み合わせによっては、libc++ のヘッダ(<cstddef>)が見つからない。
  # その場合に備えて、SDK 内の libc++ を明示する。
  SDK_PATH="$(xcrun --show-sdk-path)"
  EXTRA_ARGS+=("-DCMAKE_OSX_SYSROOT=${SDK_PATH}")
  if [[ -d "${SDK_PATH}/usr/include/c++/v1" ]]; then
    EXTRA_ARGS+=("-DCMAKE_CXX_FLAGS=-stdlib=libc++ -isystem ${SDK_PATH}/usr/include/c++/v1")
  fi
fi

cmake -S "${ROOT}/host_test" -B "${BUILD_DIR}" -DCMAKE_BUILD_TYPE=Debug "${EXTRA_ARGS[@]}"
cmake --build "${BUILD_DIR}" --parallel
ctest --test-dir "${BUILD_DIR}" --output-on-failure
