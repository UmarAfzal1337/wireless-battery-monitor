"""Per-user Windows auto-startup management via HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run.

Requires no administrator / UAC permissions. Launches the app with `--no-open`
so it starts quietly in the system tray and taskbar widget at Windows sign-in.
"""

from __future__ import annotations

import platform
import sys
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "WirelessBatteryMonitor"


def build_autostart_command(
    executable: str | None = None,
    frozen: bool | None = None,
) -> str:
    """Build the command line registered in Windows Run key."""
    exe = executable or sys.executable
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    if is_frozen:
        return f'"{exe}" --no-open'

    exe_path = Path(exe)
    pythonw = exe_path.with_name("pythonw.exe")
    launcher = str(pythonw) if pythonw.exists() else exe
    return f'"{launcher}" -m battery_monitor --no-open'


def is_autostart_supported() -> bool:
    return platform.system() == "Windows"


def get_autostart_enabled() -> bool:
    """Return True if the Windows per-user Run entry currently exists."""
    if not is_autostart_supported():
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except Exception:
        return False


def set_autostart_enabled(enabled: bool) -> tuple[bool, str]:
    """Enable or disable Windows auto-startup under HKCU (no admin required)."""
    if not is_autostart_supported():
        return False, "Auto-startup is only available on Windows"
    try:
        import winreg

        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_READ,
        ) as key:
            if enabled:
                cmd = build_autostart_command()
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "Auto-startup enabled"
            try:
                winreg.DeleteValue(key, RUN_VALUE_NAME)
            except FileNotFoundError:
                pass
            return True, "Auto-startup disabled"
    except Exception as exc:
        return False, f"Could not update Windows startup entry: {exc}"


def sync_autostart_path() -> None:
    """If auto-startup is enabled, refresh its registered path (e.g. if the EXE moved)."""
    if is_autostart_supported() and get_autostart_enabled():
        set_autostart_enabled(True)
