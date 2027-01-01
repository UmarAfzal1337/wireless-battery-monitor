"""Integration tests for BatteryMonitorService, alerts, history persistence, tray summary, and HTTP API."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.request
from pathlib import Path

from battery_monitor.hid_backend import HidDeviceInfo
from battery_monitor.models import AppConfig, ConnectionMode, DeviceKind, DeviceReading, DeviceStatus
from battery_monitor.monitor import BatteryMonitorService
from battery_monitor.protocols.attack_shark_x85 import RONGYUAN_USAGE, RONGYUAN_USAGE_PAGE, RONGYUAN_VID, X85_PRO_DONGLE_PID
from battery_monitor.protocols.glorious import GLORIOUS_VID
from battery_monitor.server import LocalDashboardServer
from battery_monitor.tray import summarize_for_tray


class DualHardwareHandle:
    def __init__(self, reply_fn) -> None:
        self._reply_fn = reply_fn

    def send_feature_report(self, data: bytes) -> int:
        return len(data)

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        return self._reply_fn()

    def write(self, data: bytes) -> int:
        return len(data)

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        return b""

    def close(self) -> None:
        pass


class DualHardwareBackend:
    available = True
    error_message = None

    def __init__(self, mouse_pct: int = 18, mouse_asleep: bool = False, kb_pct: int = 64) -> None:
        self.mouse_pct = mouse_pct
        self.mouse_asleep = mouse_asleep
        self.kb_pct = kb_pct
        self._devices = [
            HidDeviceInfo(GLORIOUS_VID, 0x2023, b"mouse", interface_number=2, usage_page=0xFF01, product_string="Glorious Model D Wireless"),
            HidDeviceInfo(RONGYUAN_VID, X85_PRO_DONGLE_PID, b"kb", interface_number=2, usage_page=RONGYUAN_USAGE_PAGE, usage=RONGYUAN_USAGE, product_string="2.4G Wireless Keyboard"),
        ]

    def enumerate(self, vendor_id: int = 0, product_id: int = 0) -> list[HidDeviceInfo]:
        return [
            d
            for d in self._devices
            if (vendor_id == 0 or d.vendor_id == vendor_id) and (product_id == 0 or d.product_id == product_id)
        ]

    def open_path(self, path: bytes | str) -> DualHardwareHandle:
        if path == b"mouse":
            def _mouse_reply() -> bytes:
                buf = bytearray(65)
                buf[1] = 0xA4 if self.mouse_asleep else 0xA1
                buf[3] = 0x02
                buf[4] = 0x02
                buf[6] = 0x83
                buf[8] = 0 if self.mouse_asleep else self.mouse_pct
                return bytes(buf)
            return DualHardwareHandle(_mouse_reply)

        def _kb_reply() -> bytes:
            buf = bytearray(65)
            buf[1] = 1
            buf[2] = self.kb_pct
            buf[4] = 0
            buf[5] = 1
            buf[6] = 1
            return bytes(buf)
        return DualHardwareHandle(_kb_reply)


class TestMonitorAndServer(unittest.TestCase):
    def test_dual_device_poll_alerts_and_last_known_memory(self) -> None:
        notifications: list[tuple[str, str, bool]] = []

        def fake_notify(title: str, msg: str, urgent: bool) -> bool:
            notifications.append((title, msg, urgent))
            return True

        with tempfile.TemporaryDirectory() as tmp:
            backend = DualHardwareBackend(mouse_pct=18, kb_pct=64)
            cfg = AppConfig(low_battery_threshold=20, critical_battery_threshold=10, enable_bluetooth=False)
            svc = BatteryMonitorService(backend=backend, data_dir=Path(tmp), notify_fn=fake_notify, config=cfg)

            readings = svc.poll_once()
            by_id = {r.device_id: r for r in readings}
            self.assertEqual(by_id["glorious-model-d-wireless"].battery_percent, 18)
            self.assertEqual(by_id["attack-shark-x85-pro"].battery_percent, 64)

            # Low-battery alert fired once for mouse (18% <= 20%)
            self.assertEqual(len(notifications), 1)
            self.assertIn("Glorious Model D Wireless", notifications[0][0])
            self.assertFalse(notifications[0][2])

            # Cooldown prevents duplicate alert on immediate second poll
            svc.poll_once()
            self.assertEqual(len(notifications), 1)

            # When mouse sleeps, last_known_percent stays 18
            backend.mouse_asleep = True
            readings2 = svc.poll_once()
            mouse2 = next(r for r in readings2 if r.device_id == "glorious-model-d-wireless")
            self.assertEqual(mouse2.status, DeviceStatus.ASLEEP)
            self.assertIsNone(mouse2.battery_percent)
            self.assertEqual(mouse2.last_known_percent, 18)

            # State persists on disk
            self.assertTrue((Path(tmp) / "state.json").exists())

    def test_tray_summary_picks_lowest_device(self) -> None:
        r1 = DeviceReading("m", "Glorious Model D Wireless", "Glorious", DeviceKind.MOUSE, ConnectionMode.WIRELESS_24G, DeviceStatus.ONLINE, battery_percent=22)
        r2 = DeviceReading("k", "Attack Shark X85 Pro", "Attack Shark", DeviceKind.KEYBOARD, ConnectionMode.WIRELESS_24G, DeviceStatus.ONLINE, battery_percent=78)
        lowest, charging, tooltip = summarize_for_tray([r1, r2])
        self.assertEqual(lowest, 22)
        self.assertFalse(charging)
        self.assertIn("Glorious Model D Wireless: 22%", tooltip)
        self.assertIn("Attack Shark X85 Pro: 78%", tooltip)

    def test_http_server_endpoints_and_demo_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            backend = DualHardwareBackend(mouse_pct=77, kb_pct=52)
            svc = BatteryMonitorService(backend=backend, data_dir=Path(tmp), demo_mode=False, config=AppConfig(enable_bluetooth=False))
            svc.poll_once()
            server = LocalDashboardServer(svc, port=0)
            url = server.start()
            try:
                # HTML dashboard
                with urllib.request.urlopen(f"{url}/") as resp:
                    html = resp.read().decode("utf-8")
                    self.assertEqual(resp.status, 200)
                    self.assertIn("Wireless Battery Monitor", html)

                # JSON status
                with urllib.request.urlopen(f"{url}/api/status") as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(len(data["devices"]), 2)

                # HID scanner
                with urllib.request.urlopen(f"{url}/api/scan") as resp:
                    scan = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(scan["available"])
                    self.assertEqual(scan["count"], 2)

                # Config update
                req = urllib.request.Request(
                    f"{url}/api/config",
                    data=json.dumps({"poll_interval_sec": 30, "low_battery_threshold": 25}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(res["ok"])
                    self.assertEqual(res["config"]["poll_interval_sec"], 30)
                    self.assertEqual(res["config"]["low_battery_threshold"], 25)
            finally:
                server.stop()
                svc.stop()


if __name__ == "__main__":
    unittest.main()
