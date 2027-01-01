"""Major gaming brand wireless protocols: SteelSeries, ASUS ROG, HyperX, and Corsair (2.4GHz & USB-C).

All commands are strictly read-only battery/link queries.
"""

from __future__ import annotations

from ..hid_backend import HidBackend, HidDeviceInfo
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

STEELSERIES_VID = 0x1038
ASUS_VID = 0x0B05
HYPERX_HP_VID = 0x03F0
HYPERX_KINGSTON_VID = 0x0951

# SteelSeries mice: pid -> (id, name, protocol, wireless)
STEELSERIES_MICE: dict[int, tuple[str, str, str, bool]] = {
    0x1838: ("ss-aerox3", "SteelSeries Aerox 3 Wireless", "aerox", True),
    0x1878: ("ss-aerox3", "SteelSeries Aerox 3 Wireless", "aerox", True),
    0x183A: ("ss-aerox3", "SteelSeries Aerox 3 Wireless", "aerox", False),
    0x187A: ("ss-aerox3", "SteelSeries Aerox 3 Wireless", "aerox", False),
    0x1890: ("ss-aerox3-g2", "SteelSeries Aerox 3 Wireless Gen 2", "aerox2", True),
    0x1892: ("ss-aerox3-g2", "SteelSeries Aerox 3 Wireless Gen 2", "aerox2", False),
    0x1852: ("ss-aerox5", "SteelSeries Aerox 5 Wireless", "aerox", True),
    0x185C: ("ss-aerox5", "SteelSeries Aerox 5 Wireless", "aerox", True),
    0x1854: ("ss-aerox5", "SteelSeries Aerox 5 Wireless", "aerox", False),
    0x1858: ("ss-aerox9", "SteelSeries Aerox 9 Wireless", "aerox", True),
    0x185A: ("ss-aerox9", "SteelSeries Aerox 9 Wireless", "aerox", False),
    0x1840: ("ss-prime", "SteelSeries Prime Wireless", "aerox", True),
    0x1842: ("ss-prime", "SteelSeries Prime Wireless", "aerox", False),
    0x1848: ("ss-prime-mini", "SteelSeries Prime Mini Wireless", "aerox", True),
    0x1830: ("ss-rival3", "SteelSeries Rival 3 Wireless", "rival", True),
    0x172B: ("ss-rival650", "SteelSeries Rival 650 Wireless", "rival", True),
}

# SteelSeries Arctis headsets: pid -> name
STEELSERIES_HEADSETS: dict[int, str] = {
    # Arctis Nova 7 / 7X / 7P (original discrete 0..4 battery)
    0x2202: "SteelSeries Arctis Nova 7",
    0x2206: "SteelSeries Arctis Nova 7X",
    0x220A: "SteelSeries Arctis Nova 7P",
    0x223A: "SteelSeries Arctis Nova 7 Diablo IV",
    0x227A: "SteelSeries Arctis Nova 7 WoW",
    0x22A4: "SteelSeries Arctis Nova 7X",
    # Arctis Nova 7 / 7X / 7P (Gen 2 / Jan 2026+ firmware: direct 0..100% battery)
    0x22A1: "SteelSeries Arctis Nova 7",
    0x227E: "SteelSeries Arctis Nova 7 Gen 2",
    0x2258: "SteelSeries Arctis Nova 7X",
    0x229E: "SteelSeries Arctis Nova 7X",
    0x22AD: "SteelSeries Arctis Nova 7X",
    0x22A9: "SteelSeries Arctis Nova 7 Diablo IV",
    0x22A5: "SteelSeries Arctis Nova 7X",
    0x22A7: "SteelSeries Arctis Nova 7P",
    0x2298: "SteelSeries Arctis Nova 7P",
    # Arctis Nova 5 / 5X / 5P & Nova 3P / 3X Wireless (percent in byte 3, charging in byte 4)
    0x2232: "SteelSeries Arctis Nova 5",
    0x2253: "SteelSeries Arctis Nova 5X",
    0x2264: "SteelSeries Arctis Nova 5P",
    0x2269: "SteelSeries Arctis Nova 3P Wireless",
    0x226D: "SteelSeries Arctis Nova 3X Wireless",
    # Legacy Arctis
    0x12AD: "SteelSeries Arctis 7 (2019)",
    0x12C2: "SteelSeries Arctis 9",
    0x12B3: "SteelSeries Arctis 1 Wireless",
}

STEELSERIES_NOVA5_PIDS: set[int] = {0x2232, 0x2253, 0x2264, 0x2269, 0x226D}
STEELSERIES_NOVA7_DISCRETE_PIDS: set[int] = {0x2202, 0x2206, 0x220A, 0x223A, 0x227A, 0x22A4}

# HyperX NGENUITY Universal (50 02 -> 51 02 PP ST)
HYPERX_UNIVERSAL: dict[int, tuple[str, DeviceKind]] = {
    0x08BE: ("HyperX Cloud Alpha 2 Wireless", DeviceKind.HEADSET),
    0x0D96: ("HyperX Pulsefire Haste 2 Wireless", DeviceKind.MOUSE),
    0x0D97: ("HyperX Pulsefire Haste 2 Wireless", DeviceKind.MOUSE),
    0x0F98: ("HyperX Pulsefire Haste 2 Mini Wireless", DeviceKind.MOUSE),
    0x098D: ("HyperX Cloud Alpha Wireless", DeviceKind.HEADSET),
    0x1743: ("HyperX Cloud Alpha Wireless", DeviceKind.HEADSET),
    0x05B7: ("HyperX Cloud III Wireless", DeviceKind.HEADSET),
    0x06BE: ("HyperX Cloud III S Wireless", DeviceKind.HEADSET),
}


def parse_steelseries_headset_reply(
    raw: bytes,
    is_nova5: bool = False,
    is_discrete: bool = False,
) -> tuple[bool, int | None, bool]:
    """Parse SteelSeries Arctis 0xB0 status reply -> (online, percent, charging)."""
    if not raw or len(raw) < 4:
        return False, None, False
    d = raw[1:] if (raw[0] == 0x00 and len(raw) >= 5 and raw[1] == 0xB0) else raw
    if d[0] != 0xB0:
        return False, None, False
    if is_nova5:
        if len(d) < 5:
            return False, None, False
        if d[1] == 0x02:  # HEADSET_OFFLINE
            return False, None, False
        pct = d[3] if 0 <= d[3] <= 100 else None
        charging = d[4] == 0x01
        return True, pct, charging
    # Nova 7 / 7X / 7P: d[3] == 0x00 is offline, 0x01/0x02 is charging
    if d[3] == 0x00:
        return False, None, False
    charging = d[3] in (0x01, 0x02)
    if is_discrete:
        if 0 <= d[2] <= 4:
            return True, min(100, d[2] * 25), charging
        return False, None, False
    pct = min(100, d[2]) if d[2] <= 100 else None
    return (pct is not None), pct, charging


def parse_steelseries_aerox(raw: bytes, gen2: bool = False) -> tuple[int | None, bool, bool]:
    if not raw or len(raw) < 3:
        return None, False, False
    data = raw[1:] if (raw[0] == 0x00 and len(raw) >= 4) else raw
    if gen2:
        if len(data) < 3 or data[2] == 0xFF or data[0] == 0x40:
            return None, False, False
        status = data[1]
        pct = data[2] if 0 <= data[2] <= 100 else None
        return pct, status == 1, status == 2
    b = data[1]
    charging = bool(b & 0x80)
    raw_val = (b & 0x7F)
    if raw_val == 0:
        return None, charging, False
    pct = max(0, min(100, (raw_val - 1) * 5))
    return pct, charging, False


def parse_asus_rog_reply(raw: bytes, is_keyboard: bool = False) -> tuple[int | None, bool]:
    """Parse ASUS ROG 0x12 0x07 (mouse) / 0x12 0x01 (keyboard) reply."""
    if not raw or len(raw) < 10:
        return None, False
    # Locate echo 12 07 or 12 01 in first 3 bytes (handles optional report ID)
    target_sub = 0x01 if is_keyboard else 0x07
    echo_at = -1
    for i in range(min(3, len(raw) - 6)):
        if raw[i] == 0x12 and raw[i + 1] == target_sub:
            echo_at = i
            break
    if echo_at < 0:
        return None, False
    d = raw[echo_at:]
    if is_keyboard:
        pct = d[5] if len(d) > 5 and 1 <= d[5] <= 100 else None
        charging = len(d) > 8 and d[8] == 1
        return pct, charging
    raw_lvl = d[4] if len(d) > 4 else 0
    charging = len(d) > 9 and d[9] != 0
    if 1 <= raw_lvl <= 100:
        return raw_lvl, charging
    return None, charging


class GamingBrandsProvider:
    """Polls SteelSeries, ASUS ROG, and HyperX wireless mice, keyboards, and headsets."""

    name = "SteelSeries / ASUS ROG / HyperX"

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []
        readings: list[DeviceReading] = []
        readings.extend(self._poll_steelseries(backend))
        readings.extend(self._poll_asus(backend))
        readings.extend(self._poll_hyperx(backend))
        return readings

    def _poll_steelseries(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(STEELSERIES_VID, 0)
        readings: list[DeviceReading] = []
        seen_ids: set[str] = set()

        for info in entries:
            if info.product_id in STEELSERIES_MICE:
                dev_id, name, proto, wireless = STEELSERIES_MICE[info.product_id]
                if dev_id in seen_ids or (info.interface_number != 3 and info.usage_page < 0xFF00):
                    continue
                seen_ids.add(dev_id)
                conn = ConnectionMode.WIRELESS_24G if wireless else ConnectionMode.USB_CABLE
                try:
                    handle = backend.open_path(info.path)
                except Exception:
                    continue
                try:
                    buf = bytearray(65)
                    if proto == "rival":
                        buf[1], buf[2] = 0xAA, 0x01
                    else:
                        buf[1] = 0xD2 if wireless else 0x92
                    handle.write(bytes(buf))
                    raw = handle.read(65, timeout_ms=280)
                    if proto == "rival" and raw and len(raw) >= 4:
                        d = raw[1:] if raw[0] == 0x00 else raw
                        pct = d[0] if 1 <= d[0] <= 100 else None
                        charging = d[2] == 1 if len(d) > 2 else False
                        full = False
                    else:
                        pct, charging, full = parse_steelseries_aerox(raw, gen2=(proto == "aerox2"))
                    readings.append(
                        DeviceReading(
                            device_id=dev_id,
                            name=name,
                            brand="SteelSeries",
                            kind=DeviceKind.MOUSE,
                            connection=conn,
                            status=DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else (DeviceStatus.ONLINE if pct is not None else DeviceStatus.ASLEEP)),
                            battery_percent=pct,
                            charging=charging and not full,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="SteelSeries HID",
                            detail="Charging" if charging else ("Connected" if pct is not None else "Asleep"),
                        )
                    )
                except Exception:
                    continue
                finally:
                    handle.close()

            elif info.product_id in STEELSERIES_HEADSETS:
                continue

        # Poll SteelSeries headsets grouped by PID so IF3 (0xFFC0:0x0001) is tried before IF5 (0xFF00)
        headset_groups: dict[int, list[HidDeviceInfo]] = {}
        for info in entries:
            if info.product_id in STEELSERIES_HEADSETS:
                if info.usage_page < 0xFF00 and info.interface_number != 3:
                    continue
                headset_groups.setdefault(info.product_id, []).append(info)

        for pid, candidates in headset_groups.items():
            dev_id = f"ss-hs-{pid:04x}"
            if dev_id in seen_ids:
                continue
            seen_ids.add(dev_id)
            name = STEELSERIES_HEADSETS[pid]
            is_nova5 = pid in STEELSERIES_NOVA5_PIDS
            is_discrete = pid in STEELSERIES_NOVA7_DISCRETE_PIDS

            # Prefer interface 3 (0xFFC0:0x0001), then other 0xFFC0, then 0xFF00
            candidates.sort(
                key=lambda e: (
                    0 if e.interface_number == 3 else 1,
                    0 if e.usage_page == 0xFFC0 else 1,
                )
            )
            primary = candidates[0]
            reading: DeviceReading | None = None

            for info in candidates:
                try:
                    handle = backend.open_path(info.path)
                except Exception:
                    continue
                try:
                    buf = bytearray(65)
                    buf[0] = 0x00
                    buf[1] = 0xB0  # Arctis Nova status/battery query
                    handle.write(bytes(buf))
                    raw = handle.read(128, timeout_ms=280)
                    online, pct, charging = parse_steelseries_headset_reply(
                        raw, is_nova5=is_nova5, is_discrete=is_discrete
                    )
                    if online and pct is not None:
                        reading = DeviceReading(
                            device_id=dev_id,
                            name=name,
                            brand="SteelSeries",
                            kind=DeviceKind.HEADSET,
                            connection=ConnectionMode.WIRELESS_24G,
                            status=DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE,
                            battery_percent=pct,
                            charging=charging,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="SteelSeries Arctis HID",
                            detail="Charging" if charging else "Connected via 2.4GHz",
                        )
                        break
                    if raw and (raw[0] == 0xB0 or (len(raw) > 1 and raw[1] == 0xB0)):
                        # Valid 0xB0 reply saying headset is offline/asleep — no need to try other interfaces
                        break
                except Exception:
                    continue
                finally:
                    handle.close()

            if reading is None:
                reading = DeviceReading(
                    device_id=dev_id,
                    name=name,
                    brand="SteelSeries",
                    kind=DeviceKind.HEADSET,
                    connection=ConnectionMode.WIRELESS_24G,
                    status=DeviceStatus.ASLEEP,
                    battery_percent=None,
                    charging=False,
                    vid=primary.vid_hex,
                    pid=primary.pid_hex,
                    protocol="SteelSeries Arctis HID",
                    detail="Headset off or asleep",
                )
            readings.append(reading)
        return readings

    def _poll_asus(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(ASUS_VID, 0)
        readings: list[DeviceReading] = []
        seen: set[tuple[int, int]] = set()
        for info in entries:
            if info.usage_page not in (0xFF00, 0xFF01):
                continue
            key = (info.product_id, info.usage_page)
            if key in seen:
                continue
            seen.add(key)

            prod = info.product_string.strip() or f"ASUS ROG {info.pid_hex}"
            is_omni = info.product_id in (0x1ACE, 0x1AD0)
            is_kb = info.usage_page == 0xFF00 or any(k in prod.lower() for k in ("azoth", "falchion", "scope", "keyboard"))
            report_id = (0x02 if is_kb else 0x03) if is_omni else 0x00

            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                buf = bytearray(65)
                buf[0] = report_id
                buf[1] = 0x12
                buf[2] = 0x01 if is_kb else 0x07
                handle.write(bytes(buf))
                raw = handle.read(65, timeout_ms=300)
                pct, charging = parse_asus_rog_reply(raw, is_keyboard=is_kb)
                if pct is not None:
                    readings.append(
                        DeviceReading(
                            device_id=f"asus-{info.pid_hex.lower()}-{'kb' if is_kb else 'mouse'}",
                            name=prod,
                            brand="ASUS ROG",
                            kind=DeviceKind.KEYBOARD if is_kb else DeviceKind.MOUSE,
                            connection=ConnectionMode.WIRELESS_24G,
                            status=DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE,
                            battery_percent=pct,
                            charging=charging,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="ASUS ROG HID 0x12",
                            detail="Charging" if charging else "Connected via 2.4GHz",
                        )
                    )
            except Exception:
                continue
            finally:
                handle.close()
        return readings

    def _poll_hyperx(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(HYPERX_HP_VID, 0) + backend.enumerate(HYPERX_KINGSTON_VID, 0)
        readings: list[DeviceReading] = []
        seen: set[int] = set()
        for info in entries:
            if info.product_id not in HYPERX_UNIVERSAL or info.product_id in seen:
                continue
            if info.usage_page < 0xFF00 and info.usage_page != 0:
                continue
            seen.add(info.product_id)
            name, kind = HYPERX_UNIVERSAL[info.product_id]
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                buf = bytearray(64)
                buf[0], buf[1] = 0x50, 0x02
                handle.write(bytes(buf))
                pct, charging, full = None, False, False
                for _ in range(4):
                    raw = handle.read(64, timeout_ms=220)
                    if not raw or len(raw) < 4:
                        break
                    d = raw[1:] if (raw[0] == 0x00 and len(raw) >= 5 and raw[1] == 0x51) else raw
                    if d[0] == 0x51 and d[1] == 0x02 and 1 <= d[2] <= 100:
                        pct = d[2]
                        charging = d[3] == 1
                        full = d[3] == 2
                        break
                readings.append(
                    DeviceReading(
                        device_id=f"hyperx-{info.pid_hex.lower()}",
                        name=name,
                        brand="HyperX",
                        kind=kind,
                        connection=ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else (DeviceStatus.ONLINE if pct is not None else DeviceStatus.ASLEEP)),
                        battery_percent=pct,
                        charging=charging and not full,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="HyperX NGENUITY HID",
                        detail="Charging" if charging else ("Connected" if pct is not None else "Off or asleep"),
                    )
                )
            except Exception:
                continue
            finally:
                handle.close()
        return readings
