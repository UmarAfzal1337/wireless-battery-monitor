# Wireless Battery Monitor

Lightweight, 100% local software to monitor battery percentage, charging status, link mode, and battery history for your wireless peripherals — built specifically for:

- **Glorious Model D Wireless**
  - 2.4 GHz wireless dongle (`258A:2023`) & USB-C wired cable (`258A:2012`)
  - Read-only HID Feature Report (`0x83`) — detects battery %, charging, full, asleep, and waking states
  - Also supports sibling Glorious mice (Model D-, Model O, Model D 2 Pro, Model O 2 Pro)
- **Attack Shark X85 Pro**
  - Rongyuan 2.4 GHz wireless dongle (`3151:5006`) — read-only HID Feature Report (`0xF7`) for live wireless battery % & sleep/awake status
  - USB-C wired cable (`3151:5002`) — detects wired/charging state automatically
  - SONiX 2.4 GHz dongle revision (`0C45:FEFE`, `0C45:FDFD`, `0C45:FEFC`, `05AC:024F`) — Form 0 (`0x20 0x01`) & Form 1 (`0xAA 0x10`) fallback
  - Bluetooth mode — reads OS Bluetooth battery level on Windows, Linux, and macOS

> All hardware queries are **strictly read-only**. Nothing writes to device firmware, RGB, macros, or profiles.

## Features

- **System Tray Icon**: Dynamically drawn battery percentage badge (green / amber / red / blue charging) with right-click device status menu.
- **Local Dashboard**: Clean, offline-first dark telemetry UI on `127.0.0.1` with radial gauges, battery drain sparklines, live SSE updates, and configurable alerts.
- **Native Low-Battery Alerts**: OS notifications (Windows Toast, Linux `notify-send`, macOS Notification Center) with configurable threshold & cooldown.
- **Built-in HID Scanner**: Inspect every attached USB HID device's VID:PID, usage page, and interface for instant troubleshooting.
- **CLI & Demo Modes**: Run in terminal (`--cli`, `--watch`, `--scan`) or preview without hardware (`--demo`).

## Quick Start

### Windows 10 / 11
1. Install [Python 3.10+](https://www.python.org/downloads/) (check **"Add Python to PATH"**).
2. Double-click **`start-windows.bat`** — it creates a local `.venv`, installs `hidapi`, `pystray`, and `Pillow`, puts the live battery icon in your system tray, and opens the dashboard.
3. *(Optional)* Run **`build-windows-exe.bat`** to package a standalone `dist\WirelessBatteryMonitor.exe`.

### Linux
1. Grant non-root HID access once (and replug your USB dongles):
   ```bash
   sudo ./scripts/install-linux-udev.sh
   ```
2. Launch:
   ```bash
   ./start-linux-mac.sh
   ```

### macOS
```bash
./start-linux-mac.sh
```
*(Grant Input Monitoring permission if macOS prompts when accessing USB HID devices.)*

## Useful CLI Commands

```bash
# Launch tray + local dashboard
python -m battery_monitor --open

# Print a one-shot battery table in your terminal
python -m battery_monitor --cli

# Watch live updates in your terminal
python -m battery_monitor --cli --watch

# Scan connected USB HID devices (VID:PID & interfaces)
python -m battery_monitor --scan

# Preview UI with simulated Glorious Model D Wireless & Attack Shark X85 Pro
python -m battery_monitor --demo --open
```

## Notes & Troubleshooting

- **Mouse or keyboard shows "Asleep"**: Wireless dongles report offline/asleep after idle timeout to save battery. Move the mouse or tap any key on the X85 Pro to wake it; the monitor remembers and displays the last known percentage while asleep.
- **Attack Shark X85 Pro plugged in via USB-C**: On Rongyuan firmware, the keyboard switches to USB mode (`3151:5002`) while charging and does not report a live % over the cable; the monitor shows **Charging (USB-C)** alongside the last known wireless percentage.
- **Different firmware revision / VID:PID?**: Open the **HID Scanner** tab in the dashboard (or run `python -m battery_monitor --scan`) to see the exact `VID:PID` your receiver reports.
