"""Attack Shark X85 Pro battery & status protocol.

Supports both known Attack Shark X85 / X85 Pro hardware revisions (all read-only):

1. Rongyuan / YC3123 / RY5088 Platform (Attack Shark X85 Pro):
   - 2.4 GHz wireless receiver: VID 0x3151, PID 0x5006 ("2.4G Wireless Keyboard")
     - Interface 2, usage page 0xFFFF, usage 0x0002, 65-byte Feature Report (report ID 0x00 + 64 bytes)
     - Request:  SetFeature [0x00, 0xF7, 0x00, ...]
     - Response: GetFeature [0x00, canRead, kbBattery, mouseBattery, kbOffline, mouseOffline, canSend, ...]
       - kbOffline == 0 means connected/awake; kbBattery in 1..100 is percentage.
   - USB-C wired cable: VID 0x3151, PID 0x5002 ("Gaming Keyboard")
     - Reported as Connected via USB-C (Charging).

2. SONiX 2.4 GHz Dongle Revision (Attack Shark X85):
   - Receivers: 0x0C45:0xFEFE, 0x0C45:0xFDFD, 0x0C45:0xFEFC, 0x05AC:0x024F (interface 3)
   - Vendor collection 0xFF60:0x0061 (or 0xFF80:0x0001 on 0xFEFC), 33-byte Output/Input reports.
   - Form 0: [0x00, 0x20, 0x01, 0x00, ..., checksum=0x21] -> reply [0x00, 0x20, 0x01, 0x00, LL, ...]
   - Form 1: [0x00, 0xAA, 0x10, 0x18, 0x00, ...]          -> reply [0x00, 0x55, 0x10, ..., byte[26]=LL]
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from ..hid_backend import HidBackend, HidDeviceInfo
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

# --- Rongyuan (Attack Shark X85 Pro & siblings) ---
RONGYUAN_VID = 0x3151
X85_PRO_DONGLE_PID = 0x5006
X85_PRO_CABLE_PID = 0x5002
RONGYUAN_REPORT_LENGTH = 65
RONGYUAN_STATUS_CMD = 0xF7
RONGYUAN_USAGE_PAGE = 0xFFFF
RONGYUAN_USAGE = 0x0002

# Known Rongyuan 2.4GHz wireless receiver PIDs (including 3151:4011 & 3151:5006 used by Attack Shark X85 Pro)
RONGYUAN_KB_DONGLE_NAMES: dict[int, str] = {
    0x4011: "Attack Shark X85 Pro",
    0x4014: "Attack Shark X85 Pro",
    0x4017: "Attack Shark Keyboard",
    0x4021: "Attack Shark Keyboard",
    0x4027: "Attack Shark Keyboard",
    0x4038: "Attack Shark Keyboard",
    0x5006: "Attack Shark X85 Pro",
    0x5007: "Attack Shark X85 Pro",
    0x5008: "Attack Shark X85 Pro",
    0x5020: "Attack Shark Keyboard",
    0x5026: "Attack Shark X82 Pro HE",
    0x502B: "Attack Shark Keyboard",
    0x5031: "Attack Shark Keyboard",
    0x5037: "Attack Shark Keyboard",
    0x5038: "Attack Shark Keyboard",
    0x503D: "Attack Shark Keyboard",
    0x503F: "Attack Shark Keyboard",
    0x5040: "Attack Shark Keyboard",
    0x5042: "Attack Shark Keyboard",
    0x5045: "Attack Shark Keyboard",
    0x504B: "Attack Shark Keyboard",
    0x504E: "Attack Shark Keyboard",
    0x5050: "Attack Shark Keyboard",
    0x5052: "Attack Shark Keyboard",
    0x5055: "Attack Shark Keyboard",
    0x505A: "Attack Shark Keyboard",
}

# Known Rongyuan wired USB-C keyboard PIDs
RONGYUAN_KB_CABLE_PIDS: set[int] = {
    0x4002,
    0x4003,
    0x4010,
    0x4015,
    0x4016,
    0x4018,
    0x5002,
}

# Known Rongyuan mouse-only receiver/cable PIDs (excluded from keyboard auto-detection)
RONGYUAN_MOUSE_ONLY_PIDS: set[int] = {
    0x400B,
    0x4026,
    0x402A,
    0x402D,
    0x5032,
    0x5035,
    0x503A,
    0x5043,
    0x5058,
}

# --- SONiX 2.4GHz Dongle Revision ---
SONIX_REPORT_LENGTH = 33
SONIX_BATTERY_CMD = 0x20
SONIX_BATTERY_ARG = 0x01
SONIX_INFO_CMD = (0xAA, 0x10)
SONIX_INFO_REPLY = (0x55, 0x10)
SONIX_INFO_PAGE = 0x18
SONIX_INFO_LEVEL_INDEX = 26


@dataclass(frozen=True)
class SonixDongleSpec:
    vid: int
    pid: int
    usage_page: int
    usage: int
    shared: bool = False
    required_interface: int | None = None


SONIX_DONGLES: tuple[SonixDongleSpec, ...] = (
    SonixDongleSpec(0x0C45, 0xFEFE, 0xFF60, 0x0061, shared=False),
    SonixDongleSpec(0x0C45, 0xFDFD, 0xFF60, 0x0061, shared=False),
    SonixDongleSpec(0x0C45, 0xFEFC, 0xFF80, 0x0001, shared=False),
    SonixDongleSpec(0x05AC, 0x024F, 0xFF60, 0x0061, shared=True, required_interface=3),
)


# ---------------- Rongyuan Protocol Helpers ----------------


def build_rongyuan_status_request(length: int = RONGYUAN_REPORT_LENGTH, bit7_checksum: bool = True) -> bytes:
    """Build the 65-byte read-only Rongyuan 0xF7 dongle status feature report.

    Rongyuan 2.4GHz receivers (such as 3151:4011 and 3151:5006) use Bit7 framing:
      payload[0] = 0xF7
      payload[7] = (255 - sum(payload[0..6])) & 0xFF = 0x08
    With leading Report ID 0x00, payload[0] is buf[1] and payload[7] is buf[8].
    """
    buf = bytearray(length)
    buf[0] = 0x00
    buf[1] = RONGYUAN_STATUS_CMD
    if bit7_checksum and length >= 9:
        buf[8] = (255 - (sum(buf[1:8]) & 0xFF)) & 0xFF
    return bytes(buf)


def normalize_rongyuan_reply(raw: bytes) -> bytes:
    """Normalize 64-byte (no leading report ID) vs 65-byte Rongyuan status replies."""
    if not raw:
        return b""
    if len(raw) == 64:
        return bytes([0x00]) + raw
    return raw


@dataclass(frozen=True)
class ParsedRongyuanReply:
    valid: bool
    kb_online: bool = False
    kb_percent: int | None = None
    mouse_online: bool = False
    mouse_percent: int | None = None
    raw_hex: str = ""


def parse_rongyuan_status_reply(raw: bytes) -> ParsedRongyuanReply:
    """Parse Rongyuan 0xF7 GetFeature reply:
    [0x00, canRead, kbBattery, mouseBattery, kbOffline, mouseOffline, canSend, deviceTypes, ...]
    """
    data = normalize_rongyuan_reply(raw)
    raw_hex = " ".join(f"{b:02X}" for b in data[:10])
    if len(data) < 7:
        return ParsedRongyuanReply(valid=False, raw_hex=raw_hex)

    # All-zero payload means the receiver hasn't populated the status reply yet
    extra = data[7] if len(data) > 7 else 0
    if (data[1] | data[2] | data[3] | data[4] | data[5] | data[6] | extra) == 0:
        return ParsedRongyuanReply(valid=False, raw_hex=raw_hex)

    kb_online = data[4] == 0
    kb_raw = data[2]
    kb_percent = kb_raw if (kb_online and 1 <= kb_raw <= 100) else None

    mouse_online = data[5] == 0
    mouse_raw = data[3]
    mouse_percent = mouse_raw if (mouse_online and 1 <= mouse_raw <= 100) else None

    return ParsedRongyuanReply(
        valid=True,
        kb_online=kb_online,
        kb_percent=kb_percent,
        mouse_online=mouse_online,
        mouse_percent=mouse_percent,
        raw_hex=raw_hex,
    )


# ---------------- SONiX Protocol Helpers ----------------


def build_sonix_battery_request() -> bytes:
    """Build 33-byte SONiX battery request: 00 20 01 00 ... checksum(0x21)."""
    buf = bytearray(SONIX_REPORT_LENGTH)
    buf[1] = SONIX_BATTERY_CMD
    buf[2] = SONIX_BATTERY_ARG
    buf[-1] = sum(buf[:-1]) & 0xFF
    return bytes(buf)


def build_sonix_info_request() -> bytes:
    """Build 33-byte SONiX device-info request: 00 AA 10 18 00 ..."""
    buf = bytearray(SONIX_REPORT_LENGTH)
    buf[1] = SONIX_INFO_CMD[0]
    buf[2] = SONIX_INFO_CMD[1]
    buf[3] = SONIX_INFO_PAGE
    return bytes(buf)


def normalize_sonix_reply(raw: bytes) -> bytes:
    """Ensure SONiX replies have leading Report ID 0x00 (33 bytes)."""
    if not raw:
        return b""
    if len(raw) == 32:
        return bytes([0x00]) + raw
    return raw


def parse_sonix_battery_reply(raw: bytes) -> int | None:
    """Parse Form 0 reply: [00, 20, 01, 00, LL, ...] -> LL in 1..100."""
    data = normalize_sonix_reply(raw)
    if len(data) < 5:
        return None
    if data[1] != SONIX_BATTERY_CMD or data[2] != SONIX_BATTERY_ARG or data[3] != 0x00:
        return None
    level = data[4]
    return level if 1 <= level <= 100 else None


def parse_sonix_info_reply(raw: bytes) -> int | None:
    """Parse Form 1 device-info reply: [00, 55, 10, ..., byte[26]=LL]."""
    data = normalize_sonix_reply(raw)
    if len(data) <= SONIX_INFO_LEVEL_INDEX:
        return None
    if data[1] != SONIX_INFO_REPLY[0] or data[2] != SONIX_INFO_REPLY[1]:
        return None
    level = data[SONIX_INFO_LEVEL_INDEX]
    return level if 1 <= level <= 100 else None


# ---------------- Provider ----------------


class AttackSharkX85Provider:
    """Polls Attack Shark X85 Pro over Rongyuan 2.4GHz, USB-C cable, or SONiX 2.4GHz dongle."""

    name = "Attack Shark X85 Pro HID"

    def __init__(self, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep_fn
        self._sonix_preferred_form: dict[str, int] = {}

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []

        readings: list[DeviceReading] = []
        rongyuan_readings = self._poll_rongyuan(backend)
        readings.extend(rongyuan_readings)

        sonix_readings = self._poll_sonix(backend)
        readings.extend(sonix_readings)

        return readings

    def _poll_rongyuan(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(RONGYUAN_VID, 0)
        if not entries:
            return []

        by_pid: dict[int, list[HidDeviceInfo]] = {}
        for entry in entries:
            by_pid.setdefault(entry.product_id, []).append(entry)

        dongle_entries: dict[int, list[HidDeviceInfo]] = {}
        cable_entries: list[HidDeviceInfo] = []

        for pid, group in by_pid.items():
            if pid in RONGYUAN_MOUSE_ONLY_PIDS:
                continue
            product_lower = " ".join(e.product_string.lower() for e in group)
            has_config_iface = any(
                (e.usage_page == RONGYUAN_USAGE_PAGE and e.usage == RONGYUAN_USAGE) or e.interface_number == 2
                for e in group
            )

            if pid in RONGYUAN_KB_DONGLE_NAMES or (has_config_iface and "2.4g" in product_lower and "mouse" not in product_lower):
                dongle_entries[pid] = group
            elif pid in RONGYUAN_KB_CABLE_PIDS or (has_config_iface and "keyboard" in product_lower and "2.4g" not in product_lower):
                cable_entries.extend(group)

        readings: list[DeviceReading] = []
        has_x85_dongle_online = False

        for pid, group in dongle_entries.items():
            # Select interface 2 / usage page 0xFFFF usage 2
            candidates = [
                e
                for e in group
                if (e.usage_page == RONGYUAN_USAGE_PAGE and e.usage == RONGYUAN_USAGE)
                or (e.usage_page == 0 and e.interface_number == 2)
            ]
            if not candidates:
                candidates = [e for e in group if e.interface_number == 2] or group

            name = RONGYUAN_KB_DONGLE_NAMES.get(pid, "Attack Shark X85 Pro")
            is_x85_pid = pid in (0x4011, 0x4014, 0x5006, 0x5007, 0x5008) or name == "Attack Shark X85 Pro"
            device_id = "attack-shark-x85-pro" if is_x85_pid else f"attack-shark-{pid:04x}"
            reading = self._query_rongyuan_dongle(backend, device_id, name, candidates)

            # If USB-C cable is ALSO plugged in while dongle is offline/asleep/unreachable, report USB-C charging
            if is_x85_pid and cable_entries and reading.status in (DeviceStatus.ASLEEP, DeviceStatus.OFFLINE, DeviceStatus.ERROR):
                cable = cable_entries[0]
                reading = DeviceReading(
                    device_id=device_id,
                    name="Attack Shark X85 Pro",
                    brand="Attack Shark",
                    kind=DeviceKind.KEYBOARD,
                    connection=ConnectionMode.USB_CABLE,
                    status=DeviceStatus.CHARGING,
                    battery_percent=None,
                    charging=True,
                    vid=cable.vid_hex,
                    pid=cable.pid_hex,
                    protocol=f"Rongyuan USB-C ({cable.vid_pid})",
                    detail="Connected via USB-C cable (charging; unplug or switch to 2.4GHz for live %)",
                    raw_hex=reading.raw_hex,
                )
            elif is_x85_pid:
                has_x85_dongle_online = True
                if cable_entries:
                    reading.charging = True
                    if reading.status == DeviceStatus.ONLINE:
                        reading.status = DeviceStatus.CHARGING
                    reading.detail = "2.4GHz active with USB-C cable attached (charging)"

            readings.append(reading)

        # Cable connected without dongle present
        if cable_entries and not has_x85_dongle_online and not any(r.device_id == "attack-shark-x85-pro" for r in readings):
            cable = cable_entries[0]
            readings.append(
                DeviceReading(
                    device_id="attack-shark-x85-pro",
                    name="Attack Shark X85 Pro",
                    brand="Attack Shark",
                    kind=DeviceKind.KEYBOARD,
                    connection=ConnectionMode.USB_CABLE,
                    status=DeviceStatus.CHARGING,
                    battery_percent=None,
                    charging=True,
                    vid=cable.vid_hex,
                    pid=cable.pid_hex,
                    protocol=f"Rongyuan USB-C ({cable.vid_pid})",
                    detail="Connected via USB-C cable (charging; switch to 2.4GHz or BT for wireless %)",
                )
            )

        return readings

    def _query_rongyuan_dongle(
        self,
        backend: HidBackend,
        device_id: str,
        name: str,
        candidates: list[HidDeviceInfo],
    ) -> DeviceReading:
        primary = candidates[0]
        last_error = ""
        last_raw = ""

        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception as exc:
                last_error = str(exc)
                continue

            try:
                parsed = ParsedRongyuanReply(valid=False)
                for attempt in range(3):
                    if attempt > 0:
                        self._sleep(0.1)
                    req = build_rongyuan_status_request(bit7_checksum=(attempt < 2))
                    handle.send_feature_report(req)
                    self._sleep(0.025)
                    raw = handle.get_feature_report(0x00, RONGYUAN_REPORT_LENGTH)
                    parsed = parse_rongyuan_status_reply(raw)
                    if parsed.raw_hex:
                        last_raw = parsed.raw_hex
                    if parsed.valid:
                        break

                if parsed.valid:
                    if parsed.kb_online:
                        detail = (
                            "Connected via 2.4GHz dongle"
                            if parsed.kb_percent is not None
                            else "Online — waiting for keyboard battery report"
                        )
                        return DeviceReading(
                            device_id=device_id,
                            name=name,
                            brand="Attack Shark",
                            kind=DeviceKind.KEYBOARD,
                            connection=ConnectionMode.WIRELESS_24G,
                            status=DeviceStatus.ONLINE,
                            battery_percent=parsed.kb_percent,
                            charging=False,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="Rongyuan HID Feature 0xF7",
                            detail=detail,
                            raw_hex=parsed.raw_hex,
                        )
                    return DeviceReading(
                        device_id=device_id,
                        name=name,
                        brand="Attack Shark",
                        kind=DeviceKind.KEYBOARD,
                        connection=ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.ASLEEP,
                        battery_percent=None,
                        charging=False,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Rongyuan HID Feature 0xF7",
                        detail="Keyboard asleep or switched off — press a key to wake",
                        raw_hex=parsed.raw_hex,
                    )
            except Exception as exc:
                last_error = str(exc)
            finally:
                handle.close()

        return DeviceReading(
            device_id=device_id,
            name=name,
            brand="Attack Shark",
            kind=DeviceKind.KEYBOARD,
            connection=ConnectionMode.WIRELESS_24G,
            status=DeviceStatus.ERROR if last_error else DeviceStatus.ASLEEP,
            battery_percent=None,
            charging=False,
            vid=primary.vid_hex,
            pid=primary.pid_hex,
            protocol="Rongyuan HID Feature 0xF7",
            detail=f"HID error: {last_error}" if last_error else "Receiver silent — press a key to wake keyboard",
            raw_hex=last_raw or None,
        )

    def _poll_sonix(self, backend: HidBackend) -> list[DeviceReading]:
        readings: list[DeviceReading] = []
        for spec in SONIX_DONGLES:
            entries = backend.enumerate(spec.vid, spec.pid)
            if not entries:
                continue
            if spec.vid == 0x0C45 and spec.pid == 0xFEFE:
                from .eweadn import is_eweadn_sonix_product

                entries = [e for e in entries if not is_eweadn_sonix_product(e.product_string)]
                if not entries:
                    continue

            matching = [
                e
                for e in entries
                if (e.usage_page == spec.usage_page and e.usage == spec.usage)
                and (spec.required_interface is None or e.interface_number == spec.required_interface)
            ]
            if not matching and not spec.shared:
                matching = [e for e in entries if e.usage_page >= 0xFF00 or e.usage_page == 0]
            if not matching:
                continue

            reading = self._query_sonix_candidates(backend, spec, matching)
            if reading is not None:
                readings.append(reading)

        return readings

    def _query_sonix_candidates(
        self,
        backend: HidBackend,
        spec: SonixDongleSpec,
        candidates: list[HidDeviceInfo],
    ) -> DeviceReading | None:
        primary = candidates[0]
        last_error = ""
        last_raw = ""
        path_key = f"{spec.vid:04x}:{spec.pid:04x}"

        forms = [self._sonix_preferred_form[path_key]] if path_key in self._sonix_preferred_form else [0, 1]

        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception as exc:
                last_error = str(exc)
                continue

            try:
                for form in forms:
                    req = build_sonix_battery_request() if form == 0 else build_sonix_info_request()
                    handle.write(req)
                    for _ in range(4):
                        raw = handle.read(SONIX_REPORT_LENGTH, timeout_ms=200)
                        if not raw:
                            break
                        last_raw = " ".join(f"{b:02X}" for b in raw[:10])
                        level = parse_sonix_battery_reply(raw) if form == 0 else parse_sonix_info_reply(raw)
                        if level is not None:
                            self._sonix_preferred_form[path_key] = form
                            product = info.product_string.strip()
                            display_name = (
                                product
                                if product and "2.4g" not in product.lower() and "dongle" not in product.lower()
                                else "Attack Shark X85 (SONiX 2.4G)"
                            )
                            return DeviceReading(
                                device_id=f"attack-shark-sonix-{spec.vid:04x}-{spec.pid:04x}",
                                name=display_name,
                                brand="Attack Shark",
                                kind=DeviceKind.KEYBOARD,
                                connection=ConnectionMode.WIRELESS_24G,
                                status=DeviceStatus.ONLINE,
                                battery_percent=level,
                                charging=False,
                                vid=info.vid_hex,
                                pid=info.pid_hex,
                                protocol=f"SONiX 2.4GHz HID (form {form})",
                                detail="Connected via 2.4GHz SONiX receiver",
                                raw_hex=last_raw,
                            )
            except Exception as exc:
                last_error = str(exc)
            finally:
                handle.close()

        if spec.shared:
            return None

        return DeviceReading(
            device_id=f"attack-shark-sonix-{spec.vid:04x}-{spec.pid:04x}",
            name="Attack Shark X85 (SONiX 2.4G)",
            brand="Attack Shark",
            kind=DeviceKind.KEYBOARD,
            connection=ConnectionMode.WIRELESS_24G,
            status=DeviceStatus.ERROR if last_error else DeviceStatus.ASLEEP,
            battery_percent=None,
            charging=False,
            vid=primary.vid_hex,
            pid=primary.pid_hex,
            protocol="SONiX 2.4GHz HID",
            detail=f"HID error: {last_error}" if last_error else "Keyboard asleep or off — press a key to wake",
            raw_hex=last_raw or None,
        )
