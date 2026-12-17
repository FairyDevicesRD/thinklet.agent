# thinklet.agent.esp32

English | [日本語](README.md)

**Client firmware for a voice and vision AI conversation agent on the M5Stack AtomS3R Cam + Atomic Echo Base** (ESP-IDF v5.5.3, C++).
Press a button and talk: the device converses in Japanese with Gemini Live through [`thinklet.agent.server`](https://github.com/FairyDevicesRD/thinklet.agent.server). During a conversation it streams camera frames to the server, so you can ask about what it sees ("What do you see?"). It uses the same server and protocol as THINKLET (a screenless, neck-worn Android device) and supports **cross-device control** (an agent on another device can operate this one, e.g. change its volume or take a photo).

- **No screen.** State is signalled by sounds.
- Half duplex: the microphone is muted while the agent speaks. A single press interrupts the agent.
- Only one device per group can converse at a time (first come, first served; a device that starts later hears a "busy" sound).

Documentation other than this README and the protocol spec is in Japanese.

## Requirements

| Item                | Notes                                                                                                                                       |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| M5Stack AtomS3R Cam | ESP32-S3 (8 MB flash, 8 MB octal PSRAM), GC0308 camera (up to 640x480). No screen; the only button is reset                                 |
| Atomic Echo Base    | Speaker and microphone (ES8311). Stacks under the AtomS3R Cam                                                                               |
| One external button | Pulls the signal line to GND when pressed. Tested: Seeed Grove LED Button (Red)                                                             |
| USB cable           | Flashing, power and the serial console (USB Serial/JTAG)                                                                                    |
| Server              | [`thinklet.agent.server`](https://github.com/FairyDevicesRD/thinklet.agent.server): the real server (Gemini) or the mock server (no Gemini) |
| Dev environment     | macOS or Linux, Python 3.9–3.13, git, network access (to fetch ESP-IDF)                                                                     |

### Wiring the button

Connect the button signal between **GPIO2** and **GND** on the HY2.0 port of the AtomS3R Cam (the internal pull-up is used; no external resistor is needed).

## Controls

| Action                 | Idle                                          | In conversation                       |
| ---------------------- | --------------------------------------------- | ------------------------------------- |
| Single press           | Start a conversation (start sound, then talk) | Interrupt while the agent is speaking |
| Long press (about 1 s) | —                                             | End the conversation (end sound)      |
| Serial `talk` / `end`  | Same as single / long press (for debugging)   | same                                  |

**Sounds:** rising two tones = conversation start; falling two tones = end; rising three short tones = connected to the server; falling three short tones = disconnected; low two tones = error; two medium short beeps = busy (another device in the group is in a conversation); high short two tones ("click") = photo taken (`take_photo`; also played when another device asks for the photo).

## Features

- Conversation with Gemini Live, half duplex, Opus (24 kHz, mono, 60 ms).
- Video: the camera is powered only during a conversation, and 1 fps JPEG frames are sent. The `take_snapshot` tool takes one frame for the AI to look at.
- Photos: the `take_photo` tool (callable from other devices, even when idle) powers the camera for about a second, takes one photo and **stores it on the server** (`PHOTO_DIR`; not deleted automatically). The shutter sound is played just before the photo. Requires server protocol revision 1.0-rev4 or later.
- Device tools: volume, device status (Wi-Fi signal, uptime, free memory).
- Always connected: Wi-Fi/server outages recover automatically (backoff of 1–10 s).

## Architecture

```text
   THINKLET (Android)          AtomS3R Cam + Echo Base (this repository)
   thinklet.app.agent                 thinklet.agent.esp32
          │  WebSocket (JSON + Opus)        │  WebSocket (JSON + Opus 24kHz + JPEG)
          └──────────────┬──────────────────┘
                         ▼
               thinklet.agent.server  ── Gemini Live
```

| Repository                                                                         | Role                                              |
| ---------------------------------------------------------------------------------- | ------------------------------------------------- |
| `thinklet.agent.esp32` (this repo)                                                 | Firmware for ESP32 (AtomS3R Cam + Echo Base)      |
| [`thinklet.app.agent`](https://github.com/FairyDevicesRD/thinklet.app.agent)       | THINKLET (Android) client app                     |
| [`thinklet.agent.server`](https://github.com/FairyDevicesRD/thinklet.agent.server) | Relay server. **Owns the protocol (`protocol/`)** |

The protocol spec is `protocol/01-protocol.md` (Japanese). Its source of truth is `protocol/` in `thinklet.agent.server`; the copy here is synced with `scripts/sync-protocol.sh` and **must not be edited directly**. The JSON in `protocol/examples/` is used by the host tests.

Source layout (`main/`): `app/` (event coordination, state machine, half-duplex and video gates), `net/` (WebSocket, message codec, Wi-Fi), `audio/` (ES8311/I2S, Opus, playback queue, sound effects), `camera/` (camera power, JPEG encoding, frame sending), `input/` (button), `tools/` (device tools), `settings/` (NVS, serial console), `board/` (pin map). `host_test/` has unit tests that run without ESP-IDF (GoogleTest).

## Server setup

See the [server README](https://github.com/FairyDevicesRD/thinklet.agent.server) for details. The minimum to connect this firmware:

- **Without Gemini (mock server):** `uv sync`, `uv run python scripts/make_mock_assets.py` (once), `uv run python scripts/mock_server.py --port 8080`. Connect to `ws://<server PC IP>:8080/v1/ws`. The mock rejects unregistered `Device-Id`s: copy `config/devices.example.yaml` to `config/devices.yaml` and add this device's MAC (the mock prefers `devices.yaml` when it exists), or start it with `--no-auth`.
- **With Gemini (real server):** you need a Google Cloud project with Vertex AI and `gcloud` (for ADC). Prepare `config/devices.yaml` and `.env`, then run `uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8081`. Connect to `ws://<server PC IP>:8081/v1/ws`.
- **Register the device** in the server's `config/devices.yaml`: this device's `id` (its MAC address, shown as `device id` in the boot log), `token`, call name (`name`) and `group` (see the server's `config/devices.example.yaml`).
- Put the server PC and the device on the same LAN (2.4 GHz Wi-Fi).

## Build and flash

```bash
bash scripts/setup_esp_idf.sh                  # unpack ESP-IDF v5.5.3 into this repo (first time only; several GB)
cp sdkconfig.defaults.local.example sdkconfig.defaults.local   # initial values (not tracked by git; can also be set over serial)
scripts/idf.sh -DSDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.atoms3r-cam-echo-base;sdkconfig.defaults.local" set-target esp32s3
scripts/idf.sh build
scripts/idf.sh -p /dev/cu.usbmodem2101 flash   # adjust the port (macOS: ls /dev/cu.usbmodem*; Linux: /dev/ttyACM0)
```

`sdkconfig.defaults.local` holds your Wi-Fi password and token: **never commit it** (it is in `.gitignore`).

## Configuration

Wi-Fi (2.4 GHz), server URL and device token can be set over the USB serial console (115200 bps) and are stored in NVS.

| Command                             | Meaning                                               |
| ----------------------------------- | ----------------------------------------------------- |
| `set wifi <ssid> [password]`        | Wi-Fi (2.4 GHz only; quote values containing spaces)  |
| `set server <ws://host:port/v1/ws>` | Server URL                                            |
| `set token <token>`                 | Device token (must match the server's `devices.yaml`) |
| `show`                              | Current settings (secrets partly masked)              |
| `talk` / `end`                      | Same as single / long press                           |
| `diag wifi_off <seconds>`           | Turn Wi-Fi off temporarily to test recovery           |
| `agent_help`                        | List commands                                         |

Reboot to apply. Unplugging and replugging USB is the most reliable way (opening the serial port reboots the device).

## Tests

```bash
scripts/host_test.sh      # no ESP-IDF needed (network access is needed on the first run to fetch GoogleTest and cJSON)
```

The golden JSON in `protocol/examples/` verifies that messages are built and parsed as the spec says. Hardware behavior (Wi-Fi, audio, video, button) is verified by flashing and checking the serial log and the server log.

## Documentation

| File                      | Content                                                         |
| ------------------------- | --------------------------------------------------------------- |
| `docs/demo-runbook.md`    | Flashing, configuration, checks, troubleshooting (Japanese)     |
| `protocol/01-protocol.md` | WebSocket protocol (Japanese; owned by `thinklet.agent.server`) |
| `THIRD_PARTY_NOTICES.md`  | Third-party software and attributions                           |

## Security

See `SECURITY.md` for how to report vulnerabilities and for operational notes (plaintext `ws://`, credentials, camera and microphone, photo storage, and more).

## License

MIT License (`LICENSE`). See `THIRD_PARTY_NOTICES.md` for third-party software and attribution.

**Note:** the Espressif components used by the firmware (`esp_audio_codec`, `esp_new_jpeg`) are licensed **for use on Espressif products (ESP32 series) only**. This firmware targets the ESP32-S3 only, but check each component's license before porting to another chip.
