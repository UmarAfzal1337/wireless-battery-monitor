"""EWEADN (前行者) & BeiYing / BY Tech wireless peripheral battery protocols (strictly read-only).

Supports:
1. BeiYing / BY Tech 0x03 Feature Report family (FF00:0001, 64-byte report 0x03):
   - EWEADN S9 Pro / S9 Ultra / S9 Max / S9 Ultra+ / S7 Ultra (VID 0x372E)
   - RK M3 (0x372E:0x1019 / 0x102A), MACHENIKE L9 X1 (0x372E:0x101F / 0x1020 / 0x104F)
   - Valkyrie (VID 0x374A), MCHOSE G7 Max (0x41E4:0x1001), Zircon 880 Pro (0x331A:0x503F)
2. EWEADN X23 Pro (0x04F3:0x026F, passive 32-byte input reports on usage page 0x000A)
3. EWEADN H2 (wireless 0x089D:0x062F, wired 0x088D:0x062E, vendor interface 2, cmd 0x30)
4. EWEADN X87 / Smart875 keyboards (SONiX 0x0C45:0xFEFE guarded by product string, wired 0x0C45:0x8006)
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from ..hid_backend import HidBackend, HidDeviceInfo, HidHandle
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

# ==================== 1. BeiYing (BY Tech) 0x03 Feature Report ====================

BEIYING_USAGE_PAGE = 0xFF00
BEIYING_USAGE = 0x0001
BEIYING_REPORT_ID = 0x03
BEIYING_REPORT_LEN = 64
BEIYING_MAGIC = 0x50
BEIYING_CMD_BATTERY = (0x4F, 0x81)
BEIYING_CMD_LINK = (0x47, 0x00)


@dataclass(frozen=True)
class BeiyingSpec:
    vid: int
    pid: int
    device_id: str
    brand: str
    name: str
    is_wireless: bool
    rk_variant: bool = False
    unproven: bool = False


BEIYING_DEVICES: dict[tuple[int, int], BeiyingSpec] = {
    # EWEADN S9 / S7 receivers & cables (VID 0x372E)
    (0x372E, 0x1026): BeiyingSpec(0x372E, 0x1026, "eweadn-s9-pro", "EWEADN", "EWEADN S9 Pro", True),
    (0x372E, 0x1029): BeiyingSpec(0x372E, 0x1029, "eweadn-s9-pro", "EWEADN", "EWEADN S9 Pro", False),
    (0x372E, 0x1033): BeiyingSpec(0x372E, 0x1033, "eweadn-s9-ultra", "EWEADN", "EWEADN S9 Ultra", True),
    (0x372E, 0x1027): BeiyingSpec(0x372E, 0x1027, "eweadn-s9-ultra", "EWEADN", "EWEADN S9 Ultra", False),
    (0x372E, 0x103D): BeiyingSpec(0x372E, 0x103D, "eweadn-s9-max", "EWEADN", "EWEADN S9 Max", True),
    (0x372E, 0x105E): BeiyingSpec(0x372E, 0x105E, "eweadn-s9-max", "EWEADN", "EWEADN S9 Max", False),
    (0x372E, 0x1055): BeiyingSpec(0x372E, 0x1055, "eweadn-s9-ultra-plus", "EWEADN", "EWEADN S9 Ultra+ / S7", True),
    (0x372E, 0x108D): BeiyingSpec(0x372E, 0x108D, "eweadn-s9-ultra-plus", "EWEADN", "EWEADN S9 Ultra+", False),
    (0x372E, 0x106E): BeiyingSpec(0x372E, 0x106E, "eweadn-s7-ultra", "EWEADN", "EWEADN S7 Ultra", False, unproven=True),
    # RK M3 (RK variant)
    (0x372E, 0x1019): BeiyingSpec(0x372E, 0x1019, "rk-m3", "Royal Kludge", "RK M3", True, rk_variant=True),
    (0x372E, 0x102A): BeiyingSpec(0x372E, 0x102A, "rk-m3", "Royal Kludge", "RK M3", False, rk_variant=True),
    # MACHENIKE L9 X1 (RK variant)
    (0x372E, 0x101F): BeiyingSpec(0x372E, 0x101F, "machenike-l9-x1", "MACHENIKE", "MACHENIKE L9 X1", True, rk_variant=True, unproven=True),
    (0x372E, 0x1020): BeiyingSpec(0x372E, 0x1020, "machenike-l9-x1", "MACHENIKE", "MACHENIKE L9 X1", False, rk_variant=True, unproven=True),
    (0x372E, 0x104F): BeiyingSpec(0x372E, 0x104F, "machenike-l9-x1", "MACHENIKE", "MACHENIKE L9 X1", True, rk_variant=True, unproven=True),
    # Valkyrie (VID 0x374A)
    (0x374A, 0xA302): BeiyingSpec(0x374A, 0xA302, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA305): BeiyingSpec(0x374A, 0xA305, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA307): BeiyingSpec(0x374A, 0xA307, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA308): BeiyingSpec(0x374A, 0xA308, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA312): BeiyingSpec(0x374A, 0xA312, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA313): BeiyingSpec(0x374A, 0xA313, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA315): BeiyingSpec(0x374A, 0xA315, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    (0x374A, 0xA316): BeiyingSpec(0x374A, 0xA316, "valkyrie-mouse", "Valkyrie", "Valkyrie Wireless Mouse", True, unproven=True),
    # MCHOSE G7 Max & Zircon 880 Pro
    (0x41E4, 0x1001): BeiyingSpec(0x41E4, 0x1001, "mchose-g7-max", "MCHOSE", "MCHOSE G7 Max", True, unproven=True),
    (0x331A, 0x503F): BeiyingSpec(0x331A, 0x503F, "zircon-880-pro", "Zircon", "Zircon 880 Pro", True, unproven=True),
}


def build_beiying_request(cmd: int, sub: int, seq: int = 0) -> bytes:
    """Build 64-byte BeiYing feature report 0x03.

    Layout: [0]=0x03, [1]=sum(bytes 2..63)&0xFF, [2]=0x50, [3]=0x00, [4]=seq, [5]=cmd, [6]=sub
    """
    buf = bytearray(BEIYING_REPORT_LEN)
    buf[0] = BEIYING_REPORT_ID
    buf[2] = BEIYING_MAGIC
    buf[3] = 0x00
    buf[4] = seq & 0xFF
    buf[5] = cmd & 0xFF
    buf[6] = sub & 0xFF
    buf[1] = sum(buf[2:]) & 0xFF
    return bytes(buf)


def normalize_beiying_reply(raw: bytes) -> bytes:
    """Normalize BeiYing 0x03 feature reply (strip leading 0x00 if present)."""
    if not raw:
        return b""
    if len(raw) >= 7 and raw[0] == 0x00 and raw[1] == BEIYING_REPORT_ID:
        return raw[1:]
    return raw


def parse_beiying_battery_reply(raw: bytes, expected_seq: int = 0) -> tuple[int, bool] | None:
    """Parse BeiYing 0x03 battery reply -> (percent, charging) or None."""
    data = normalize_beiying_reply(raw)
    if len(data) < 7:
        return None
    if data[0] != BEIYING_REPORT_ID or data[1] != BEIYING_MAGIC:
        return None
    if data[2] != 0x00:  # ack must be 0
        return None
    if data[4] != (expected_seq & 0xFF):
        return None
    val = data[6]
    charging = (val & 0x80) != 0
    percent = val & 0x7F
    if 1 <= percent <= 100:
        return percent, charging
    return None


def parse_beiying_link_reply(raw: bytes, expected_seq: int = 0) -> bool | None:
    """Parse BeiYing 0x03 link check reply -> True if linked, False if unlinked, None if invalid."""
    data = normalize_beiying_reply(raw)
    if len(data) < 7:
        return None
    if data[0] != BEIYING_REPORT_ID or data[1] != BEIYING_MAGIC:
        return None
    if data[2] != 0x00 or data[4] != (expected_seq & 0xFF):
        return None
    return data[6] == 1


# ==================== 2. EWEADN X23 Pro (Passive Input) ====================

X23_PRO_VID = 0x04F3
X23_PRO_PID = 0x026F
X23_PRO_USAGE_PAGE = 0x000A
X23_PRO_REPORT_LEN = 32


def parse_x23_pro_report(raw: bytes) -> int | None:
    """Parse passive 32-byte input report from EWEADN X23 Pro (04F3:026F)."""
    if not raw:
        return None
    data = raw[1:] if (len(raw) >= 6 and raw[0] == 0x00 and raw[1] == 0x04) else raw
    if len(data) < 5:
        return None
    if data[0] != 0x04:
        return None
    if (data[1] | data[2] | data[3]) == 0:
        return None
    level = data[4]
    return level if 1 <= level <= 100 else None


# ==================== 3. EWEADN H2 (089D:062F / 088D:062E) ====================

H2_WIRELESS_VID = 0x089D
H2_WIRELESS_PID = 0x062F
H2_WIRED_VID = 0x088D
H2_WIRED_PID = 0x062E
H2_REPORT_LEN = 33
H2_CMD_DEVICE_INFO = 0x30


def build_h2_device_info_request() -> bytes:
    """Build 33-byte EWEADN H2 getDeviceInfo (0x30) output report."""
    arr = bytearray(H2_REPORT_LEN)
    arr[0] = 0x00
    arr[1] = H2_CMD_DEVICE_INFO
    arr[32] = sum(arr[5:32]) & 0xFF
    return bytes(arr)


def normalize_h2_reply(raw: bytes) -> bytes:
    """Return 32-byte H2 payload without leading Report ID 0x00."""
    if not raw:
        return b""
    if len(raw) == 33 and raw[0] == 0x00:
        return raw[1:]
    return raw


@dataclass(frozen=True)
class ParsedH2Info:
    percent: int
    charging: bool
    connect_status: int
    model_code: str


def parse_h2_device_info_reply(raw: bytes) -> ParsedH2Info | None:
    """Parse EWEADN H2 0x30 reply. Skips async status packets (r[0] in 209, 210)."""
    r = normalize_h2_reply(raw)
    if len(r) < 15:
        return None
    if r[0] in (209, 210):
        return None
    ic_type = r[10]
    report_max = r[11]
    charge_flag = r[12]
    battery = r[13]
    connect_status = r[14]
    if ic_type == 0 or report_max == 0:
        return None
    if charge_flag not in (0, 1):
        return None
    if not (1 <= battery <= 100):
        return None
    if connect_status > 5:
        return None
    model_bytes = r[4:8]
    if not all((0x30 <= b <= 0x39) or (0x41 <= b <= 0x5A) for b in model_bytes):
        return None
    return ParsedH2Info(
        percent=battery,
        charging=(charge_flag == 1),
        connect_status=connect_status,
        model_code=model_bytes.decode("ascii"),
    )


# ==================== 4. EWEADN X87 / Smart875 (SONiX) ====================

SONIX_VID = 0x0C45
SONIX_FEFE_PID = 0xFEFE
SONIX_SMART875_WIRED_PID = 0x8006
SONIX_REPORT_LEN = 33
EWEADN_SONIX_KEYWORDS = ("eweadn", "smart875", "smart 875", "x87")


def is_eweadn_sonix_product(product_string: str) -> bool:
    low = (product_string or "").lower()
    return any(kw in low for kw in EWEADN_SONIX_KEYWORDS)


def build_smart875_info_request() -> bytes:
    """Build 33-byte Smart875 SONiX query: 00 AA 10 18 00 00 00 01 00..."""
    buf = bytearray(SONIX_REPORT_LEN)
    buf[0] = 0x00
    buf[1] = 0xAA
    buf[2] = 0x10
    buf[3] = 0x18
    buf[7] = 0x01
    return bytes(buf)


def build_x87_battery_request() -> bytes:
    """Build 33-byte X87 SONiX query: 00 20 01 00 ... 21."""
    buf = bytearray(SONIX_REPORT_LEN)
    buf[1] = 0x20
    buf[2] = 0x01
    buf[-1] = sum(buf[:-1]) & 0xFF
    return bytes(buf)


@dataclass(frozen=True)
class ParsedSmart875Reply:
    percent: int
    charging: bool
    mode: int  # 0=wired, 1=BT, 2=2.4G


def parse_smart875_info_reply(raw: bytes) -> ParsedSmart875Reply | None:
    """Parse 32/33-byte Smart875 RX: 55 10 18 00 00 00 0x 00 <body>."""
    if not raw:
        return None
    d = raw[1:] if (len(raw) == 33 and raw[0] == 0x00) else raw
    if len(d) < 27:
        return None
    if d[0] != 0x55 or d[1] != 0x10 or d[2] != 0x18:
        return None
    if d[3] != 0 or d[4] != 0 or d[5] != 0 or d[6] > 1 or d[7] != 0:
        return None
    body = d[8:]
    if len(body) < 19:
        return None
    mode = body[16]
    level = body[17]
    charging = body[18] == 1
    if not (1 <= level <= 100):
        return None
    return ParsedSmart875Reply(percent=level, charging=charging, mode=mode)


def parse_x87_battery_reply(raw: bytes) -> int | None:
    """Parse 32/33-byte X87 SONiX reply: 20 01 00 LL ..."""
    if not raw:
        return None
    d = raw[1:] if (len(raw) == 33 and raw[0] == 0x00) else raw
    if len(d) < 4:
        return None
    if d[0] != 0x20 or d[1] != 0x01 or d[2] != 0x00:
        return None
    level = d[3]
    return level if 1 <= level <= 100 else None


# ==================== Provider ====================


class EweadnProvider:
    """Polls EWEADN & BeiYing wireless mice and keyboards (strictly read-only)."""

    name = "EWEADN / BeiYing HID"

    def __init__(self, sleep_fn=time.sleep) -> None:
        self._sleep = sleep_fn
        self._x23_handles: dict[bytes | str, HidHandle] = {}
        self._x23_last_percent: dict[bytes | str, int] = {}

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []

        readings: list[DeviceReading] = []
        readings.extend(self._poll_beiying(backend))
        readings.extend(self._poll_x23_pro(backend))
        readings.extend(self._poll_h2(backend))
        readings.extend(self._poll_sonix_eweadn(backend))
        return readings

    # ---- 1. BeiYing ----

    def _poll_beiying(self, backend: HidBackend) -> list[DeviceReading]:
        seen_vids: set[int] = set()
        entries_by_vid: dict[int, list[HidDeviceInfo]] = {}
        for vid, _pid in BEIYING_DEVICES:
            if vid not in seen_vids:
                seen_vids.add(vid)
                entries_by_vid[vid] = backend.enumerate(vid, 0)

        grouped: dict[tuple[int, int], list[HidDeviceInfo]] = {}
        for vid, all_entries in entries_by_vid.items():
            for info in all_entries:
                key = (info.vendor_id, info.product_id)
                if key in BEIYING_DEVICES:
                    grouped.setdefault(key, []).append(info)

        # Group by device_id so wired cable supersedes wireless receiver
        per_device: dict[str, DeviceReading] = {}
        for (vid, pid), entries in grouped.items():
            spec = BEIYING_DEVICES[(vid, pid)]
            reading = self._query_beiying_device(backend, spec, entries)
            if reading is None:
                continue
            existing = per_device.get(spec.device_id)
            if existing is None or (not spec.is_wireless and existing.connection != ConnectionMode.USB_CABLE):
                per_device[spec.device_id] = reading

        return list(per_device.values())

    def _query_beiying_device(
        self,
        backend: HidBackend,
        spec: BeiyingSpec,
        entries: list[HidDeviceInfo],
    ) -> DeviceReading | None:
        candidates = [e for e in entries if e.usage_page == BEIYING_USAGE_PAGE and e.usage == BEIYING_USAGE]
        if not candidates:
            candidates = [e for e in entries if e.usage_page >= 0xFF00 or e.usage_page == 0]
        if not candidates:
            candidates = entries

        primary = candidates[0]
        seqs = [2, 0] if spec.unproven else ([2] if spec.rk_variant else [0])
        last_error = ""
        last_raw = ""

        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception as exc:
                last_error = str(exc)
                continue

            try:
                for seq in seqs:
                    wait_s = 0.2 if seq == 2 else 0.1
                    linked = True
                    if spec.is_wireless and not spec.unproven:
                        link_res = self._beiying_feature_query(
                            handle,
                            BEIYING_CMD_LINK[0],
                            BEIYING_CMD_LINK[1],
                            seq,
                            wait_s,
                            parse_beiying_link_reply,
                        )
                        if link_res is False:
                            linked = False
                    if not linked:
                        return DeviceReading(
                            device_id=spec.device_id,
                            name=spec.name,
                            brand=spec.brand,
                            kind=DeviceKind.MOUSE,
                            connection=ConnectionMode.WIRELESS_24G,
                            status=DeviceStatus.ASLEEP,
                            battery_percent=None,
                            charging=False,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="BeiYing HID Feature 0x03",
                            detail="Receiver connected — mouse asleep (move to wake)",
                        )

                    bat_res = self._beiying_feature_query(
                        handle,
                        BEIYING_CMD_BATTERY[0],
                        BEIYING_CMD_BATTERY[1],
                        seq,
                        wait_s,
                        parse_beiying_battery_reply,
                    )
                    if bat_res is not None:
                        percent, charging = bat_res
                        conn = ConnectionMode.WIRELESS_24G if spec.is_wireless else ConnectionMode.USB_CABLE
                        status = DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE
                        detail = (
                            "Charging via USB-C"
                            if charging
                            else ("Connected via 2.4GHz receiver" if spec.is_wireless else "Connected via USB-C")
                        )
                        return DeviceReading(
                            device_id=spec.device_id,
                            name=spec.name,
                            brand=spec.brand,
                            kind=DeviceKind.MOUSE,
                            connection=conn,
                            status=status,
                            battery_percent=percent,
                            charging=charging,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="BeiYing HID Feature 0x03",
                            detail=detail,
                        )
            except Exception as exc:
                last_error = str(exc)
            finally:
                handle.close()

        if spec.unproven:
            return None

        conn = ConnectionMode.WIRELESS_24G if spec.is_wireless else ConnectionMode.USB_CABLE
        return DeviceReading(
            device_id=spec.device_id,
            name=spec.name,
            brand=spec.brand,
            kind=DeviceKind.MOUSE,
            connection=conn,
            status=DeviceStatus.ERROR if last_error else (DeviceStatus.ASLEEP if spec.is_wireless else DeviceStatus.ONLINE),
            battery_percent=None,
            charging=False,
            vid=primary.vid_hex,
            pid=primary.pid_hex,
            protocol="BeiYing HID Feature 0x03",
            detail=f"HID error: {last_error}" if last_error else "Receiver silent — move mouse to wake",
            raw_hex=last_raw or None,
        )

    def _beiying_feature_query(self, handle: HidHandle, cmd: int, sub: int, seq: int, wait_s: float, parser):
        req = build_beiying_request(cmd, sub, seq=seq)
        for _ in range(3):
            handle.send_feature_report(req)
            self._sleep(wait_s)
            raw = handle.get_feature_report(BEIYING_REPORT_ID, BEIYING_REPORT_LEN)
            parsed = parser(raw, expected_seq=seq)
            if parsed is not None:
                return parsed
        return None

    # ---- 2. EWEADN X23 Pro ----

    def _poll_x23_pro(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(X23_PRO_VID, X23_PRO_PID)
        if not entries:
            for h in self._x23_handles.values():
                h.close()
            self._x23_handles.clear()
            return []

        candidates = [e for e in entries if e.usage_page == X23_PRO_USAGE_PAGE]
        if not candidates:
            candidates = [e for e in entries if e.usage_page >= 0xFF00 or e.usage_page == 0]
        if not candidates:
            candidates = entries

        primary = candidates[0]
        for info in candidates:
            first_open = info.path not in self._x23_handles
            handle = self._x23_handles.get(info.path)
            if handle is None:
                try:
                    handle = backend.open_path(info.path)
                    self._x23_handles[info.path] = handle
                except Exception:
                    continue

            try:
                # Passive push every ~5s: wait up to ~6s on first open, drain non-blocking thereafter
                attempts = 12 if first_open else 4
                timeout_ms = 500 if first_open else 20
                for _ in range(attempts):
                    raw = handle.read(X23_PRO_REPORT_LEN, timeout_ms=timeout_ms)
                    if not raw:
                        if not first_open:
                            break
                        continue
                    level = parse_x23_pro_report(raw)
                    if level is not None:
                        self._x23_last_percent[info.path] = level
                        return [
                            DeviceReading(
                                device_id="eweadn-x23-pro",
                                name="EWEADN X23 Pro",
                                brand="EWEADN",
                                kind=DeviceKind.MOUSE,
                                connection=ConnectionMode.WIRELESS_24G,
                                status=DeviceStatus.ONLINE,
                                battery_percent=level,
                                charging=False,
                                vid=info.vid_hex,
                                pid=info.pid_hex,
                                protocol="EWEADN X23 Passive HID",
                                detail="Connected via 2.4GHz receiver (passive 5s report)",
                                raw_hex=" ".join(f"{b:02X}" for b in raw[:10]),
                            )
                        ]
            except Exception:
                handle.close()
                self._x23_handles.pop(info.path, None)

        cached = self._x23_last_percent.get(primary.path)
        return [
            DeviceReading(
                device_id="eweadn-x23-pro",
                name="EWEADN X23 Pro",
                brand="EWEADN",
                kind=DeviceKind.MOUSE,
                connection=ConnectionMode.WIRELESS_24G,
                status=DeviceStatus.ONLINE if cached is not None else DeviceStatus.ASLEEP,
                battery_percent=cached,
                charging=False,
                vid=primary.vid_hex,
                pid=primary.pid_hex,
                protocol="EWEADN X23 Passive HID",
                detail=(
                    "Connected via 2.4GHz receiver (cached passive reading)"
                    if cached is not None
                    else "Waiting for passive 5s battery packet — move mouse to wake"
                ),
            )
        ]

    # ---- 3. EWEADN H2 ----

    def _poll_h2(self, backend: HidBackend) -> list[DeviceReading]:
        specs = (
            (H2_WIRED_VID, H2_WIRED_PID, False),
            (H2_WIRELESS_VID, H2_WIRELESS_PID, True),
        )
        for vid, pid, is_wireless in specs:
            entries = backend.enumerate(vid, pid)
            if not entries:
                continue
            candidates = [e for e in entries if e.interface_number == 2]
            if not candidates:
                candidates = [e for e in entries if e.usage_page >= 0xFF00 or e.usage_page == 0]
            if not candidates:
                candidates = entries

            primary = candidates[0]
            last_error = ""
            for info in candidates:
                try:
                    handle = backend.open_path(info.path)
                except Exception as exc:
                    last_error = str(exc)
                    continue
                try:
                    # Drain stale reports before writing
                    for _ in range(4):
                        if not handle.read(H2_REPORT_LEN, timeout_ms=20):
                            break
                    handle.write(build_h2_device_info_request())
                    for _ in range(6):
                        raw = handle.read(H2_REPORT_LEN, timeout_ms=200)
                        if not raw:
                            break
                        parsed = parse_h2_device_info_reply(raw)
                        if parsed is not None:
                            conn = ConnectionMode.WIRELESS_24G if is_wireless else ConnectionMode.USB_CABLE
                            status = DeviceStatus.CHARGING if parsed.charging else DeviceStatus.ONLINE
                            return [
                                DeviceReading(
                                    device_id="eweadn-h2",
                                    name=f"EWEADN H2 ({parsed.model_code})",
                                    brand="EWEADN",
                                    kind=DeviceKind.MOUSE,
                                    connection=conn,
                                    status=status,
                                    battery_percent=parsed.percent,
                                    charging=parsed.charging,
                                    vid=info.vid_hex,
                                    pid=info.pid_hex,
                                    protocol="EWEADN H2 HID 0x30",
                                    detail="Charging via USB-C" if parsed.charging else (
                                        "Connected via 2.4GHz receiver" if is_wireless else "Connected via USB-C"
                                    ),
                                    raw_hex=" ".join(f"{b:02X}" for b in raw[:16]),
                                )
                            ]
                except Exception as exc:
                    last_error = str(exc)
                finally:
                    handle.close()

            conn = ConnectionMode.WIRELESS_24G if is_wireless else ConnectionMode.USB_CABLE
            return [
                DeviceReading(
                    device_id="eweadn-h2",
                    name="EWEADN H2",
                    brand="EWEADN",
                    kind=DeviceKind.MOUSE,
                    connection=conn,
                    status=DeviceStatus.ERROR if last_error else DeviceStatus.ASLEEP,
                    battery_percent=None,
                    charging=False,
                    vid=primary.vid_hex,
                    pid=primary.pid_hex,
                    protocol="EWEADN H2 HID 0x30",
                    detail=f"HID error: {last_error}" if last_error else "Device silent — move mouse to wake",
                )
            ]

        return []

    # ---- 4. EWEADN X87 / Smart875 (SONiX) ----

    def _poll_sonix_eweadn(self, backend: HidBackend) -> list[DeviceReading]:
        readings: list[DeviceReading] = []

        # Wired Smart875 (0C45:8006, FF68:0061)
        wired_entries = backend.enumerate(SONIX_VID, SONIX_SMART875_WIRED_PID)
        if wired_entries:
            eweadn_wired = [e for e in wired_entries if is_eweadn_sonix_product(e.product_string)]
            if eweadn_wired:
                primary = eweadn_wired[0]
                readings.append(
                    DeviceReading(
                        device_id="eweadn-smart875",
                        name=primary.product_string.strip() or "EWEADN Smart875",
                        brand="EWEADN",
                        kind=DeviceKind.KEYBOARD,
                        connection=ConnectionMode.USB_CABLE,
                        status=DeviceStatus.CHARGING,
                        battery_percent=None,
                        charging=True,
                        vid=primary.vid_hex,
                        pid=primary.pid_hex,
                        protocol="SONiX Wired USB-C",
                        detail="Connected via USB-C cable (charging)",
                    )
                )
                return readings

        # Wireless SONiX 0C45:FEFE guarded by product string
        entries = backend.enumerate(SONIX_VID, SONIX_FEFE_PID)
        eweadn_entries = [e for e in entries if is_eweadn_sonix_product(e.product_string)]
        if not eweadn_entries:
            return readings

        candidates = [
            e for e in eweadn_entries if e.usage_page == 0xFF60 and e.usage == 0x0061
        ] or [e for e in eweadn_entries if e.interface_number == 3] or [
            e for e in eweadn_entries if e.usage_page >= 0xFF00 or e.usage_page == 0
        ] or eweadn_entries

        primary = candidates[0]
        product = primary.product_string.strip() or "EWEADN Keyboard"
        is_smart875 = "smart875" in product.lower() or "smart 875" in product.lower()
        dev_id = "eweadn-smart875" if is_smart875 else "eweadn-x87"

        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                # Try Smart875 info query first if Smart875 or unknown, then X87 0x20 0x01
                for req, parser in (
                    (build_smart875_info_request(), parse_smart875_info_reply),
                    (build_x87_battery_request(), parse_x87_battery_reply),
                ):
                    handle.write(req)
                    for _ in range(4):
                        raw = handle.read(SONIX_REPORT_LEN, timeout_ms=200)
                        if not raw:
                            break
                        parsed = parser(raw)
                        if parsed is not None:
                            if isinstance(parsed, ParsedSmart875Reply):
                                status = DeviceStatus.CHARGING if parsed.charging else DeviceStatus.ONLINE
                                return [
                                    DeviceReading(
                                        device_id=dev_id,
                                        name=product,
                                        brand="EWEADN",
                                        kind=DeviceKind.KEYBOARD,
                                        connection=ConnectionMode.WIRELESS_24G,
                                        status=status,
                                        battery_percent=parsed.percent,
                                        charging=parsed.charging,
                                        vid=info.vid_hex,
                                        pid=info.pid_hex,
                                        protocol="SONiX Smart875 HID",
                                        detail="Charging" if parsed.charging else "Connected via 2.4GHz SONiX receiver",
                                    )
                                ]
                            return [
                                DeviceReading(
                                    device_id=dev_id,
                                    name=product,
                                    brand="EWEADN",
                                    kind=DeviceKind.KEYBOARD,
                                    connection=ConnectionMode.WIRELESS_24G,
                                    status=DeviceStatus.ONLINE,
                                    battery_percent=int(parsed),
                                    charging=False,
                                    vid=info.vid_hex,
                                    pid=info.pid_hex,
                                    protocol="SONiX X87 HID",
                                    detail="Connected via 2.4GHz SONiX receiver",
                                )
                            ]
            except Exception:
                pass
            finally:
                handle.close()

        readings.append(
            DeviceReading(
                device_id=dev_id,
                name=product,
                brand="EWEADN",
                kind=DeviceKind.KEYBOARD,
                connection=ConnectionMode.WIRELESS_24G,
                status=DeviceStatus.ASLEEP,
                battery_percent=None,
                charging=False,
                vid=primary.vid_hex,
                pid=primary.pid_hex,
                protocol="SONiX 2.4GHz HID",
                detail="Keyboard asleep or off — press a key to wake",
            )
        )
        return readings
