"""Razer wireless mice & keyboards battery protocol (OpenRazer 90-byte HID feature report).

Read-only queries only:
- Battery level: class 0x07, command 0x80 -> arg[1] in 0..255 scaled to 0..100%
- Charging state: class 0x07, command 0x84 -> arg[1] == 1 charging
- Covers Viper V2/V3/V4 Pro, Viper Ultimate, DeathAdder V2/V3/V4 Pro, Basilisk V3/V4 Pro,
  Cobra Pro, Orochi V2, Naga Pro/V2/V3, BlackWidow V3/V4 Wireless, DeathStalker V2 Pro, Joro, etc.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from ..hid_backend import HidBackend, HidDeviceInfo
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

RAZER_VID = 0x1532
RAZER_REPORT_LEN = 91  # 1 report ID byte (0x00) + 90-byte Razer packet


@dataclass(frozen=True)
class RazerDeviceSpec:
    model_id: str
    name: str
    kind: DeviceKind
    wireless: bool
    tid: int = 0x1F
    interface: int = 0
    wait_ms: int = 35
    query_charging: bool = True


def _m(mid: str, name: str, wireless: bool, tid: int = 0x1F, wait_ms: int = 35, iface: int = 0, chg: bool = True) -> RazerDeviceSpec:
    return RazerDeviceSpec(mid, f"Razer {name}", DeviceKind.MOUSE, wireless, tid, iface, wait_ms, chg)


def _k(mid: str, name: str, wireless: bool, tid: int = 0x9F, iface: int = 2, wait_ms: int = 10) -> RazerDeviceSpec:
    return RazerDeviceSpec(mid, f"Razer {name}", DeviceKind.KEYBOARD, wireless, tid, iface, wait_ms, True)


RAZER_PIDS: dict[int, RazerDeviceSpec] = {
    # Mice
    0x007A: _m("razer-viper-ultimate", "Viper Ultimate", False, 0xFF, 60),
    0x007B: _m("razer-viper-ultimate", "Viper Ultimate", True, 0xFF, 60),
    0x007C: _m("razer-da-v2-pro", "DeathAdder V2 Pro", False, 0x3F, 60),
    0x007D: _m("razer-da-v2-pro", "DeathAdder V2 Pro", True, 0x3F, 60),
    0x0083: _m("razer-basilisk-x", "Basilisk X HyperSpeed", True, 0xFF, 35, chg=False),
    0x0086: _m("razer-basilisk-ult", "Basilisk Ultimate", False, 0x1F, 35),
    0x0088: _m("razer-basilisk-ult", "Basilisk Ultimate", True, 0x1F, 35),
    0x008F: _m("razer-naga-pro", "Naga Pro", False, 0x1F, 10),
    0x0090: _m("razer-naga-pro", "Naga Pro", True, 0x1F, 35),
    0x0094: _m("razer-orochi-v2", "Orochi V2", True, 0x1F, 60, chg=False),
    0x0095: _m("razer-orochi-v2", "Orochi V2", True, 0x1F, 60, chg=False),
    0x009E: _m("razer-viper-mini-se", "Viper Mini SE", False, 0x1F, 60),
    0x009F: _m("razer-viper-mini-se", "Viper Mini SE", True, 0x1F, 60),
    0x00A5: _m("razer-viper-v2-pro", "Viper V2 Pro", False, 0x1F, 35),
    0x00A6: _m("razer-viper-v2-pro", "Viper V2 Pro", True, 0x1F, 35),
    0x00A7: _m("razer-naga-v2-pro", "Naga V2 Pro", False, 0x1F, 35),
    0x00A8: _m("razer-naga-v2-pro", "Naga V2 Pro", True, 0x1F, 35),
    0x00AA: _m("razer-basilisk-v3-pro", "Basilisk V3 Pro", False, 0x1F, 35),
    0x00AB: _m("razer-basilisk-v3-pro", "Basilisk V3 Pro", True, 0x1F, 35),
    0x00AF: _m("razer-cobra-pro", "Cobra Pro", False, 0x1F, 35),
    0x00B0: _m("razer-cobra-pro", "Cobra Pro", True, 0x1F, 35),
    0x00B3: _m("razer-hyperpolling", "HyperPolling Mouse", True, 0x1F, 60),
    0x00B6: _m("razer-da-v3-pro", "DeathAdder V3 Pro", False, 0x1F, 35),
    0x00B7: _m("razer-da-v3-pro", "DeathAdder V3 Pro", True, 0x1F, 35),
    0x00B8: _m("razer-viper-v3-hs", "Viper V3 HyperSpeed", True, 0x1F, 60, chg=False),
    0x00B9: _m("razer-basilisk-v3-x", "Basilisk V3 X HyperSpeed", True, 0x1F, 35, chg=False),
    0x00BE: _m("razer-da-v4-pro", "DeathAdder V4 Pro", False, 0x1F, 35),
    0x00BF: _m("razer-da-v4-pro", "DeathAdder V4 Pro", True, 0x1F, 35),
    0x00C0: _m("razer-viper-v3-pro", "Viper V3 Pro", False, 0x1F, 35),
    0x00C1: _m("razer-viper-v3-pro", "Viper V3 Pro", True, 0x1F, 60),
    0x00C2: _m("razer-da-v3-pro", "DeathAdder V3 Pro", False, 0x1F, 35),
    0x00C3: _m("razer-da-v3-pro", "DeathAdder V3 Pro", True, 0x1F, 35),
    0x00C4: _m("razer-da-v3-hs", "DeathAdder V3 HyperSpeed", False, 0x1F, 35),
    0x00C5: _m("razer-da-v3-hs", "DeathAdder V3 HyperSpeed", True, 0x1F, 35),
    0x00CC: _m("razer-basilisk-v3-35k", "Basilisk V3 Pro 35K", False, 0x1F, 35),
    0x00CD: _m("razer-basilisk-v3-35k", "Basilisk V3 Pro 35K", True, 0x1F, 35),
    0x00DA: _m("razer-cobra-hs", "Cobra HyperSpeed", False, 0x1F, 35),
    0x00DB: _m("razer-cobra-hs", "Cobra HyperSpeed", True, 0x1F, 35),
    0x00DE: _m("razer-viper-v3-pro-se", "Viper V3 Pro SE", False, 0x1F, 35),
    0x00DF: _m("razer-viper-v3-pro-se", "Viper V3 Pro SE", True, 0x1F, 60),
    0x00E2: _m("razer-basilisk-v4-pro", "Basilisk V4 Pro", False, 0x1F, 35, iface=3),
    0x00E3: _m("razer-basilisk-v4-pro", "Basilisk V4 Pro", True, 0x1F, 35, iface=3),
    0x00E5: _m("razer-viper-v4-pro", "Viper V4 Pro", False, 0x1F, 60, iface=3),
    0x00E6: _m("razer-viper-v4-pro", "Viper V4 Pro", True, 0x1F, 60, iface=3),
    # Keyboards
    0x0258: _k("razer-bw-v3-mini", "BlackWidow V3 Mini HyperSpeed", False, 0x1F, 3),
    0x0271: _k("razer-bw-v3-mini", "BlackWidow V3 Mini HyperSpeed", True, 0x9F, 3),
    0x025A: _k("razer-bw-v3-pro", "BlackWidow V3 Pro", False, 0x3F, 2),
    0x025C: _k("razer-bw-v3-pro", "BlackWidow V3 Pro", True, 0x9F, 2),
    0x0292: _k("razer-ds-v2-pro", "DeathStalker V2 Pro", False, 0x1F, 3),
    0x0290: _k("razer-ds-v2-pro", "DeathStalker V2 Pro", True, 0x9F, 2),
    0x0298: _k("razer-ds-v2-pro-tkl", "DeathStalker V2 Pro TKL", False, 0x1F, 3),
    0x0296: _k("razer-ds-v2-pro-tkl", "DeathStalker V2 Pro TKL", True, 0x9F, 2),
    0x02B9: _k("razer-bw-v4-mini", "BlackWidow V4 Mini HyperSpeed", False, 0x1F, 3),
    0x02BA: _k("razer-bw-v4-mini", "BlackWidow V4 Mini HyperSpeed", True, 0x9F, 3),
    0x02D7: _k("razer-bw-v4-tkl", "BlackWidow V4 TKL HyperSpeed", False, 0x1F, 3),
    0x02D5: _k("razer-bw-v4-tkl", "BlackWidow V4 TKL HyperSpeed", True, 0x9F, 2),
    0x02CD: _k("razer-joro", "Joro Wireless", True, 0x1F, 3),
}


def build_razer_report(tid: int, cmd_class: int, cmd_id: int, data_size: int = 2) -> bytes:
    """Build a 91-byte Razer feature report (report ID 0x00 + 90-byte packet with XOR CRC at byte 88)."""
    pkt = bytearray(90)
    pkt[0] = 0x00  # status = new command
    pkt[1] = tid
    pkt[5] = data_size
    pkt[6] = cmd_class
    pkt[7] = cmd_id
    crc = 0
    for b in pkt[2:88]:
        crc ^= b
    pkt[88] = crc
    return bytes([0x00]) + bytes(pkt)


def parse_razer_reply(raw: bytes, cmd_class: int, cmd_id: int) -> tuple[str, int | None]:
    """Parse a Razer 90/91-byte feature reply. Returns (state, arg1)."""
    if not raw:
        return "error", None
    pkt = raw[1:] if len(raw) >= 91 else raw
    if len(pkt) < 12:
        return "error", None
    status = pkt[0]
    if pkt[6] != cmd_class or pkt[7] != cmd_id:
        return "pending", None
    if status == 0x02:
        return "ok", pkt[9]
    if status == 0x04:
        return "asleep", None
    if status == 0x01:
        return "pending", None
    return "error", None


class RazerPeripheralProvider:
    """Polls Razer wireless mice and keyboards over 2.4GHz HyperSpeed/HyperPolling & USB-C."""

    name = "Razer HID"

    def __init__(self, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep_fn

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []

        entries = backend.enumerate(RAZER_VID, 0)
        grouped: dict[str, list[tuple[HidDeviceInfo, RazerDeviceSpec]]] = {}
        for e in entries:
            spec = RAZER_PIDS.get(e.product_id)
            if not spec:
                continue
            grouped.setdefault(spec.model_id, []).append((e, spec))

        readings: list[DeviceReading] = []
        for model_id, items in grouped.items():
            # Prefer wired entry if plugged in simultaneously with dongle
            wired_items = [x for x in items if not x[1].wireless]
            active = wired_items if wired_items else items
            spec = active[0][1]

            candidates = [e for e, _ in active if e.interface_number == spec.interface] or [e for e, _ in active]
            reading = self._query_device(backend, spec, candidates)
            if reading is not None:
                readings.append(reading)
        return readings

    def _query_device(
        self,
        backend: HidBackend,
        spec: RazerDeviceSpec,
        candidates: list[HidDeviceInfo],
    ) -> DeviceReading | None:
        primary = candidates[0]
        conn = ConnectionMode.WIRELESS_24G if spec.wireless else ConnectionMode.USB_CABLE

        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                state, raw_level = self._cmd(handle, spec.tid, 0x07, 0x80, spec.wait_ms)
                if state == "ok" and raw_level is not None:
                    pct = max(0, min(100, int(round((raw_level * 100) / 255))))
                    charging = False
                    if spec.query_charging:
                        c_state, c_val = self._cmd(handle, spec.tid, 0x07, 0x84, spec.wait_ms)
                        if c_state == "ok" and c_val is not None:
                            charging = c_val in (1, 4)
                    full = charging and pct >= 100
                    status = DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE)
                    return DeviceReading(
                        device_id=spec.model_id,
                        name=spec.name,
                        brand="Razer",
                        kind=spec.kind,
                        connection=conn,
                        status=status,
                        battery_percent=pct,
                        charging=charging and not full,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Razer HID 0x07:80",
                        detail="Charging" if charging else f"Connected via {conn.value}",
                    )
                if state == "asleep":
                    return DeviceReading(
                        device_id=spec.model_id,
                        name=spec.name,
                        brand="Razer",
                        kind=spec.kind,
                        connection=conn,
                        status=DeviceStatus.ASLEEP,
                        battery_percent=None,
                        charging=False,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Razer HID 0x07:80",
                        detail="Device asleep or switched off",
                    )
            except Exception:
                continue
            finally:
                handle.close()

        return DeviceReading(
            device_id=spec.model_id,
            name=spec.name,
            brand="Razer",
            kind=spec.kind,
            connection=conn,
            status=DeviceStatus.ASLEEP,
            battery_percent=None,
            charging=False,
            vid=primary.vid_hex,
            pid=primary.pid_hex,
            protocol="Razer HID 0x07:80",
            detail="Receiver detected — move mouse or press a key to wake",
        )

    def _cmd(self, handle, tid: int, cmd_class: int, cmd_id: int, wait_ms: int) -> tuple[str, int | None]:
        req = build_razer_report(tid, cmd_class, cmd_id)
        handle.send_feature_report(req)
        for _ in range(3):
            self._sleep(max(0.015, wait_ms / 1000.0))
            raw = handle.get_feature_report(0x00, RAZER_REPORT_LEN)
            state, val = parse_razer_reply(raw, cmd_class, cmd_id)
            if state != "pending":
                return state, val
        return "pending", None
