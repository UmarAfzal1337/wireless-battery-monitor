"""Core data models and configuration for Wireless Battery Monitor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class DeviceKind(str, Enum):
    MOUSE = "mouse"
    KEYBOARD = "keyboard"
    HEADSET = "headset"
    CONTROLLER = "controller"
    OTHER = "other"


class ConnectionMode(str, Enum):
    WIRELESS_24G = "2.4GHz"
    USB_CABLE = "USB-C"
    BLUETOOTH = "Bluetooth"
    UNKNOWN = "Unknown"


class DeviceStatus(str, Enum):
    ONLINE = "online"
    CHARGING = "charging"
    FULL = "full"
    ASLEEP = "asleep"
    WAKING = "waking"
    OFFLINE = "offline"
    ERROR = "error"


@dataclass
class DeviceReading:
    """Snapshot of a single wireless peripheral's battery and link status."""

    device_id: str
    name: str
    brand: str
    kind: DeviceKind
    connection: ConnectionMode
    status: DeviceStatus
    battery_percent: int | None = None
    charging: bool = False
    vid: str | None = None
    pid: str | None = None
    protocol: str = ""
    detail: str = ""
    last_updated: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    last_known_percent: int | None = None
    raw_hex: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["kind"] = self.kind.value
        data["connection"] = self.connection.value
        data["status"] = self.status.value
        return data

    @property
    def display_percent(self) -> int | None:
        return self.battery_percent if self.battery_percent is not None else self.last_known_percent

    @property
    def is_low(self) -> bool:
        return self.battery_percent is not None and not self.charging and self.battery_percent <= 20


@dataclass
class HistoryPoint:
    timestamp: str
    percent: int
    charging: bool = False
    connection: str = "2.4GHz"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


VALID_THEMES: tuple[str, ...] = (
    "obsidian",
    "arctic",
    "rain",
    "snowfall",
    "sunset",
    "aurora",
    "sakura",
    "cyberpunk",
    "shonen",
    "meadow",
    "crimson-empress",
    "violet-tempest",
    "neon-netrunner",
)


@dataclass
class AppConfig:
    poll_interval_sec: int = 15
    low_battery_threshold: int = 20
    critical_battery_threshold: int = 10
    notifications_enabled: bool = True
    notify_cooldown_min: int = 20
    enable_bluetooth: bool = True
    port: int = 47821
    taskbar_enabled: bool = True
    taskbar_layout: str = "stacked"  # "stacked" (2-line like date/time) or "inline" (1-line)
    taskbar_color_mode: str = "colored"  # "colored" or "monochrome"
    taskbar_x_offset: int = 0
    theme: str = "obsidian"
    start_with_windows: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        defaults = cls()
        layout = str(data.get("taskbar_layout", defaults.taskbar_layout))
        if layout not in ("stacked", "inline"):
            layout = defaults.taskbar_layout
        color_mode = str(data.get("taskbar_color_mode", defaults.taskbar_color_mode))
        if color_mode not in ("colored", "monochrome"):
            color_mode = defaults.taskbar_color_mode
        theme = str(data.get("theme", defaults.theme)).strip().lower()
        if theme not in VALID_THEMES:
            theme = defaults.theme
        return cls(
            poll_interval_sec=max(3, min(300, int(data.get("poll_interval_sec", defaults.poll_interval_sec)))),
            low_battery_threshold=max(5, min(50, int(data.get("low_battery_threshold", defaults.low_battery_threshold)))),
            critical_battery_threshold=max(3, min(30, int(data.get("critical_battery_threshold", defaults.critical_battery_threshold)))),
            notifications_enabled=bool(data.get("notifications_enabled", defaults.notifications_enabled)),
            notify_cooldown_min=max(1, min(180, int(data.get("notify_cooldown_min", defaults.notify_cooldown_min)))),
            enable_bluetooth=bool(data.get("enable_bluetooth", defaults.enable_bluetooth)),
            port=max(1024, min(65535, int(data.get("port", defaults.port)))),
            taskbar_enabled=bool(data.get("taskbar_enabled", defaults.taskbar_enabled)),
            taskbar_layout=layout,
            taskbar_color_mode=color_mode,
            taskbar_x_offset=max(-2000, min(2000, int(data.get("taskbar_x_offset", defaults.taskbar_x_offset)))),
            theme=theme,
            start_with_windows=bool(data.get("start_with_windows", defaults.start_with_windows)),
        )
