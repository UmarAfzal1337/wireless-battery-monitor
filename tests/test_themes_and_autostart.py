"""Unit tests for SFW anime character themes, custom wallpaper API, and Windows auto-startup."""

from __future__ import annotations

import base64
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from battery_monitor.autostart import build_autostart_command
from battery_monitor.models import VALID_THEMES, AppConfig
from battery_monitor.monitor import BatteryMonitorService
from battery_monitor.server import LocalDashboardServer, _detect_image_mime


class TestThemesAndAutostart(unittest.TestCase):
    def test_character_themes_and_autostart_config(self) -> None:
        for theme in ("crimson-empress", "violet-tempest", "neon-netrunner"):
            self.assertIn(theme, VALID_THEMES)
            self.assertEqual(AppConfig.from_dict({"theme": theme}).theme, theme)
        self.assertTrue(AppConfig.from_dict({"start_with_windows": True}).start_with_windows)
        self.assertFalse(AppConfig.from_dict({}).start_with_windows)

    def test_autostart_command_builder(self) -> None:
        frozen_cmd = build_autostart_command(executable=r"C:\Apps\WirelessBatteryMonitor.exe", frozen=True)
        self.assertEqual(frozen_cmd, r'"C:\Apps\WirelessBatteryMonitor.exe" --no-open')

        py_cmd = build_autostart_command(executable=r"C:\Python312\python.exe", frozen=False)
        self.assertIn("-m battery_monitor --no-open", py_cmd)

    def test_theme_wallpapers_and_custom_wallpaper_api(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            svc = BatteryMonitorService(data_dir=Path(tmp), demo_mode=True)
            srv = LocalDashboardServer(svc, port=0)
            url = srv.start()
            try:
                # Bundled theme artwork is served cleanly
                with urllib.request.urlopen(f"{url}/themes/crimson-empress.jpg", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "image/jpeg")
                    data = resp.read()
                    self.assertEqual(_detect_image_mime(data), "image/jpeg")

                # Upload a tiny valid PNG as custom wallpaper
                tiny_png = (
                    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
                    b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
                )
                b64 = base64.b64encode(tiny_png).decode("ascii")
                req = urllib.request.Request(
                    f"{url}/api/wallpaper",
                    data=json.dumps({"data_url": f"data:image/png;base64,{b64}"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertTrue(json.loads(resp.read())["ok"])

                # Fetch it back
                with urllib.request.urlopen(f"{url}/api/wallpaper", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "image/png")
                    self.assertEqual(resp.read(), tiny_png)

                # Delete custom wallpaper
                del_req = urllib.request.Request(f"{url}/api/wallpaper", method="DELETE")
                with urllib.request.urlopen(del_req, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                self.assertFalse(svc.has_custom_wallpaper)
            finally:
                srv.stop()
                svc.stop()


if __name__ == "__main__":
    unittest.main()
