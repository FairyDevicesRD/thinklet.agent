"""サーバー本体のテストの共通部品。"""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import yaml

from thinklet_agent_server.config import Settings
from thinklet_agent_server.devices.registry import DeviceRegistry
from thinklet_agent_server.live.bridge import LiveBridge, LiveFactory, LiveUnavailableError
from thinklet_agent_server.main import create_app

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_DEVICES = ROOT / "config" / "devices.example.yaml"
PROTOCOL = ROOT.parent / "protocol"

THINKLET = "thinklet-001"
ESP32 = "aa:bb:cc:dd:ee:ff"
TOKENS = {THINKLET: "change-me", ESP32: "change-me-too"}


def example(name: str) -> dict:
    return json.loads((PROTOCOL / "examples" / "valid" / f"{name}.json").read_text("utf-8"))


def esp32_no_video_hello() -> dict:
    """映像を送らない ESP32 の hello(`hello-esp32` から、カメラの宣言と、撮影のツールを除く)。"""
    hello = example("hello-esp32")
    hello["capabilities"] = {"video": "none", "duplex": "half"}
    hello["tools"] = [
        t for t in hello["tools"] if t["name"] != "take_snapshot" and not t.get("image")
    ]
    return hello


def headers(device: str = THINKLET, token: str | None = None, **extra: str) -> dict[str, str]:
    h = {
        "Authorization": f"Bearer {TOKENS[device] if token is None else token}",
        "Device-Id": device,
        "Protocol-Version": "1",
    }
    h.update(extra)
    return h


class RecordingBridge:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.opened = False
        self.closed = False
        self.audio: list[tuple[bytes, int]] = []
        self.tool_responses: list = []
        self.interrupts = 0
        self.video: list[bytes] = []

    async def open(self) -> None:
        if self.fail:
            raise LiveUnavailableError("test")
        self.opened = True

    async def send_audio(self, pcm: bytes, sample_rate: int) -> None:
        self.audio.append((pcm, sample_rate))

    async def send_tool_response(self, responses) -> None:
        self.tool_responses.append(responses)

    async def send_interrupt(self) -> None:
        self.interrupts += 1

    async def send_video(self, jpeg: bytes) -> None:
        self.video.append(jpeg)

    async def close(self) -> None:
        self.closed = True


class RecordingFactory:
    def __init__(self) -> None:
        self.bridges: list[RecordingBridge] = []
        self.fail_next = False

    def __call__(self, session, mode: str) -> LiveBridge:
        b = RecordingBridge(self.fail_next)
        self.fail_next = False
        self.bridges.append(b)
        return b


def devices_data(policy: str | None = None) -> dict:
    """devices.example.yaml の内容。policy があれば demo の exclusive_policy を上書きする。"""
    data = yaml.safe_load(EXAMPLE_DEVICES.read_text(encoding="utf-8"))
    if policy is not None:
        data["groups"]["demo"]["exclusive_policy"] = policy
    return data


def registry_with_policy(policy: str) -> DeviceRegistry:
    return DeviceRegistry.from_dict(devices_data(policy))


def devices_file_with_policy(tmp_path: Path, policy: str) -> Path:
    path = tmp_path / "devices.yaml"
    path.write_text(yaml.safe_dump(devices_data(policy), allow_unicode=True), encoding="utf-8")
    return path


def make_app(
    factory: LiveFactory | None = None, registry: DeviceRegistry | None = None, **settings
):
    s = replace(Settings(devices_file=EXAMPLE_DEVICES), **settings)
    return create_app(s, registry or DeviceRegistry.load(EXAMPLE_DEVICES), factory)
