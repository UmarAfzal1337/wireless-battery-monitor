"""Native Windows 10/11 Taskbar Battery Text widget (styled like the Windows clock & date).

Renders compact, crisp text directly beside the system tray / clock on the Windows taskbar:
- Transparent background matching Windows dark/light taskbar automatically
- Stacked 2-line style (like Time + Date) or single-line inline style
- Click to open the dashboard, drag horizontally to reposition along the taskbar, right-click for menu
- Never steals keyboard focus (WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW)
- Automatically hides while fullscreen games or videos are active
"""

from __future__ import annotations

import platform
import threading
from dataclasses import dataclass
from typing import Callable

from .app_window import open_app_window
from .models import DeviceKind, DeviceReading, DeviceStatus
from .monitor import BatteryMonitorService

TRANSPARENT_KEY_COLOR = "#010203"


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
    for prefix in ("Glorious ", "Attack Shark ", "RAWM ", "Logitech ", "Razer ", "Corsair ", "SteelSeries ", "HyperX "):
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
    """Minimal Win32 API wrapper via ctypes (Windows only)."""

    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_TOPMOST = 0x00000008
    WS_EX_NOACTIVATE = 0x08000000

    HWND_TOPMOST = -1
    SWP_NOSIZE = 0x0001
    SWP_NOMOVE = 0x0002
    SWP_NOACTIVATE = 0x0010
    SWP_SHOWWINDOW = 0x0040

    MONITOR_DEFAULTTONEAREST = 2

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        self.ctypes = ctypes
        self.user32 = ctypes.windll.user32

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

        # Enable crisp Per-Monitor DPI awareness so taskbar text matches the native clock
        try:
            self.user32.SetProcessDpiAwarenessContext(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        except Exception:
            try:
                self.user32.SetProcessDPIAware()
            except Exception:
                pass

    def configure_overlay_window(self, hwnd: int) -> None:
        style = self.user32.GetWindowLongW(hwnd, self.GWL_EXSTYLE)
        new_style = style | self.WS_EX_TOOLWINDOW | self.WS_EX_TOPMOST | self.WS_EX_NOACTIVATE
        self.user32.SetWindowLongW(hwnd, self.GWL_EXSTYLE, new_style)
        self.keep_above_taskbar(hwnd)

    def keep_above_taskbar(self, hwnd: int) -> None:
        self.user32.SetWindowPos(
            hwnd,
            self.HWND_TOPMOST,
            0,
            0,
            0,
            0,
            self.SWP_NOMOVE | self.SWP_NOSIZE | self.SWP_NOACTIVATE,
        )

    def get_taskbar_rects(self) -> tuple[tuple[int, int, int, int] | None, tuple[int, int, int, int] | None]:
        tb = self.user32.FindWindowW("Shell_TrayWnd", None)
        if not tb:
            return None, None
        tb_rect = self.RECT()
        if not self.user32.GetWindowRect(tb, self.ctypes.byref(tb_rect)):
            return None, None
        tb_tuple = (tb_rect.left, tb_rect.top, tb_rect.right, tb_rect.bottom)

        tray = self.user32.FindWindowExW(tb, None, "TrayNotifyWnd", None)
        tray_tuple = None
        if tray:
            tr = self.RECT()
            if self.user32.GetWindowRect(tray, self.ctypes.byref(tr)):
                tray_tuple = (tr.left, tr.top, tr.right, tr.bottom)
        return tb_tuple, tray_tuple

    def is_foreground_fullscreen(self, self_hwnd: int) -> bool:
        fg = self.user32.GetForegroundWindow()
        if not fg or fg == self_hwnd:
            return False

        # Ignore desktop / shell / taskbar windows
        buf = self.ctypes.create_unicode_buffer(128)
        self.user32.GetClassNameW(fg, buf, 128)
        if buf.value in ("Shell_TrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow", "Windows.UI.Core.CoreWindow"):
            return False

        fg_rect = self.RECT()
        if not self.user32.GetWindowRect(fg, self.ctypes.byref(fg_rect)):
            return False

        mon = self.user32.MonitorFromWindow(fg, self.MONITOR_DEFAULTTONEAREST)
        if not mon:
            return False
        mi = self.MONITORINFO()
        mi.cbSize = self.ctypes.sizeof(self.MONITORINFO)
        if not self.user32.GetMonitorInfoW(mon, self.ctypes.byref(mi)):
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
        self._hidden_for_fullscreen = False
        self._last_render_key: str = ""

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
        root.configure(bg=TRANSPARENT_KEY_COLOR)
        root.attributes("-topmost", True)
        root.attributes("-transparentcolor", TRANSPARENT_KEY_COLOR)

        container = tk.Frame(root, bg=TRANSPARENT_KEY_COLOR, padx=4, pady=1)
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

        def _on_press(event) -> None:
            self._drag_start_x = event.x_root
            self._drag_orig_offset = self._monitor.config.taskbar_x_offset
            self._was_dragged = False

        def _on_drag(event) -> None:
            dx = event.x_root - self._drag_start_x
            if abs(dx) >= 4:
                self._was_dragged = True
            new_offset = self._drag_orig_offset + dx
            tb_rect, tray_rect = win32.get_taskbar_rects()
            if tb_rect:
                root.update_idletasks()
                x, y = compute_taskbar_position(
                    tb_rect, tray_rect, root.winfo_reqwidth(), root.winfo_reqheight(), x_offset=new_offset
                )
                root.geometry(f"+{x}+{y}")

        def _on_release(event) -> None:
            if self._was_dragged:
                dx = event.x_root - self._drag_start_x
                self._monitor.save_config({"taskbar_x_offset": self._drag_orig_offset + dx})
            else:
                open_app_window(self._url)

        def _on_right_click(event) -> None:
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        def _bind_widget(widget) -> None:
            widget.bind("<ButtonPress-1>", _on_press)
            widget.bind("<B1-Motion>", _on_drag)
            widget.bind("<ButtonRelease-1>", _on_release)
            widget.bind("<Button-3>", _on_right_click)
            widget.configure(cursor="hand2")

        _bind_widget(root)
        _bind_widget(container)

        root.update_idletasks()
        hwnd = int(root.winfo_id())
        self._hwnd = hwnd
        win32.configure_overlay_window(hwnd)

        def _render() -> None:
            if self._stop_event.is_set():
                root.quit()
                return

            cfg = self._monitor.config
            if not cfg.taskbar_enabled:
                root.withdraw()
                root.after(800, _render)
                return

            if win32.is_foreground_fullscreen(hwnd):
                if not self._hidden_for_fullscreen:
                    root.withdraw()
                    self._hidden_for_fullscreen = True
                root.after(600, _render)
                return
            elif self._hidden_for_fullscreen:
                root.deiconify()
                self._hidden_for_fullscreen = False
                win32.keep_above_taskbar(hwnd)

            light_tb = _is_windows_light_taskbar()
            label_fg = "#1E293B" if light_tb else "#E2E8F0"
            sep_fg = "#64748B" if light_tb else "#64748B"
            readings = self._monitor.get_readings()
            rows = format_taskbar_rows(
                readings,
                layout=cfg.taskbar_layout,
                color_mode=cfg.taskbar_color_mode,
                light_taskbar=light_tb,
            )

            render_key = repr((rows, cfg.taskbar_layout, cfg.taskbar_x_offset, light_tb))
            if render_key != self._last_render_key:
                self._last_render_key = render_key
                for child in container.winfo_children():
                    child.destroy()

                font_size = 9 if len(rows) > 1 else 10
                font_regular = ("Segoe UI", font_size)
                font_bold = ("Segoe UI Semibold", font_size)

                for row_segments in rows:
                    row_frame = tk.Frame(container, bg=TRANSPARENT_KEY_COLOR)
                    row_frame.pack(anchor="e")
                    _bind_widget(row_frame)
                    for idx, seg in enumerate(row_segments):
                        if idx > 0:
                            sep = tk.Label(
                                row_frame,
                                text=" · ",
                                fg=sep_fg,
                                bg=TRANSPARENT_KEY_COLOR,
                                font=font_regular,
                                padx=0,
                                pady=0,
                            )
                            sep.pack(side="left")
                            _bind_widget(sep)

                        lbl = tk.Label(
                            row_frame,
                            text=f"{seg.label} ",
                            fg=label_fg if not seg.is_dim else seg.color,
                            bg=TRANSPARENT_KEY_COLOR,
                            font=font_regular,
                            padx=0,
                            pady=0,
                        )
                        lbl.pack(side="left")
                        _bind_widget(lbl)

                        val = tk.Label(
                            row_frame,
                            text=seg.value,
                            fg=seg.color,
                            bg=TRANSPARENT_KEY_COLOR,
                            font=font_bold,
                            padx=0,
                            pady=0,
                        )
                        val.pack(side="left")
                        _bind_widget(val)

                root.update_idletasks()
                if not root.winfo_viewable():
                    root.deiconify()

            tb_rect, tray_rect = win32.get_taskbar_rects()
            if tb_rect:
                x, y = compute_taskbar_position(
                    tb_rect,
                    tray_rect,
                    root.winfo_reqwidth(),
                    root.winfo_reqheight(),
                    x_offset=cfg.taskbar_x_offset,
                )
                root.geometry(f"+{x}+{y}")
                win32.keep_above_taskbar(hwnd)

            root.after(1000, _render)

        def _check_stop() -> None:
            if self._stop_event.is_set():
                try:
                    root.quit()
                except Exception:
                    pass
                return
            root.after(150, _check_stop)

        root.after(100, _render)
        root.after(150, _check_stop)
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
