"""Native system tray icon with dynamically rendered battery gauge using pystray + Pillow."""

from __future__ import annotations

import threading
from typing import Callable

from .app_window import open_app_window
from .models import DeviceReading, DeviceStatus
from .monitor import BatteryMonitorService


def render_tray_icon(percent: int | None, charging: bool = False):
    """Draw a crisp 64x64 dynamic battery badge icon for the OS system tray."""
    from PIL import Image, ImageDraw, ImageFont

    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Pick accent color based on battery state
    if charging:
        accent = (56, 189, 248, 255)  # Sky blue
    elif percent is None:
        accent = (148, 163, 184, 255)  # Slate gray
    elif percent <= 15:
        accent = (248, 113, 113, 255)  # Red
    elif percent <= 35:
        accent = (251, 191, 36, 255)  # Amber
    else:
        accent = (74, 222, 128, 255)  # Emerald green

    # Dark rounded container
    draw.rounded_rectangle([2, 2, 61, 61], radius=14, fill=(15, 23, 42, 245), outline=accent, width=3)

    # Bottom battery bar track
    draw.rounded_rectangle([10, 46, 54, 54], radius=3, fill=(30, 41, 59, 255))
    if percent is not None:
        fill_w = max(4, int((44 * max(0, min(100, percent))) / 100))
        draw.rounded_rectangle([10, 46, 10 + fill_w, 54], radius=3, fill=accent)

    # Centered percentage text
    label = f"{percent}" if percent is not None else "--"
    if charging and percent is not None:
        label = f"{percent}"
    try:
        font = ImageFont.truetype("DejaVuSans-Bold.ttf", 26 if len(label) <= 2 else 20)
    except Exception:
        try:
            font = ImageFont.truetype("arialbd.ttf", 26 if len(label) <= 2 else 20)
        except Exception:
            font = ImageFont.load_default()

    bbox = draw.textbbox((0, 0), label, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (size - tw) // 2
    ty = max(6, (44 - th) // 2 - bbox[1])
    draw.text((tx, ty), label, fill=(248, 250, 252, 255), font=font)

    return img


def summarize_for_tray(readings: list[DeviceReading]) -> tuple[int | None, bool, str]:
    """Compute the tray icon level (lowest active device) and hover tooltip."""
    if not readings:
        return None, False, "Wireless Battery Monitor\nNo supported devices detected"

    lines = ["Wireless Battery Monitor"]
    lowest: int | None = None
    any_charging = False

    for r in readings:
        pct = r.display_percent
        if r.charging:
            any_charging = True
        if r.battery_percent is not None:
            if lowest is None or r.battery_percent < lowest:
                lowest = r.battery_percent

        if r.battery_percent is not None:
            suffix = " (Charging)" if r.charging else ("" if r.status == DeviceStatus.ONLINE else f" ({r.status.value})")
            lines.append(f"{r.name}: {r.battery_percent}%{suffix}")
        elif pct is not None:
            lines.append(f"{r.name}: {r.status.value.title()} (last {pct}%)")
        else:
            lines.append(f"{r.name}: {r.status.value.title()}")

    if lowest is None:
        fallback_vals = [r.display_percent for r in readings if r.display_percent is not None]
        if fallback_vals:
            lowest = min(fallback_vals)

    return lowest, any_charging, "\n".join(lines)


class TrayController:
    """Runs the OS system tray icon and keeps it synced with the monitor service."""

    def __init__(
        self,
        monitor: BatteryMonitorService,
        dashboard_url: str,
        on_quit: Callable[[], None],
    ) -> None:
        self._monitor = monitor
        self._url = dashboard_url
        self._on_quit = on_quit
        self._icon = None
        self._stop_event = threading.Event()

    def _create_icon(self):
        import platform
        import pystray

        def _open_dashboard(icon, item):
            open_app_window(self._url)

        def _refresh(icon, item):
            threading.Thread(target=self._monitor.trigger_refresh, daemon=True).start()

        def _check_updates(icon, item):
            open_app_window(f"{self._url}/?check_update=1")

        def _toggle_taskbar(icon, item):
            self._monitor.save_config({"taskbar_enabled": not self._monitor.config.taskbar_enabled})

        def _quit(icon, item):
            self._stop_event.set()
            icon.stop()
            self._on_quit()

        def _device_label(reading: DeviceReading) -> str:
            if reading.battery_percent is not None:
                bolt = " ⚡" if reading.charging else ""
                return f"{reading.name}: {reading.battery_percent}%{bolt} ({reading.connection.value})"
            if reading.last_known_percent is not None:
                return f"{reading.name}: {reading.status.value.title()} (last {reading.last_known_percent}%)"
            return f"{reading.name}: {reading.status.value.title()}"

        def _build_menu():
            readings = self._monitor.get_readings()
            items = []
            if readings:
                for r in readings:
                    items.append(pystray.MenuItem(_device_label(r), None, enabled=False))
            else:
                items.append(pystray.MenuItem("No wireless devices detected", None, enabled=False))
            items.extend(
                [
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("Open Dashboard", _open_dashboard, default=True),
                    pystray.MenuItem("Refresh Now", _refresh),
                    pystray.MenuItem("Check for Updates", _check_updates),
                ]
            )
            if platform.system() == "Windows":
                items.append(
                    pystray.MenuItem(
                        "Show Taskbar Battery Text",
                        _toggle_taskbar,
                        checked=lambda _item: self._monitor.config.taskbar_enabled,
                    )
                )
            items.extend(
                [
                    pystray.Menu.SEPARATOR,
                    pystray.MenuItem("Quit", _quit),
                ]
            )
            return pystray.Menu(*items)

        lowest, charging, tooltip = summarize_for_tray(self._monitor.get_readings())
        self._icon = pystray.Icon(
            "wireless_battery_monitor",
            render_tray_icon(lowest, charging),
            tooltip,
            menu=_build_menu(),
        )
        updater = threading.Thread(target=self._sync_loop, args=(_build_menu,), daemon=True)
        updater.start()
        return self._icon

    def run_blocking(self) -> None:
        """Start the tray icon event loop on the calling thread."""
        icon = self._create_icon()
        icon.run()

    def run_detached(self) -> None:
        """Start the tray icon in its own background thread (used alongside Windows taskbar overlay)."""
        icon = self._create_icon()
        icon.run_detached()

    def stop(self) -> None:
        self._stop_event.set()
        if self._icon is not None:
            try:
                self._icon.stop()
            except Exception:
                pass

    def _sync_loop(self, build_menu_fn) -> None:
        sub = self._monitor.subscribe()
        try:
            while not self._stop_event.is_set():
                try:
                    msg = sub.get(timeout=2.0)
                except Exception:
                    continue
                if msg is None or self._icon is None or self._stop_event.is_set():
                    break
                lowest, charging, tooltip = summarize_for_tray(self._monitor.get_readings())
                self._icon.icon = render_tray_icon(lowest, charging)
                self._icon.title = tooltip
                self._icon.menu = build_menu_fn()
                try:
                    self._icon.update_menu()
                except Exception:
                    pass
        finally:
            self._monitor.unsubscribe(sub)
