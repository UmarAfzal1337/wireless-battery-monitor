"""Unit tests for Glorious Model D Wireless HID battery protocol."""

from __future__ import annotations

import unittest

from battery_monitor.hid_backend import HidDeviceInfo
from battery_monitor.models import ConnectionMode, DeviceStatus
from battery_monitor.protocols.glorious import (
    GLORIOUS_VID,
    GloriousMouseProvider,
    build_battery_request,
    parse_battery_reply,
)


class FakeHandle:
    def __init__(self, feature_replies: list[bytes]) -> None:
        self.sent_features: list[bytes] = []
        self._replies = list(feature_replies)
        self.closed = False

    def send_feature_report(self, data: bytes) -> int:
        self.sent_features.append(data)
        return len(data)

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        if self._replies:
            return self._replies.pop(0)
        return b"\x00" * length

    def write(self, data: bytes) -> int:
        return len(data)

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        return b""

    def close(self) -> None:
        self.closed = True


class FakeBackend:
    available = True
    error_message = None

    def __init__(self, devices: list[HidDeviceInfo], handles: dict[bytes | str, FakeHandle]) -> None:
        self._devices = devices
        self._handles = handles

    def enumerate(self, vendor_id: int = 0, product_id: int = 0) -> list[HidDeviceInfo]:
        return [
            d
            for d in self._devices
            if (vendor_id == 0 or d.vendor_id == vendor_id) and (product_id == 0 or d.product_id == product_id)
        ]

    def open_path(self, path: bytes | str) -> FakeHandle:
        return self._handles[path]


def _make_reply(status: int, charge: int, level: int, cmd: int = 0x83, length: int = 65) -> bytes:
    buf = bytearray(length)
    offset = 0 if length == 65 else -1
    if length == 65:
        buf[0] = 0x00
    buf[1 + offset] = status
    buf[3 + offset] = 0x02
    buf[4 + offset] = 0x02
    buf[5 + offset] = 0x00
    buf[6 + offset] = cmd
    buf[7 + offset] = charge
    buf[8 + offset] = level
    return bytes(buf)


class TestGloriousProtocol(unittest.TestCase):
    def test_build_battery_request_exact_bytes(self) -> None:
        req = build_battery_request()
        self.assertEqual(len(req), 65)
        self.assertEqual(req[:7], bytes([0x00, 0x00, 0x00, 0x02, 0x02, 0x00, 0x83]))
        self.assertTrue(all(b == 0 for b in req[7:]))

    def test_parse_wireless_online(self) -> None:
        parsed = parse_battery_reply(_make_reply(0xA1, 0x00, 82), wired=False)
        self.assertEqual(parsed.state, "data")
        self.assertEqual(parsed.percent, 82)
        self.assertFalse(parsed.charging)
        self.assertFalse(parsed.full)

    def test_parse_wired_charging_and_full(self) -> None:
        charging = parse_battery_reply(_make_reply(0xA1, 0x01, 55), wired=True)
        self.assertEqual(charging.state, "data")
        self.assertEqual(charging.percent, 55)
        self.assertTrue(charging.charging)
        self.assertFalse(charging.full)

        full = parse_battery_reply(_make_reply(0xA1, 0x02, 100), wired=True)
        self.assertEqual(full.state, "data")
        self.assertEqual(full.percent, 100)
        self.assertFalse(full.charging)
        self.assertTrue(full.full)

    def test_parse_64_byte_hidraw_reply(self) -> None:
        raw64 = _make_reply(0xA1, 0x00, 67, length=64)
        parsed = parse_battery_reply(raw64, wired=False)
        self.assertEqual(parsed.state, "data")
        self.assertEqual(parsed.percent, 67)

    def test_parse_asleep_waking_and_pending(self) -> None:
        self.assertEqual(parse_battery_reply(_make_reply(0xA4, 0x00, 0)).state, "asleep")
        self.assertEqual(parse_battery_reply(_make_reply(0x02, 0x00, 0)).state, "asleep")
        self.assertEqual(parse_battery_reply(_make_reply(0xA0, 0x00, 0)).state, "waking")
        self.assertEqual(parse_battery_reply(_make_reply(0xA1, 0x00, 0), wired=False).state, "pending")
        self.assertEqual(parse_battery_reply(_make_reply(0xA1, 0x00, 120), wired=False).state, "pending")
        self.assertEqual(parse_battery_reply(_make_reply(0xA1, 0x00, 50, cmd=0x01)).state, "pending")

    def test_provider_polls_model_d_wireless_dongle_with_retry(self) -> None:
        info = HidDeviceInfo(
            vendor_id=GLORIOUS_VID,
            product_id=0x2023,
            path=b"/dev/hidraw3",
            interface_number=2,
            usage_page=0xFF01,
            usage=0x0001,
            product_string="Glorious Model D Wireless",
        )
        # First reply pending, second reply online at 74%
        handle = FakeHandle([_make_reply(0xA2, 0x00, 0), _make_reply(0xA1, 0x00, 74)])
        backend = FakeBackend([info], {b"/dev/hidraw3": handle})
        provider = GloriousMouseProvider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        r = readings[0]
        self.assertEqual(r.name, "Glorious Model D Wireless")
        self.assertEqual(r.battery_percent, 74)
        self.assertEqual(r.connection, ConnectionMode.WIRELESS_24G)
        self.assertEqual(r.status, DeviceStatus.ONLINE)
        self.assertTrue(handle.closed)

    def test_provider_prefers_wired_when_both_plugged_in(self) -> None:
        dongle = HidDeviceInfo(GLORIOUS_VID, 0x2023, b"dongle", interface_number=2, usage_page=0xFF01)
        cable = HidDeviceInfo(GLORIOUS_VID, 0x2012, b"cable", interface_number=2, usage_page=0xFF01)
        h_dongle = FakeHandle([_make_reply(0xA4, 0x00, 0)])
        h_cable = FakeHandle([_make_reply(0xA1, 0x01, 63)])
        backend = FakeBackend([dongle, cable], {b"dongle": h_dongle, b"cable": h_cable})
        provider = GloriousMouseProvider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].connection, ConnectionMode.USB_CABLE)
        self.assertEqual(readings[0].status, DeviceStatus.CHARGING)
        self.assertEqual(readings[0].battery_percent, 63)
        self.assertTrue(readings[0].charging)


if __name__ == "__main__":
    unittest.main()
