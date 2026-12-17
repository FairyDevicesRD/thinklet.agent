"""devices.yaml の読み込みと認証。"""

from __future__ import annotations

import hmac
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_VIDEO = {"fps": 1, "max_edge": 640, "snapshot_max_edge": 1280, "jpeg_quality": 70}


class DeviceConfigError(ValueError):
    pass


def normalize_label(text: str) -> str:
    """呼び名の比較用(全角半角、大文字小文字、前後の空白を区別しない)。"""
    return unicodedata.normalize("NFKC", text).strip().casefold()


EXCLUSIVE_POLICIES = ("first", "latest")
DEFAULT_EXCLUSIVE_POLICY = "first"


@dataclass(frozen=True)
class GroupConfig:
    name: str
    exclusive_conversation: bool = False
    exclusive_policy: str = DEFAULT_EXCLUSIVE_POLICY  # first(先勝ち)/ latest(後勝ち)


@dataclass(frozen=True)
class DeviceConfig:
    id: str
    token: str = field(repr=False)
    name: str | None = None
    aliases: tuple[str, ...] = ()
    group: str | None = None
    persona: str = ""
    video: dict[str, int] = field(default_factory=lambda: dict(DEFAULT_VIDEO))
    default_mode: str | None = None
    downlink_lead_ms: int | None = None


class DeviceRegistry:
    def __init__(self, devices: list[DeviceConfig], groups: dict[str, GroupConfig]) -> None:
        self.devices = {d.id: d for d in devices}
        self.groups = groups
        if len(self.devices) != len(devices):
            raise DeviceConfigError("devices.yaml: id が重複しています")
        self._check_names()

    def _check_names(self) -> None:
        """呼び名は、グループ内で一意。比較は、呼び出しの解決と同じ正規化で行う。"""
        seen: dict[tuple[str | None, str], str] = {}
        for d in self.devices.values():
            for label in ([d.name] if d.name else []) + list(d.aliases):
                key = (d.group, normalize_label(label))
                if key in seen:
                    raise DeviceConfigError(
                        f"devices.yaml: 呼び名 {label!r} がグループ {d.group!r} で重複しています"
                        f"({seen[key]} と {d.id})。全角半角・大文字小文字は区別しません"
                    )
                seen[key] = d.id

    @classmethod
    def load(cls, path: Path) -> DeviceRegistry:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except FileNotFoundError:
            raise DeviceConfigError(
                f"{path} が見つかりません(config/devices.example.yaml をコピーしてください)"
            ) from None
        return cls.from_dict(data)

    @staticmethod
    def _parse_group(name: str, raw: dict[str, Any]) -> GroupConfig:
        policy = str(raw.get("exclusive_policy", DEFAULT_EXCLUSIVE_POLICY))
        if policy not in EXCLUSIVE_POLICIES:
            raise DeviceConfigError(
                f"devices.yaml: グループ {name!r} の exclusive_policy {policy!r} は扱えません"
                f"(使えるのは {', '.join(EXCLUSIVE_POLICIES)})"
            )
        return GroupConfig(name, bool(raw.get("exclusive_conversation", False)), policy)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DeviceRegistry:
        groups = {
            str(name): cls._parse_group(str(name), g or {})
            for name, g in (data.get("groups") or {}).items()
        }
        devices = []
        for raw in data.get("devices") or []:
            if "id" not in raw or "token" not in raw:
                raise DeviceConfigError("devices.yaml: デバイスには id と token が必要です")
            group = raw.get("group")
            if group is not None and str(group) not in groups:
                groups[str(group)] = GroupConfig(str(group))
            devices.append(
                DeviceConfig(
                    id=str(raw["id"]),
                    token=str(raw["token"]),
                    name=raw.get("name"),
                    aliases=tuple(str(a) for a in raw.get("aliases") or ()),
                    group=str(group) if group is not None else None,
                    persona=str(raw.get("persona") or "").strip(),
                    video={**DEFAULT_VIDEO, **(raw.get("video") or {})},
                    default_mode=raw.get("default_mode"),
                    downlink_lead_ms=raw.get("downlink_lead_ms"),
                )
            )
        return cls(devices, groups)

    def authenticate(self, device_id: str | None, token: str | None) -> DeviceConfig | None:
        """`(Device-Id, token)` の組が一致したときだけ、デバイス設定を返す。"""
        dev = self.devices.get(device_id or "")
        if dev is None or token is None:
            return None
        return dev if hmac.compare_digest(dev.token.encode(), token.encode()) else None

    def exclusive_policy(self, group: str | None) -> str | None:
        """排他が有効なグループの方針(`first` / `latest`)。排他でなければ None。"""
        g = self.groups.get(group) if group else None
        return g.exclusive_policy if g and g.exclusive_conversation else None

    def is_exclusive(self, group: str | None) -> bool:
        g = self.groups.get(group) if group else None
        return bool(g and g.exclusive_conversation)
