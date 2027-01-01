"""RAWM wireless gaming mice battery protocol (RAWM HUB 2.0 over Nordic VID 0x1915).

Covers both 2.4 GHz / 4K / 8K wireless receivers and USB-C cables for:
- RAWM Leviathan V4
- RAWM ES21 / ES21 Pro / ES21M
- RAWM ER21 / ER21 Pro
- RAWM SA-SH01 / SA-SH01 Pro
- RAWM SA-MH01 / SA-MH01 Pro
- RAWM G11 & SADES Dagger

Read-only queries only (`CMD_QUERY` 0x01 + `CMD_PING` 0x0E on vendor collection `FF00:0001`):
- 65-byte reports (Report ID 0x00 + 64-byte payload).
- Receiver responds with JSON on direct stream; mouse behind receiver responds on ESB channel 0 (`0xC0`)
  with JSON containing `"dn"` (model name), `"pi"` (product ID), `"battery"` (0..100), `"chr"` (0/1).
"""

from __future__ import annotations

import json
import struct
import time
from dataclasses import dataclass, field
from typing import Callable

from ..hid_backend import HidBackend, HidDeviceInfo, HidHandle
from ..models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus

RAWM_VID = 0x1915
RAWM_REPORT_LEN = 65
RAWM_USAGE_PAGE = 0xFF00
RAWM_USAGE = 0x0001

CMD_QUERY = 0x01
CMD_QUERY_RESULT = 0x02
CMD_NOTIFY = 0x0B
CMD_PING = 0x0E
NOTIFY_BATTERY = 0x17
OS_PC = 0x03

NO_CHANNEL = -1

RAWM_RECEIVER_PIDS: set[int] = {
    0x232A,
    0x232B,
    0x2335,
    0x2336,
    0x233B,
    0x233C,
    0x2346,
    0x2347,
    0x234B,
}

RAWM_MOUSE_CABLE_PIDS: set[int] = {
    0x2328,
    0x2329,
    0x232C,
    0x232D,
    0x232E,
    0x232F,
    0x2330,
    0x2331,
    0x2332,
    0x2333,
    0x2334,
    0x2337,
    0x2338,
    0x2339,
    0x233A,
    0x233E,
    0x233F,
    0x2340,
    0x2341,
    0x2343,
    0x2344,
    0x2348,
    0x2349,
    0x234A,
    0x2352,
}


def build_query_event(unix_seconds: int | None = None) -> bytes:
    """Build CMD_QUERY event: [0x01, len(13), OS_PC(3), 0, 0, unix_seconds(uint64 LE)]."""
    ts = int(time.time()) if unix_seconds is None else int(unix_seconds)
    body = struct.pack("<BBBBB", CMD_QUERY, 13, OS_PC, 0, 0) + struct.pack("<Q", ts)
    return body


def build_ping_event() -> bytes:
    """Build CMD_PING event: [0x0E, 0x04, 0x00, 0x00]."""
    return bytes([CMD_PING, 0x04, 0x00, 0x00])


def build_rawm_packet(event: bytes, channel: int = NO_CHANNEL) -> bytes:
    """Wrap an event into a 65-byte HID output report (Report ID 0x00 + optional 0xC0|ch + 0x80|len + event)."""
    buf = bytearray(RAWM_REPORT_LEN)
    pos = 1  # buf[0] = 0x00 Report ID
    if channel >= 0:
        buf[pos] = 0xC0 | (channel & 0x3F)
        pos += 1
    buf[pos] = 0x80 | (len(event) & 0x3F)
    pos += 1
    end = min(RAWM_REPORT_LEN, pos + len(event))
    buf[pos:end] = event[: end - pos]
    return bytes(buf)


@dataclass
class RawmStreamStatus:
    have_info: bool = False
    json_text: str = ""
    info: dict[str, object] = field(default_factory=dict)
    percent: int | None = None
    charging: bool = False


class RawmStream:
    """Reassembles chunked RAWM HID event payloads and decodes CMD_QUERY_RESULT and CMD_NOTIFY."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.status = RawmStreamStatus()

    def append(self, data: bytes) -> None:
        if not data:
            return
        self._buf.extend(data)
        if len(self._buf) > 8192:
            del self._buf[:-4096]
        self._parse()

    def _parse(self) -> None:
        o = 0
        buf = self._buf
        n_buf = len(buf)
        while o + 6 <= n_buf:
            if not (buf[o] == 0xFF and buf[o + 1] == 0xFF and buf[o + 2] == 0xFF and buf[o + 3] == 0xFF):
                o += 1
                continue
            h = o + 4
            cmd = buf[h] & 0x0F
            length = ((buf[h] << 4) & 0xF00) | buf[h + 1]
            if length < 2:
                o = h
                continue
            if h + length > n_buf:
                break  # Wait for remaining chunks
            body = bytes(buf[h + 2 : h + length])
            if cmd == CMD_QUERY_RESULT:
                self._on_info(body)
            elif cmd == CMD_NOTIFY and len(body) >= 3 and body[0] == NOTIFY_BATTERY and body[1] <= 100:
                self.status.percent = int(body[1])
                self.status.charging = body[2] == 1
            o = h + length

        if o > 0:
            del self._buf[:o]

    def _on_info(self, body: bytes) -> None:
        text = body.split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
        if not text.startswith("{"):
            return
        self.status.have_info = True
        self.status.json_text = text
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                self.status.info = parsed
                batt = parsed.get("battery")
                if isinstance(batt, (int, float)) and 0 <= int(batt) <= 100:
                    self.status.percent = int(batt)
                chr_val = parsed.get("chr")
                if isinstance(chr_val, (int, float, bool)):
                    self.status.charging = int(chr_val) == 1
        except Exception:
            pass


class RawmLink:
    """Routes incoming 64/65-byte RAWM HID input reports to direct (receiver/cable) or ESB channel 0 (mouse)."""

    def __init__(self) -> None:
        self.direct = RawmStream()
        self.channel0 = RawmStream()

    def feed(self, raw: bytes) -> None:
        if not raw:
            return
        # Strip leading 0x00 report ID if hidapi included it (65-byte report)
        data = raw[1:] if (len(raw) >= 65 and raw[0] == 0x00) else raw
        if not data:
            return
        pos = 0
        target = self.direct
        if (data[pos] & 0xC0) == 0xC0:
            if (data[pos] & 0x3F) != 0:
                return
            target = self.channel0
            pos += 1
            if pos >= len(data):
                return
        if (data[pos] & 0xC0) != 0x80:
            return
        size = data[pos] & 0x3F
        payload = data[pos + 1 : pos + 1 + size]
        target.append(payload)


class RawmMouseProvider:
    """Polls RAWM wireless mice over 2.4GHz / 4K / 8K receivers and USB-C cables."""

    name = "RAWM HUB HID"

    def __init__(self, time_fn: Callable[[], float] = time.monotonic, unix_time_fn: Callable[[], float] = time.time) -> None:
        self._now = time_fn
        self._unix_time = unix_time_fn

    def poll(self, backend: HidBackend) -> list[DeviceReading]:
        if not backend.available:
            return []

        entries = backend.enumerate(RAWM_VID, 0)
        if not entries:
            return []

        by_pid: dict[int, list[HidDeviceInfo]] = {}
        for info in entries:
            if info.product_id in RAWM_RECEIVER_PIDS or info.product_id in RAWM_MOUSE_CABLE_PIDS:
                by_pid.setdefault(info.product_id, []).append(info)

        merged: dict[str, DeviceReading] = {}
        for pid, group in by_pid.items():
            is_receiver = pid in RAWM_RECEIVER_PIDS
            candidates = [
                e for e in group if (e.usage_page == RAWM_USAGE_PAGE and e.usage == RAWM_USAGE) or e.usage_page == 0
            ]
            if not candidates:
                candidates = [e for e in group if e.usage_page >= 0xFF00] or group

            reading = self._poll_candidates(backend, pid, is_receiver, candidates)
            if reading is None:
                continue

            existing = merged.get(reading.device_id)
            if existing is None:
                merged[reading.device_id] = reading
            elif not is_receiver and existing.connection == ConnectionMode.WIRELESS_24G:
                # Prefer USB-C wired reading (carries charging state) when both cable and receiver are plugged in
                merged[reading.device_id] = reading

        return list(merged.values())

    def _poll_candidates(
        self,
        backend: HidBackend,
        pid: int,
        is_receiver: bool,
        candidates: list[HidDeviceInfo],
    ) -> DeviceReading | None:
        conn = ConnectionMode.WIRELESS_24G if is_receiver else ConnectionMode.USB_CABLE
        for info in candidates:
            try:
                handle = backend.open_path(info.path)
            except Exception:
                continue
            try:
                link = RawmLink()
                deadline = self._now() + 1.2

                # Always query the USB device itself first (receiver hello, or wired mouse directly)
                direct_status = self._query_channel(handle, link, NO_CHANNEL, deadline)
                if not direct_status:
                    continue

                if is_receiver:
                    mouse_status = self._query_channel(handle, link, 0, deadline)
                    if not mouse_status:
                        rx_name = str(direct_status.info.get("dn") or info.product_string or "RAWM Wireless Mouse").strip()
                        if "rawm" not in rx_name.lower() and "sades" not in rx_name.lower():
                            rx_name = f"RAWM {rx_name}"
                        return DeviceReading(
                            device_id=f"rawm-rx-{pid:04x}",
                            name=rx_name.replace(" Receiver", "").replace(" receiver", ""),
                            brand="RAWM",
                            kind=DeviceKind.MOUSE,
                            connection=conn,
                            status=DeviceStatus.ASLEEP,
                            battery_percent=None,
                            charging=False,
                            vid=info.vid_hex,
                            pid=info.pid_hex,
                            protocol="RAWM HUB 2.0 HID",
                            detail="Mouse asleep or out of range — move mouse to wake",
                        )
                    target_status = mouse_status
                else:
                    target_status = direct_status

                if target_status.percent is None:
                    continue

                mouse_pid_raw = target_status.info.get("pi")
                stable_pid = (
                    int(mouse_pid_raw)
                    if isinstance(mouse_pid_raw, (int, float)) and 0 < int(mouse_pid_raw) <= 0xFFFF
                    else pid
                )
                dn = str(target_status.info.get("dn") or info.product_string or "Wireless Mouse").strip()
                brand = "SADES" if "sades" in dn.lower() else "RAWM"
                if "rawm" not in dn.lower() and "sades" not in dn.lower():
                    name = f"RAWM {dn}"
                else:
                    name = dn

                charging = target_status.charging
                full = charging and target_status.percent >= 100
                status = DeviceStatus.FULL if full else (DeviceStatus.CHARGING if charging else DeviceStatus.ONLINE)

                return DeviceReading(
                    device_id=f"rawm-{stable_pid:04x}",
                    name=name,
                    brand=brand,
                    kind=DeviceKind.MOUSE,
                    connection=conn,
                    status=status,
                    battery_percent=target_status.percent,
                    charging=charging and not full,
                    vid=info.vid_hex,
                    pid=info.pid_hex,
                    protocol="RAWM HUB 2.0 HID",
                    detail="Fully charged" if full else ("Charging via USB-C" if charging else f"Connected via {conn.value}"),
                )
            except Exception:
                continue
            finally:
                handle.close()
        return None

    def _query_channel(self, handle: HidHandle, link: RawmLink, channel: int, deadline: float) -> RawmStreamStatus | None:
        stream = link.direct if channel == NO_CHANNEL else link.channel0
        handle.write(build_rawm_packet(build_query_event(int(self._unix_time())), channel))
        ping_pkt = build_rawm_packet(build_ping_event(), channel)

        for _ in range(24):
            if self._now() >= deadline:
                break
            handle.write(ping_pkt)
            # Drain all replies that arrive in a short window
            for _ in range(8):
                raw = handle.read(RAWM_REPORT_LEN, timeout_ms=45)
                if not raw:
                    break
                link.feed(raw)
                if stream.status.have_info:
                    return stream.status
            if stream.status.have_info:
                return stream.status
        return stream.status if stream.status.have_info else None
