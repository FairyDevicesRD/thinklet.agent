# thinklet.agent

English | [日本語](README.md)

**An AI conversation agent system that connects THINKLET and small ESP32 devices to the Gemini Live API.**
Press a button on the device and talk; the server relays the conversation to Gemini. You can ask about what the camera sees, ask the device to "turn the volume down" or "take a photo", or have one device control another.

This repository holds three programs and the protocol they share.

| Directory | What it is | Stack |
| --- | --- | --- |
| [`server/`](server/) | Conversation server (relays to Gemini Live, manages cross-device control, includes a mock server) | Python, FastAPI, uv |
| [`thinklet/`](thinklet/) | Client app for THINKLET (a screenless, neck-worn device running an AOSP-based Fairy OS, Android-app compatible, Android 8.1 equivalent) | Kotlin, Jetpack Compose, Hilt |
| [`esp32/`](esp32/) | Client firmware for ESP32-S3 (M5Stack AtomS3R Cam + Atomic Echo Base) | ESP-IDF, C++ |
| [`protocol/`](protocol/) | JSON Schemas and golden JSON for the WebSocket protocol between them (the spec itself is [`docs/01-protocol.md`](docs/01-protocol.md), the single source of truth) | JSON |

```mermaid
flowchart LR
    T["THINKLET<br/>thinklet/"] <-- "WebSocket<br/>(protocol/)" --> S["Server<br/>server/"]
    E["ESP32<br/>esp32/"] <-- "WebSocket<br/>(protocol/)" --> S
    S <--> G["Gemini Live API<br/>(Vertex AI)"]
```

## Where to start

1. **Server**: see "Quick start" in [`server/README.en.md`](server/README.en.md). A mock server lets you try it without Gemini.
2. **THINKLET**: see [`thinklet/README.en.md`](thinklet/README.en.md). Set the server URL and a device token.
3. **ESP32** (optional): see [`esp32/README.en.md`](esp32/README.en.md).

Each README lists requirements, configuration and tests.

## Documentation

Design notes, risks and measurements, and dated experiment records are in [`docs/`](docs/README.md) (Japanese).

## Changing the protocol

There is exactly one `protocol/`, and all three test suites read `protocol/examples/`. Change the protocol together with the three implementations and their tests, in a single PR. See [`protocol/README.md`](protocol/README.md).

## Security

See [`SECURITY.md`](SECURITY.md) for how to report a vulnerability and for operational notes. Connections are unencrypted by default (`ws://`); use them on a trusted local network.

## License

[MIT License](LICENSE). For third-party software, see `THIRD_PARTY_NOTICES.md` in each directory.
