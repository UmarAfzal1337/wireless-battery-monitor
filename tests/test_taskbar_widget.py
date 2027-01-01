"""Unit tests for the Windows Taskbar Battery Text widget helpers."""

from __future__ import annotations

import unittest

from battery_monitor.models import ConnectionMode, DeviceKind, DeviceReading, DeviceStatus
from battery_monitor.taskbar_widget import (
    compute_taskbar_position,
    format_taskbar_rows,
    format_taskbar_segments,
    is_rect_fullscreen,
)


class TestTaskbarWidget(unittest.TestCase):
    def test_stacked_layout_two_devices_like_clock_and_date(self) -> None:
        mouse = DeviceReading(
            "m", "Glorious Model D Wireless", "Glorious", DeviceKind.MOUSE, ConnectionMode.WIRELESS_24G, DeviceStatus.ONLINE, battery_percent=74
        )
        kb = DeviceReading(
            "k", "Attack Shark X85 Pro", "Attack Shark", DeviceKind.KEYBOARD, ConnectionMode.WIRELESS_24G, DeviceStatus.ONLINE, battery_percent=85
        )
        rows = format_taskbar_rows([mouse, kb], layout="stacked", color_mode="colored")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][0].label, "Mouse")
        self.assertEqual(rows[0][0].value, "74%")
        self.assertEqual(rows[1][0].label, "KB")
        self.assertEqual(rows[1][0].value, "85%")

    def test_inline_layout_and_charging_asleep_states(self) -> None:
        mouse = DeviceReading(
            "m", "Glorious Model D Wireless", "Glorious", DeviceKind.MOUSE, ConnectionMode.WIRELESS_24G, DeviceStatus.ASLEEP, battery_percent=None, last_known_percent=42
        )
        kb = DeviceReading(
            "k", "Attack Shark X85 Pro", "Attack Shark", DeviceKind.KEYBOARD, ConnectionMode.USB_CABLE, DeviceStatus.CHARGING, battery_percent=None, charging=True
        )
        rows = format_taskbar_rows([mouse, kb], layout="inline", color_mode="colored")
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0]), 2)
        self.assertEqual(rows[0][0].value, "~42%")
        self.assertTrue(rows[0][0].is_dim)
        self.assertEqual(rows[0][1].value, "⚡USB")
        self.assertEqual(rows[0][1].color, "#38BDF8")

    def test_monochrome_matches_light_and_dark_taskbar(self) -> None:
        mouse = DeviceReading(
            "m", "Glorious Model D Wireless", "Glorious", DeviceKind.MOUSE, ConnectionMode.WIRELESS_24G, DeviceStatus.ONLINE, battery_percent=12
        )
        dark = format_taskbar_segments([mouse], color_mode="monochrome", light_taskbar=False)
        light = format_taskbar_segments([mouse], color_mode="monochrome", light_taskbar=True)
        self.assertEqual(dark[0].color, "#F8FAFC")
        self.assertEqual(light[0].color, "#0F172A")

    def test_compute_taskbar_position_next_to_tray_clock(self) -> None:
        # 1920x1080 screen, 48px taskbar at bottom, tray clock from x=1740..1920
        x, y = compute_taskbar_position(
            taskbar_rect=(0, 1032, 1920, 1080),
            tray_rect=(1740, 1032, 1920, 1080),
            widget_width=90,
            widget_height=34,
            x_offset=0,
            margin_px=10,
        )
        self.assertEqual(x, 1640)
        self.assertEqual(y, 1039)

        # Custom drag offset shifts left cleanly and clamps inside taskbar
        x_shifted, _ = compute_taskbar_position(
            taskbar_rect=(0, 1032, 1920, 1080),
            tray_rect=(1740, 1032, 1920, 1080),
            widget_width=90,
            widget_height=34,
            x_offset=-120,
            margin_px=10,
        )
        self.assertEqual(x_shifted, 1520)

    def test_fullscreen_detection(self) -> None:
        self.assertTrue(is_rect_fullscreen((0, 0, 1920, 1080), (0, 0, 1920, 1080)))
        self.assertFalse(is_rect_fullscreen((100, 100, 1600, 900), (0, 0, 1920, 1080)))

    def test_auto_hide_taskbar_detection(self) -> None:
        from battery_monitor.taskbar_widget import is_taskbar_hidden

        # Visible 48px taskbar at bottom of 1920x1080 monitor
        self.assertFalse(is_taskbar_hidden((0, 1032, 1920, 1080), (0, 0, 1920, 1080)))
        # Auto-hidden taskbar collapsed to 2px sliver at bottom edge
        self.assertTrue(is_taskbar_hidden((0, 1078, 1920, 1126), (0, 0, 1920, 1080)))

    def test_colorref_luminance_and_hover_shading(self) -> None:
        from battery_monitor.taskbar_widget import (
            adjust_hover_color,
            colorref_to_hex,
            is_light_hex_color,
        )

        # Win32 COLORREF is 0x00BBGGRR: R=0x1F, G=0x20, B=0x22 -> #1F2022
        self.assertEqual(colorref_to_hex(0x0022201F), "#1F2022")
        self.assertIsNone(colorref_to_hex(0xFFFFFFFF))

        self.assertFalse(is_light_hex_color("#1F1F1F"))
        self.assertTrue(is_light_hex_color("#F3F3F3"))

        # Dark taskbar hovers slightly lighter; light taskbar hovers slightly darker
        self.assertEqual(adjust_hover_color("#1F1F1F", light_bg=False), "#313131")
        self.assertEqual(adjust_hover_color("#F3F3F3", light_bg=True), "#E5E5E5")


if __name__ == "__main__":
    unittest.main()
