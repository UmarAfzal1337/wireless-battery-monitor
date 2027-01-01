"""Native Windows 10/11 Taskbar Battery Text widget (styled like the Windows clock & date).

Renders compact, crisp text directly beside the system tray / clock on the Windows taskbar:
- Transparent background matching Windows dark/light taskbar automatically
- Stacked 2-line style (like Time + Date) or single-line inline style
- Click to open the dashboard, drag horizontally to reposition along the taskbar, right-click for menu
- Never steals keyboard focus (WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW)
- Automatically hides while fullscreen games or videos are active
"""

from __future__ import annotations

import os
import platform
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .app_window import open_app_window
from .models import DeviceKind, DeviceReading, DeviceStatus
from .monitor import BatteryMonitorService

DEFAULT_DARK_TASKBAR_BG = "#1F1F1F"
DEFAULT_LIGHT_TASKBAR_BG = "#F3F3F3"


def _log_taskbar_error(msg: str) -> None:
    try:
        if platform.system() == "Windows":
            base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
            log_path = base / "WirelessBatteryMonitor" / "taskbar.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


@dataclass(frozen=True)
class TaskbarSegment:
    label: str
    value: str
    color: str
    is_dim: bool = False


def short_device_label(reading: DeviceReading, all_readings: list[DeviceReading]) -> str:
    """Return a compact, readable taskbar label like 'Mouse', 'KB', or short model name."""
    same_kind = [r for r in all_readings if r.kind == reading.kind]
    if len(same_kind) == 1:
        if reading.kind == DeviceKind.MOUSE:
            return "Mouse"
        if reading.kind == DeviceKind.KEYBOARD:
            return "KB"
        if reading.kind == DeviceKind.HEADSET:
            return "Headset"
        if reading.kind == DeviceKind.CONTROLLER:
            return "Pad"

    # Disambiguate when multiple devices share the same kind
    name = reading.name.strip()
    for prefix in ("Glorious ", "Attack Shark ", "RAWM ", "EWEADN ", "Logitech ", "Razer ", "Corsair ", "SteelSeries ", "HyperX "):
        if name.lower().startswith(prefix.lower()):
            name = name[len(prefix) :].strip()
            break
    words = name.split()
    return " ".join(words[:2])[:10] if words else "Dev"


def pick_segment_color(
    reading: DeviceReading,
    color_mode: str = "colored",
    light_taskbar: bool = False,
) -> str:
    """Pick a crisp, readable text color for the taskbar."""
    default_fg = "#0F172A" if light_taskbar else "#F8FAFC"
    dim_fg = "#475569" if light_taskbar else "#94A3B8"

    if reading.status in (DeviceStatus.ASLEEP, DeviceStatus.OFFLINE):
        return dim_fg
    if color_mode == "monochrome":
        return default_fg

    if reading.charging or reading.status == DeviceStatus.CHARGING:
        return "#0284C7" if light_taskbar else "#38BDF8"
    if reading.status == DeviceStatus.ERROR:
        return "#DC2626" if light_taskbar else "#F87171"

    pct = reading.battery_percent
    if pct is None:
        return dim_fg
    if pct <= 15:
        return "#DC2626" if light_taskbar else "#F87171"
    if pct <= 35:
        return "#D97706" if light_taskbar else "#FBBF24"
    return "#16A34A" if light_taskbar else "#4ADE80"


def format_taskbar_segments(
    readings: list[DeviceReading],
    color_mode: str = "colored",
    light_taskbar: bool = False,
) -> list[TaskbarSegment]:
    """Build concise text segments (e.g. 'Mouse 74%', 'KB 85%', 'KB ⚡ USB') for taskbar display."""
    if not readings:
        dim = "#475569" if light_taskbar else "#94A3B8"
        return [TaskbarSegment(label="Battery", value="--", color=dim, is_dim=True)]

    segments: list[TaskbarSegment] = []
    for r in readings:
        label = short_device_label(r, readings)
        color = pick_segment_color(r, color_mode=color_mode, light_taskbar=light_taskbar)
        is_dim = r.status in (DeviceStatus.ASLEEP, DeviceStatus.OFFLINE)

        if r.battery_percent is not None:
            if r.charging or r.status == DeviceStatus.CHARGING:
                val = f"⚡{r.battery_percent}%"
            else:
                val = f"{r.battery_percent}%"
        elif r.charging or r.status == DeviceStatus.CHARGING:
            val = "⚡USB"
        elif r.last_known_percent is not None:
            val = f"~{r.last_known_percent}%"
        elif r.status == DeviceStatus.ASLEEP:
            val = "zzz"
        else:
            val = "--"

        segments.append(TaskbarSegment(label=label, value=val, color=color, is_dim=is_dim))
    return segments


def format_taskbar_rows(
    readings: list[DeviceReading],
    layout: str = "stacked",
    color_mode: str = "colored",
    light_taskbar: bool = False,
) -> list[list[TaskbarSegment]]:
    """Arrange segments into 1 row (inline) or 2 stacked rows (like Windows Time + Date)."""
    segments = format_taskbar_segments(readings, color_mode=color_mode, light_taskbar=light_taskbar)
    if layout == "inline" or len(segments) <= 1:
        return [segments]

    # Stacked (2-row) layout: 2 devices -> 1 per row (exact clock/date footprint);
    # 3+ devices -> split evenly across 2 compact rows.
    mid = (len(segments) + 1) // 2
    return [segments[:mid], segments[mid:]]


def compute_taskbar_position(
    taskbar_rect: tuple[int, int, int, int],
    tray_rect: tuple[int, int, int, int] | None,
    widget_width: int,
    widget_height: int,
    x_offset: int = 0,
    margin_px: int = 10,
) -> tuple[int, int]:
    """Compute (x, y) to anchor the widget beside the Windows system tray clock."""
    tb_left, tb_top, tb_right, tb_bottom = taskbar_rect
    tb_height = max(1, tb_bottom - tb_top)

    if tray_rect is not None and tray_rect[0] > tb_left:
        base_x = tray_rect[0] - widget_width - margin_px
    else:
        base_x = tb_right - widget_width - 140

    x = base_x + x_offset
    # Keep inside the taskbar bounds
    x = max(tb_left + 8, min(tb_right - widget_width - 8, x))
    y = tb_top + max(0, (tb_height - widget_height) // 2)
    return (int(x), int(y))


def is_rect_fullscreen(
    fg_rect: tuple[int, int, int, int],
    monitor_rect: tuple[int, int, int, int],
    tolerance_px: int = 4,
) -> bool:
    """Return True if a foreground window covers the entire monitor (e.g. fullscreen game/video)."""
    fl, ft, fr, fb = fg_rect
    ml, mt, mr, mb = monitor_rect
    return (
        fl <= ml + tolerance_px
        and ft <= mt + tolerance_px
        and fr >= mr - tolerance_px
        and fb >= mb - tolerance_px
    )


def is_taskbar_hidden(
    taskbar_rect: tuple[int, int, int, int],
    monitor_rect: tuple[int, int, int, int],
    min_visible_px: int = 12,
) -> bool:
    """Return True when the Windows taskbar is auto-hidden off the monitor edge."""
    tl, tt, tr, tb = taskbar_rect
    ml, mt, mr, mb = monitor_rect
    inter_w = min(tr, mr) - max(tl, ml)
    inter_h = min(tb, mb) - max(tt, mt)
    return inter_w < min_visible_px or inter_h < min_visible_px


def colorref_to_hex(colorref: int) -> str | None:
    """Convert a Win32 COLORREF (0x00BBGGRR) to '#RRGGBB', or None if CLR_INVALID."""
    if colorref < 0 or colorref == 0xFFFFFFFF:
        return None
    r = colorref & 0xFF
    g = (colorref >> 8) & 0xFF
    b = (colorref >> 16) & 0xFF
    return f"#{r:02X}{g:02X}{b:02X}"


def is_light_hex_color(hex_color: str) -> bool:
    """Return True if the given '#RRGGBB' surface color is visually light."""
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        return False
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return luminance >= 145.0


def adjust_hover_color(hex_color: str, light_bg: bool) -> str:
    """Return a subtle native Windows-style hover surface shade for the taskbar widget."""
    clean = hex_color.lstrip("#")
    if len(clean) != 6:
        return "#E2E8F0" if light_bg else "#2D2D2D"
    r = int(clean[0:2], 16)
    g = int(clean[2:4], 16)
    b = int(clean[4:6], 16)
    delta = -14 if light_bg else 18
    r = max(0, min(255, r + delta))
    g = max(0, min(255, g + delta))
    b = max(0, min(255, b + delta))
    return f"#{r:02X}{g:02X}{b:02X}"


def _is_windows_light_taskbar() -> bool:
    if platform.system() != "Windows":
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
            return int(val) == 1
    except Exception:
        return False


class _Win32TaskbarHelper:
    """64-bit safe Win32 API wrapper via ctypes for Windows 10/11 taskbar integration."""

    GWL_EXSTYLE = -20
    GA_ROOT = 2

    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_TOPMOST = 0x00000008
    WS_EX_NOACTIVATE = 0x08000000

    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_FRAMECHANGED = 0x0020
    SWP_SHOWWINDOW = 0x0040

    MONITOR_DEFAULTTONEAREST = 2

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.wintypes = wintypes
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

        class RECT(ctypes.Structure):
            _fields_ = [
                ("left", wintypes.LONG),
                ("top", wintypes.LONG),
                ("right", wintypes.LONG),
                ("bottom", wintypes.LONG),
            ]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", RECT),
                ("rcWork", RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        self.RECT = RECT
        self.MONITORINFO = MONITORINFO
        self.HWND_TOPMOST = wintypes.HWND(-1)

        # Declare explicit 64-bit safe signatures so HWND/HMONITOR pointers are never truncated to 32-bit int
        self.user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.user32.GetAncestor.restype = wintypes.HWND

        self._get_window_long = getattr(self.user32, "GetWindowLongPtrW", self.user32.GetWindowLongW)
        self._get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
        self._get_window_long.restype = ctypes.c_ssize_t

        self._set_window_long = getattr(self.user32, "SetWindowLongPtrW", self.user32.SetWindowLongW)
        self._set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        self._set_window_long.restype = ctypes.c_ssize_t

        self.user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        self.user32.SetWindowPos.restype = wintypes.BOOL

        self.user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        self.user32.FindWindowW.restype = wintypes.HWND

        self.user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
        self.user32.FindWindowExW.restype = wintypes.HWND

        self.user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
        self.user32.GetWindowRect.restype = wintypes.BOOL

        self.user32.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user32.IsWindowVisible.restype = wintypes.BOOL

        self.user32.IsIconic.argtypes = [wintypes.HWND]
        self.user32.IsIconic.restype = wintypes.BOOL

        self.user32.GetForegroundWindow.argtypes = []
        self.user32.GetForegroundWindow.restype = wintypes.HWND

        self.user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user32.GetClassNameW.restype = ctypes.c_int

        self.user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.user32.MonitorFromWindow.restype = wintypes.HMONITOR

        self.user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
        self.user32.GetMonitorInfoW.restype = wintypes.BOOL

        self.user32.GetDC.argtypes = [wintypes.HWND]
        self.user32.GetDC.restype = wintypes.HDC

        self.user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        self.user32.ReleaseDC.restype = ctypes.c_int

        self.gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        self.gdi32.GetPixel.restype = wintypes.COLORREF

        # Enable crisp Per-Monitor v2 DPI awareness (pass c_void_p(-4) for 64-bit HANDLE safety)
        try:
            self.user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            self.user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
            if not self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                self.user32.SetProcessDPIAware()
        except Exception:
            try:
                self.user32.SetProcessDPIAware()
            except Exception:
                pass

    def get_root_hwnd(self, tk_winfo_id: int) -> int:
        """Resolve a Tkinter widget's inner HWND to its true Win32 top-level window HWND."""
        hwnd = self.user32.GetAncestor(self.wintypes.HWND(tk_winfo_id), self.GA_ROOT)
        return int(hwnd) if hwnd else int(tk_winfo_id)

    def configure_overlay_window(self, hwnd: int) -> None:
        h = self.wintypes.HWND(hwnd)
        style = int(self._get_window_long(h, self.GWL_EXSTYLE))
        new_style = style | self.WS_EX_TOOLWINDOW | self.WS_EX_TOPMOST | self.WS_EX_NOACTIVATE
        self._set_window_long(h, self.GWL_EXSTYLE, new_style)
        self.user32.SetWindowPos(
            h,
            self.HWND_TOPMOST,
            0,
            0,
            0,
            0,
            self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOACTIVATE | self.SWP_FRAMECHANGED,
        )

    def place_above_taskbar(self, hwnd: int, x: int, y: int, width: int, height: int) -> None:
        self.user32.SetWindowPos(
            self.wintypes.HWND(hwnd),
            self.HWND_TOPMOST,
            int(x),
            int(y),
            max(1, int(width)),
            max(1, int(height)),
            self.SWP_NOACTIVATE | self.SWP_SHOWWINDOW,
        )

    def keep_above_taskbar(self, hwnd: int) -> None:
        self.user32.SetWindowPos(
            self.wintypes.HWND(hwnd),
            self.HWND_TOPMOST,
            0,
            0,
            0,
            0,
            self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOACTIVATE,
        )

    def _get_monitor_rect(self, hwnd: int) -> tuple[int, int, int, int] | None:
        mon = self.user32.MonitorFromWindow(self.wintypes.HWND(hwnd), self.MONITOR_DEFAULTTONEAREST)
        if not mon:
            return None
        mi = self.MONITORINFO()
        mi.cbSize = self.ctypes.sizeof(self.MONITORINFO)
        if not self.user32.GetMonitorInfoW(mon, self.ctypes.byref(mi)):
            return None
        return (mi.rcMonitor.left, mi.rcMonitor.top, mi.rcMonitor.right, mi.rcMonitor.bottom)

    def get_taskbar_info(
        self,
    ) -> tuple[int | None, tuple[int, int, int, int] | None, tuple[int, int, int, int] | None, bool]:
        """Return (tb_hwnd, taskbar_rect, tray_rect, is_visible)."""
        tb = self.user32.FindWindowW("Shell_TrayWnd", None)
        if not tb:
            return None, None, None, False
        tb_hwnd = int(tb)
        tb_rect = self.RECT()
        if not self.user32.GetWindowRect(tb, self.ctypes.byref(tb_rect)):
            return tb_hwnd, None, None, False
        tb_tuple = (tb_rect.left, tb_rect.top, tb_rect.right, tb_rect.bottom)

        visible = bool(self.user32.IsWindowVisible(tb))
        if visible:
            mon_rect = self._get_monitor_rect(tb_hwnd)
            if mon_rect and is_taskbar_hidden(tb_tuple, mon_rect):
                visible = False

        tray = self.user32.FindWindowExW(tb, None, "TrayNotifyWnd", None)
        tray_tuple = None
        if tray:
            tr = self.RECT()
            if self.user32.GetWindowRect(tray, self.ctypes.byref(tr)):
                tray_tuple = (tr.left, tr.top, tr.right, tr.bottom)
        return tb_hwnd, tb_tuple, tray_tuple, visible

    def sample_taskbar_bg_hex(
        self,
        tb_rect: tuple[int, int, int, int],
        avoid_rect: tuple[int, int, int, int] | None = None,
    ) -> str | None:
        """Sample the live taskbar surface pixel so the overlay blends seamlessly without color-key halos."""
        tb_left, tb_top, tb_right, tb_bottom = tb_rect
        tb_h = tb_bottom - tb_top
        if tb_h < 8 or (tb_right - tb_left) < 40:
            return None

        sample_y = tb_top + max(3, min(tb_h - 3, tb_h // 2))
        if avoid_rect is not None:
            sample_x = max(tb_left + 12, avoid_rect[0] - 8)
            if avoid_rect[0] <= sample_x <= avoid_rect[2]:
                sample_x = min(tb_right - 12, avoid_rect[2] + 8)
        else:
            sample_x = tb_right - 160
            sample_x = max(tb_left + 12, min(tb_right - 12, sample_x))

        hdc = self.user32.GetDC(None)
        if not hdc:
            return None
        try:
            pixel = int(self.gdi32.GetPixel(hdc, int(sample_x), int(sample_y)))
            return colorref_to_hex(pixel)
        finally:
            self.user32.ReleaseDC(None, hdc)

    def is_foreground_fullscreen_on_taskbar_monitor(self, self_hwnd: int, tb_hwnd: int | None) -> bool:
        """Return True only when a fullscreen app covers the SAME monitor as the Windows taskbar."""
        fg = self.user32.GetForegroundWindow()
        if not fg or int(fg) == self_hwnd or self.user32.IsIconic(fg):
            return False

        # Ignore desktop / shell / taskbar windows
        buf = self.ctypes.create_unicode_buffer(128)
        self.user32.GetClassNameW(fg, buf, 128)
        if buf.value in (
            "Shell_TrayWnd",
            "Shell_SecondaryTrayWnd",
            "Progman",
            "WorkerW",
            "NotifyIconOverflowWindow",
            "Windows.UI.Core.CoreWindow",
            "XamlExplorerHostIslandWindow",
        ):
            return False

        fg_mon = self.user32.MonitorFromWindow(fg, self.MONITOR_DEFAULTTONEAREST)
        if not fg_mon:
            return False

        # Multi-monitor fix: ignore fullscreen apps running on a DIFFERENT monitor than the taskbar
        if tb_hwnd:
            tb_mon = self.user32.MonitorFromWindow(self.wintypes.HWND(tb_hwnd), self.MONITOR_DEFAULTTONEAREST)
            if tb_mon and int(tb_mon) != int(fg_mon):
                return False

        fg_rect = self.RECT()
        if not self.user32.GetWindowRect(fg, self.ctypes.byref(fg_rect)):
            return False

        mi = self.MONITORINFO()
        mi.cbSize = self.ctypes.sizeof(self.MONITORINFO)
        if not self.user32.GetMonitorInfoW(fg_mon, self.ctypes.byref(mi)):
            return False

        return is_rect_fullscreen(
            (fg_rect.left, fg_rect.top, fg_rect.right, fg_rect.bottom),
            (mi.rcMonitor.left, mi.rcMonitor.top, mi.rcMonitor.right, mi.rcMonitor.bottom),
        )


class TaskbarOverlay:
    """Runs the Windows taskbar battery text overlay on the main thread."""

    def __init__(
        self,
        monitor: BatteryMonitorService,
        dashboard_url: str,
        on_quit: Callable[[], None],
    ) -> None:
        self._monitor = monitor
        self._url = dashboard_url
        self._on_quit = on_quit
        self._stop_event = threading.Event()
        self._root = None
        self._hwnd: int | None = None
        self._drag_start_x = 0
        self._drag_orig_offset = 0
        self._was_dragged = False
        self._is_dragging = False
        self._is_hovered = False
        self._is_withdrawn = False
        self._last_render_key: str = ""
        self._last_geom: tuple[int, int, int, int] | None = None
        self._sampled_bg: str | None = None
        self._last_bg_sample_ts: float = 0.0
        self._current_bg: str = DEFAULT_DARK_TASKBAR_BG
        self._hover_bg: str = adjust_hover_color(DEFAULT_DARK_TASKBAR_BG, light_bg=False)
        self._bg_widgets: list[object] = []

    def stop(self) -> None:
        # Only set the thread-safe event; the main Tk thread checks it every 150ms and exits cleanly
        # without risking a Windows Tcl cross-thread deadlock.
        self._stop_event.set()

    def run_blocking(self) -> None:
        if platform.system() != "Windows":
            return

        import tkinter as tk

        win32 = _Win32TaskbarHelper()
        root = tk.Tk()
        self._root = root
        root.title("Wireless Battery Taskbar")
        root.overrideredirect(True)
        root.configure(bg=self._current_bg, bd=0, highlightthickness=0)
        root.attributes("-topmost", True)

        container = tk.Frame(root, bg=self._current_bg, padx=8, pady=2, bd=0, highlightthickness=0)
        container.pack()

        # Right-click context menu
        menu = tk.Menu(root, tearoff=0)
        menu.add_command(label="Open Dashboard", command=lambda: open_app_window(self._url))
        menu.add_command(
            label="Refresh Now",
            command=lambda: threading.Thread(target=self._monitor.trigger_refresh, daemon=True).start(),
        )
        menu.add_command(
            label="Check for Updates",
            command=lambda: open_app_window(f"{self._url}/?check_update=1"),
        )
        menu.add_separator()
        menu.add_command(
            label="Layout: Stacked (like Date/Time)",
            command=lambda: self._monitor.save_config({"taskbar_layout": "stacked"}),
        )
        menu.add_command(
            label="Layout: Single Line",
            command=lambda: self._monitor.save_config({"taskbar_layout": "inline"}),
        )
        menu.add_command(
            label="Color: Battery Level",
            command=lambda: self._monitor.save_config({"taskbar_color_mode": "colored"}),
        )
        menu.add_command(
            label="Color: Match Clock",
            command=lambda: self._monitor.save_config({"taskbar_color_mode": "monochrome"}),
        )
        menu.add_command(
            label="Reset Taskbar Position",
            command=lambda: self._monitor.save_config({"taskbar_x_offset": 0}),
        )
        menu.add_separator()
        menu.add_command(
            label="Hide Taskbar Text",
            command=lambda: self._monitor.save_config({"taskbar_enabled": False}),
        )
        menu.add_command(label="Quit", command=self._handle_quit)

        def _apply_surface_bg(color: str) -> None:
            for w in self._bg_widgets:
                try:
                    w.configure(bg=color)  # type: ignore[attr-defined]
                except Exception:
                    pass

        def _on_enter(_event) -> None:
            self._is_hovered = True
            _apply_surface_bg(self._hover_bg)

        def _on_leave(_event) -> None:
            self._is_hovered = False
            _apply_surface_bg(self._current_bg)

        def _on_press(event) -> None:
            self._is_dragging = True
            self._drag_start_x = event.x_root
            self._drag_orig_offset = self._monitor.config.taskbar_x_offset
            self._was_dragged = False

        def _on_drag(event) -> None:
            dx = event.x_root - self._drag_start_x
            if abs(dx) >= 4:
                self._was_dragged = True
            new_offset = self._drag_orig_offset + dx
            _tb_hwnd, tb_rect, tray_rect, _vis = win32.get_taskbar_info()
            if tb_rect and self._hwnd:
                root.update_idletasks()
                w = max(1, root.winfo_reqwidth())
                h = max(1, root.winfo_reqheight())
                x, y = compute_taskbar_position(tb_rect, tray_rect, w, h, x_offset=new_offset)
                self._last_geom = (x, y, w, h)
                win32.place_above_taskbar(self._hwnd, x, y, w, h)

        def _on_release(event) -> None:
            was_dragged = self._was_dragged
            self._is_dragging = False
            if was_dragged:
                dx = event.x_root - self._drag_start_x
                self._monitor.save_config({"taskbar_x_offset": self._drag_orig_offset + dx})
            else:
                open_app_window(self._url)

        def _on_right_click(event) -> None:
            try:
                root.update_idletasks()
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                try:
                    menu.grab_release()
                except Exception:
                    pass

        def _bind_widget(widget) -> None:
            widget.bind("<ButtonPress-1>", _on_press)
            widget.bind("<B1-Motion>", _on_drag)
            widget.bind("<ButtonRelease-1>", _on_release)
            widget.bind("<Button-3>", _on_right_click)
            widget.bind("<Enter>", _on_enter)
            widget.bind("<Leave>", _on_leave)
            widget.configure(cursor="hand2")

        _bind_widget(root)
        _bind_widget(container)
        self._bg_widgets = [root, container]

        # Start hidden until the first render builds labels and places the widget directly onto the taskbar
        root.withdraw()
        self._is_withdrawn = True
        root.update_idletasks()
        # Resolve to the REAL top-level Win32 HWND (Tk's winfo_id() can be an inner child HWND)
        root_hwnd = win32.get_root_hwnd(int(root.winfo_id()))
        self._hwnd = root_hwnd
        win32.configure_overlay_window(root_hwnd)

        def _hide_overlay() -> None:
            if not self._is_withdrawn:
                root.withdraw()
                self._is_withdrawn = True
                self._last_geom = None

        def _show_overlay(x: int, y: int, w: int, h: int) -> None:
            if self._is_withdrawn:
                root.geometry(f"{w}x{h}+{x}+{y}")
                root.deiconify()
                self._is_withdrawn = False
                # Re-resolve & re-apply extended styles after deiconify in case Tk recreated flags
                self._hwnd = win32.get_root_hwnd(int(root.winfo_id()))
                win32.configure_overlay_window(self._hwnd)

        def _render() -> None:
            if self._stop_event.is_set():
                try:
                    root.quit()
                except Exception:
                    pass
                return

            try:
                cfg = self._monitor.config
                if not cfg.taskbar_enabled:
                    _hide_overlay()
                    return

                tb_hwnd, tb_rect, tray_rect, tb_visible = win32.get_taskbar_info()
                if not tb_rect or not tb_visible:
                    _hide_overlay()
                    return

                hwnd = self._hwnd or win32.get_root_hwnd(int(root.winfo_id()))
                self._hwnd = hwnd

                if win32.is_foreground_fullscreen_on_taskbar_monitor(hwnd, tb_hwnd):
                    _hide_overlay()
                    return

                # Refresh sampled taskbar color every 5 seconds so overlay blends into dark/light/accent taskbars
                now = time.monotonic()
                if self._sampled_bg is None or (now - self._last_bg_sample_ts) >= 5.0:
                    avoid = None
                    if not self._is_withdrawn and self._last_geom is not None:
                        gx, gy, gw, gh = self._last_geom
                        avoid = (gx, gy, gx + gw, gy + gh)
                    sampled = win32.sample_taskbar_bg_hex(tb_rect, avoid_rect=avoid)
                    if sampled:
                        self._sampled_bg = sampled
                    self._last_bg_sample_ts = now

                if self._sampled_bg:
                    bg_color = self._sampled_bg
                    light_tb = is_light_hex_color(bg_color)
                else:
                    light_tb = _is_windows_light_taskbar()
                    bg_color = DEFAULT_LIGHT_TASKBAR_BG if light_tb else DEFAULT_DARK_TASKBAR_BG

                self._current_bg = bg_color
                self._hover_bg = adjust_hover_color(bg_color, light_bg=light_tb)
                active_bg = self._hover_bg if self._is_hovered else self._current_bg

                label_fg = "#1E293B" if light_tb else "#E2E8F0"
                sep_fg = "#64748B"
                readings = self._monitor.get_readings()
                rows = format_taskbar_rows(
                    readings,
                    layout=cfg.taskbar_layout,
                    color_mode=cfg.taskbar_color_mode,
                    light_taskbar=light_tb,
                )

                render_key = repr((rows, cfg.taskbar_layout, cfg.taskbar_x_offset, light_tb, bg_color))
                if render_key != self._last_render_key:
                    self._last_render_key = render_key
                    for child in container.winfo_children():
                        child.destroy()

                    self._bg_widgets = [root, container]
                    root.configure(bg=active_bg)
                    container.configure(bg=active_bg)

                    font_size = 9 if len(rows) > 1 else 10
                    font_regular = ("Segoe UI", font_size)
                    font_bold = ("Segoe UI Semibold", font_size)

                    for row_segments in rows:
                        row_frame = tk.Frame(container, bg=active_bg, bd=0, highlightthickness=0)
                        row_frame.pack(anchor="e")
                        _bind_widget(row_frame)
                        self._bg_widgets.append(row_frame)
                        for idx, seg in enumerate(row_segments):
                            if idx > 0:
                                sep = tk.Label(
                                    row_frame,
                                    text=" · ",
                                    fg=sep_fg,
                                    bg=active_bg,
                                    font=font_regular,
                                    bd=0,
                                    highlightthickness=0,
                                    padx=0,
                                    pady=0,
                                )
                                sep.pack(side="left")
                                _bind_widget(sep)
                                self._bg_widgets.append(sep)

                            lbl = tk.Label(
                                row_frame,
                                text=f"{seg.label} ",
                                fg=label_fg if not seg.is_dim else seg.color,
                                bg=active_bg,
                                font=font_regular,
                                bd=0,
                                highlightthickness=0,
                                padx=0,
                                pady=0,
                            )
                            lbl.pack(side="left")
                            _bind_widget(lbl)
                            self._bg_widgets.append(lbl)

                            val = tk.Label(
                                row_frame,
                                text=seg.value,
                                fg=seg.color,
                                bg=active_bg,
                                font=font_bold,
                                bd=0,
                                highlightthickness=0,
                                padx=0,
                                pady=0,
                            )
                            val.pack(side="left")
                            _bind_widget(val)
                            self._bg_widgets.append(val)

                    root.update_idletasks()
                    # Force geometry re-placement after content size changed
                    self._last_geom = None

                if not self._is_dragging:
                    w = max(1, root.winfo_reqwidth())
                    h = max(1, root.winfo_reqheight())
                    x, y = compute_taskbar_position(
                        tb_rect,
                        tray_rect,
                        w,
                        h,
                        x_offset=cfg.taskbar_x_offset,
                    )
                    if self._is_withdrawn:
                        _show_overlay(x, y, w, h)
                        hwnd = self._hwnd or hwnd
                    geom = (x, y, w, h)
                    if geom != self._last_geom:
                        self._last_geom = geom
                        win32.place_above_taskbar(hwnd, x, y, w, h)
                    else:
                        win32.keep_above_taskbar(hwnd)
            except Exception as exc:
                _log_taskbar_error(f"render error: {exc}")
            finally:
                if not self._stop_event.is_set():
                    root.after(500, _render)

        def _keep_alive() -> None:
            """Fast lightweight tick to keep overlay above the taskbar and check shutdown cleanly."""
            if self._stop_event.is_set():
                try:
                    root.quit()
                except Exception:
                    pass
                return
            try:
                if not self._is_withdrawn and not self._is_dragging and self._hwnd:
                    win32.keep_above_taskbar(self._hwnd)
            except Exception:
                pass
            finally:
                if not self._stop_event.is_set():
                    root.after(200, _keep_alive)

        root.after(80, _render)
        root.after(200, _keep_alive)
        try:
            root.mainloop()
        finally:
            try:
                root.destroy()
            except Exception:
                pass

    def _handle_quit(self) -> None:
        self.stop()
        self._on_quit()
