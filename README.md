# Wireless Battery Monitor

Lightweight, 100% local desktop software to monitor battery percentage, charging status, link mode, and battery trends for wireless mice, keyboards, headsets, and controllers — with a **Windows Taskbar Battery Text** widget (styled like the clock/date), **animated Weather & Anime themes**, **standalone desktop app window**, and **one-click in-app updates**.

> **Direct Windows `.exe` Download (No Python Required):**
> Grab `WirelessBatteryMonitor.exe` from [GitHub Releases](https://github.com/UmarAfzal1337/wireless-battery-monitor/releases/latest) and double-click to run!

## Supported Brands & Ports (2.4 GHz, 4K/8K Dongles, USB-C, Bluetooth, XInput)

All hardware queries are **strictly read-only** — nothing writes to firmware, RGB, macros, or device settings.

- **Glorious**: Model D / D- / O / O- Wireless, Model D 2 / O 2 Pro (1K/4K/8K), Series One / 2 Pro (2.4 GHz & USB-C)
- **Attack Shark**: X85 / X85 Pro (`3151:4011`, `3151:5006`, `3151:4015`, `3151:5002`, SONiX `0C45:FEFE`), X82 Pro HE, X98, R1 / R3 / R5 Ultra / R6 / R8, X1 / X3 / X3 Pro / X3 Max / X6 / X8 / X11 / X11 Pro / V3 Pro / V6 / G3 Pro
- **Famous Chinese & Enthusiast Brands**:
  - **RAWM**: Leviathan V4, ES21 / ES21 Pro / ES21M, ER21 / ER21 Pro, SA-SH01 / SA-SH01 Pro, SA-MH01 / SA-MH01 Pro, G11, and SADES Dagger (2.4 GHz / 4K / 8K receivers & USB-C)
  - **VXE / VGN / ATK**: Dragonfly R1 / R1 SE / R1 Pro / Pro Max, F2 / F2 Ultra+, MAD R, ATK X1 / A9 / F1, VGN V98 / V87 / N75 / V108
  - **MCHOSE**: A5, L7, M7, A7, K7, G3 V2/V3, G7 Pro, K87, K99, G75, X75
  - **AULA**: F75, F75 Max, F87 Pro / V2, F99 / F99 MAX, F108 Pro
  - **AJAZZ**: AJ179 Pro, AK820 Pro / MAX / Max Plus
  - **LAMZU**: Atlantis / Mini, Maya / Maya X, Thorn, Inca, Tachi, Paro
  - **WLmouse**: Beast X / Pro / Mini / Max / V2, Beast Miao, Strider, Sword X
  - **Scyrox** (V8 / V8S), **Zaopin** (Z2), **Delux** (M600/M900 Pro), **Inphic** (IN10), **FURYCUBE**, **DAREU** (A950 Wing), **Redragon**, **Kysona**, **iLovBee**, **GravaStar**, **Hitscan**, **HECATE**, **Arbiter Studio**
- **Major Global Gaming Brands**:
  - **Logitech** (HID++ 2.0 Lightspeed / Bolt / Unifying / USB-C: G Pro X Superlight / 2, G305, G502 X, G703, G903, G915, MX Master 3/3S, MX Keys, etc.)
  - **Razer** (Viper V2/V3/V4 Pro, Viper Ultimate, DeathAdder V2/V3/V4 Pro, Basilisk V3/V4 Pro, Cobra Pro, Orochi V2, Naga Pro/V2/V3, BlackWidow V3/V4 Wireless, DeathStalker V2 Pro, Joro)
  - **SteelSeries** (Aerox 3/5/9 Wireless, Prime Wireless, Rival 3/650 Wireless, Arctis Nova 7 / 7P / 7X / 5 / Arctis 7 / 9)
  - **ASUS ROG** (Harpe Ace, Gladius III, Keris, Azoth, Falchion, Omni Receiver & SpeedNova 8K)
  - **HyperX** (Cloud Alpha / Alpha 2 Wireless, Cloud III / III S Wireless, Pulsefire Haste 2 Wireless)
  - **Corsair** (Sabre v2 Pro Wireless)
- **Controllers & Bluetooth**:
  - **Sony PlayStation**: DualSense, DualSense Edge, DualShock 4 (USB-C & Bluetooth)
  - **Xbox**: Xbox Wireless / Wired controllers via Windows XInput
  - **Bluetooth**: Any OS-reported Bluetooth keyboard, mouse, headset, earbuds, or controller (Windows, Linux, macOS)

## Features

- **Standalone Desktop App Window**: Opens in its own clean app window (no browser tabs or address bar).
- **Windows Taskbar Battery Text**: Compact text right beside your Windows clock & date (Stacked 2-line or Single-line, colored or clock-matched monochrome, draggable horizontally, auto-hides in fullscreen games).
- **10 Built-In Themes**:
  - *Hardware*: Obsidian Telemetry, Arctic Daylight
  - *Animated Weather*: Midnight Rain, Tokyo Snowfall, Golden Sunset, Aurora Borealis
  - *Animated Anime*: Sakura Shrine, Cyberpunk Neo-Tokyo, Shonen Flame, Studio Meadow
- **One-Click In-App Updates**: Click **Updates** in the top bar (or right-click tray/taskbar) to check GitHub and update automatically.
- **Built-In HID Scanner**: Inspect any connected USB device's `VID:PID`, usage page, and interfaces in one click.

## Running from Source (Windows / Linux / macOS)

- **Windows**: Double-click `start-windows.bat` (or `build-windows-exe.bat` to build your own `.exe`).
- **Linux**: Run `sudo ./scripts/install-linux-udev.sh` once, replug dongles, then `./start-linux-mac.sh`.
- **macOS**: Run `./start-linux-mac.sh`.
