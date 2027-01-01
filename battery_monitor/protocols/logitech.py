"""Logitech HID++ 2.0 battery protocol (Lightspeed, Bolt, Unifying, Nano receivers & USB-C).

Read-only HID++ 2.0 queries (never writes registers or settings):
- Supports receiver slots 1..6 (0xC5xx PIDs) and direct USB-C wired devices (device index 0xFF).
- Feature discovery via Root (0x0000):
  - 0x1004 UnifiedBattery (most modern G Pro X Superlight / Superlight 2, MX Master 3S, G502 X, G915, etc.)
  - 0x1000 BatteryStatus (older HID++ 2.0 devices)
  - 0x1001 BatteryVoltage (voltage-based mice like G305 / G Pro Wireless)
  - 0x0005 DeviceName (reads friendly name & device kind once and caches per slot)
"""

from __future__ import annotations

from dataclasses import dataclass

from ..hid_backend import HidBackend, HidDeviceInfo, HidHandle
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

LOGITECH_VID = 0x046D
SW_ID = 0x0C
SHORT_REPORT_ID = 0x10
LONG_REPORT_ID = 0x11
SHORT_LEN = 7
LONG_LEN = 20

FEATURE_NAME = 0x0005
BATTERY_FEATURES = (0x1004, 0x1000, 0x1001)

# Li-ion voltage (mV) -> approximate percentage curve used by Solaar / HID++ 0x1001
_VOLTAGE_TABLE: tuple[tuple[int, int], ...] = (
    (4186, 100),
    (4067, 90),
    (3989, 80),
    (3922, 70),
    (3859, 60),
    (3811, 50),
    (3778, 40),
    (3751, 30),
    (3717, 20),
    (3671, 10),
    (3500, 5),
    (3300, 0),
)


def voltage_mv_to_percent(mv: int) -> int:
    if mv >= _VOLTAGE_TABLE[0][0]:
        return 100
    if mv <= _VOLTAGE_TABLE[-1][0]:
        return 0
    for i in range(len(_VOLTAGE_TABLE) - 1):
        v_hi, p_hi = _VOLTAGE_TABLE[i]
        v_lo, p_lo = _VOLTAGE_TABLE[i + 1]
        if v_lo <= mv <= v_hi:
            ratio = (mv - v_lo) / max(1, v_hi - v_lo)
            return int(round(p_lo + ratio * (p_hi - p_lo)))
    return 0


def parse_unified_battery_1004(params: bytes) -> tuple[int | None, bool, bool]:
    """Parse HID++ 0x1004 UnifiedBattery GetStatus reply params: [soc, levelBits, chargeStatus, extPower]."""
    if len(params) < 3:
        return None, False, False
    soc = params[0]
    level_bits = params[1]
    charge_status = params[2]
    if 1 <= soc <= 100:
        pct: int | None = soc
    elif level_bits & 0x08:
        pct = 90
    elif level_bits & 0x04:
        pct = 50
    elif level_bits & 0x02:
        pct = 20
    elif level_bits & 0x01:
        pct = 5
    else:
        pct = None
    charging = charge_status in (1, 2)
    full = charge_status == 3
    return pct, charging, full


def parse_battery_status_1000(params: bytes) -> tuple[int | None, bool, bool]:
    """Parse HID++ 0x1000 BatteryStatus reply params: [level, nextLevel, status]."""
    if len(params) < 3:
        return None, False, False
    level = params[0]
    status = params[2]
    pct = level if 1 <= level <= 100 else None
    charging = status in (1, 2, 4)
    full = status == 3
    return pct, charging, full


def parse_battery_voltage_1001(params: bytes) -> tuple[int | None, bool, bool]:
    """Parse HID++ 0x1001 BatteryVoltage reply params: [mV_hi, mV_lo, flags]."""
    if len(params) < 3:
        return None, False, False
    mv = (params[0] << 8) | params[1]
    flags = params[2]
    if mv < 2500 or mv > 5000:
        return None, False, False
    charging = bool(flags & 0x80) and not bool(flags & 0x40)
    full = bool(flags & 0x40)
    return voltage_mv_to_percent(mv), charging, full


def _kind_from_hidpp_type(dev_type: int) -> DeviceKind:
    if dev_type == 0:
        return DeviceKind.KEYBOARD
    if dev_type in (3, 4):
        return DeviceKind.MOUSE
    if dev_type == 8:
        return DeviceKind.HEADSET
    if dev_type == 7:
        return DeviceKind.CONTROLLER
    return DeviceKind.OTHER


@dataclass
class _CachedSlot:
    name: str
    kind: DeviceKind
    feature_idx: int
    feature_id: int


class LogitechHidppProvider:
    """Polls Logitech HID++ 2.0 mice, keyboards & receivers over 2.4GHz and USB-C."""

    name = "Logitech HID++"

    def __init__(self) -> None:
        self._slot_cache: dict[tuple[int, int, int], _CachedSlot] = {}

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []

        entries = backend.enumerate(LOGITECH_VID, 0)
        if not entries:
            return []

        # Group by PID, skip Bluetooth LE (handled by OS Bluetooth battery)
        by_pid: dict[int, list[HidDeviceInfo]] = {}
        for e in entries:
            path_str = e.path.decode("utf-8", errors="ignore") if isinstance(e.path, bytes) else str(e.path)
            if "{00001812-" in path_str.lower():
                continue
            by_pid.setdefault(e.product_id, []).append(e)

        readings: list[DeviceReading] = []
        for pid, group in by_pid.items():
            # HID++ vendor collections live on usage_page 0xFF00 (usage 0x0001 short, 0x0002 long) or 0xFF43
            long_col = next((e for e in group if e.usage_page == 0xFF00 and e.usage == 0x0002), None)
            short_col = next((e for e in group if e.usage_page == 0xFF00 and e.usage == 0x0001), None)
            fallback_col = next((e for e in group if e.usage_page in (0xFF00, 0xFF43) or (e.usage_page == 0 and e.interface_number >= 1)), None)

            target = long_col or short_col or fallback_col
            if target is None:
                continue

            is_receiver = 0xC500 <= pid <= 0xC5FF
            conn = ConnectionMode.WIRELESS_24G if is_receiver else ConnectionMode.USB_CABLE
            indices = (1, 2, 3, 4, 5, 6) if is_receiver else (0xFF,)

            try:
                handle = backend.open_path(target.path)
            except Exception:
                continue

            try:
                for dev_idx in indices:
                    reading = self._poll_device_index(handle, target, pid, dev_idx, conn)
                    if reading is not None:
                        readings.append(reading)
            finally:
                handle.close()

        return readings

    def _hidpp_request(self, handle: HidHandle, dev_idx: int, feat_idx: int, func: int, params: bytes = b"") -> bytes | None:
        buf = bytearray(LONG_LEN)
        buf[0] = LONG_REPORT_ID
        buf[1] = dev_idx
        buf[2] = feat_idx
        buf[3] = ((func & 0x0F) << 4) | (SW_ID & 0x0F)
        for i, b in enumerate(params[:16]):
            buf[4 + i] = b
        try:
            handle.write(bytes(buf))
        except Exception:
            return None

        for _ in range(6):
            try:
                raw = handle.read(LONG_LEN, timeout_ms=220)
            except Exception:
                return None
            if not raw or len(raw) < 7:
                return None
            if raw[0] not in (SHORT_REPORT_ID, LONG_REPORT_ID):
                continue
            if raw[1] != dev_idx:
                continue
            # HID++ error response
            if raw[2] == 0x8F or raw[2] == 0xFF:
                return None
            if raw[2] == feat_idx and (raw[3] & 0x0F) == SW_ID:
                return raw[4:]
        return None

    def _discover_slot(self, handle: HidHandle, info: HidDeviceInfo, pid: int, dev_idx: int) -> _CachedSlot | None:
        # Ping Root (0x00, func 1)
        ping = self._hidpp_request(handle, dev_idx, 0x00, 1, bytes([0x00, 0x00, 0xAA]))
        if not ping or len(ping) < 3 or ping[2] != 0xAA:
            return None

        # Find battery feature
        feat_idx = 0
        feat_id = 0
        for fid in BATTERY_FEATURES:
            resp = self._hidpp_request(handle, dev_idx, 0x00, 0, bytes([(fid >> 8) & 0xFF, fid & 0xFF]))
            if resp and resp[0] != 0:
                feat_idx = resp[0]
                feat_id = fid
                break
        if feat_idx == 0:
            return None

        # Read friendly device name (feature 0x0005)
        name = info.product_string.strip() or f"Logitech {pid:04X}"
        kind = DeviceKind.MOUSE if "mouse" in name.lower() or "superlight" in name.lower() else DeviceKind.OTHER
        name_feat = self._hidpp_request(handle, dev_idx, 0x00, 0, bytes([(FEATURE_NAME >> 8) & 0xFF, FEATURE_NAME & 0xFF]))
        if name_feat and name_feat[0] != 0:
            nidx = name_feat[0]
            len_resp = self._hidpp_request(handle, dev_idx, nidx, 0)
            if len_resp and 1 <= len_resp[0] <= 64:
                total_len = len_resp[0]
                chunks = bytearray()
                while len(chunks) < total_len:
                    c_resp = self._hidpp_request(handle, dev_idx, nidx, 1, bytes([len(chunks)]))
                    if not c_resp:
                        break
                    chunks.extend(c_resp)
                decoded = chunks[:total_len].decode("utf-8", errors="ignore").strip("\x00 ")
                if decoded:
                    name = decoded if decoded.lower().startswith("logitech") else f"Logitech {decoded}"
            type_resp = self._hidpp_request(handle, dev_idx, nidx, 2)
            if type_resp:
                kind = _kind_from_hidpp_type(type_resp[0])

        return _CachedSlot(name=name, kind=kind, feature_idx=feat_idx, feature_id=feat_id)

    def _poll_device_index(
        self,
        handle: HidHandle,
        info: HidDeviceInfo,
        pid: int,
        dev_idx: int,
        conn: ConnectionMode,
    ) -> DeviceReading | None:
        cache_key = (LOGITECH_VID, pid, dev_idx)
        slot = self._slot_cache.get(cache_key)
        if slot is None:
            slot = self._discover_slot(handle, info, pid, dev_idx)
            if slot is None:
                return None
            self._slot_cache[cache_key] = slot

        # Query battery status (func 0 for 0x1000/0x1001, func 1 for 0x1004)
        func = 1 if slot.feature_id == 0x1004 else 0
        resp = self._hidpp_request(handle, dev_idx, slot.feature_idx, func)
        dev_id = f"logitech-{pid:04x}-{dev_idx:02x}"

        if not resp:
            return DeviceReading(
                device_id=dev_id,
                name=slot.name,
                brand="Logitech",
                kind=slot.kind,
                connection=conn,
                status=DeviceStatus.ASLEEP,
                battery_percent=None,
                charging=False,
                vid=info.vid_hex,
                pid=info.pid_hex,
                protocol=f"Logitech HID++ 0x{slot.feature_id:04X}",
                detail="Device asleep or switched off",
            )

        if slot.feature_id == 0x1004:
            pct, charging, full = parse_unified_battery_1004(resp)
        elif slot.feature_id == 0x1000:
            pct, charging, full = parse_battery_status_1000(resp)
        else:
            pct, charging, full = parse_battery_voltage_1001(resp)

        status = DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE)
        detail = "Fully charged" if full else ("Charging" if charging else f"Connected via {conn.value}")
        raw_hex = " ".join(f"{b:02X}" for b in resp[:6])
        return DeviceReading(
            device_id=dev_id,
            name=slot.name,
            brand="Logitech",
            kind=slot.kind,
            connection=conn,
            status=status,
            battery_percent=pct,
            charging=charging,
            vid=info.vid_hex,
            pid=info.pid_hex,
            protocol=f"Logitech HID++ 0x{slot.feature_id:04X}",
            detail=detail,
            raw_hex=raw_hex,
        )
