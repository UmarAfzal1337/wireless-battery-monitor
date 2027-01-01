"""Unit tests for EWEADN & BeiYing wireless peripheral battery protocols."""

from __future__ import annotations

import unittest

from battery_monitor.hid_backend import HidDeviceInfo
from battery_monitor.models import ConnectionMode, DeviceKind, DeviceStatus
from battery_monitor.protocols.attack_shark_x85 import AttackSharkX85Provider
from battery_monitor.protocols.eweadn import (
    BEIYING_CMD_BATTERY,
    BEIYING_CMD_LINK,
    BEIYING_USAGE,
    BEIYING_USAGE_PAGE,
    H2_WIRELESS_PID,
    H2_WIRELESS_VID,
    SONIX_FEFE_PID,
    SONIX_VID,
    X23_PRO_PID,
    X23_PRO_USAGE_PAGE,
    X23_PRO_VID,
    EweadnProvider,
    build_beiying_request,
    build_h2_device_info_request,
    build_smart875_info_request,
    build_x87_battery_request,
    parse_beiying_battery_reply,
    parse_beiying_link_reply,
    parse_h2_device_info_reply,
    parse_smart875_info_reply,
    parse_x23_pro_report,
    parse_x87_battery_reply,
)


class FakeHandle:
    def __init__(
        self,
        feature_replies: dict[tuple[int, int], bytes] | None = None,
        reads: list[bytes] | None = None,
        write_replies: list[bytes] | None = None,
    ) -> None:
        self._feature_replies = feature_replies or {}
        self._reads = list(reads or [])
        self._write_replies = list(write_replies or [])
        self._last_cmd: tuple[int, int] | None = None
        self.feature_writes: list[bytes] = []
        self.writes: list[bytes] = []

    def send_feature_report(self, data: bytes) -> int:
        self.feature_writes.append(data)
        if len(data) >= 7:
            self._last_cmd = (data[5], data[6])
        return len(data)

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        if self._last_cmd in self._feature_replies:
            return self._feature_replies[self._last_cmd]
        return b""

    def write(self, data: bytes) -> int:
        self.writes.append(data)
        if self._write_replies:
            self._reads.extend(self._write_replies)
            self._write_replies.clear()
        return len(data)

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        if self._reads:
            return self._reads.pop(0)
        return b""

    def close(self) -> None:
        pass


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


class TestEweadnProtocol(unittest.TestCase):
    def test_beiying_request_packets(self) -> None:
        bat = build_beiying_request(BEIYING_CMD_BATTERY[0], BEIYING_CMD_BATTERY[1], seq=0)
        self.assertEqual(len(bat), 64)
        self.assertEqual(bat[:7], bytes([0x03, 0x20, 0x50, 0x00, 0x00, 0x4F, 0x81]))

        link = build_beiying_request(BEIYING_CMD_LINK[0], BEIYING_CMD_LINK[1], seq=0)
        self.assertEqual(len(link), 64)
        self.assertEqual(link[:7], bytes([0x03, 0x97, 0x50, 0x00, 0x00, 0x47, 0x00]))

    def test_beiying_reply_parsing_and_validation(self) -> None:
        # 94%, not charging, seq=0
        rep = bytes([0x03, 0x50, 0x00, 0x0B, 0x00, 0x01, 0x5E]) + bytes(57)
        self.assertEqual(parse_beiying_battery_reply(rep, expected_seq=0), (94, False))

        # 94%, charging (0x5E | 0x80 = 0xDE)
        rep_chg = bytes([0x03, 0x50, 0x00, 0x0B, 0x00, 0x01, 0xDE]) + bytes(57)
        self.assertEqual(parse_beiying_battery_reply(rep_chg, expected_seq=0), (94, True))

        # Nonzero ack rejected
        rep_bad_ack = bytes([0x03, 0x50, 0x01, 0x0B, 0x00, 0x01, 0x5E]) + bytes(57)
        self.assertIsNone(parse_beiying_battery_reply(rep_bad_ack, expected_seq=0))

        # Sequence mismatch rejected
        self.assertIsNone(parse_beiying_battery_reply(rep, expected_seq=2))

        # Link reply
        link_ok = bytes([0x03, 0x50, 0x00, 0x01, 0x00, 0x01, 0x01]) + bytes(57)
        self.assertTrue(parse_beiying_link_reply(link_ok, expected_seq=0))

    def test_x23_pro_passive_report(self) -> None:
        frame = bytes([0x04, 0x01, 0x02, 0x02, 0x57]) + bytes(27)
        self.assertEqual(parse_x23_pro_report(frame), 87)

        # All-zero payload[1..3] rejected
        bad = bytes([0x04, 0x00, 0x00, 0x00, 0x57]) + bytes(27)
        self.assertIsNone(parse_x23_pro_report(bad))

    def test_h2_request_and_reply(self) -> None:
        req = build_h2_device_info_request()
        self.assertEqual(len(req), 33)
        self.assertEqual(req[0], 0x00)
        self.assertEqual(req[1], 0x30)
        self.assertEqual(req[32], 0x00)

        # Async status packet (r[0] == 209) must be skipped
        async_pkt = bytes([209] + [0] * 31)
        self.assertIsNone(parse_h2_device_info_reply(async_pkt))

        # Valid 32-byte reply
        valid = bytearray(32)
        valid[0] = 0x30
        valid[4:8] = b"H201"
        valid[10] = 2  # ic_type
        valid[11] = 8  # report_max
        valid[12] = 1  # charging
        valid[13] = 76  # battery 76%
        valid[14] = 1  # connect_status
        parsed = parse_h2_device_info_reply(bytes(valid))
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.percent, 76)
        self.assertTrue(parsed.charging)
        self.assertEqual(parsed.model_code, "H201")

    def test_smart875_and_x87_sonix(self) -> None:
        req875 = build_smart875_info_request()
        self.assertEqual(len(req875), 33)
        self.assertEqual(req875[:8], bytes([0x00, 0xAA, 0x10, 0x18, 0x00, 0x00, 0x00, 0x01]))

        req87 = build_x87_battery_request()
        self.assertEqual(len(req87), 33)
        self.assertEqual(req87[-1], 0x21)

        # Smart875 reply: 55 10 18 00 00 00 01 00 + body (mode=2, level=82, charging=0)
        reply = bytearray(32)
        reply[0:8] = bytes([0x55, 0x10, 0x18, 0x00, 0x00, 0x00, 0x01, 0x00])
        reply[8 + 16] = 2
        reply[8 + 17] = 82
        reply[8 + 18] = 0
        parsed = parse_smart875_info_reply(bytes(reply))
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.percent, 82)
        self.assertFalse(parsed.charging)
        self.assertEqual(parsed.mode, 2)

        # X87 reply
        x87_reply = bytes([0x00, 0x20, 0x01, 0x00, 65]) + bytes(28)
        self.assertEqual(parse_x87_battery_reply(x87_reply), 65)

    def test_provider_polls_s9_pro_x23_h2_and_smart875(self) -> None:
        s9_info = HidDeviceInfo(
            0x372E, 0x1026, b"s9-rx", interface_number=1, usage_page=BEIYING_USAGE_PAGE, usage=BEIYING_USAGE
        )
        s9_handle = FakeHandle(
            feature_replies={
                BEIYING_CMD_LINK: bytes([0x03, 0x50, 0x00, 0x01, 0x00, 0x01, 0x01]) + bytes(57),
                BEIYING_CMD_BATTERY: bytes([0x03, 0x50, 0x00, 0x0B, 0x00, 0x01, 0x5E]) + bytes(57),
            }
        )

        x23_info = HidDeviceInfo(
            X23_PRO_VID, X23_PRO_PID, b"x23-rx", interface_number=1, usage_page=X23_PRO_USAGE_PAGE, usage=0x0001
        )
        x23_handle = FakeHandle(reads=[bytes([0x04, 0x01, 0x02, 0x02, 0x57]) + bytes(27)])

        h2_info = HidDeviceInfo(H2_WIRELESS_VID, H2_WIRELESS_PID, b"h2-rx", interface_number=2, usage_page=0xFF00, usage=0x0001)
        h2_valid = bytearray(32)
        h2_valid[0] = 0x30
        h2_valid[4:8] = b"H201"
        h2_valid[10] = 2
        h2_valid[11] = 8
        h2_valid[12] = 0
        h2_valid[13] = 63
        h2_valid[14] = 1
        # Include stale report (drained before write) + async 209 before valid reply
        h2_handle = FakeHandle(
            reads=[bytes([0x99] * 32)],
            write_replies=[bytes([209] + [0] * 31), bytes(h2_valid)],
        )

        kb_info = HidDeviceInfo(
            SONIX_VID,
            SONIX_FEFE_PID,
            b"smart875-rx",
            interface_number=3,
            usage_page=0xFF60,
            usage=0x0061,
            product_string="EWEADN Smart875",
        )
        kb_reply = bytearray(32)
        kb_reply[0:8] = bytes([0x55, 0x10, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00])
        kb_reply[8 + 16] = 2
        kb_reply[8 + 17] = 91
        kb_reply[8 + 18] = 1
        kb_handle = FakeHandle(reads=[bytes(kb_reply)])

        backend = FakeBackend(
            [s9_info, x23_info, h2_info, kb_info],
            {
                b"s9-rx": s9_handle,
                b"x23-rx": x23_handle,
                b"h2-rx": h2_handle,
                b"smart875-rx": kb_handle,
            },
        )
        provider = EweadnProvider(sleep_fn=lambda _s: None)
        readings = provider.poll(backend)

        by_id = {r.device_id: r for r in readings}
        self.assertEqual(by_id["eweadn-s9-pro"].battery_percent, 94)
        self.assertEqual(by_id["eweadn-s9-pro"].brand, "EWEADN")
        self.assertEqual(by_id["eweadn-x23-pro"].battery_percent, 87)
        self.assertEqual(by_id["eweadn-h2"].battery_percent, 63)
        self.assertEqual(by_id["eweadn-smart875"].battery_percent, 91)
        self.assertEqual(by_id["eweadn-smart875"].status, DeviceStatus.CHARGING)
        self.assertEqual(by_id["eweadn-smart875"].kind, DeviceKind.KEYBOARD)
        self.assertEqual(by_id["eweadn-smart875"].connection, ConnectionMode.WIRELESS_24G)

        # Ensure AttackSharkX85Provider skips EWEADN-labeled 0C45:FEFE devices
        x85_readings = AttackSharkX85Provider().poll(FakeBackend([kb_info], {b"smart875-rx": FakeHandle()}))
        self.assertEqual(x85_readings, [])


if __name__ == "__main__":
    unittest.main()
