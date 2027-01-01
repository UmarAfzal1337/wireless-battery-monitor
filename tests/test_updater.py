"""Unit tests for GitHub update checker and safe zip updater."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from battery_monitor import __version__
from battery_monitor.updater import (
    COMMITS_API_URL,
    RAW_INIT_URL,
    check_for_updates,
    extract_version_from_init,
    extract_zip_safely,
    is_update_available,
    parse_version_tuple,
)


class TestUpdater(unittest.TestCase):
    def test_version_parsing_and_comparison(self) -> None:
        self.assertEqual(parse_version_tuple("1.3.0"), (1, 3, 0))
        self.assertTrue(is_update_available("1.3.0", "1.4.0", None, None))
        self.assertTrue(is_update_available("1.3.0", "1.3.1", None, None))
        self.assertFalse(is_update_available("1.3.0", "1.3.0", "abc1234", "abc123456789"))
        self.assertTrue(is_update_available("1.3.0", "1.3.0", "abc1234", "def999999999"))
        self.assertFalse(is_update_available("2.0.0", "1.9.9", "abc1234", "def9999"))

    def test_extract_version_from_init(self) -> None:
        self.assertEqual(extract_version_from_init('__version__ = "2.1.4"\n'), "2.1.4")
        self.assertIsNone(extract_version_from_init("print('hello')"))

    def test_check_for_updates_detects_newer_remote(self) -> None:
        def fake_fetch(url: str, _timeout: float) -> bytes:
            if url == COMMITS_API_URL:
                return json.dumps(
                    {
                        "sha": "deadbeef1234567890",
                        "commit": {
                            "message": "v9.9.9: Add awesome new brands\n\nDetails",
                            "committer": {"date": "2027-01-01T02:00:00Z"},
                        },
                    }
                ).encode("utf-8")
            if url == RAW_INIT_URL:
                return b'__version__ = "9.9.9"\n'
            raise AssertionError(f"Unexpected URL: {url}")

        with tempfile.TemporaryDirectory() as tmp:
            res = check_for_updates(repo_dir=Path(tmp), fetch_fn=fake_fetch)
            self.assertTrue(res["ok"])
            self.assertTrue(res["update_available"])
            self.assertEqual(res["current_version"], __version__)
            self.assertEqual(res["remote_version"], "9.9.9")
            self.assertEqual(res["remote_sha"], "deadbee")
            self.assertEqual(res["commit_message"], "v9.9.9: Add awesome new brands")

    def test_check_for_updates_handles_network_error(self) -> None:
        def failing_fetch(_url: str, _timeout: float) -> bytes:
            raise OSError("network offline")

        with tempfile.TemporaryDirectory() as tmp:
            res = check_for_updates(repo_dir=Path(tmp), fetch_fn=failing_fetch)
            self.assertFalse(res["ok"])
            self.assertFalse(res["update_available"])
            self.assertIn("Could not reach GitHub", res["error"])

    def test_check_exe_release_update_finds_asset(self) -> None:
        from battery_monitor.updater import LATEST_RELEASE_API_URL

        def fake_fetch(url: str, _timeout: float) -> bytes:
            self.assertEqual(url, LATEST_RELEASE_API_URL)
            return json.dumps(
                {
                    "tag_name": "v9.9.9",
                    "name": "Wireless Battery Monitor v9.9.9",
                    "html_url": "https://github.com/UmarAfzal1337/wireless-battery-monitor/releases/tag/v9.9.9",
                    "published_at": "2027-01-01T03:00:00Z",
                    "assets": [
                        {
                            "name": "WirelessBatteryMonitor.exe",
                            "browser_download_url": "https://github.com/UmarAfzal1337/wireless-battery-monitor/releases/download/v9.9.9/WirelessBatteryMonitor.exe",
                        }
                    ],
                }
            ).encode("utf-8")

        res = check_for_updates(fetch_fn=fake_fetch, frozen_override=True)
        self.assertTrue(res["ok"])
        self.assertTrue(res["update_available"])
        self.assertEqual(res["install_method"], "exe")
        self.assertEqual(res["remote_version"], "9.9.9")
        self.assertTrue(res["download_url"].endswith("WirelessBatteryMonitor.exe"))

    def test_extract_zip_safely_preserves_venv_and_blocks_traversal(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("wireless-battery-monitor-main/README.md", "updated readme")
            zf.writestr("wireless-battery-monitor-main/battery_monitor/__init__.py", '__version__ = "2.0.0"\n')
            zf.writestr("wireless-battery-monitor-main/.venv/should_skip.txt", "nope")
            zf.writestr("wireless-battery-monitor-main/../../evil.txt", "nope")

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            count = extract_zip_safely(buf.getvalue(), dest)
            self.assertEqual(count, 2)
            self.assertEqual((dest / "README.md").read_text(encoding="utf-8"), "updated readme")
            self.assertFalse((dest / ".venv" / "should_skip.txt").exists())
            self.assertFalse((dest.parent / "evil.txt").exists())


if __name__ == "__main__":
    unittest.main()
