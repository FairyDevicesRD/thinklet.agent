# thinklet.agent / server

English | [日本語](README.md)

**A voice-conversation server that connects THINKLET and ESP32 devices to the Gemini Live API** (Vertex AI + ADC). Talk to a device and it answers; ask it to "turn the volume down" or "take a photo"; ask one device to control another ("turn down the volume on Atom").

## Features

- Speech-to-speech conversation with the Gemini Live API (barge-in, Opus, half-duplex for small devices).
- Two kinds of clients on one server and one protocol: THINKLET (Android 8.1 equivalent, full duplex, video) and ESP32 (AtomS3R Cam + Atomic Echo Base, Opus, half duplex, audio and video).
- Tool calls (`tool_call` / `tool_result`), snapshots the model can look at, and low-fps video for context.
- **Cross-device control**: an agent on one device can call tools on another device in the same group. The server manages permissions, online state, and "one conversation at a time per group" (`exclusive_policy`).
- **Preview page** (`/preview`): see the latest video frames of devices in conversation in a browser. Enabled only when `PREVIEW_TOKEN` is set.
- **Photo storage**: photos taken by `image: true` tools (e.g. the ESP32 `take_photo`) are saved under `PHOTO_DIR`.
- Conversations longer than 10 minutes continue through reconnection (session resumption).
- A mock server that needs no Gemini, and automated scenario checks (`scripts/demo_check.py`).

## The three programs

This repository (`thinklet.agent`) holds the server, two clients, and the protocol they share.

| Directory | Role |
|---|---|
| `server/` (this directory) | The server |
| [`protocol/`](../protocol/) | **The canonical protocol definition** (shared by all three) |
| [`thinklet/`](../thinklet/) | THINKLET (Android 8.1 equivalent) client app |
| [`esp32/`](../esp32/) | ESP32 firmware (AtomS3R Cam + Atomic Echo Base) |

The WebSocket protocol is specified in [`docs/01-protocol.md`](../docs/01-protocol.md) (Japanese), with JSON Schemas and golden JSON examples (protocol revision `protocol/PROTOCOL_REVISION`). When you change the protocol, update the three implementations and their tests together in a single PR (see [`protocol/README.md`](../protocol/README.md)).

## Quick start

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), and the Opus library (`brew install opus` on macOS, `apt install libopus0` on Debian/Ubuntu).

**1. Without Gemini (no credentials needed)**

```bash
uv sync
uv run python scripts/demo_check.py   # runs the scripted scenarios against the real server code
uv run pytest -q
```

**2. With Gemini (Vertex AI)**: a Google Cloud project with Vertex AI enabled, and the `gcloud` CLI. No API keys are used.

```bash
cp config/devices.example.yaml config/devices.yaml   # device ids, tokens, names, groups
cp .env.example .env                                 # set GOOGLE_CLOUD_PROJECT etc.
gcloud auth application-default login                # ADC
uv run uvicorn thinklet_agent_server.main:app --host 0.0.0.0 --port 8081
```

Clients connect to `ws://<server-ip>:8081/v1/ws` with the headers `Device-Id` and `Authorization: Bearer <token>`.

**3. Mock server (for client development; no Gemini)**: generating the mock audio needs macOS `say` and `ffmpeg`.

```bash
uv run python scripts/make_mock_assets.py   # first time only
uv run python scripts/mock_server.py --port 8080
```

See [`.env.example`](.env.example) for settings (`PREVIEW_TOKEN`, `PHOTO_DIR`, …), [`docs/runbook.md`](docs/runbook.md) (Japanese) for operations, and [`SECURITY.md`](../SECURITY.md) for security notes. The server speaks plain `ws://` and HTTP: use it on a trusted LAN, or put a TLS-terminating reverse proxy in front of it and expose `wss://` (WebSocket) and `https://` (preview).

## License

MIT ([`LICENSE`](../LICENSE)). Third-party software and its licenses: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
