"""Unit tests for RAWM wireless gaming mice (RAWM HUB 2.0 Nordic 1915 protocol)."""

from __future__ import annotations

import json
import unittest

from battery_monitor.hid_backend import HidDeviceInfo
from battery_monitor.models import ConnectionMode, DeviceStatus
from battery_monitor.protocols.rawm import (
    CMD_NOTIFY,
    CMD_QUERY_RESULT,
    NOTIFY_BATTERY,
    RAWM_USAGE,
    RAWM_USAGE_PAGE,
    RAWM_VID,
    RawmLink,
    RawmMouseProvider,
    build_ping_event,
    build_query_event,
    build_rawm_packet,
)


def _encode_event_chunks(cmd: int, body: bytes, channel: int = -1, chunk_size: int = 30) -> list[bytes]:
    """Encode an event with FF FF FF FF sync + 12-bit length header into chunked 65-byte HID input reports."""
    total_len = len(body) + 2
    header = bytes([0xFF, 0xFF, 0xFF, 0xFF, (cmd & 0x0F) | ((total_len >> 4) & 0xF0), total_len & 0xFF])
    stream = header + body
    reports: list[bytes] = []
    for i in range(0, len(stream), chunk_size):
        chunk = stream[i : i + chunk_size]
        buf = bytearray(65)
        pos = 1
        if channel >= 0:
            buf[pos] = 0xC0 | channel
            pos += 1
        buf[pos] = 0x80 | len(chunk)
        pos += 1
        buf[pos : pos + len(chunk)] = chunk
        reports.append(bytes(buf))
    return reports


class FakeRawmHandle:
    def __init__(self, receiver_reports: list[bytes], mouse_reports: list[bytes]) -> None:
        self._rx = list(receiver_reports)
        self._mouse = list(mouse_reports)
        self._queue: list[bytes] = []
        self.writes: list[bytes] = []

    def send_feature_report(self, data: bytes) -> int:
        return len(data)

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        return b""

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        # Check if host wrote to channel 0 (0xC0) or direct receiver
        if len(data) > 1 and (data[1] & 0xC0) == 0xC0:
            if self._mouse:
                self._queue.append(self._mouse.pop(0))
        else:
            if self._rx:
                self._queue.append(self._rx.pop(0))
        return len(data)

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        if self._queue:
            return self._queue.pop(0)
        return b""

    def close(self) -> None:
        pass


class FakeBackend:
    available = True
    error_message = None

    def __init__(self, devices: list[HidDeviceInfo], handles: dict[bytes | str, FakeRawmHandle]) -> None:
        self._devices = devices
        self._handles = handles

    def enumerate(self, vendor_id: int = 0, product_id: int = 0) -> list[HidDeviceInfo]:
        return [
            d
            for d in self._devices
            if (vendor_id == 0 or d.vendor_id == vendor_id) and (product_id == 0 or d.product_id == product_id)
        ]

    def open_path(self, path: bytes | str) -> FakeRawmHandle:
        return self._handles[path]


class TestRawmProtocol(unittest.TestCase):
    def test_packet_builders(self) -> None:
        q = build_query_event(1700000000)
        self.assertEqual(len(q), 13)
        self.assertEqual(q[:5], bytes([0x01, 0x0D, 0x03, 0x00, 0x00]))

        pkt_direct = build_rawm_packet(q)
        self.assertEqual(len(pkt_direct), 65)
        self.assertEqual(pkt_direct[0], 0x00)
        self.assertEqual(pkt_direct[1], 0x8D)

        pkt_ch0 = build_rawm_packet(build_ping_event(), channel=0)
        self.assertEqual(pkt_ch0[:7], bytes([0x00, 0xC0, 0x84, 0x0E, 0x04, 0x00, 0x00]))

    def test_stream_reassembles_chunked_json_and_notify(self) -> None:
        link = RawmLink()
        payload = json.dumps({"r": "1.2.0", "dn": "LEVIATHAN V4", "pi": 9034, "vi": 6421, "battery": 84, "chr": 0}).encode("utf-8")
        for rep in _encode_event_chunks(CMD_QUERY_RESULT, payload, channel=0, chunk_size=24):
            link.feed(rep)

        self.assertTrue(link.channel0.status.have_info)
        self.assertEqual(link.channel0.status.percent, 84)
        self.assertFalse(link.channel0.status.charging)

        # Follow-up CMD_NOTIFY battery update (79%, charging=1)
        for rep in _encode_event_chunks(CMD_NOTIFY, bytes([NOTIFY_BATTERY, 79, 1]), channel=0):
            link.feed(rep)
        self.assertEqual(link.channel0.status.percent, 79)
        self.assertTrue(link.channel0.status.charging)

    def test_provider_polls_leviathan_v4_behind_hs_receiver(self) -> None:
        rx_info = HidDeviceInfo(
            RAWM_VID, 0x2346, b"rawm-rx", interface_number=1, usage_page=RAWM_USAGE_PAGE, usage=RAWM_USAGE, product_string="RAWM HS Receiver"
        )
        rx_json = json.dumps({"r": "2.0.2", "dn": "RAWM HS Receiver", "pi": 9030, "vi": 6421}).encode("utf-8")
        mouse_json = json.dumps({"r": "1.2.0", "dn": "ES21 PRO", "pi": 9034, "vi": 6421, "battery": 68, "chr": 0}).encode("utf-8")

        handle = FakeRawmHandle(
            receiver_reports=_encode_event_chunks(CMD_QUERY_RESULT, rx_json, channel=-1),
            mouse_reports=_encode_event_chunks(CMD_QUERY_RESULT, mouse_json, channel=0, chunk_size=28),
        )
        backend = FakeBackend([rx_info], {b"rawm-rx": handle})
        provider = RawmMouseProvider()

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        r = readings[0]
        self.assertEqual(r.name, "RAWM ES21 PRO")
        self.assertEqual(r.brand, "RAWM")
        self.assertEqual(r.battery_percent, 68)
        self.assertEqual(r.connection, ConnectionMode.WIRELESS_24G)
        self.assertEqual(r.status, DeviceStatus.ONLINE)

    def test_provider_prefers_usb_cable_when_charging(self) -> None:
        rx_info = HidDeviceInfo(RAWM_VID, 0x2346, b"rawm-rx", interface_number=1, usage_page=RAWM_USAGE_PAGE, usage=RAWM_USAGE)
        cable_info = HidDeviceInfo(RAWM_VID, 0x234A, b"rawm-cable", interface_number=1, usage_page=RAWM_USAGE_PAGE, usage=RAWM_USAGE)
        rx_json = json.dumps({"dn": "RAWM HS Receiver", "pi": 9030}).encode("utf-8")
        mouse_rx_json = json.dumps({"dn": "LEVIATHAN V4", "pi": 0x234A, "battery": 52, "chr": 0}).encode("utf-8")
        mouse_cable_json = json.dumps({"dn": "LEVIATHAN V4", "pi": 0x234A, "battery": 52, "chr": 1}).encode("utf-8")

        h_rx = FakeRawmHandle(
            _encode_event_chunks(CMD_QUERY_RESULT, rx_json, channel=-1),
            _encode_event_chunks(CMD_QUERY_RESULT, mouse_rx_json, channel=0),
        )
        h_cable = FakeRawmHandle(
            _encode_event_chunks(CMD_QUERY_RESULT, mouse_cable_json, channel=-1),
            [],
        )
        backend = FakeBackend([rx_info, cable_info], {b"rawm-rx": h_rx, b"rawm-cable": h_cable})
        readings = RawmMouseProvider().poll(backend)

        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].name, "RAWM LEVIATHAN V4")
        self.assertEqual(readings[0].connection, ConnectionMode.USB_CABLE)
        self.assertEqual(readings[0].status, DeviceStatus.CHARGING)
        self.assertTrue(readings[0].charging)
        self.assertEqual(readings[0].battery_percent, 52)


if __name__ == "__main__":
    unittest.main()
