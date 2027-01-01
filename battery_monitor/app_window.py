"""Standalone desktop app window launcher (opens as a dedicated app window, NOT a browser tab).

Uses the OS-native Chromium/Edge `--app=` single-window mode with an isolated app profile so:
- Zero browser tabs, zero address bar, zero bookmarks bar
- Dedicated app window with custom Wireless Battery Monitor title and battery icon
- Full 60 FPS GPU-accelerated rendering for animated Weather & Anime themes
- Zero fragile .NET / WebView2 DLL issues inside PyInstaller single-file .exe builds
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import webbrowser
from pathlib import Path

from .monitor import default_data_dir

_WINDOWS_CANDIDATES: tuple[str, ...] = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
)

_MACOS_CANDIDATES: tuple[str, ...] = (
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
)

_LINUX_COMMANDS: tuple[str, ...] = (
    "microsoft-edge",
    "microsoft-edge-stable",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "brave-browser",
)


def find_app_runtime() -> str | None:
    """Locate an OS-native Chromium/Edge binary capable of standalone `--app=` desktop windows."""
    system = platform.system()
    if system == "Windows":
        local_app = os.environ.get("LOCALAPPDATA", "")
        dynamic = [
            os.path.join(local_app, r"Microsoft\Edge\Application\msedge.exe"),
            os.path.join(local_app, r"Google\Chrome\Application\chrome.exe"),
            os.path.join(local_app, r"BraveSoftware\Brave-Browser\Application\brave.exe"),
        ]
        for path in (*_WINDOWS_CANDIDATES, *dynamic):
            if path and Path(path).is_file():
                return path
        for cmd in ("msedge", "chrome", "brave"):
            found = shutil.which(cmd)
            if found:
                return found
        return None

    if system == "Darwin":
        for path in _MACOS_CANDIDATES:
            if Path(path).is_file():
                return path
        return None

    for cmd in _LINUX_COMMANDS:
        found = shutil.which(cmd)
        if found:
            return found
    return None


def open_app_window(url: str, width: int = 1120, height: int = 760) -> bool:
    """Launch Wireless Battery Monitor in a clean standalone desktop app window."""
    runtime = find_app_runtime()
    if not runtime:
        webbrowser.open(url)
        return False

    profile_dir = default_data_dir() / "app_window_profile"
    try:
        profile_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

    cmd = [
        runtime,
        f"--app={url}",
        f"--user-data-dir={profile_dir}",
        f"--window-size={width},{height}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-extensions",
        "--disable-features=Translate",
    ]
    kwargs: dict[str, object] = {
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
    }
    if platform.system() == "Windows":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
    else:
        kwargs["start_new_session"] = True

    try:
        subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]
        return True
    except Exception:
        webbrowser.open(url)
        return False
