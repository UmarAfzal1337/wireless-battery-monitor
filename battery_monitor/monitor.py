"""Core background polling engine, persistent state/history store, alert manager, and demo simulator."""

from __future__ import annotations

import json
import os
import platform
import queue
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .autostart import (
    get_autostart_enabled,
    is_autostart_supported,
    set_autostart_enabled,
    sync_autostart_path,
)
from .hid_backend import HidBackend, SystemHidBackend
from .models import (
    AppConfig,
    ConnectionMode,
    DeviceKind,
    DeviceReading,
    DeviceStatus,
    HistoryPoint,
)
from .notifications import send_desktop_notification
from .protocols import (
    AttackSharkX85Provider,
    BluetoothBatteryProvider,
    ChineseOemProvider,
    ControllersProvider,
    EweadnProvider,
    GamingBrandsProvider,
    GloriousMouseProvider,
    LogitechHidppProvider,
    RawmMouseProvider,
    RazerPeripheralProvider,
)

MAX_HISTORY_POINTS = 240

KNOWN_VENDOR_HINTS: dict[int, str] = {
    0x258A: "Sinowealth / Glorious / VGN",
    0x3151: "Rongyuan / Attack Shark / Akko",
    0x0C45: "SONiX / Attack Shark / AJAZZ / AULA / EWEADN",
    0x05AC: "Apple / Shared SONiX",
    0x1D57: "Xenta / Attack Shark / Delux / Inphic",
    0x1915: "Nordic / RAWM / SADES",
    0x046D: "Logitech (HID++)",
    0x1532: "Razer",
    0x1038: "SteelSeries",
    0x1B1C: "Corsair",
    0x0B05: "ASUS ROG / TUF",
    0x03F0: "HyperX (HP)",
    0x0951: "HyperX (Kingston)",
    0x054C: "Sony PlayStation",
    0x3554: "CompX / VXE / VGN / AULA / LAMZU / Scyrox / Zaopin",
    0x373B: "ATK / VXE",
    0x373E: "CompX ODM / Attack Shark R5-R8 / RAWM Hub 3 / Arbiter",
    0x37B0: "LAMZU",
    0x36A7: "WLmouse",
    0x3837: "MCHOSE",
    0x41E4: "MCHOSE / BY Keyboard",
    0x1A2C: "Semico / Attack Shark X98 / AJAZZ",
    0x260D: "DAREU",
    0x3434: "Keychron",
    0x3367: "Endgame Gear",
    0x33E4: "G-Wolves",
    0x3770: "Hitscan",
    0x25A7: "Areson / Redragon",
    0x391D: "VGN / Rongyuan",
    0x342D: "Akko / MonsGeek",
    0x372E: "BY Tech / EWEADN / RK / MACHENIKE",
    0x04F3: "EWEADN X23 Pro",
    0x089D: "EWEADN H2 (Wireless)",
    0x088D: "EWEADN H2 (Wired)",
    0x374A: "Valkyrie (BeiYing)",
    0xA8A5: "AJAZZ / EWEADN E9",
}


def default_data_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "WirelessBatteryMonitor"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "wireless-battery-monitor"


class BatteryMonitorService:
    """Polls connected wireless peripherals, records history, and pushes live updates."""

    def __init__(
        self,
        backend: HidBackend | None = None,
        data_dir: Path | None = None,
        demo_mode: bool = False,
        notify_fn: Callable[[str, str, bool], bool] = send_desktop_notification,
        config: AppConfig | None = None,
    ) -> None:
        self.instance_id: str = uuid.uuid4().hex[:12]
        self.backend: HidBackend = backend or SystemHidBackend()
        self.data_dir: Path = data_dir or default_data_dir()
        self.demo_mode = demo_mode
        self._notify_fn = notify_fn

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._glorious = GloriousMouseProvider()
        self._attack_shark = AttackSharkX85Provider()
        self._logitech = LogitechHidppProvider()
        self._razer = RazerPeripheralProvider()
        self._chinese_oem = ChineseOemProvider()
        self._rawm = RawmMouseProvider()
        self._eweadn = EweadnProvider()
        self._gaming_brands = GamingBrandsProvider()
        self._controllers = ControllersProvider()
        self._bluetooth = BluetoothBatteryProvider()

        self.config: AppConfig = config or self._load_config()
        self._readings: dict[str, DeviceReading] = {}
        self._last_known: dict[str, int] = {}
        self._history: dict[str, list[HistoryPoint]] = {}
        self._last_notified: dict[str, float] = {}
        self._last_poll_iso: str | None = None
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._provider_errors: list[str] = []
        self._demo_tick: int = 0

        self._load_state()
        if self.demo_mode:
            self._seed_demo_history()

    # ---------------- Persistence ----------------

    @property
    def _config_path(self) -> Path:
        return self.data_dir / "config.json"

    @property
    def _state_path(self) -> Path:
        return self.data_dir / "state.json"

    @property
    def custom_wallpaper_path(self) -> Path:
        return self.data_dir / "custom_wallpaper"

    @property
    def has_custom_wallpaper(self) -> bool:
        try:
            return self.custom_wallpaper_path.is_file() and self.custom_wallpaper_path.stat().st_size > 0
        except Exception:
            return False

    def save_custom_wallpaper(self, image_bytes: bytes) -> None:
        self._ensure_data_dir()
        self.custom_wallpaper_path.write_bytes(image_bytes)
        self._broadcast(self.get_snapshot())

    def delete_custom_wallpaper(self) -> None:
        try:
            if self.custom_wallpaper_path.exists():
                self.custom_wallpaper_path.unlink()
        except Exception:
            pass
        self._broadcast(self.get_snapshot())

    def _ensure_data_dir(self) -> None:
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    def _load_config(self) -> AppConfig:
        cfg = AppConfig()
        try:
            if self._config_path.exists():
                raw = json.loads(self._config_path.read_text(encoding="utf-8"))
                cfg = AppConfig.from_dict(raw)
        except Exception:
            pass
        if is_autostart_supported():
            actual = get_autostart_enabled()
            cfg.start_with_windows = actual
            if actual:
                sync_autostart_path()
        return cfg

    def save_config(self, updates: dict[str, Any]) -> AppConfig:
        with self._lock:
            merged = self.config.to_dict()
            merged.update(updates)
            new_cfg = AppConfig.from_dict(merged)
            if "start_with_windows" in updates and is_autostart_supported():
                ok, _msg = set_autostart_enabled(new_cfg.start_with_windows)
                if not ok:
                    new_cfg.start_with_windows = get_autostart_enabled()
            self.config = new_cfg
            self._ensure_data_dir()
            try:
                self._config_path.write_text(json.dumps(self.config.to_dict(), indent=2), encoding="utf-8")
            except Exception:
                pass
            self._wake_event.set()
            snapshot = self.get_snapshot()
        self._broadcast(snapshot)
        return self.config

    def _load_state(self) -> None:
        if self.demo_mode:
            return
        try:
            if not self._state_path.exists():
                return
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            self._last_known = {k: int(v) for k, v in raw.get("last_known", {}).items() if isinstance(v, (int, float))}
            for dev_id, points in raw.get("history", {}).items():
                self._history[dev_id] = [
                    HistoryPoint(
                        timestamp=str(p["timestamp"]),
                        percent=int(p["percent"]),
                        charging=bool(p.get("charging", False)),
                        connection=str(p.get("connection", "2.4GHz")),
                    )
                    for p in points[-MAX_HISTORY_POINTS:]
                ]
        except Exception:
            pass

    def _save_state(self) -> None:
        if self.demo_mode:
            return
        self._ensure_data_dir()
        try:
            payload = {
                "last_known": self._last_known,
                "history": {
                    dev_id: [pt.to_dict() for pt in pts[-MAX_HISTORY_POINTS:]]
                    for dev_id, pts in self._history.items()
                },
            }
            self._state_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception:
            pass

    # ---------------- Lifecycle ----------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self.poll_once()
        self._thread = threading.Thread(target=self._loop, name="battery-poll-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                if q.full():
                    q.get_nowait()
                q.put_nowait(None)  # type: ignore[arg-type]
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def trigger_refresh(self) -> dict[str, Any]:
        self.poll_once()
        return self.get_snapshot()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            interval = self.config.poll_interval_sec
            self._wake_event.wait(timeout=interval)
            self._wake_event.clear()
            if self._stop_event.is_set():
                break
            self.poll_once()

    # ---------------- Polling ----------------

    def poll_once(self) -> list[DeviceReading]:
        if self.demo_mode:
            fresh = self._poll_demo()
        else:
            fresh = self._poll_hardware()

        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            new_map: dict[str, DeviceReading] = {}
            for reading in fresh:
                reading.last_updated = now_iso
                if reading.battery_percent is not None:
                    self._last_known[reading.device_id] = reading.battery_percent
                    reading.last_known_percent = reading.battery_percent
                    self._record_history_point(reading)
                elif reading.device_id in self._last_known:
                    reading.last_known_percent = self._last_known[reading.device_id]
                new_map[reading.device_id] = reading
                self._check_low_battery_alert(reading)

            self._readings = new_map
            self._last_poll_iso = now_iso
            self._save_state()
            snapshot = self.get_snapshot()

        self._broadcast(snapshot)
        return list(new_map.values())

    def _poll_hardware(self) -> list[DeviceReading]:
        readings: list[DeviceReading] = []
        errors: list[str] = []

        for label, fn in (
            ("Glorious", lambda: self._glorious.poll(self.backend)),
            ("Attack Shark / Rongyuan / SONiX", lambda: self._attack_shark.poll(self.backend)),
            ("Logitech HID++", lambda: self._logitech.poll(self.backend)),
            ("Razer", lambda: self._razer.poll(self.backend)),
            ("Chinese & OEM Wireless", lambda: self._chinese_oem.poll(self.backend)),
            ("RAWM", lambda: self._rawm.poll(self.backend)),
            ("EWEADN / BeiYing", lambda: self._eweadn.poll(self.backend)),
            ("SteelSeries / ASUS / HyperX", lambda: self._gaming_brands.poll(self.backend)),
            ("Controllers", lambda: self._controllers.poll(self.backend)),
        ):
            try:
                readings.extend(fn())
            except Exception as exc:
                errors.append(f"{label}: {exc}")

        if self.config.enable_bluetooth:
            try:
                bt_readings = self._bluetooth.poll()
            except Exception as exc:
                bt_readings = []
                errors.append(f"Bluetooth: {exc}")
            # Avoid duplicating Attack Shark X85 Pro if already online via 2.4GHz dongle
            has_x85_hid = any(
                r.device_id == "attack-shark-x85-pro" and r.status in (DeviceStatus.ONLINE, DeviceStatus.CHARGING)
                for r in readings
            )
            for bt in bt_readings:
                if has_x85_hid and "x85" in bt.name.lower():
                    continue
                readings.append(bt)

        with self._lock:
            self._provider_errors = errors

        return readings

    def _record_history_point(self, reading: DeviceReading) -> None:
        if reading.battery_percent is None:
            return
        points = self._history.setdefault(reading.device_id, [])
        # Record if first point, percentage/charging changed, or >= 5 minutes since last point
        should_add = False
        if not points:
            should_add = True
        else:
            last = points[-1]
            if last.percent != reading.battery_percent or last.charging != reading.charging:
                should_add = True
            else:
                try:
                    last_dt = datetime.fromisoformat(last.timestamp)
                    if datetime.now(timezone.utc) - last_dt >= timedelta(minutes=5):
                        should_add = True
                except Exception:
                    should_add = True
        if should_add:
            points.append(
                HistoryPoint(
                    timestamp=reading.last_updated,
                    percent=reading.battery_percent,
                    charging=reading.charging,
                    connection=reading.connection.value,
                )
            )
            if len(points) > MAX_HISTORY_POINTS:
                del points[:-MAX_HISTORY_POINTS]

    def _check_low_battery_alert(self, reading: DeviceReading) -> None:
        if not self.config.notifications_enabled:
            return
        if reading.battery_percent is None or reading.charging:
            return
        if reading.status not in (DeviceStatus.ONLINE, DeviceStatus.WAKING):
            return

        threshold = self.config.low_battery_threshold
        critical = self.config.critical_battery_threshold
        if reading.battery_percent > threshold:
            return

        now_mono = time.monotonic()
        cooldown_sec = self.config.notify_cooldown_min * 60
        last_sent = self._last_notified.get(reading.device_id, 0.0)
        if last_sent and (now_mono - last_sent) < cooldown_sec:
            return

        is_critical = reading.battery_percent <= critical
        title = (
            f"Critical Battery: {reading.name}"
            if is_critical
            else f"Low Battery: {reading.name}"
        )
        msg = f"{reading.name} is at {reading.battery_percent}% ({reading.connection.value}). Plug in USB-C to charge."
        if self._notify_fn(title, msg, is_critical):
            self._last_notified[reading.device_id] = now_mono

    # ---------------- Demo Simulator ----------------

    def _seed_demo_history(self) -> None:
        now = datetime.now(timezone.utc)
        mouse_pts = [94, 91, 88, 86, 83, 81, 78, 76, 74]
        kb_pts = [62, 60, 58, 55, 53, 51, 49, 47, 46]
        self._history["glorious-model-d-wireless"] = [
            HistoryPoint(
                timestamp=(now - timedelta(minutes=30 * (len(mouse_pts) - i))).isoformat(),
                percent=val,
                charging=False,
                connection="2.4GHz",
            )
            for i, val in enumerate(mouse_pts)
        ]
        self._history["attack-shark-x85-pro"] = [
            HistoryPoint(
                timestamp=(now - timedelta(minutes=30 * (len(kb_pts) - i))).isoformat(),
                percent=val,
                charging=False,
                connection="2.4GHz",
            )
            for i, val in enumerate(kb_pts)
        ]

    def _poll_demo(self) -> list[DeviceReading]:
        self._demo_tick += 1
        mouse_pct = max(14, 74 - (self._demo_tick // 4) % 60)
        kb_pct = max(18, 46 - (self._demo_tick // 6) % 28)
        kb_charging = (self._demo_tick % 12) >= 9
        return [
            DeviceReading(
                device_id="glorious-model-d-wireless",
                name="Glorious Model D Wireless",
                brand="Glorious",
                kind=DeviceKind.MOUSE,
                connection=ConnectionMode.WIRELESS_24G,
                status=DeviceStatus.ONLINE,
                battery_percent=mouse_pct,
                charging=False,
                vid="258A",
                pid="2023",
                protocol="Glorious HID Feature 0x83 (Demo)",
                detail="Simulated 2.4GHz wireless telemetry",
                raw_hex=f"00 A1 00 02 02 00 83 00 {mouse_pct:02X}",
            ),
            DeviceReading(
                device_id="attack-shark-x85-pro",
                name="Attack Shark X85 Pro",
                brand="Attack Shark",
                kind=DeviceKind.KEYBOARD,
                connection=ConnectionMode.USB_CABLE if kb_charging else ConnectionMode.WIRELESS_24G,
                status=DeviceStatus.CHARGING if kb_charging else DeviceStatus.ONLINE,
                battery_percent=kb_pct,
                charging=kb_charging,
                vid="3151",
                pid="5002" if kb_charging else "5006",
                protocol="Rongyuan HID Feature 0xF7 (Demo)",
                detail="Simulated USB-C charging" if kb_charging else "Simulated 2.4GHz wireless telemetry",
                raw_hex=f"00 01 {kb_pct:02X} 00 00 01 01",
            ),
        ]

    # ---------------- Diagnostics / HID Scanner ----------------

    def scan_hid_devices(self) -> dict[str, Any]:
        """Enumerate all connected USB HID devices for troubleshooting VID/PID mismatches."""
        if not self.backend.available:
            return {
                "available": False,
                "error": self.backend.error_message,
                "devices": [],
            }
        raw_devices = self.backend.enumerate(0, 0)
        grouped: dict[tuple[int, int], dict[str, Any]] = {}
        for info in raw_devices:
            key = (info.vendor_id, info.product_id)
            if key not in grouped:
                hint = KNOWN_VENDOR_HINTS.get(info.vendor_id, "")
                grouped[key] = {
                    "vid": info.vid_hex,
                    "pid": info.pid_hex,
                    "vid_pid": info.vid_pid,
                    "manufacturer": info.manufacturer_string,
                    "product": info.product_string,
                    "hint": hint,
                    "recognized": bool(hint),
                    "interfaces": [],
                }
            grouped[key]["interfaces"].append(
                {
                    "interface_number": info.interface_number,
                    "usage_page": f"0x{info.usage_page:04X}",
                    "usage": f"0x{info.usage:04X}",
                }
            )
        sorted_list = sorted(grouped.values(), key=lambda d: (not d["recognized"], d["vid_pid"]))
        return {
            "available": True,
            "error": None,
            "count": len(sorted_list),
            "devices": sorted_list,
        }

    # ---------------- Snapshots & Live Subscribers ----------------

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            devices = [r.to_dict() for r in self._readings.values()]
            history = {
                dev_id: [pt.to_dict() for pt in pts[-60:]]
                for dev_id, pts in self._history.items()
            }
            return {
                "version": __version__,
                "instance_id": self.instance_id,
                "demo_mode": self.demo_mode,
                "hid_available": self.backend.available,
                "hid_error": self.backend.error_message,
                "provider_errors": list(self._provider_errors),
                "platform": platform.system(),
                "autostart_supported": is_autostart_supported(),
                "has_custom_wallpaper": self.has_custom_wallpaper,
                "last_poll": self._last_poll_iso,
                "config": self.config.to_dict(),
                "devices": devices,
                "history": history,
            }

    def get_readings(self) -> list[DeviceReading]:
        with self._lock:
            return list(self._readings.values())

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=16)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, snapshot: dict[str, Any]) -> None:
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                if q.full():
                    q.get_nowait()
                q.put_nowait(snapshot)
            except Exception:
                pass
