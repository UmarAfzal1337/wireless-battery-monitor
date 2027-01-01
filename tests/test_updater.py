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

    def test_clean_restart_env_strips_pyinstaller_and_tk_vars(self) -> None:
        from battery_monitor.updater import clean_restart_env

        dirty = {
            "PATH": r"C:\Windows\System32",
            "_PYI_PARENT_PROCESS_LEVEL": "1",
            "_PYI_APPLICATION_HOME_DIR": r"C:\Temp\_MEI123",
            "_PYI_ARCHIVE_FILE": r"C:\App\WirelessBatteryMonitor.exe",
            "_MEIPASS2": r"C:\Temp\_MEI123",
            "TCL_LIBRARY": r"C:\Temp\_MEI123\tcl",
            "TK_LIBRARY": r"C:\Temp\_MEI123\tk",
            "PYTHONHOME": r"C:\Temp\_MEI123",
            "KEEP_ME": "yes",
        }
        cleaned = clean_restart_env(dirty)
        self.assertEqual(cleaned.get("KEEP_ME"), "yes")
        self.assertIn("PATH", cleaned)
        for bad in (
            "_PYI_PARENT_PROCESS_LEVEL",
            "_PYI_APPLICATION_HOME_DIR",
            "_PYI_ARCHIVE_FILE",
            "_MEIPASS2",
            "TCL_LIBRARY",
            "TK_LIBRARY",
            "PYTHONHOME",
        ):
            self.assertNotIn(bad, cleaned)

    def test_windows_ps_updater_script_handles_spaces_quotes_and_bootloader(self) -> None:
        from battery_monitor.updater import build_windows_ps_updater_script

        script = build_windows_ps_updater_script(
            current_exe=Path(r"C:\Users\O'Connor\Desktop\WirelessBatteryMonitor.exe"),
            staged_exe=Path(r"C:\Users\O'Connor\Desktop\WirelessBatteryMonitor.exe.new"),
            child_pid=4321,
            parent_pid=4300,
            log_file=Path(r"C:\Users\O'Connor\AppData\Local\WirelessBatteryMonitor\updater.log"),
        )
        # Single quotes inside paths must be PowerShell-escaped as ''
        self.assertIn("O''Connor", script)
        self.assertIn("$childPid  = 4321", script)
        self.assertIn("$parentPid = 4300", script)
        self.assertIn("Stop-Process -Id $childPid -Force", script)
        self.assertIn("Stop-Process -Id $parentPid -Force", script)
        self.assertIn("Move-Item -LiteralPath $stagedExe -Destination $targetExe -Force", script)
        self.assertIn("ArgumentList '--post-update'", script)
        self.assertIn("Remove-Item \"Env:$($_.Name)\"", script)

    def test_windows_bat_updater_script_retries_and_uses_post_update(self) -> None:
        from battery_monitor.updater import build_windows_bat_updater_script

        script = build_windows_bat_updater_script(
            current_exe=Path(r"C:\Apps\WirelessBatteryMonitor.exe"),
            staged_exe=Path(r"C:\Apps\WirelessBatteryMonitor.exe.new"),
            child_pid=2222,
            parent_pid=2200,
        )
        self.assertIn("taskkill /F /PID 2222", script)
        self.assertIn(":swaploop", script)
        self.assertIn("--post-update", script)

    def test_windows_creationflags_never_combines_detached_and_no_window(self) -> None:
        import subprocess
        from battery_monitor.updater import _windows_hidden_creationflags

        flags = _windows_hidden_creationflags()
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        if detached and no_window:
            self.assertFalse((flags & detached) and (flags & no_window))

    def test_monitor_snapshot_has_instance_id_and_stop_unblocks_sse(self) -> None:
        from battery_monitor.monitor import BatteryMonitorService

        with tempfile.TemporaryDirectory() as tmp:
            svc1 = BatteryMonitorService(data_dir=Path(tmp), demo_mode=True)
            svc2 = BatteryMonitorService(data_dir=Path(tmp), demo_mode=True)
            snap1 = svc1.get_snapshot()
            snap2 = svc2.get_snapshot()
            self.assertTrue(snap1.get("instance_id"))
            self.assertNotEqual(snap1["instance_id"], snap2["instance_id"])

            q = svc1.subscribe()
            svc1.stop()
            self.assertIsNone(q.get(timeout=1.0))


if __name__ == "__main__":
    unittest.main()
