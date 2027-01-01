"""Standalone desktop app window launcher.

On Windows, prefers our bundled native Win32 frameless WebView2 host (`wbm_window.exe`) so there is
ZERO traditional OS title bar — just native Windows 11 rounded corners, native drag/Aero Snap, and
our custom glass window controls integrated directly into the floating dock.

Falls back cleanly to Chromium/Edge `--app=` mode (with dark frame preference) on Linux/macOS or
if the WebView2 runtime is unavailable.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from .monitor import default_data_dir

_BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
_ASSETS_DIR = _BUNDLE_ROOT / "assets"

THEME_BG_COLORS: dict[str, str] = {
    "obsidian": "#090d16",
    "arctic": "#f8fafc",
    "rain": "#0b132b",
    "snowfall": "#0f1c30",
    "sunset": "#1f1135",
    "aurora": "#040d19",
    "sakura": "#1b1026",
    "cyberpunk": "#090414",
    "shonen": "#12090a",
    "meadow": "#bae6fd",
}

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


def _saved_theme_bg() -> tuple[str, bool]:
    """Read the user's saved theme so the window opens with the matching color and zero white flash."""
    theme = "obsidian"
    try:
        cfg_path = default_data_dir() / "config.json"
        if cfg_path.is_file():
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            t = str(data.get("theme") or "obsidian").strip().lower()
            if t in THEME_BG_COLORS:
                theme = t
    except Exception:
        pass
    is_light = theme in ("arctic", "meadow")
    return THEME_BG_COLORS[theme], is_light


def _stage_native_window_helper() -> tuple[Path | None, Path | None]:
    """Locate (and on Windows frozen builds, stage outside _MEIPASS) wbm_window.exe and app.ico."""
    src_exe = _ASSETS_DIR / "wbm_window.exe"
    if not src_exe.is_file():
        return None, None

    src_ico = _ASSETS_DIR / "app.ico"
    bin_dir = default_data_dir() / "bin"
    try:
        bin_dir.mkdir(parents=True, exist_ok=True)
        dst_exe = bin_dir / "wbm_window.exe"
        src_size = src_exe.stat().st_size
        if not dst_exe.is_file() or dst_exe.stat().st_size != src_size:
            try:
                shutil.copy2(src_exe, dst_exe)
            except OSError:
                # If already running & locked, launch the staged copy directly
                if not dst_exe.is_file():
                    dst_exe = src_exe
        dst_ico: Path | None = None
        if src_ico.is_file():
            dst_ico = bin_dir / "app.ico"
            if not dst_ico.is_file() or dst_ico.stat().st_size != src_ico.stat().st_size:
                try:
                    shutil.copy2(src_ico, dst_ico)
                except OSError:
                    dst_ico = src_ico
        return dst_exe, dst_ico
    except Exception:
        return src_exe, (src_ico if src_ico.is_file() else None)


def _open_native_frameless_window(url: str, width: int, height: int, bg_hex: str) -> bool:
    """Launch our native Win32 frameless WebView2 window host on Windows."""
    if platform.system() != "Windows":
        return False
    helper_exe, icon_path = _stage_native_window_helper()
    if not helper_exe:
        return False

    wv_data = default_data_dir() / "webview2_data"
    try:
        wv_data.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

    cmd = [
        str(helper_exe),
        "--url",
        url,
        "--width",
        str(width),
        "--height",
        str(height),
        "--data-dir",
        str(wv_data),
        "--bg",
        bg_hex,
    ]
    if icon_path and icon_path.is_file():
        cmd.extend(["--icon", str(icon_path)])

    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(helper_exe.parent),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        # Fast-fail check: if WebView2 Runtime is missing, wbm_window.exe exits with code 2 in <50ms
        time.sleep(0.12)
        rc = proc.poll()
        if rc is not None and rc != 0:
            return False
        return True
    except Exception:
        return False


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
    """Launch Wireless Battery Monitor in a modern frameless desktop app window."""
    bg_hex, is_light = _saved_theme_bg()

    # 1. Prefer native Win32 frameless WebView2 window on Windows (zero OS title bar)
    if _open_native_frameless_window(url, width=width, height=height, bg_hex=bg_hex):
        return True

    # 2. Fallback to standalone Chromium/Edge --app= window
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
    if not is_light:
        cmd.append("--force-dark-mode")

    kwargs: dict[str, object] = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if platform.system() == "Windows":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    else:
        kwargs["start_new_session"] = True

    try:
        subprocess.Popen(cmd, **kwargs)  # type: ignore[arg-type]
        return True
    except Exception:
        webbrowser.open(url)
        return False
