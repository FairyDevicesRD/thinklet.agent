# A層テスト(ESP-IDF 不要)。実行は scripts/host_test.sh。
cmake_minimum_required(VERSION 3.16)
project(thinklet_agent_host_test C CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# 古い cmake_minimum_required を持つ依存(cJSON)を、新しい CMake で扱えるようにする
set(CMAKE_POLICY_VERSION_MINIMUM 3.5)

include(FetchContent)
FetchContent_Declare(
  googletest
  URL https://github.com/google/googletest/archive/refs/tags/v1.15.2.tar.gz)
set(gtest_force_shared_crt ON CACHE BOOL "" FORCE)
# ESP-IDF の `json` コンポーネントは cJSON。host テストでも同じ API の cJSON を使う。
FetchContent_Declare(
  cjson
  URL https://github.com/DaveGamble/cJSON/archive/refs/tags/v1.7.18.tar.gz)
set(ENABLE_CJSON_TEST OFF CACHE BOOL "" FORCE)
set(ENABLE_CJSON_UNINSTALL OFF CACHE BOOL "" FORCE)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "" FORCE)
set(ENABLE_CJSON_UTILS OFF CACHE BOOL "" FORCE)
FetchContent_MakeAvailable(googletest cjson)

enable_testing()

set(MAIN_DIR ${CMAKE_CURRENT_SOURCE_DIR}/../main)
add_executable(host_test
  smoke_test.cc
  message_codec_test.cc
  half_duplex_gate_test.cc
  device_state_machine_test.cc
  button_mapping_test.cc
  button_detector_test.cc
  connection_cue_test.cc
  power_up_sequence_test.cc
  ws_message_assembler_test.cc
  packet_ring_test.cc
  deadline_test.cc
  tool_registry_test.cc
  console_commands_test.cc
  effect_tones_test.cc
  effect_queue_test.cc
  hello_params_test.cc
  error_presentation_test.cc
  disconnect_classifier_test.cc
  session_policy_test.cc
  video_gate_test.cc
  ${MAIN_DIR}/net/message_codec.cc
  ${MAIN_DIR}/tools/tool_registry.cc
  ${MAIN_DIR}/audio/effect_tones.cc
  ${MAIN_DIR}/net/hello_params.cc
  ${MAIN_DIR}/app/error_presentation.cc
  ${MAIN_DIR}/net/disconnect_classifier.cc
  ${MAIN_DIR}/app/session_policy.cc
  ${MAIN_DIR}/app/video_gate.cc
  ${MAIN_DIR}/settings/console_commands.cc
  ${MAIN_DIR}/app/half_duplex_gate.cc
  ${MAIN_DIR}/app/device_state_machine.cc
  ${MAIN_DIR}/input/button_detector.cc
  ${MAIN_DIR}/input/button_mapping.cc)
target_include_directories(host_test PRIVATE ${MAIN_DIR} ${cjson_SOURCE_DIR})
target_compile_definitions(host_test PRIVATE
  PROTOCOL_EXAMPLES_DIR="${CMAKE_CURRENT_SOURCE_DIR}/../../protocol/examples")
target_link_libraries(host_test GTest::gtest_main cjson)
include(GoogleTest)
gtest_discover_tests(host_test)
