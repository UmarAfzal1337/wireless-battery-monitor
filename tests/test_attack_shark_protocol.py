"""Unit tests for Attack Shark X85 Pro (Rongyuan 2.4GHz/USB-C & SONiX 2.4GHz) protocols."""

from __future__ import annotations

import unittest

from battery_monitor.hid_backend import HidDeviceInfo
from battery_monitor.models import ConnectionMode, DeviceStatus
from battery_monitor.protocols.attack_shark_x85 import (
    RONGYUAN_USAGE,
    RONGYUAN_USAGE_PAGE,
    RONGYUAN_VID,
    X85_PRO_CABLE_PID,
    X85_PRO_DONGLE_PID,
    AttackSharkX85Provider,
    build_rongyuan_status_request,
    build_sonix_battery_request,
    build_sonix_info_request,
    parse_rongyuan_status_reply,
    parse_sonix_battery_reply,
    parse_sonix_info_reply,
)


class FakeHandle:
    def __init__(self, feature_replies: list[bytes] | None = None, input_replies: list[bytes] | None = None) -> None:
        self.sent_features: list[bytes] = []
        self.written: list[bytes] = []
        self._feature_replies = list(feature_replies or [])
        self._input_replies = list(input_replies or [])
        self.closed = False

    def send_feature_report(self, data: bytes) -> int:
        self.sent_features.append(data)
        return len(data)

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        if self._feature_replies:
            return self._feature_replies.pop(0)
        return b"\x00" * length

    def write(self, data: bytes) -> int:
        self.written.append(data)
        return len(data)

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        if self._input_replies:
            return self._input_replies.pop(0)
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


def _make_rongyuan_reply(
    kb_batt: int,
    kb_offline: int = 0,
    mouse_batt: int = 0,
    mouse_offline: int = 1,
    can_read: int = 1,
    can_send: int = 1,
    length: int = 65,
) -> bytes:
    buf = bytearray(length)
    if length == 65:
        buf[0] = 0x00
        buf[1] = can_read
        buf[2] = kb_batt
        buf[3] = mouse_batt
        buf[4] = kb_offline
        buf[5] = mouse_offline
        buf[6] = can_send
    else:
        buf[0] = can_read
        buf[1] = kb_batt
        buf[2] = mouse_batt
        buf[3] = kb_offline
        buf[4] = mouse_offline
        buf[5] = can_send
    return bytes(buf)


class TestAttackSharkX85Protocol(unittest.TestCase):
    def test_rongyuan_request_format(self) -> None:
        req = build_rongyuan_status_request()
        self.assertEqual(len(req), 65)
        self.assertEqual(req[0], 0x00)
        self.assertEqual(req[1], 0xF7)
        self.assertEqual(req[8], 0x08)  # Bit7 checksum: 255 - 0xF7 = 0x08
        self.assertTrue(all(b == 0 for b in req[2:8]))
        self.assertTrue(all(b == 0 for b in req[9:]))

        req_plain = build_rongyuan_status_request(bit7_checksum=False)
        self.assertEqual(req_plain[8], 0x00)

    def test_rongyuan_parse_online_asleep_and_empty(self) -> None:
        online = parse_rongyuan_status_reply(_make_rongyuan_reply(kb_batt=88, kb_offline=0))
        self.assertTrue(online.valid)
        self.assertTrue(online.kb_online)
        self.assertEqual(online.kb_percent, 88)

        # 64-byte hidraw reply normalization
        online64 = parse_rongyuan_status_reply(_make_rongyuan_reply(kb_batt=64, kb_offline=0, length=64))
        self.assertTrue(online64.valid)
        self.assertEqual(online64.kb_percent, 64)

        asleep = parse_rongyuan_status_reply(_make_rongyuan_reply(kb_batt=0, kb_offline=1))
        self.assertTrue(asleep.valid)
        self.assertFalse(asleep.kb_online)
        self.assertIsNone(asleep.kb_percent)

        zeros = parse_rongyuan_status_reply(b"\x00" * 65)
        self.assertFalse(zeros.valid)

    def test_provider_rongyuan_4011_dongle_online(self) -> None:
        dongle = HidDeviceInfo(
            vendor_id=RONGYUAN_VID,
            product_id=0x4011,
            path=b"x85-4011-dongle",
            interface_number=2,
            usage_page=RONGYUAN_USAGE_PAGE,
            usage=RONGYUAN_USAGE,
            manufacturer_string="ROYUAN",
            product_string="2.4G Wireless Keyboard",
        )
        handle = FakeHandle(feature_replies=[_make_rongyuan_reply(kb_batt=85, kb_offline=0)])
        backend = FakeBackend([dongle], {b"x85-4011-dongle": handle})
        provider = AttackSharkX85Provider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        r = readings[0]
        self.assertEqual(r.name, "Attack Shark X85 Pro")
        self.assertEqual(r.vid, "3151")
        self.assertEqual(r.pid, "4011")
        self.assertEqual(r.battery_percent, 85)
        self.assertEqual(r.connection, ConnectionMode.WIRELESS_24G)
        self.assertEqual(r.status, DeviceStatus.ONLINE)
        self.assertEqual(handle.sent_features[0][8], 0x08)

    def test_provider_rongyuan_24g_online(self) -> None:
        dongle = HidDeviceInfo(
            vendor_id=RONGYUAN_VID,
            product_id=X85_PRO_DONGLE_PID,
            path=b"x85-dongle",
            interface_number=2,
            usage_page=RONGYUAN_USAGE_PAGE,
            usage=RONGYUAN_USAGE,
            product_string="2.4G Wireless Keyboard",
        )
        # First reply zeros (not ready), second reply valid 71%
        handle = FakeHandle(feature_replies=[b"\x00" * 65, _make_rongyuan_reply(kb_batt=71, kb_offline=0)])
        backend = FakeBackend([dongle], {b"x85-dongle": handle})
        provider = AttackSharkX85Provider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        r = readings[0]
        self.assertEqual(r.name, "Attack Shark X85 Pro")
        self.assertEqual(r.battery_percent, 71)
        self.assertEqual(r.connection, ConnectionMode.WIRELESS_24G)
        self.assertEqual(r.status, DeviceStatus.ONLINE)

    def test_provider_rongyuan_cable_and_dongle_merge(self) -> None:
        dongle = HidDeviceInfo(
            RONGYUAN_VID, X85_PRO_DONGLE_PID, b"x85-dongle", interface_number=2, usage_page=RONGYUAN_USAGE_PAGE, usage=RONGYUAN_USAGE
        )
        cable = HidDeviceInfo(
            RONGYUAN_VID, X85_PRO_CABLE_PID, b"x85-cable", interface_number=2, usage_page=RONGYUAN_USAGE_PAGE, usage=RONGYUAN_USAGE
        )
        # Dongle reports offline while cable is plugged in -> merges to single USB-C Charging card
        handle = FakeHandle(feature_replies=[_make_rongyuan_reply(kb_batt=0, kb_offline=1)])
        backend = FakeBackend([dongle, cable], {b"x85-dongle": handle})
        provider = AttackSharkX85Provider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].connection, ConnectionMode.USB_CABLE)
        self.assertEqual(readings[0].status, DeviceStatus.CHARGING)
        self.assertTrue(readings[0].charging)

    def test_provider_rongyuan_4011_and_4015_cable_merge(self) -> None:
        dongle = HidDeviceInfo(
            RONGYUAN_VID, 0x4011, b"x85-4011", interface_number=2, usage_page=RONGYUAN_USAGE_PAGE, usage=RONGYUAN_USAGE, product_string="2.4G Wireless Keyboard"
        )
        cable = HidDeviceInfo(
            RONGYUAN_VID, 0x4015, b"x85-4015", interface_number=2, usage_page=RONGYUAN_USAGE_PAGE, usage=RONGYUAN_USAGE, product_string="Gaming Keyboard"
        )
        # Even if dongle returns empty/error while keyboard is on USB-C 3151:4015, USB-C Charging card is shown
        handle = FakeHandle(feature_replies=[b"\x00" * 65, b"\x00" * 65, b"\x00" * 65])
        backend = FakeBackend([dongle, cable], {b"x85-4011": handle})
        provider = AttackSharkX85Provider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].name, "Attack Shark X85 Pro")
        self.assertEqual(readings[0].connection, ConnectionMode.USB_CABLE)
        self.assertEqual(readings[0].status, DeviceStatus.CHARGING)
        self.assertEqual(readings[0].pid, "4015")
        self.assertTrue(readings[0].charging)

    def test_sonix_requests_and_parsers(self) -> None:
        req0 = build_sonix_battery_request()
        self.assertEqual(len(req0), 33)
        self.assertEqual(req0[:3], bytes([0x00, 0x20, 0x01]))
        self.assertEqual(req0[-1], 0x21)

        rep0 = bytearray(33)
        rep0[1:5] = bytes([0x20, 0x01, 0x00, 73])
        self.assertEqual(parse_sonix_battery_reply(bytes(rep0)), 73)

        rep0_off = bytearray(33)
        rep0_off[1:5] = bytes([0x20, 0x01, 0x00, 0])
        self.assertIsNone(parse_sonix_battery_reply(bytes(rep0_off)))

        req1 = build_sonix_info_request()
        self.assertEqual(req1[:4], bytes([0x00, 0xAA, 0x10, 0x18]))

        rep1 = bytearray(33)
        rep1[1:3] = bytes([0x55, 0x10])
        rep1[26] = 48
        self.assertEqual(parse_sonix_info_reply(bytes(rep1)), 48)

    def test_provider_sonix_dongle_polling(self) -> None:
        dongle = HidDeviceInfo(0x0C45, 0xFEFE, b"sonix-x85", interface_number=3, usage_page=0xFF60, usage=0x0061, product_string="2.4G Dongle")
        rep = bytearray(33)
        rep[1:5] = bytes([0x20, 0x01, 0x00, 91])
        handle = FakeHandle(input_replies=[bytes(rep)])
        backend = FakeBackend([dongle], {b"sonix-x85": handle})
        provider = AttackSharkX85Provider(sleep_fn=lambda _: None)

        readings = provider.poll(backend)
        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].battery_percent, 91)
        self.assertEqual(readings[0].status, DeviceStatus.ONLINE)


if __name__ == "__main__":
    unittest.main()
