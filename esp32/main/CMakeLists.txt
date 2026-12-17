idf_component_register(
    SRCS
        "main.cc"
        "settings/serial_console.cc"
        "settings/settings.cc"
        "settings/console_commands.cc"
        "tools/tool_registry.cc"
        "audio/effect_tones.cc"
        "app/application.cc"
        "app/device_state_machine.cc"
        "app/error_presentation.cc"
        "app/half_duplex_gate.cc"
        "app/session_policy.cc"
        "app/video_gate.cc"
        "camera/camera_service.cc"
        "audio/audio_codec_hal.cc"
        "audio/audio_service.cc"
        "audio/opus_codec.cc"
        "input/button_detector.cc"
        "input/button_mapping.cc"
        "input/button_service.cc"
        "net/agent_protocol.cc"
        "net/disconnect_classifier.cc"
        "net/hello_params.cc"
        "net/message_codec.cc"
        "net/wifi_manager.cc"
    INCLUDE_DIRS "."
    PRIV_REQUIRES
        json console nvs_flash esp_partition esp_wifi esp_event esp_netif esp_timer esp_psram
        esp_driver_i2c esp_driver_i2s esp_driver_gpio
)
