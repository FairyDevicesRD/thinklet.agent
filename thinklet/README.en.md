# thinklet.app.agent

English | [日本語](README.md)

**A client app that turns THINKLET into a voice AI agent.**

Press the button on the neck-worn THINKLET and talk. Through `thinklet.agent.server`, Gemini answers you aloud. The agent can describe what the camera sees, and you can ask it by voice to control the device: adjust the volume, record video, or take a photo. The THINKLET can also be controlled from another device connected to the same server (a small ESP32 device), and it can control that device in turn.

THINKLET has no screen, so the app tells the wearer what is happening with **sound cues, spoken prompts (in Japanese) and the camera LED**. If you connect the device over USB and mirror it with scrcpy, a **demo screen** shows the state, captions, the frame sent to the AI, and a tool log. It is meant for developers and demonstrations.

- Package: `ai.fd.thinklet.app.agent`. Kotlin, Jetpack Compose, Hilt, minSdk 27 (THINKLET runs Android 8.1).
- Communication: a persistent WebSocket connection to `thinklet.agent.server`. The specification is in [`protocol/01-protocol.md`](protocol/01-protocol.md).
- Status: the main features (connection, conversation, buttons, tools, camera, sound cues and spoken prompts, demo screen, configuration, cross-device control) are implemented and have been tested end to end on a real THINKLET with a real server.

## Features

| Feature              | Description                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Conversation         | A short press of the center button starts a conversation. A short press during a conversation interrupts the agent, and a long press ends it. The app sends microphone audio and plays the agent's voice, with acoustic echo cancellation (AEC).                                                                                                                                                                                                                                                                                                              |
| Vision               | During a conversation the app sends camera frames at about 1 fps. When you ask something like "What is this?", it takes one high-resolution picture (a snapshot) and answers from it.                                                                                                                                                                                                                                                                                                                                                                         |
| Device tools         | Volume (set, up, down), battery level and time, launching apps, taking photos, and recording video with microphone audio (H.264 800x600 + AAC 16 kHz mono).                                                                                                                                                                                                                                                                                                                                                                                                   |
| Cross-device control | A device on the same server can change the volume of an idle THINKLET or control its recording. When an operation uses the camera, the THINKLET plays a notification sound and lights the camera LED, so the wearer is not photographed unaware. If another device in the same group is already in a conversation, the server refuses the new conversation (`error(busy)`). The THINKLET then returns to standby and says "ほかの端末が使用中です" ("Another device is in use.") along with a sound cue. It does not retry by itself; press the button again. |
| Wearer notifications | Sound cues, spoken prompts in Japanese (offline text-to-speech with Josee TTS), and the camera LED, which stays on while the camera is in use.                                                                                                                                                                                                                                                                                                                                                                                                                |
| Demo screen          | A screen for scrcpy with large text and explicit colors. It shows the state, captions, the frame the AI sees, the tool log, and a summary of the settings.                                                                                                                                                                                                                                                                                                                                                                                                    |
| Configuration        | Push `agent_config.json` with `adb push` and the app reconnects within about one second. It takes priority over the defaults in `local.properties`.                                                                                                                                                                                                                                                                                                                                                                                                           |

## Architecture

```mermaid
flowchart LR
    subgraph THINKLET["THINKLET (this app)"]
        BTN["Buttons<br/>center / left / right"] --> CTRL["AgentController<br/>state machine + action execution"]
        CTRL <--> WS["WebSocket client<br/>(OkHttp, reconnect, ping)"]
        MIC["Microphone<br/>AudioRecord + AEC"] --> CTRL
        CTRL --> SPK["Playback<br/>AudioTrack"]
        CAM["Camera<br/>CameraX"] --> CTRL
        CTRL --> TOOLS["Tools<br/>volume, battery, recording, photos, launching apps"]
        CTRL --> LED["Camera LED"]
        CTRL --> VOICE["Sound cues + spoken prompts<br/>(Josee TTS)"]
        CTRL --> DEMO["Demo screen<br/>(scrcpy)"]
    end
    WS <-->|"WebSocket<br/>JSON + binary"| SRV["thinklet.agent.server"]
    SRV <-->|"Gemini Live"| GEM["Gemini"]
    SRV <-->|"same protocol"| ESP["ESP32 devices"]
```

- The **state machine** (`domain/statemachine/`) is a pure function without side effects. `AgentController` (`data/service/`) carries out its results, such as starting the microphone or sending `conversation.stop`.
- The canonical **protocol** definition lives in `thinklet.agent.server`. The tests use golden JSON files synced from there (`protocol/examples/`) and check that messages can be built and parsed in both directions.
- Layers: `ui/` (buttons, demo screen) → `domain/` (state machine, tools, demo screen content) → `data/` (WebSocket, audio, camera, LED, TTS, configuration, service). Dependency injection uses Hilt (`di/`).

## Example session

1. Press the center button. You hear the start sound and the camera LED turns on. The status band on the scrcpy screen turns green and reads "聞いています" ("Listening").
2. Say "Describe what you can see right now." The agent looks at the camera image and answers. The demo screen shows the frame that was sent to the AI.
3. Say "Turn the volume down." The tool runs and the volume goes down. The tool log on the demo screen shows it.
4. Say "Start recording." You hear a notification sound and the LED stays on. Say "Stop recording" to stop. The video includes audio, whether you are in a conversation or on standby. Copy it to your PC with `adb pull` (or `./scripts/pull-media.sh`) and play it in QuickTime or VLC.
5. Say "What is this part called?" The app takes a snapshot and answers from it.
6. Press the center button while the agent is speaking. The speech stops (an interruption). Hold the center button to end the conversation.
7. Cross-device control: tell the THINKLET "Turn down the volume on Atom", and the volume of the idle ESP32 device goes down. Tell the ESP32 device "Start recording on Thinklet", and the idle THINKLET starts recording (with a notification sound and the LED).

## Requirements

- A **THINKLET** (Android 8.1) and a USB cable. `adb` must work.
- **Build environment**: JDK 17 and the Android SDK (`compileSdk` 36). To show the demo screen on your PC you also need [scrcpy](https://github.com/Genymobile/scrcpy).
- **Server**: run `thinklet.agent.server` (see "Related repositories and overall architecture" below) on a network the THINKLET can reach. The `device_id` and `device_token` in the server's `devices.yaml` must match this app's settings (see below).
- **THINKLET SDK access**: `ai.fd.thinklet:sdk-audio` and `sdk-led` are distributed through GitHub Packages. Create a GitHub token with the `read:packages` scope and put it in `local.properties` as `USERNAME` and `TOKEN` (or set environment variables with the same names).
- Optional: Josee TTS, a separate app, for the Japanese spoken prompts (see below).

## Build and run

```bash
cp local.properties.example local.properties   # edit sdk.dir, USERNAME / TOKEN, and the server settings (AGENT_SERVER_URL etc.)
./gradlew test lint                             # local JVM tests and lint
./gradlew assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant ai.fd.thinklet.app.agent android.permission.RECORD_AUDIO   # the device has no screen, so grant permissions with adb
adb shell pm grant ai.fd.thinklet.app.agent android.permission.CAMERA
adb shell am start -n ai.fd.thinklet.app.agent/.ui.MainActivity
scrcpy                                           # mirror the demo screen to your PC
```

- The app connects to `thinklet.agent.server`, either the real server or the mock server, which lets you develop without Gemini.
- For the spoken prompts, install Josee TTS (a separate app). Its APK is not included in this repository. Installation steps are in section 7 of [`docs/06-operations.md`](docs/06-operations.md) (Japanese).
- [`docs/06-operations.md`](docs/06-operations.md) (Japanese) also covers installation, permissions, configuration, button assignment (`key_config.json`; section 5 explains how to use `key_config.example.json`), retrieving recordings, switching networks, troubleshooting, and a pre-use checklist.
- Retrieve recordings and photos with `./scripts/pull-media.sh`. To turn off audio in recordings, set `"recording": {"audio": false}` in `agent_config.json`.

## Tests

- **296** local tests (`./gradlew test`). They cover the state-machine transition table, protocol messages (golden JSON), the WebSocket client with `MockWebServer` (reconnection, authentication, ping), `AgentController` (with fake connection, microphone, playback and camera: starting, interrupting and ending a conversation, tools, spoken prompts, notifications to the demo screen), configuration, and the demo screen content.
- Steps for testing on a real THINKLET are in [`docs/06-operations.md`](docs/06-operations.md) (Japanese).

## Documentation

| Document                                                        | Contents                                                                                                                          |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| [`docs/06-operations.md`](docs/06-operations.md) (Japanese)     | Operations notes: installation, permissions, configuration, retrieving recordings, switching networks, troubleshooting, checklist |
| [`protocol/01-protocol.md`](protocol/01-protocol.md) (Japanese) | WebSocket protocol specification (the canonical copy is in `protocol/` of `thinklet.agent.server`)                                |

Attributions for third-party software are in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).

## Related repositories and overall architecture

Three repositories make up one system. Every device connects to `thinklet.agent.server` using the same WebSocket protocol, and the server mediates between the devices and Gemini Live.

| Repository                                                                             | Role                                                                                                                                                                                     |
| -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`thinklet.app.agent`](https://github.com/FairyDevicesRD/thinklet.app.agent) (this repository) | The client app for THINKLET (Android 8.1, no screen)                                                                                                                                     |
| [`thinklet.agent.server`](https://github.com/FairyDevicesRD/thinklet.agent.server)     | The server. It connects to Gemini Live, relays cross-device operations, holds the **canonical protocol definition** (`protocol/`), and includes a mock server that works without Gemini. |
| [`thinklet.agent.esp32`](https://github.com/FairyDevicesRD/thinklet.agent.esp32)       | The client for ESP32 (AtomS3R Cam + Atomic Echo Base; no screen, one external button)                                                                                                    |

- **The canonical protocol definition is `protocol/` in `thinklet.agent.server`.** The `protocol/` directory in this repository is a copy made with `scripts/sync-protocol.sh`. Do not edit it. The current revision is in `protocol/PROTOCOL_REVISION`.
- Related: [`thinklet.app.actuator`](https://github.com/FairyDevicesRD/thinklet.app.actuator) is a separate app that controls THINKLET through MCP (Actuator). It is independent of this app. This app borrows ideas from part of its implementation: how to launch apps, how to drive the LED, and how to use local TTS.

## Design notes

- **State machine**: `Disconnected`, `Standby`, `Connecting`, `Listening`, `Thinking` and `Speaking`. The WebSocket stays connected during standby. After sending `conversation.start`, the app does not start the microphone or the camera until it receives `conversation.started`. If the server refuses to start a conversation because another device is in one (`error(busy)`), the app returns to standby and notifies the wearer with a sound and a spoken prompt.
- **Buttons**: a short press of center starts a conversation or interrupts the agent, and a long press ends the conversation. The OS changes the volume with left and right. The app handles input in two ways at once: `dispatchKeyEvent`, and a launch through `key_config.json` combined with `onNewIntent`. `MainActivity` is `singleTask`.
- **Audio**: the microphone is 16 kHz, mono, PCM16, with AEC and noise suppression. Playback is 24 kHz, mono, PCM16. A conversation and a recording share a single microphone.
- **Camera**: during a conversation the app sends JPEG frames at about 1 fps. For "What is this?" it sends one high-resolution picture (`take_snapshot`) as binary frame type `0x04` and returns `tool_result` afterward. Photos and recordings are stored on the device, and the LED is on while the camera is in use.
- **Tools**: they are declared in `hello.tools` and can be called by Gemini on the server or by other devices. Other devices can call only the tools that declare `remote`. `take_snapshot` and `launch_app` cannot be called from other devices.
- **Configuration**: `agent_config.json` (pushed with `adb push`) takes priority over the defaults from `local.properties` (`BuildConfig`). The app has no settings screen.
- **Layers**: `ui/` → `domain/` → `data/`, with dependency injection through Hilt (`di/`). The state machine is a pure function, and `AgentController` carries out its results.

## License

[MIT License](LICENSE) (Copyright (c) 2026 Fairy Devices). For the third-party software used and its licenses, see [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
