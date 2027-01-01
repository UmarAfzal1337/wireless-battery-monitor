"""Cross-platform Bluetooth battery reader (fallback for Attack Shark X85 Pro in BT mode & other BT devices).

Reads OS-reported Bluetooth battery percentages without requiring third-party Bluetooth stacks:
- Windows: PowerShell query of PnP property `{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2` (DEVPKEY_Bluetooth_Battery)
- Linux:   `/sys/class/power_supply/*` (HID/Bluetooth batteries exposed by kernel) + `upower` fallback
- macOS:   `ioreg -r -c AppleDeviceManagementHIDEventService`
"""

from __future__ import annotations

import json
import platform
import re
import subprocess
from pathlib import Path

from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

_WINDOWS_BT_SCRIPT = r"""
$props = Get-PnpDevice -Class Bluetooth -Status OK -ErrorAction SilentlyContinue | ForEach-Object {
    $batt = Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2' -ErrorAction SilentlyContinue
    if ($batt -and $null -ne $batt.Data) {
        [PSCustomObject]@{
            Name = $_.FriendlyName
            InstanceId = $_.InstanceId
            Battery = [int]$batt.Data
        }
    }
}
if ($props) { $props | ConvertTo-Json -Compress } else { '[]' }
"""


def _guess_kind(name: str) -> DeviceKind:
    lower = name.lower()
    if any(k in lower for k in ("x85", "keyboard", "kbd", "keychron", "ak820", "aula")):
        return DeviceKind.KEYBOARD
    if any(k in lower for k in ("mouse", "model d", "model o", "glorious", "viper", "superlight")):
        return DeviceKind.MOUSE
    if any(k in lower for k in ("headset", "headphone", "buds", "airpods", "wh-1000", "barracuda")):
        return DeviceKind.HEADSET
    if any(k in lower for k in ("xbox", "dualsense", "controller", "gamepad")):
        return DeviceKind.CONTROLLER
    return DeviceKind.OTHER


def _guess_brand(name: str) -> str:
    lower = name.lower()
    if "attack shark" in lower or "x85" in lower:
        return "Attack Shark"
    if "glorious" in lower or "model d" in lower or "model o" in lower:
        return "Glorious"
    return name.split()[0] if name.strip() else "Bluetooth"


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return cleaned or "bt-device"


class BluetoothBatteryProvider:
    """Reads Bluetooth peripheral battery levels from the local operating system."""

    name = "OS Bluetooth Battery"

    def poll(self) -> list[DeviceReading]:
        system = platform.system()
        if system == "Windows":
            return self._poll_windows()
        if system == "Linux":
            return self._poll_linux()
        if system == "Darwin":
            return self._poll_macos()
        return []

    def _poll_windows(self) -> list[DeviceReading]:
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_BT_SCRIPT],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0 or not proc.stdout.strip():
                return []
            parsed = json.loads(proc.stdout.strip())
            if isinstance(parsed, dict):
                parsed = [parsed]
        except Exception:
            return []

        readings: list[DeviceReading] = []
        seen: set[str] = set()
        for entry in parsed:
            name = str(entry.get("Name") or "Bluetooth Device").strip()
            batt = entry.get("Battery")
            if not isinstance(batt, int) or not (0 <= batt <= 100):
                continue
            dev_id = f"bt-{_slugify(name)}"
            if dev_id in seen:
                continue
            seen.add(dev_id)
            readings.append(
                DeviceReading(
                    device_id=dev_id,
                    name=name,
                    brand=_guess_brand(name),
                    kind=_guess_kind(name),
                    connection=ConnectionMode.BLUETOOTH,
                    status=DeviceStatus.ONLINE,
                    battery_percent=batt,
                    charging=False,
                    protocol="Windows Bluetooth PnP",
                    detail="Connected via Bluetooth",
                )
            )
        return readings

    def _poll_linux(self) -> list[DeviceReading]:
        readings: list[DeviceReading] = []
        power_dir = Path("/sys/class/power_supply")
        if not power_dir.exists():
            return readings

        for supply in sorted(power_dir.iterdir()):
            name_low = supply.name.lower()
            # Skip laptop internal battery / AC adapter
            if not (name_low.startswith("hid-") or "bluetooth" in name_low or "hidpp" in name_low):
                continue
            try:
                cap_file = supply / "capacity"
                if not cap_file.exists():
                    continue
                percent = int(cap_file.read_text(encoding="utf-8").strip())
                if not (0 <= percent <= 100):
                    continue
                model_file = supply / "model_name"
                name = model_file.read_text(encoding="utf-8").strip() if model_file.exists() else supply.name
                status_file = supply / "status"
                raw_status = status_file.read_text(encoding="utf-8").strip().lower() if status_file.exists() else ""
                charging = raw_status == "charging"
                full = raw_status == "full"
                readings.append(
                    DeviceReading(
                        device_id=f"sysfs-{_slugify(supply.name)}",
                        name=name or supply.name,
                        brand=_guess_brand(name),
                        kind=_guess_kind(name),
                        connection=ConnectionMode.BLUETOOTH,
                        status=DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE),
                        battery_percent=percent,
                        charging=charging,
                        protocol="Linux HID/BlueZ sysfs",
                        detail="Connected via Bluetooth / HID battery class",
                    )
                )
            except Exception:
                continue
        return readings

    def _poll_macos(self) -> list[DeviceReading]:
        try:
            proc = subprocess.run(
                ["ioreg", "-r", "-c", "AppleDeviceManagementHIDEventService", "-l"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            if proc.returncode != 0:
                return []
        except Exception:
            return []

        readings: list[DeviceReading] = []
        blocks = proc.stdout.split("+-o ")
        for block in blocks[1:]:
            prod_match = re.search(r'"Product"\s*=\s*"([^"]+)"', block)
            batt_match = re.search(r'"BatteryPercent"\s*=\s*(\d+)', block)
            if not prod_match or not batt_match:
                continue
            name = prod_match.group(1).strip()
            percent = int(batt_match.group(1))
            if not (0 <= percent <= 100):
                continue
            readings.append(
                DeviceReading(
                    device_id=f"bt-{_slugify(name)}",
                    name=name,
                    brand=_guess_brand(name),
                    kind=_guess_kind(name),
                    connection=ConnectionMode.BLUETOOTH,
                    status=DeviceStatus.ONLINE,
                    battery_percent=percent,
                    charging=False,
                    protocol="macOS IORegistry HID/Bluetooth",
                    detail="Connected via Bluetooth",
                )
            )
        return readings
