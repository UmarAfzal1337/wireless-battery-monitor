"""Unit tests for multi-brand wireless protocols (Logitech, Razer, Chinese OEM, Gaming, Controllers) and themes."""

from __future__ import annotations

import unittest

from battery_monitor.models import VALID_THEMES, AppConfig
from battery_monitor.protocols.chinese_oem import (
    build_by_kb_battery_request,
    build_compx_out_request,
    build_mchose_modern_request,
    parse_by_kb_battery_reply,
    parse_compx_out_power_reply,
    parse_mchose_modern_reply,
    parse_semico_reply,
    parse_xenta_frame,
)
from battery_monitor.protocols.controllers import parse_dualshock4_report, parse_dualsense_report
from battery_monitor.hid_backend import HidDeviceInfo
from battery_monitor.protocols.gaming_brands import (
    GamingBrandsProvider,
    parse_asus_rog_reply,
    parse_steelseries_aerox,
    parse_steelseries_headset_reply,
)
from battery_monitor.protocols.logitech import (
    parse_battery_status_1000,
    parse_battery_voltage_1001,
    parse_unified_battery_1004,
    voltage_mv_to_percent,
)
from battery_monitor.protocols.razer import build_razer_report, parse_razer_reply


class TestMultiBrandProtocols(unittest.TestCase):
    def test_logitech_hidpp_parsers(self) -> None:
        self.assertEqual(parse_unified_battery_1004(bytes([76, 0x04, 0x00, 0x00])), (76, False, False))
        self.assertEqual(parse_unified_battery_1004(bytes([88, 0x08, 0x01, 0x01])), (88, True, False))
        self.assertEqual(parse_battery_status_1000(bytes([55, 50, 0x00])), (55, False, False))
        self.assertEqual(parse_battery_status_1000(bytes([100, 0, 0x03])), (100, False, True))
        # 4067 mV -> 90%, not charging
        mv = 4067
        pct, chg, full = parse_battery_voltage_1001(bytes([(mv >> 8) & 0xFF, mv & 0xFF, 0x00]))
        self.assertEqual(pct, 90)
        self.assertFalse(chg)
        self.assertFalse(full)
        self.assertEqual(voltage_mv_to_percent(4200), 100)

    def test_razer_report_crc_and_reply(self) -> None:
        req = build_razer_report(tid=0x1F, cmd_class=0x07, cmd_id=0x80)
        self.assertEqual(len(req), 91)
        self.assertEqual(req[0], 0x00)
        self.assertEqual(req[2], 0x1F)
        # CRC is XOR of packet bytes 2..87 (req[3..89]): 0x02 ^ 0x07 ^ 0x80 = 0x85
        self.assertEqual(req[89], 0x02 ^ 0x07 ^ 0x80)

        reply = bytearray(91)
        reply[1] = 0x02  # ok
        reply[7] = 0x07
        reply[8] = 0x80
        reply[10] = 204  # ~80%
        self.assertEqual(parse_razer_reply(bytes(reply), 0x07, 0x80), ("ok", 204))

        reply[1] = 0x04  # timeout/asleep
        self.assertEqual(parse_razer_reply(bytes(reply), 0x07, 0x80), ("asleep", None))

    def test_chinese_oem_compx_xenta_bykb_semico_mchose(self) -> None:
        # CompX Output (VXE / ATK / LAMZU / Scyrox)
        req = build_compx_out_request(0x04)
        self.assertEqual(len(req), 17)
        self.assertEqual((sum(req[:16]) + req[16]) & 0xFF, 0x55)
        rep = bytearray(17)
        rep[0], rep[1], rep[6], rep[7] = 0x08, 0x04, 83, 1
        self.assertEqual(parse_compx_out_power_reply(bytes(rep)), (83, True))

        # CompX BY Keyboard (AULA F75 / MCHOSE / VGN)
        kb_req = build_by_kb_battery_request()
        self.assertEqual(kb_req[0], 0x13)
        self.assertEqual(kb_req[1], 0x4A)
        self.assertEqual(kb_req[19], 0x5E)
        kb_rep = bytearray(20)
        kb_rep[0], kb_rep[1], kb_rep[5], kb_rep[6] = 0x13, 0x4A, 67, 0x10
        self.assertEqual(parse_by_kb_battery_reply(bytes(kb_rep)), (67, True))

        # Xenta (Attack Shark X11 / X6 / V3 Pro)
        self.assertEqual(parse_xenta_frame(bytes([0x04, 0x55, 0x03, 0x01, 72])), ("Attack Shark", "Attack Shark X11", 72, False))
        self.assertEqual(parse_xenta_frame(bytes([0x04, 0x10, 0x03, 0x01, 7])), ("Attack Shark", "Attack Shark X6 / R1", 70, False))

        # Semico (Attack Shark X98 / AJAZZ AK820 Max Plus)
        self.assertEqual(parse_semico_reply(bytes([0x00, 0xAA, 0x55, 0xCC, 0x33, 0x0E, 92, 0x02])), (True, 92))
        self.assertEqual(parse_semico_reply(bytes([0x00, 0xAA, 0x55, 0xCC, 0x33, 0x0E, 0, 0x00])), (False, None))

        # MCHOSE modern
        m_req = build_mchose_modern_request()
        self.assertEqual(m_req[0], 0x4D)
        m_rep = bytearray(65)
        m_rep[0], m_rep[5] = 0x4D, 0x09
        m_rep[8 + 10], m_rep[8 + 11], m_rep[8 + 12] = 1, 0, 61
        self.assertEqual(parse_mchose_modern_reply(bytes(m_rep)), (True, 61, False))

    def test_gaming_brands_and_controllers(self) -> None:
        # SteelSeries Aerox Gen 1 & Gen 2
        self.assertEqual(parse_steelseries_aerox(bytes([0xD2, 16, 0x00]), gen2=False), (75, False, False))
        self.assertEqual(parse_steelseries_aerox(bytes([0xD2, 0x01, 64, 0x00]), gen2=True), (64, True, False))

        # ASUS ROG mouse & keyboard
        rog_m = bytearray(16)
        rog_m[1], rog_m[2], rog_m[5], rog_m[10] = 0x12, 0x07, 88, 1
        self.assertEqual(parse_asus_rog_reply(bytes(rog_m), is_keyboard=False), (88, True))

        # Sony DualSense USB
        ds = bytearray(64)
        ds[0] = 0x01
        ds[53] = 0x17  # charging (1), level 7 -> 80%
        self.assertEqual(parse_dualsense_report(bytes(ds)), (80, True, False))

        # Sony DualShock 4 USB
        ds4 = bytearray(64)
        ds4[0] = 0x01
        ds4[30] = 0x16  # cable=1, level=6 -> 60% charging
        self.assertEqual(parse_dualshock4_report(bytes(ds4)), (60, True, False))

    def test_theme_config_validation(self) -> None:
        self.assertGreaterEqual(len(VALID_THEMES), 10)
        self.assertEqual(AppConfig.from_dict({"theme": "sakura"}).theme, "sakura")
        self.assertEqual(AppConfig.from_dict({"theme": "rain"}).theme, "rain")
        self.assertEqual(AppConfig.from_dict({"theme": "cyberpunk"}).theme, "cyberpunk")
        self.assertEqual(AppConfig.from_dict({"theme": "nonexistent"}).theme, "obsidian")

    def test_steelseries_arctis_nova_5_2232(self) -> None:
        # Nova 5 0xB0 reply: [0]=0xB0, [1]=0x03 (online) / 0x02 (offline), [3]=percent, [4]=0x01 (charging) / 0x03 (battery)
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x03, 0x02, 84, 0x03]), is_nova5=True), (True, 84, False))
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x03, 0x02, 97, 0x01]), is_nova5=True), (True, 97, True))
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x02, 0x00, 0, 0x00]), is_nova5=True), (False, None, False))

        # Provider must prefer IF3 (0xFFC0:0x0001) even if IF5 (0xFF00:0x0001) is enumerated first
        class _FakeHandle:
            def __init__(self, reply: bytes) -> None:
                self._reply = reply
                self.writes: list[bytes] = []

            def write(self, data: bytes) -> int:
                self.writes.append(data)
                return len(data)

            def read(self, length: int, timeout_ms: int = 500) -> bytes:
                return self._reply

            def close(self) -> None:
                pass

        class _FakeBackend:
            available = True

            def __init__(self, devs, handles) -> None:
                self._devs = devs
                self._handles = handles

            def enumerate(self, vid: int = 0, pid: int = 0):
                return [d for d in self._devs if d.vendor_id == vid]

            def open_path(self, path):
                return self._handles[path]

        if4 = HidDeviceInfo(0x1038, 0x2232, b"if4", interface_number=4, usage_page=0x000C, usage=0x0001)
        if5 = HidDeviceInfo(0x1038, 0x2232, b"if5", interface_number=5, usage_page=0xFF00, usage=0x0001)
        if3 = HidDeviceInfo(0x1038, 0x2232, b"if3", interface_number=3, usage_page=0xFFC0, usage=0x0001)

        h_if5 = _FakeHandle(b"")
        h_if3 = _FakeHandle(bytes([0xB0, 0x03, 0x02, 73, 0x01]) + bytes(59))
        readings = GamingBrandsProvider().poll(_FakeBackend([if4, if5, if3], {b"if5": h_if5, b"if3": h_if3}))

        self.assertEqual(len(readings), 1)
        self.assertEqual(readings[0].name, "SteelSeries Arctis Nova 5")
        self.assertEqual(readings[0].battery_percent, 73)
        self.assertTrue(readings[0].charging)
        self.assertEqual(h_if3.writes[0][:2], bytes([0x00, 0xB0]))
        self.assertEqual(h_if5.writes, [])

        # Arctis Nova 7 (1038:22A1) direct percentage & charging (d[3]=0x01/0x02 charging, 0x00 offline)
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x00, 68, 0x03]), is_nova5=False, is_discrete=False), (True, 68, False))
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x00, 4, 0x01]), is_nova5=False, is_discrete=False), (True, 4, True))
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x00, 68, 0x00]), is_nova5=False, is_discrete=False), (False, None, False))
        # Discrete Nova 7 (0x2202) maps 0..4 -> 0..100
        self.assertEqual(parse_steelseries_headset_reply(bytes([0xB0, 0x00, 3, 0x03]), is_nova5=False, is_discrete=True), (True, 75, False))

        n7_if3 = HidDeviceInfo(0x1038, 0x22A1, b"n7-if3", interface_number=3, usage_page=0xFFC0, usage=0x0001)
        h_n7 = _FakeHandle(bytes([0xB0, 0x00, 81, 0x02]) + bytes(60))
        n7_readings = GamingBrandsProvider().poll(_FakeBackend([n7_if3], {b"n7-if3": h_n7}))
        self.assertEqual(len(n7_readings), 1)
        self.assertEqual(n7_readings[0].name, "SteelSeries Arctis Nova 7")
        self.assertEqual(n7_readings[0].battery_percent, 81)
        self.assertTrue(n7_readings[0].charging)


if __name__ == "__main__":
    unittest.main()
