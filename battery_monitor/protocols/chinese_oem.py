"""Famous Chinese & Enthusiast wireless peripheral protocols (2.4GHz, 4K/8K dongles, USB-C).

Covers strictly read-only HID battery protocols for:
1. CompX Output Mice (`FF02:0002`, 17-byte report `0x08`, cmd `0x04`):
   - VXE / VGN (R1, R1 SE, R1 Pro, R1 Pro Max, Dragonfly F2 / F2 Ultra+, MAD R)
   - ATK (X1, A9, A9 Plus, A9 Ultimate, A9 Ultra Max 2.0, F1 Ultimate 2.0)
   - LAMZU (Atlantis, Atlantis Mini, Thorn), Scyrox (V8, V8S, V6)
   - Zaopin (Z2 / Z2 Mini), Redragon, Kysona, GravaStar, DAREU (A950 Wing), Hitscan Hyperlight, HECATE
2. CompX Page Mice (`0x83` 65-byte feature report — same family as Glorious):
   - LAMZU Aurora (Maya, Maya X, Inca, Tachi, Paro, Thorn V2, Orcus)
   - WLmouse (Beast X / Pro / Mini / Max / V2, Beast Miao, Strider, Sword X, Ying, Huan)
   - Attack Shark (R5 Ultra, R6, R8), Arbiter Studio Akitsu, G-Wolves, MCHOSE A5
3. CompX BY Keyboards (`FF02:0002`, 20-byte report `0x13`, cmd `0x4A`):
   - AULA (F75, F75 Max, F87 Pro, F99), MCHOSE (K99 V2, G75 Pro, X75, G87, K87)
   - VGN (V98 Pro V3, V87 V2, N75 V2, V108), iLovBee B75, Redragon Horus Pro
4. Xenta / Beken 2.4GHz Mice (`1D57:FA60`, `1D57:FA65` & USB-C cables `1D57:212C/2126/FA55/2155`):
   - Attack Shark (X1, X3, X3 Pro, X3 Max, X6, R1, X8 Pro, X11, X11 SE, X11 Pro, V3 Pro, V6, G3 Pro)
   - Delux (M600 Pro, M900 Pro), Inphic (IN6, IN9, IN10), FURYCUBE (F1 Pro, F3, G3), MAMBASNAKE M3, IO Nova SE
5. Semico Tri-Mode Keyboards (`1A2C:8FFF` / `1A2C:A034` / `1A2C:A036`):
   - Attack Shark X98, AJAZZ AK820 Max Plus
6. MCHOSE Modern (`3837:*`, report `0x4D` cmd `0x09`):
   - MCHOSE L7, M7, A7, K7, G3 V2/V3, G7 Pro, K87 V3
7. Sinowealth Stock Receiver (`258A:002F`):
   - Redragon M602-KS, M690 Pro, M910-KS
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from ..hid_backend import HidBackend, HidDeviceInfo
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus
from .glorious import build_battery_request as build_compx_page_req
from .glorious import parse_battery_reply as parse_compx_page_reply

# ==================== 1. CompX Output Mice (VXE / VGN / ATK / LAMZU / Scyrox / Zaopin) ====================

COMPX_OUT_REPORT_ID = 0x08
COMPX_OUT_LEN = 17
COMPX_CMD_LINK = 0x03
COMPX_CMD_POWER = 0x04

COMPX_OUT_MICE: dict[tuple[int, int], tuple[str, str, str, bool]] = {
    # (vid, pid): (device_id, brand, name, is_wireless)
    (0x3554, 0xF58A): ("vxe-r1-pro", "VXE", "VXE R1 Pro / Pro Max", True),
    (0x3554, 0xF58C): ("vxe-r1-pro", "VXE", "VXE R1 Pro / Pro Max", False),
    (0x373B, 0x1272): ("vxe-r1-pro", "VXE", "VXE R1 Pro / Pro Max", False),
    (0x3554, 0xF58E): ("vxe-r1-se", "VXE", "VXE R1 SE / SE+", True),
    (0x373B, 0x1085): ("vxe-r1-se", "VXE", "VXE R1 SE / SE+", True),
    (0x3554, 0xF58F): ("vxe-r1-se", "VXE", "VXE R1 SE / SE+", False),
    (0x3554, 0xF505): ("vgn-r1", "VGN", "VGN / VXE Dragonfly R1", True),
    (0x3554, 0xF506): ("vgn-r1", "VGN", "VGN / VXE Dragonfly R1", False),
    (0x3554, 0xFB56): ("vgn-f2", "VGN", "VGN Dragonfly F2", True),
    (0x3554, 0xFB57): ("vgn-f2", "VGN", "VGN Dragonfly F2", False),
    (0x3554, 0xFB49): ("vgn-f2-ultra", "VGN", "VGN Dragonfly F2 Ultra+", True),
    (0x3554, 0xF503): ("vgn-mouse", "VGN", "VGN Wireless Mouse", True),
    (0x373B, 0x104D): ("vxe-mad-r", "VXE", "VXE MAD R", True),
    (0x373B, 0x1040): ("vxe-mad-r", "VXE", "VXE MAD R", True),
    (0x373B, 0x103F): ("vxe-mad-r", "VXE", "VXE MAD R", False),
    (0x373B, 0x101A): ("atk-mouse-101a", "ATK", "ATK Wireless Mouse", True),
    (0x373B, 0x101B): ("atk-mouse-101b", "ATK", "ATK Wireless Mouse", True),
    (0x373B, 0x10C9): ("atk-mouse-10c9", "ATK", "ATK Wireless Mouse", True),
    (0x373B, 0x1278): ("atk-mouse-1278", "ATK", "ATK Wireless Mouse", True),
    (0x373B, 0x11D9): ("atk-mouse-11d9", "ATK", "ATK 8K Wireless Mouse", True),
    (0x373B, 0x11B6): ("atk-a9-ult", "ATK", "ATK A9 Ultimate", False),
    (0x373B, 0x11FE): ("atk-a9-ultra-max", "ATK", "ATK A9 Ultra Max 2.0", True),
    (0x373B, 0x1017): ("atk-x1-pro-max", "ATK", "ATK X1 Pro Max", False),
    (0x373B, 0x1115): ("atk-a9-plus", "ATK", "ATK A9 Plus", False),
    (0x373B, 0x11E4): ("atk-f1-ult2", "ATK", "ATK F1 Ultimate 2.0", False),
    (0x373B, 0x128E): ("atk-a9-mini", "ATK", "ATK A9 Mini+", False),
    (0x3554, 0xF50D): ("lamzu-atlantis", "LAMZU", "LAMZU Atlantis / Thorn", True),
    (0x3554, 0xF510): ("lamzu-atlantis", "LAMZU", "LAMZU Atlantis / Thorn", True),
    (0x3554, 0xF50F): ("lamzu-atlantis", "LAMZU", "LAMZU Atlantis / Thorn", False),
    (0x3554, 0xF517): ("scyrox-v8s", "Scyrox", "Scyrox V8 / V8S", True),
    (0x3554, 0xF515): ("scyrox-v8s", "Scyrox", "Scyrox V8 / EWEADN Z7", False),
    (0x3554, 0xF527): ("zaopin-z2", "Zaopin", "Zaopin Z2 / 8K Mouse", True),
    (0x3554, 0xF524): ("zaopin-mouse", "Zaopin", "Zaopin Wireless Mouse", True),
    (0x3554, 0xF5D5): ("kysona-redragon", "Kysona", "Kysona / Redragon Wireless Mouse", True),
    (0x3554, 0xF55D): ("redragon-mouse", "Redragon", "Redragon Wireless Mouse", True),
    (0x3554, 0xF55E): ("redragon-mouse", "Redragon", "Redragon Wireless Mouse", False),
    (0x3554, 0xF54B): ("gravastar-mouse", "GravaStar", "GravaStar Wireless Mouse", True),
    (0x3554, 0xF575): ("gravastar-mouse", "GravaStar", "GravaStar Wireless Mouse", True),
    (0x260D, 0x1114): ("dareu-mouse", "DAREU", "DAREU Wireless Mouse", True),
    (0x260D, 0x1154): ("dareu-a950", "DAREU", "DAREU A950 Wing", True),
    (0x260D, 0x1196): ("dareu-a950", "DAREU", "DAREU A950 Wing", False),
    (0x35BB, 0xD3FB): ("hecate-g5m", "HECATE", "HECATE G5M Pro", True),
    (0x3770, 0x0200): ("hitscan-hyperlight", "Hitscan", "Hitscan Hyperlight", True),
    (0x3770, 0x0300): ("hitscan-hyperlight", "Hitscan", "Hitscan Hyperlight", True),
    (0x3770, 0x0100): ("hitscan-hyperlight", "Hitscan", "Hitscan Hyperlight", False),
    (0x1B1C, 0x2B2A): ("corsair-sabre-v2", "Corsair", "Corsair Sabre v2 Pro Wireless", True),
    (0x1B1C, 0x2B28): ("corsair-sabre-v2", "Corsair", "Corsair Sabre v2 Pro Wireless", False),
}


def build_compx_out_request(cmd: int) -> bytes:
    """Build 17-byte CompX output report 0x08 with checksum at byte 16."""
    buf = bytearray(COMPX_OUT_LEN)
    buf[0] = COMPX_OUT_REPORT_ID
    buf[1] = cmd
    # Checksum: (0x55 - sum(buf[0..15])) & 0xFF
    buf[16] = (0x55 - (sum(buf[:16]) & 0xFF)) & 0xFF
    return bytes(buf)


def parse_compx_out_power_reply(raw: bytes) -> tuple[int | None, bool]:
    """Parse 17-byte CompX 0x08 0x04 power reply: byte[6]=level (1..100), byte[7]=charging."""
    if len(raw) < 8:
        return None, False
    # Strip optional leading 0x00 if present
    offset = 1 if (raw[0] == 0x00 and len(raw) >= 9 and raw[1] == COMPX_OUT_REPORT_ID) else 0
    if raw[offset] != COMPX_OUT_REPORT_ID or raw[offset + 1] != COMPX_CMD_POWER:
        return None, False
    level = raw[offset + 6]
    charging = raw[offset + 7] == 1
    if 1 <= level <= 100:
        return level, charging
    return None, charging


# ==================== 2. CompX Page Mice (LAMZU Aurora / WLmouse / Attack Shark R5-R8) ====================

COMPX_PAGE_MICE: dict[tuple[int, int], tuple[str, str, str, bool]] = {
    # LAMZU Aurora
    (0x37B0, 0x003B): ("lamzu-maya-x", "LAMZU", "LAMZU Maya X", True),
    (0x37B0, 0x003A): ("lamzu-maya-x", "LAMZU", "LAMZU Maya X", False),
    (0x37B0, 0x0013): ("lamzu-maya", "LAMZU", "LAMZU Maya", True),
    (0x37B0, 0x0015): ("lamzu-maya", "LAMZU", "LAMZU Maya", True),
    (0x37B0, 0x0011): ("lamzu-maya", "LAMZU", "LAMZU Maya", False),
    (0x37B0, 0x0019): ("lamzu-thorn", "LAMZU", "LAMZU Thorn", True),
    (0x37B0, 0x001B): ("lamzu-thorn", "LAMZU", "LAMZU Thorn", True),
    (0x37B0, 0x0017): ("lamzu-thorn", "LAMZU", "LAMZU Thorn", False),
    (0x37B0, 0x000F): ("lamzu-inca", "LAMZU", "LAMZU Inca", True),
    (0x37B0, 0x000B): ("lamzu-tachi", "LAMZU", "LAMZU Tachi", True),
    (0x37B0, 0x000D): ("lamzu-paro", "LAMZU", "LAMZU Paro", True),
    (0x37B0, 0x0001): ("lamzu-aurora-8k", "LAMZU", "LAMZU Wireless Mouse (8K)", True),
    (0x37B0, 0x0003): ("lamzu-aurora-1k", "LAMZU", "LAMZU Wireless Mouse", True),
    # WLmouse
    (0x36A7, 0xA883): ("wlmouse-beast-x", "WLmouse", "WLmouse Beast X", True),
    (0x36A7, 0xA884): ("wlmouse-beast-x", "WLmouse", "WLmouse Beast X", False),
    (0x36A7, 0xA870): ("wlmouse-beast-x-pro", "WLmouse", "WLmouse Beast X Pro", True),
    (0x36A7, 0xA871): ("wlmouse-beast-x-pro", "WLmouse", "WLmouse Beast X Pro", False),
    (0x36A7, 0xA885): ("wlmouse-beast-x-mini", "WLmouse", "WLmouse Beast X Mini", True),
    (0x36A7, 0xA886): ("wlmouse-beast-x-mini", "WLmouse", "WLmouse Beast X Mini", False),
    (0x36A7, 0xA880): ("wlmouse-beast-x-max", "WLmouse", "WLmouse Beast X Max", True),
    (0x36A7, 0xA881): ("wlmouse-beast-x-max", "WLmouse", "WLmouse Beast X Max", False),
    (0x36A7, 0xA856): ("wlmouse-beast-x-v2", "WLmouse", "WLmouse Beast X V2", True),
    (0x36A7, 0xA866): ("wlmouse-beast-miao", "WLmouse", "WLmouse Beast Miao", True),
    (0x36A7, 0xA872): ("wlmouse-strider", "WLmouse", "WLmouse Strider", True),
    (0x36A7, 0xA878): ("wlmouse-sword-x", "WLmouse", "WLmouse Sword X", True),
    (0x36A7, 0xA882): ("wlmouse-1k", "WLmouse", "WLmouse Wireless Mouse", True),
    # Attack Shark R5/R6/R8 & Arbiter Studio on CompX ODM VID 0x373E
    (0x373E, 0x0047): ("attack-shark-r5-ultra", "Attack Shark", "Attack Shark R5 Ultra", True),
    (0x373E, 0x0046): ("attack-shark-r5-ultra", "Attack Shark", "Attack Shark R5 Ultra", False),
    (0x373E, 0x0022): ("attack-shark-r6", "Attack Shark", "Attack Shark R6", True),
    (0x373E, 0x0021): ("attack-shark-r6", "Attack Shark", "Attack Shark R6", False),
    (0x373E, 0x003B): ("attack-shark-r8", "Attack Shark", "Attack Shark R8", True),
    (0x373E, 0x003A): ("attack-shark-r8", "Attack Shark", "Attack Shark R8", False),
    (0x373E, 0x000A): ("arbiter-akitsu", "Arbiter Studio", "Arbiter Studio Akitsu", True),
    (0x373E, 0x0039): ("arbiter-akitsu-3950", "Arbiter Studio", "Arbiter Studio Akitsu 3950", True),
}

# ==================== 3. CompX BY Keyboards (AULA F75/F87/F99, MCHOSE, VGN, iLovBee) ====================

BY_KB_RECEIVERS: dict[tuple[int, int], tuple[str, str]] = {
    (0x3554, 0xFA09): ("AULA / MCHOSE", "AULA / MCHOSE 2.4G Keyboard"),
    (0x3554, 0xFB40): ("AULA", "AULA F75 Max Keyboard"),
    (0x41E4, 0x2001): ("MCHOSE", "MCHOSE Wireless Keyboard"),
    (0x258A, 0x024F): ("VGN", "VGN V98 Pro V3"),
    (0x258A, 0x027F): ("VGN", "VGN V98 Pro V3"),
    (0x258A, 0x027B): ("VGN", "VGN V87 V2"),
    (0x258A, 0x01BB): ("iLovBee", "iLovBee B75 Keyboard"),
    (0x391D, 0x2A01): ("VGN", "VGN N75 V2"),
    (0x391D, 0x2A02): ("VGN", "VGN V108"),
}


def build_by_kb_battery_request() -> bytes:
    """Build 20-byte CompX BY keyboard battery request: 13 4A 01 00 .. 00 5E."""
    buf = bytearray(20)
    buf[0] = 0x13
    buf[1] = 0x4A
    buf[2] = 0x01
    buf[19] = sum(buf[:19]) & 0xFF
    return bytes(buf)


def parse_by_kb_battery_reply(raw: bytes) -> tuple[int | None, bool]:
    """Parse 20-byte BY keyboard reply: 13 4A 01 00 xx LL SS."""
    if len(raw) < 7:
        return None, False
    offset = 1 if (raw[0] == 0x00 and len(raw) >= 8 and raw[1] == 0x13) else 0
    if raw[offset] != 0x13 or (raw[offset + 1] & 0x7F) != 0x4A:
        return None, False
    level = raw[offset + 5]
    charging = ((raw[offset + 6] >> 4) & 0x0F) == 1
    if 1 <= level <= 100:
        return level, charging
    return None, charging


# ==================== 4. Xenta / Beken 2.4GHz Receivers (Attack Shark X3/X11/X6/V3/G3, Delux, Inphic) ====================

XENTA_VID = 0x1D57
XENTA_RECEIVER_PIDS = (0xFA60, 0xFA65)
XENTA_CABLE_PIDS = (0x212C, 0x2126, 0xFA55, 0x2155, 0xFA71)

XENTA_MODEL_CODES: dict[int, tuple[str, str, bool]] = {
    # code: (brand, model_name, counts_in_tens)
    0x55: ("Attack Shark", "Attack Shark X11", False),
    0x07: ("Attack Shark", "Attack Shark X11 SE", False),
    0x4E: ("Attack Shark", "Attack Shark X3 Max", False),
    0xE5: ("Attack Shark", "Attack Shark V3 Pro", False),
    0x10: ("Attack Shark", "Attack Shark X6 / R1", True),
    0x08: ("Attack Shark", "Attack Shark X8 Pro", False),
    0x24: ("Attack Shark", "Attack Shark V6", False),
    0x0E: ("Attack Shark", "Attack Shark G3 Pro", False),
    0x20: ("Delux", "Delux M600 Pro", False),
    0x30: ("Delux", "Delux M900 Pro", False),
    0x50: ("Delux", "Delux M900 Pro", False),
    0x73: ("Inphic", "Inphic IN10R Max", False),
    0x74: ("Inphic", "Inphic IN10 Max", False),
    0x66: ("FURYCUBE", "FURYCUBE G3", False),
    0x05: ("FURYCUBE", "FURYCUBE F1 Pro / F3", False),
    0x47: ("IO Nova", "IO Nova SE", False),
}


def parse_xenta_frame(raw: bytes) -> tuple[str, str, int | None, bool] | None:
    """Parse passive Xenta battery frame: [report_id(0x04), model_code, frame_type(0x03/0x04), status, level]."""
    if len(raw) < 5:
        return None
    offset = 1 if (raw[0] == 0x00 and len(raw) >= 6 and raw[1] == 0x04) else 0
    if raw[offset] != 0x04 or raw[offset + 2] not in (0x03, 0x04):
        return None
    code = raw[offset + 1]
    st = raw[offset + 3]
    lvl = raw[offset + 4]
    brand, model_name, tens = XENTA_MODEL_CODES.get(code, ("Attack Shark", "Attack Shark Wireless Mouse", False))
    if tens and 1 <= lvl <= 10:
        return brand, model_name, lvl * 10, False
    if st in (0x02, 0x03):
        return brand, model_name, None, True
    if 1 <= lvl <= 100:
        return brand, model_name, lvl, False
    return brand, model_name, None, False


# ==================== 5. Semico Tri-Mode Keyboards (Attack Shark X98, AJAZZ AK820 Max Plus) ====================

SEMICO_VID = 0x1A2C
SEMICO_PIDS: dict[int, tuple[str, str]] = {
    0x8FFF: ("Attack Shark", "Attack Shark X98 / AJAZZ Keyboard"),
    0xA034: ("Attack Shark", "Attack Shark X98"),
    0xA036: ("AJAZZ", "AJAZZ AK820 Max Plus"),
}
SEMICO_STATUS_PREFIX = bytes([0xAA, 0x55, 0xCC, 0x33, 0x0E])


def parse_semico_reply(raw: bytes) -> tuple[bool, int | None]:
    """Parse Semico reply: AA 55 CC 33 0E LL SS (SS=0 asleep, 1..3 online)."""
    if len(raw) < 7:
        return False, None
    data = raw[1:] if (raw[0] == 0x00 and len(raw) >= 8) else raw
    if data[:5] != SEMICO_STATUS_PREFIX:
        return False, None
    level, state = data[5], data[6]
    if state == 0:
        return False, None
    if state in (1, 2, 3) and 1 <= level <= 100:
        return True, level
    return False, None


# ==================== 6. MCHOSE Modern (`3837:*`, report `0x4D`) ====================

MCHOSE_VID = 0x3837


def build_mchose_modern_request() -> bytes:
    """Build 65-byte MCHOSE M HUB device-info read: 4D 01 01 00 00 09 00 00 08."""
    buf = bytearray(65)
    buf[0] = 0x4D
    buf[1] = 0x01
    buf[2] = 0x01
    buf[5] = 0x09
    buf[8] = 0x08  # XOR of bytes 2..7
    return bytes(buf)


def parse_mchose_modern_reply(raw: bytes) -> tuple[bool, int | None, bool]:
    """Parse MCHOSE 0x4D reply: data starts at byte 8 -> [10]=link, [11]=charging, [12]=percent."""
    if len(raw) < 21:
        return False, None, False
    offset = 1 if (raw[0] == 0x00 and len(raw) >= 22 and raw[1] == 0x4D) else 0
    if raw[offset] != 0x4D or raw[offset + 5] != 0x09:
        return False, None, False
    payload = raw[offset + 8 :]
    if len(payload) < 13 or payload[0] == 0xFF:
        return False, None, False
    linked = payload[10] != 0
    charging = payload[11] == 1
    pct = payload[12] if 1 <= payload[12] <= 100 else None
    return linked, pct, charging


# ==================== Unified Provider ====================


class ChineseOemProvider:
    """Polls famous Chinese & enthusiast wireless peripherals across CompX, Xenta, Semico, and MCHOSE."""

    name = "Chinese & OEM Wireless HID"

    def __init__(self, sleep_fn: Callable[[float], None] = time.sleep) -> None:
        self._sleep = sleep_fn

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []
        readings: list[DeviceReading] = []
        readings.extend(self._poll_compx_out(backend))
        readings.extend(self._poll_compx_page(backend))
        readings.extend(self._poll_by_keyboards(backend))
        readings.extend(self._poll_xenta(backend))
        readings.extend(self._poll_semico(backend))
        readings.extend(self._poll_mchose(backend))
        return readings

    def _poll_compx_out(self, backend: HidBackend) -> list[DeviceReading]:
        all_hid = backend.enumerate(0, 0)
        matched: dict[str, list[tuple[HidDeviceInfo, str, str, bool]]] = {}
        for info in all_hid:
            spec = COMPX_OUT_MICE.get((info.vendor_id, info.product_id))
            if not spec:
                continue
            dev_id, brand, name, is_wireless = spec
            matched.setdefault(dev_id, []).append((info, brand, name, is_wireless))

        readings: list[DeviceReading] = []
        for dev_id, items in matched.items():
            # Prefer wired when plugged in
            wired = [x for x in items if not x[3]]
            active = wired if wired else items
            _, brand, name, is_wireless = active[0]
            conn = ConnectionMode.WIRELESS_24G if is_wireless else ConnectionMode.USB_CABLE
            candidates = [x[0] for x in active if x[0].usage_page == 0xFF02] or [x[0] for x in active if x[0].usage_page >= 0xFF00 or x[0].usage_page == 0]
            if not candidates:
                candidates = [active[0][0]]

            reading = self._query_compx_out(backend, dev_id, brand, name, conn, candidates)
            readings.append(reading)
        return readings

    def _query_compx_out(
        self,
        backend: HidBackend,
        dev_id: str,
        brand: str,
        name: str,
        conn: ConnectionMode,
        candidates: list[HidDeviceInfo],
    ) -> DeviceReading:
        primary = candidates[0]
        display = primary.product_string.strip()
        if display and len(display) >= 4 and "dongle" not in display.lower() and "receiver" not in display.lower():
            name = display
        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                if conn == ConnectionMode.WIRELESS_24G:
                    handle.write(build_compx_out_request(COMPX_CMD_LINK))
                    handle.read(COMPX_OUT_LEN, timeout_ms=150)
                handle.write(build_compx_out_request(COMPX_CMD_POWER))
                for _ in range(3):
                    raw = handle.read(COMPX_OUT_LEN, timeout_ms=250)
                    if not raw:
                        break
                    pct, charging = parse_compx_out_power_reply(raw)
                    if pct is not None:
                        full = charging and pct >= 100
                        return DeviceReading(
                            device_id=dev_id,
                            name=name,
                            brand=brand,
                            kind=DeviceKind.MOUSE,
                            connection=conn,
                            status=DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE),
                            battery_percent=pct,
                            charging=charging and not full,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="CompX HID 0x08:04",
                            detail="Charging" if charging else f"Connected via {conn.value}",
                        )
            except Exception:
                continue
            finally:
                handle.close()

        return DeviceReading(
            device_id=dev_id,
            name=name,
            brand=brand,
            kind=DeviceKind.MOUSE,
            connection=conn,
            status=DeviceStatus.ASLEEP,
            battery_percent=None,
            charging=False,
            vid=primary.vid_hex,
            pid=primary.pid_hex,
            protocol="CompX HID 0x08:04",
            detail="Mouse asleep — move to wake",
        )

    def _poll_compx_page(self, backend: HidBackend) -> list[DeviceReading]:
        all_hid = backend.enumerate(0, 0)
        matched: dict[str, list[tuple[HidDeviceInfo, str, str, bool]]] = {}
        for info in all_hid:
            spec = COMPX_PAGE_MICE.get((info.vendor_id, info.product_id))
            if not spec:
                continue
            dev_id, brand, name, is_wireless = spec
            matched.setdefault(dev_id, []).append((info, brand, name, is_wireless))

        readings: list[DeviceReading] = []
        for dev_id, items in matched.items():
            wired = [x for x in items if not x[3]]
            active = wired if wired else items
            _, brand, name, is_wireless = active[0]
            conn = ConnectionMode.WIRELESS_24G if is_wireless else ConnectionMode.USB_CABLE
            candidates = sorted(
                [x[0] for x in active if x[0].usage_page >= 0xFF00 or x[0].usage_page == 0],
                key=lambda i: -i.interface_number,
            ) or [active[0][0]]

            found_reading: DeviceReading | None = None
            for info in candidates:
                try:
                    handle = backend.open_path(info.path)
                except Exception:
                    continue
                try:
                    handle.send_feature_report(build_compx_page_req())
                    for _ in range(4):
                        self._sleep(0.05)
                        raw = handle.get_feature_report(0x00, 65)
                        parsed = parse_compx_page_reply(raw, wired=not is_wireless)
                        if parsed.state == "data":
                            status = DeviceStatus.FULL if parsed.full else (DeviceStatus.CHARGING if parsed.charging else DeviceStatus.ONLINE)
                            found_reading = DeviceReading(
                                device_id=dev_id,
                                name=name,
                                brand=brand,
                                kind=DeviceKind.MOUSE,
                                connection=conn,
                                status=status,
                                battery_percent=parsed.percent,
                                charging=parsed.charging,
                                vid=info.vid_hex,
                                pid=info.pid_hex,
                                protocol="CompX Page 0x83",
                                detail="Charging" if parsed.charging else f"Connected via {conn.value}",
                                raw_hex=parsed.raw_hex,
                            )
                            break
                        if parsed.state == "asleep":
                            found_reading = DeviceReading(
                                device_id=dev_id,
                                name=name,
                                brand=brand,
                                kind=DeviceKind.MOUSE,
                                connection=conn,
                                status=DeviceStatus.ASLEEP,
                                vid=info.vid_hex,
                                pid=info.pid_hex,
                                protocol="CompX Page 0x83",
                                detail="Mouse asleep — move to wake",
                            )
                            break
                except Exception:
                    continue
                finally:
                    handle.close()
                if found_reading is not None:
                    break

            if found_reading is not None:
                readings.append(found_reading)
        return readings

    def _poll_by_keyboards(self, backend: HidBackend) -> list[DeviceReading]:
        all_hid = backend.enumerate(0, 0)
        readings: list[DeviceReading] = []
        seen_ids: set[tuple[int, int]] = set()
        for info in all_hid:
            key = (info.vendor_id, info.product_id)
            if key not in BY_KB_RECEIVERS or key in seen_ids:
                continue
            if info.usage_page != 0xFF02 and info.usage_page != 0:
                continue
            seen_ids.add(key)
            brand, fallback_name = BY_KB_RECEIVERS[key]
            prod = info.product_string.strip()
            name = prod if (prod and "2.4g" not in prod.lower() and "receiver" not in prod.lower()) else fallback_name
            dev_id = f"bykb-{info.vendor_id:04x}-{info.product_id:04x}"
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                handle.write(build_by_kb_battery_request())
                pct, charging = None, False
                for _ in range(4):
                    raw = handle.read(20, timeout_ms=250)
                    if not raw:
                        break
                    pct, charging = parse_by_kb_battery_reply(raw)
                    if pct is not None:
                        break
                readings.append(
                    DeviceReading(
                        device_id=dev_id,
                        name=name,
                        brand=brand,
                        kind=DeviceKind.KEYBOARD,
                        connection=ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.CHARGING if charging else (DeviceStatus.ONLINE if pct is not None else DeviceStatus.ASLEEP),
                        battery_percent=pct,
                        charging=charging,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="CompX BY Keyboard 0x13:4A",
                        detail="Connected via 2.4GHz" if pct is not None else "Keyboard asleep — press a key to wake",
                    )
                )
            except Exception:
                continue
            finally:
                handle.close()
        return readings

    def _poll_xenta(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(XENTA_VID, 0)
        if not entries:
            return []
        readings: list[DeviceReading] = []

        # Check wired Attack Shark / Delux cables first
        cables = [e for e in entries if e.product_id in XENTA_CABLE_PIDS]
        receivers = [e for e in entries if e.product_id in XENTA_RECEIVER_PIDS and (e.usage_page >= 0xFF00 or e.usage_page == 0)]

        if receivers:
            info = receivers[0]
            try:
                handle = backend.open_path(info.path)
                try:
                    raw = handle.read(64, timeout_ms=450)
                    parsed = parse_xenta_frame(raw) if raw else None
                finally:
                    handle.close()
            except Exception:
                parsed = None

            if parsed:
                brand, name, pct, charging = parsed
                readings.append(
                    DeviceReading(
                        device_id=f"xenta-{info.pid_hex.lower()}",
                        name=name,
                        brand=brand,
                        kind=DeviceKind.MOUSE,
                        connection=ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.CHARGING if charging else (DeviceStatus.ONLINE if pct is not None else DeviceStatus.ASLEEP),
                        battery_percent=pct,
                        charging=charging,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Xenta 2.4GHz Telemetry",
                        detail="Charging on dock/cable" if charging else "Connected via 2.4GHz receiver",
                    )
                )
            elif cables:
                cable = cables[0]
                readings.append(
                    DeviceReading(
                        device_id="xenta-mouse-cable",
                        name=cable.product_string.strip() or "Attack Shark Wireless Mouse",
                        brand="Attack Shark",
                        kind=DeviceKind.MOUSE,
                        connection=ConnectionMode.USB_CABLE,
                        status=DeviceStatus.CHARGING,
                        charging=True,
                        vid=cable.vid_hex,
                        pid=cable.pid_hex,
                        protocol="Xenta USB-C",
                        detail="Charging via USB-C cable",
                    )
                )
            else:
                readings.append(
                    DeviceReading(
                        device_id=f"xenta-{info.pid_hex.lower()}",
                        name="Attack Shark / Xenta Mouse",
                        brand="Attack Shark",
                        kind=DeviceKind.MOUSE,
                        connection=ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.ASLEEP,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Xenta 2.4GHz Telemetry",
                        detail="Waiting for mouse heartbeat (move mouse to wake)",
                    )
                )
        elif cables:
            cable = cables[0]
            readings.append(
                DeviceReading(
                    device_id="xenta-mouse-cable",
                    name=cable.product_string.strip() or "Attack Shark Wireless Mouse",
                    brand="Attack Shark",
                    kind=DeviceKind.MOUSE,
                    connection=ConnectionMode.USB_CABLE,
                    status=DeviceStatus.CHARGING,
                    charging=True,
                    vid=cable.vid_hex,
                    pid=cable.pid_hex,
                    protocol="Xenta USB-C",
                    detail="Charging via USB-C cable",
                )
            )
        return readings

    def _poll_semico(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(SEMICO_VID, 0)
        readings: list[DeviceReading] = []
        seen: set[int] = set()
        for info in entries:
            if info.product_id not in SEMICO_PIDS or info.product_id in seen:
                continue
            if info.usage_page not in (0xFF02, 0):
                continue
            seen.add(info.product_id)
            brand, name = SEMICO_PIDS[info.product_id]
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                req = bytearray(65)
                req[1:6] = SEMICO_STATUS_PREFIX
                handle.write(bytes(req))
                online, pct = False, None
                for _ in range(4):
                    raw = handle.read(65, timeout_ms=200)
                    if not raw:
                        break
                    online, pct = parse_semico_reply(raw)
                    if online:
                        break
                readings.append(
                    DeviceReading(
                        device_id=f"semico-{info.pid_hex.lower()}",
                        name=name,
                        brand=brand,
                        kind=DeviceKind.KEYBOARD,
                        connection=ConnectionMode.WIRELESS_24G if info.product_id == 0x8FFF else ConnectionMode.USB_CABLE,
                        status=DeviceStatus.ONLINE if online else DeviceStatus.ASLEEP,
                        battery_percent=pct,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="Semico HID 0x0E",
                        detail="Connected via 2.4GHz" if online else "Keyboard asleep — press a key to wake",
                    )
                )
            except Exception:
                continue
            finally:
                handle.close()
        return readings

    def _poll_mchose(self, backend: HidBackend) -> list[DeviceReading]:
        entries = backend.enumerate(MCHOSE_VID, 0)
        readings: list[DeviceReading] = []
        seen: set[int] = set()
        for info in entries:
            if info.product_id in seen or info.usage_page not in (0xFF01, 0xFF80, 0):
                continue
            seen.add(info.product_id)
            prod = info.product_string.strip() or f"MCHOSE {info.pid_hex}"
            kind = DeviceKind.KEYBOARD if any(k in prod.lower() for k in ("k87", "k99", "g75", "x75", "keyboard")) else DeviceKind.MOUSE
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                handle.write(build_mchose_modern_request())
                raw = handle.read(65, timeout_ms=300)
                linked, pct, charging = parse_mchose_modern_reply(raw) if raw else (False, None, False)
                readings.append(
                    DeviceReading(
                        device_id=f"mchose-{info.pid_hex.lower()}",
                        name=prod if "mchose" in prod.lower() else f"MCHOSE {prod}",
                        brand="MCHOSE",
                        kind=kind,
                        connection=ConnectionMode.WIRELESS_24G,
                        status=DeviceStatus.CHARGING if charging else (DeviceStatus.ONLINE if linked else DeviceStatus.ASLEEP),
                        battery_percent=pct,
                        charging=charging,
                        vid=info.vid_hex,
                        pid=info.pid_hex,
                        protocol="MCHOSE HID 0x4D",
                        detail="Charging" if charging else ("Connected via 2.4GHz" if linked else "Asleep"),
                    )
                )
            except Exception:
                continue
            finally:
                handle.close()
        return readings
