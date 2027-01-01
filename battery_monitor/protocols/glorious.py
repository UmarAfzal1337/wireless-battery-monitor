"""Glorious Wireless mouse battery protocol (Model D Wireless & siblings).

Protocol details (read-only HID Feature Report, Sinowealth / CompX page protocol):
- Vendor ID: 0x258A
- Glorious Model D Wireless:
    - 0x2023: 2.4 GHz wireless receiver
    - 0x2012: USB-C wired cable
- Feature Report (65 bytes including Report ID 0x00):
    Request:  [0x00, 0x00, 0x00, 0x02, 0x02, 0x00, 0x83, 0x00...]
    Response: [0x00, status, 0x00, target, len, 0x00, 0x83, charge_flag, percentage, ...]
      - status: 0xA1 = online/done, 0xA4 / 0x02 = asleep/disconnected, 0xA0 = waking up
      - charge_flag: 0x01 = charging, 0x02 = full (on cable), 0x00 = discharging
      - percentage: 1..100 (0 on battery = pending/no reading yet)
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from ..hid_backend import HidBackend, HidDeviceInfo
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

GLORIOUS_VID = 0x258A

REPORT_LENGTH = 65
REPORT_ID = 0x00
TARGET_MOUSE = 0x02
PAGE_DEVICE = 0x00
CMD_BATTERY = 0x83

STATUS_DONE = 0xA1
STATUS_NO_MOUSE = 0xA4
STATUS_ASLEEP = 0x02
STATUS_WAKING = 0xA0

MAX_SEND_RETRIES = 2
MAX_READ_ATTEMPTS = 5
READ_WAIT_SEC = 0.06


@dataclass(frozen=True)
class GloriousModelSpec:
    model_id: str
    name: str
    wireless_pids: tuple[int, ...]
    wired_pids: tuple[int, ...]


GLORIOUS_MODELS: tuple[GloriousModelSpec, ...] = (
    GloriousModelSpec("glorious-model-d-wireless", "Glorious Model D Wireless", (0x2023,), (0x2012,)),
    GloriousModelSpec("glorious-model-d-minus-wireless", "Glorious Model D- Wireless", (0x2025,), (0x2014,)),
    GloriousModelSpec("glorious-model-d-2-pro", "Glorious Model D 2 PRO", (0x2034,), (0x201A,)),
    GloriousModelSpec("glorious-model-d-2-pro-8k", "Glorious Model D 2 PRO 4K/8KHz", (0x2036,), (0x201C,)),
    GloriousModelSpec("glorious-model-o-wireless", "Glorious Model O Wireless", (0x2022,), (0x2011,)),
    GloriousModelSpec("glorious-model-o-minus-wireless", "Glorious Model O- Wireless", (0x2024,), (0x2013,)),
    GloriousModelSpec("glorious-model-o-pro", "Glorious Model O PRO Wireless", (0x2027,), (0x2015,)),
    GloriousModelSpec("glorious-model-o-2-pro", "Glorious Model O 2 PRO", (0x2033,), (0x2019,)),
    GloriousModelSpec("glorious-model-o-2-pro-8k", "Glorious Model O 2 PRO 4K/8KHz", (0x2035,), (0x201B,)),
    GloriousModelSpec("glorious-series-one-pro", "Glorious Series One PRO", (0x2031,), (0x2018,)),
    GloriousModelSpec("glorious-series-2-pro", "Glorious Series 2 PRO", (0x2039,), (0x201D,)),
)

_PID_LOOKUP: dict[int, tuple[GloriousModelSpec, bool]] = {}
for _spec in GLORIOUS_MODELS:
    for _pid in _spec.wireless_pids:
        _PID_LOOKUP[_pid] = (_spec, False)
    for _pid in _spec.wired_pids:
        _PID_LOOKUP[_pid] = (_spec, True)


def build_battery_request() -> bytes:
    """Build the 65-byte read-only Glorious battery query feature report."""
    buf = bytearray(REPORT_LENGTH)
    buf[0] = REPORT_ID
    buf[3] = TARGET_MOUSE
    buf[4] = 0x02
    buf[5] = PAGE_DEVICE
    buf[6] = CMD_BATTERY
    return bytes(buf)


def normalize_feature_reply(raw: bytes) -> bytes:
    """Normalize 64-byte (no report ID on some hidraw builds) vs 65-byte replies."""
    if not raw:
        return b""
    if len(raw) == 64 and raw[5] == CMD_BATTERY and (len(raw) < 7 or raw[6] != CMD_BATTERY):
        return bytes([REPORT_ID]) + raw
    return raw


@dataclass(frozen=True)
class ParsedGloriousReply:
    state: str  # "data", "asleep", "waking", "pending"
    percent: int | None = None
    charging: bool = False
    full: bool = False
    raw_hex: str = ""


def parse_battery_reply(raw: bytes, wired: bool = False) -> ParsedGloriousReply:
    """Parse a Glorious HID battery feature report response."""
    data = normalize_feature_reply(raw)
    raw_hex = " ".join(f"{b:02X}" for b in data[:12])
    if len(data) < 9 or data[0] != REPORT_ID or data[5] != PAGE_DEVICE or data[6] != CMD_BATTERY:
        return ParsedGloriousReply(state="pending", raw_hex=raw_hex)

    status = data[1]
    if status in (STATUS_NO_MOUSE, STATUS_ASLEEP):
        return ParsedGloriousReply(state="asleep", raw_hex=raw_hex)
    if status == STATUS_WAKING:
        return ParsedGloriousReply(state="waking", raw_hex=raw_hex)
    if status != STATUS_DONE:
        return ParsedGloriousReply(state="pending", raw_hex=raw_hex)

    charge_flag = data[7]
    level = data[8]

    if level > 100 or (level == 0 and charge_flag != 0x01 and not wired):
        return ParsedGloriousReply(state="pending", raw_hex=raw_hex)

    percent = max(1, min(100, level)) if level > 0 else 1
    full = charge_flag == 0x02 or (wired and percent >= 100)
    charging = (charge_flag == 0x01 or wired) and not full
    return ParsedGloriousReply(
        state="data",
        percent=percent,
        charging=charging,
        full=full,
        raw_hex=raw_hex,
    )


def _interface_priority(info: HidDeviceInfo) -> tuple[int, int]:
    """Rank vendor HID collections first, preferring 0xFF01 / 0xFF00 and higher interface numbers."""
    page = info.usage_page
    if page == 0xFF01:
        score = 0
    elif page == 0xFF00:
        score = 1
    elif page >= 0xFF00:
        score = 2
    elif page == 0:
        # On some Linux hidraw setups usage_page may be reported as 0.
        score = 3
    else:
        score = 10
    return (score, -info.interface_number)


class GloriousMouseProvider:
    """Polls Glorious Wireless mice over USB HID (2.4GHz dongle or USB-C cable)."""

    name = "Glorious HID"

    def __init__(self, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep_fn

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []

        all_entries = backend.enumerate(GLORIOUS_VID, 0)
        grouped: dict[str, list[tuple[HidDeviceInfo, GloriousModelSpec, bool]]] = {}
        for entry in all_entries:
            match = _PID_LOOKUP.get(entry.product_id)
            if not match:
                continue
            spec, is_wired = match
            grouped.setdefault(spec.model_id, []).append((entry, spec, is_wired))

        readings: list[DeviceReading] = []
        for model_id, entries in grouped.items():
            # Prefer wired entry if cable is plugged in simultaneously with the dongle
            wired_entries = [e for e in entries if e[2]]
            active_entries = wired_entries if wired_entries else entries
            spec = active_entries[0][1]
            is_wired = active_entries[0][2]

            candidates = sorted(
                (item[0] for item in active_entries),
                key=_interface_priority,
            )
            # Only attempt vendor collections (or unknown usage_page=0 on Linux)
            vendor_candidates = [c for c in candidates if c.usage_page >= 0xFF00 or c.usage_page == 0]
            if not vendor_candidates:
                vendor_candidates = candidates

            reading = self._query_candidates(backend, spec, is_wired, vendor_candidates)
            readings.append(reading)

        return readings

    def _query_candidates(
        self,
        backend: HidBackend,
        spec: GloriousModelSpec,
        wired: bool,
        candidates: list[HidDeviceInfo],
    ) -> DeviceReading:
        last_error = ""
        last_raw = ""
        primary = candidates[0]
        connection = ConnectionMode.USB_CABLE if wired else ConnectionMode.WIRELESS_24G

        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception as exc:
                last_error = str(exc)
                continue

            try:
                parsed = self._query_single_handle(handle, wired=wired)
                if parsed.raw_hex:
                    last_raw = parsed.raw_hex
                if parsed.state == "data":
                    status = (
                        DeviceStatus.FULL
                        if parsed.full
                        else (DeviceStatus.CHARGING if parsed.charging else DeviceStatus.ONLINE)
                    )
                    detail = (
                        "Fully charged on USB-C"
                        if parsed.full
                        else ("Charging via USB-C" if parsed.charging else "Connected via 2.4GHz dongle")
                    )
                    return DeviceReading(
                        device_id=spec.model_id,
                        name=spec.name,
                        brand="Glorious",
                        kind=DeviceKind.MOUSE,
                        connection=connection,
                        status=status,
                        battery_percent=parsed.percent,
                        charging=parsed.charging,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Glorious HID Feature 0x83",
                        detail=detail,
                        raw_hex=parsed.raw_hex,
                    )
                if parsed.state == "asleep":
                    return DeviceReading(
                        device_id=spec.model_id,
                        name=spec.name,
                        brand="Glorious",
                        kind=DeviceKind.MOUSE,
                        connection=connection,
                        status=DeviceStatus.ASLEEP,
                        battery_percent=None,
                        charging=False,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Glorious HID Feature 0x83",
                        detail="Mouse asleep or switched off — move it to wake",
                        raw_hex=parsed.raw_hex,
                    )
                if parsed.state == "waking":
                    return DeviceReading(
                        device_id=spec.model_id,
                        name=spec.name,
                        brand="Glorious",
                        kind=DeviceKind.MOUSE,
                        connection=connection,
                        status=DeviceStatus.WAKING,
                        battery_percent=None,
                        charging=False,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Glorious HID Feature 0x83",
                        detail="Mouse waking up from sleep…",
                        raw_hex=parsed.raw_hex,
                    )
            except Exception as exc:
                last_error = str(exc)
            finally:
                handle.close()

        # Dongle/mouse is connected but didn't answer yet (or permission denied on Linux)
        detail = (
            f"Permission or HID error: {last_error}"
            if last_error
            else "Receiver detected, awaiting mouse reply (move mouse or check udev rules)"
        )
        return DeviceReading(
            device_id=spec.model_id,
            name=spec.name,
            brand="Glorious",
            kind=DeviceKind.MOUSE,
            connection=connection,
            status=DeviceStatus.ERROR if last_error else DeviceStatus.ASLEEP,
            battery_percent=None,
            charging=wired,
            vid=primary.vid_hex,
            pid=primary.pid_hex,
            protocol="Glorious HID Feature 0x83",
            detail=detail,
            raw_hex=last_raw or None,
        )

    def _query_single_handle(self, handle, wired: bool) -> ParsedGloriousReply:
        req = build_battery_request()
        last_parsed = ParsedGloriousReply(state="pending")
        for _ in range(MAX_SEND_RETRIES):
            handle.send_feature_report(req)
            for _ in range(MAX_READ_ATTEMPTS):
                self._sleep(READ_WAIT_SEC)
                raw = handle.get_feature_report(REPORT_ID, REPORT_LENGTH)
                parsed = parse_battery_reply(raw, wired=wired)
                if parsed.raw_hex:
                    last_parsed = parsed
                if parsed.state != "pending":
                    return parsed
        return last_parsed
