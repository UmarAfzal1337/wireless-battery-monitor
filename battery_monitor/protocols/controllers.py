"""Wireless controller battery provider: Sony DualSense / DualShock 4 (USB & BT) + Xbox (Windows XInput)."""

from __future__ import annotations

import platform

from ..hid_backend import HidBackend
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

SONY_VID = 0x054C
SONY_CONTROLLERS: dict[int, tuple[str, bool]] = {
    0x0CE6: ("Sony DualSense", True),
    0x0DF2: ("Sony DualSense Edge", True),
    0x05C4: ("Sony DualShock 4", False),
    0x09CC: ("Sony DualShock 4", False),
    0x0BA0: ("Sony DualShock 4 (Wireless Adapter)", False),
}

# XInput battery level constants (xinput1_4.dll)
_XINPUT_BATT_EMPTY = 0
_XINPUT_BATT_LOW = 1
_XINPUT_BATT_MEDIUM = 2
_XINPUT_BATT_FULL = 3
_XINPUT_TYPE_WIRED = 1
_XINPUT_TYPE_DISCONNECTED = 0


def parse_dualsense_report(raw: bytes) -> tuple[int | None, bool, bool]:
    """Parse Sony DualSense USB (0x01, byte 53) or Bluetooth (0x31, byte 54) input report."""
    if not raw:
        return None, False, False
    if raw[0] == 0x01 and len(raw) > 53:
        status_byte = raw[53]
    elif raw[0] == 0x31 and len(raw) > 54:
        status_byte = raw[54]
    else:
        return None, False, False
    level_nibble = status_byte & 0x0F
    state_nibble = (status_byte >> 4) & 0x0F
    pct = min(100, (level_nibble + 1) * 10) if state_nibble in (0, 1) else (100 if state_nibble == 2 else None)
    if level_nibble == 0 and state_nibble == 0:
        pct = 5
    charging = state_nibble == 1
    full = state_nibble == 2
    return pct, charging, full


def parse_dualshock4_report(raw: bytes) -> tuple[int | None, bool, bool]:
    """Parse Sony DualShock 4 USB (0x01, byte 30) or Bluetooth (0x11, byte 32) input report."""
    if not raw:
        return None, False, False
    if raw[0] == 0x01 and len(raw) > 30:
        b = raw[30]
    elif raw[0] == 0x11 and len(raw) > 32:
        b = raw[32]
    else:
        return None, False, False
    cable = bool(b & 0x10)
    raw_lvl = b & 0x0F
    full = cable and raw_lvl >= 11
    charging = cable and not full
    pct = 100 if full else min(100, raw_lvl * 10 if cable else min(10, raw_lvl + 1) * 10)
    return pct, charging, full


class ControllersProvider:
    """Polls PlayStation DualSense/DS4 (via HID) and Xbox controllers (via Windows XInput)."""

    name = "PlayStation & Xbox Controllers"

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        readings: list[DeviceReading] = []
        if backend.available:
            readings.extend(self._poll_playstation(backend))
        if platform.system() == "Windows":
            readings.extend(self._poll_windows_xinput())
        return readings

    def _poll_playstation(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(SONY_VID, 0)
        readings: list[DeviceReading] = []
        for idx, info in enumerate(entries):
            spec = SONY_CONTROLLERS.get(info.product_id)
            if not spec:
                continue
            if info.usage_page != 0x01 or info.usage != 0x05:
                continue
            name, is_ds = spec
            path_str = info.path.decode("utf-8", errors="ignore") if isinstance(info.path, bytes) else str(info.path)
            is_bt = "{00001124-" in path_str.lower()
            conn = ConnectionMode.BLUETOOTH if is_bt else (ConnectionMode.WIRELESS_24G if info.product_id == 0x0BA0 else ConnectionMode.USB_CABLE)

            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                raw = handle.read(78, timeout_ms=200)
                pct, charging, full = parse_dualsense_report(raw) if is_ds else parse_dualshock4_report(raw)
                readings.append(
                    DeviceReading(
                        device_id=f"sony-{info.pid_hex.lower()}-{idx}",
                        name=name,
                        brand="Sony",
                        kind=DeviceKind.CONTROLLER,
                        connection=conn,
                        status=DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE),
                        battery_percent=pct,
                        charging=charging,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="PlayStation HID",
                        detail="Charging" if charging else f"Connected via {conn.value}",
                    )
                )
            except Exception:
                continue
            finally:
                handle.close()
        return readings

    def _poll_windows_xinput(self) -> list[DeviceReading]:
        try:
            import ctypes

            xinput = ctypes.windll.xinput1_4

            class XINPUT_BATTERY_INFORMATION(ctypes.Structure):
                _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]

            readings: list[DeviceReading] = []
            level_map = {
                _XINPUT_BATT_EMPTY: 5,
                _XINPUT_BATT_LOW: 25,
                _XINPUT_BATT_MEDIUM: 65,
                _XINPUT_BATT_FULL: 100,
            }
            for slot in range(4):
                info = XINPUT_BATTERY_INFORMATION()
                res = xinput.XInputGetBatteryInformation(slot, 0, ctypes.byref(info))
                if res != 0 or info.BatteryType == _XINPUT_TYPE_DISCONNECTED:
                    continue
                is_wired = info.BatteryType == _XINPUT_TYPE_WIRED
                pct = 100 if is_wired else level_map.get(info.BatteryLevel, None)
                readings.append(
                    DeviceReading(
                        device_id=f"xbox-xinput-{slot}",
                        name=f"Xbox Controller #{slot + 1}" if slot > 0 else "Xbox Wireless Controller",
                        brand="Xbox",
                        kind=DeviceKind.CONTROLLER,
                        connection=ConnectionMode.USB_CABLE if is_wired else ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.CHARGING if is_wired else DeviceStatus.ONLINE,
                        battery_percent=pct,
                        charging=is_wired,
                        protocol="Windows XInput",
                        detail="Connected via USB" if is_wired else "Connected wirelessly (4-step level)",
                    )
                )
            return readings
        except Exception:
            return []
