"""CLI & Desktop entry point for Wireless Battery Monitor."""

from __future__ import annotations

import argparse
import os
import platform
import signal
import sys
import threading
import time

from . import __version__
from .app_window import open_app_window
from .monitor import BatteryMonitorService
from .server import LocalDashboardServer


def _print_cli_table(service: BatteryMonitorService) -> None:
    readings = service.poll_once()
    print(f"\nWireless Battery Monitor v{__version__} {'(DEMO)' if service.demo_mode else ''}")
    print("-" * 78)
    if not readings:
        print("No supported wireless devices detected.")
        if not service.backend.available:
            print(f"HID status: {service.backend.error_message}")
        print("Tip: run with --scan to inspect connected USB HID VID:PIDs, or --demo to test.")
        return

    print(f"{'Device':<28} {'Battery':<10} {'Status':<12} {'Link':<10} {'Details'}")
    print("-" * 78)
    for r in readings:
        pct = (
            f"{r.battery_percent}%"
            if r.battery_percent is not None
            else (f"~{r.last_known_percent}%" if r.last_known_percent is not None else "--")
        )
        status = "Charging" if r.charging else r.status.value.title()
        print(f"{r.name:<28} {pct:<10} {status:<12} {r.connection.value:<10} {r.detail}")
    print("-" * 78)


def _print_hid_scan(service: BatteryMonitorService) -> None:
    result = service.scan_hid_devices()
    if not result["available"]:
        print(f"Error: {result['error']}")
        sys.exit(1)
    devices = result["devices"]
    print(f"\nDetected {len(devices)} USB HID device(s):")
    print("-" * 82)
    for d in devices:
        tag = f"  <-- MATCH: {d['hint']}" if d["recognized"] else ""
        print(f"{d['vid_pid']}  {d['product'] or '(unnamed)'} [{d['manufacturer'] or 'unknown'}]{tag}")
        for iface in d["interfaces"]:
            print(f"    IF {iface['interface_number']:>2}  usage_page={iface['usage_page']}  usage={iface['usage']}")
    print("-" * 82)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wireless-battery-monitor",
        description="Local battery & status monitor for Glorious Model D Wireless, Attack Shark X85 Pro, and Bluetooth devices.",
    )
    parser.add_argument("--demo", action="store_true", help="Run with simulated Glorious Model D Wireless & Attack Shark X85 Pro telemetry")
    parser.add_argument("--cli", action="store_true", help="Print device battery status in the terminal and exit (combine with --watch)")
    parser.add_argument("--watch", action="store_true", help="Continuously refresh in --cli mode")
    parser.add_argument("--scan", action="store_true", help="Scan and list all connected USB HID devices (VID:PID & interfaces)")
    parser.add_argument("--no-tray", action="store_true", help="Run local dashboard server without system tray icon")
    parser.add_argument("--no-taskbar", action="store_true", help="Disable the Windows taskbar battery text overlay")
    parser.add_argument("--open", dest="open_browser", action="store_true", help="Open the dashboard automatically on startup")
    parser.add_argument("--no-open", dest="no_open", action="store_true", help="Do not open the dashboard automatically on startup")
    parser.add_argument("--post-update", dest="post_update", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--port", type=int, default=None, help="Local dashboard port (default: 47821)")
    parser.add_argument("--interval", type=int, default=None, help="Polling interval in seconds (default: 15)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    service = BatteryMonitorService(demo_mode=args.demo)
    if args.interval is not None:
        service.save_config({"poll_interval_sec": args.interval})
    port = args.port if args.port is not None else service.config.port

    if args.scan:
        _print_hid_scan(service)
        return 0

    if args.cli:
        try:
            while True:
                _print_cli_table(service)
                if not args.watch:
                    break
                time.sleep(service.config.poll_interval_sec)
        except KeyboardInterrupt:
            pass
        return 0

    service.start()
    tray_ref: list[object] = []
    taskbar_ref: list[object] = []
    shutting_down = {"flag": False}

    def _shutdown(*_args) -> None:
        if shutting_down["flag"]:
            return
        shutting_down["flag"] = True
        if taskbar_ref:
            try:
                taskbar_ref[0].stop()  # type: ignore[attr-defined]
            except Exception:
                pass
        if tray_ref:
            try:
                tray_ref[0].stop()  # type: ignore[attr-defined]
            except Exception:
                pass
        try:
            server.stop()
        except Exception:
            pass
        try:
            service.stop()
        except Exception:
            pass

    def _shutdown_and_exit() -> None:
        """Guarantee prompt process exit during in-app .exe self-update or /api/shutdown."""
        watchdog = threading.Timer(2.5, os._exit, args=(0,))
        watchdog.daemon = True
        watchdog.start()
        _shutdown()
        time.sleep(0.15)
        os._exit(0)

    def _restart() -> None:
        from .updater import spawn_restarted_process

        watchdog = threading.Timer(3.5, os._exit, args=(0,))
        watchdog.daemon = True
        watchdog.start()
        _shutdown()
        time.sleep(0.25)
        spawn_restarted_process(post_update=True)
        os._exit(0)

    server = LocalDashboardServer(
        service,
        port=port,
        on_shutdown_request=_shutdown,
        on_restart_request=_restart,
        on_update_exit=_shutdown_and_exit,
    )

    # When launched right after an update, retry port binding briefly while Windows releases the old socket
    bind_attempts = 16 if args.post_update else 1
    url: str | None = None
    for attempt in range(bind_attempts):
        try:
            url = server.start()
            break
        except OSError:
            if attempt + 1 < bind_attempts:
                time.sleep(0.25)
            else:
                # Another instance is already running on this port — bring up its dashboard and exit cleanly
                service.stop()
                if not args.no_open:
                    open_app_window(f"http://127.0.0.1:{port}")
                return 0

    assert url is not None
    print(f"Wireless Battery Monitor v{__version__} running locally at {url}")

    if args.post_update and not args.no_open:
        # If the user still had the app window open, it auto-reloads onto this new instance within ~1s.
        # If it was closed (or did not reload), automatically open a fresh updated app window.
        def _ensure_post_update_window(target_url: str = url) -> None:
            time.sleep(2.2)
            if not shutting_down["flag"] and not server.has_served_dashboard():
                open_app_window(f"{target_url}/?updated=1")

        threading.Thread(target=_ensure_post_update_window, name="post-update-window", daemon=True).start()
    else:
        should_open = (args.open_browser or bool(getattr(sys, "frozen", False))) and not args.no_open
        if should_open:
            open_app_window(url)

    signal.signal(signal.SIGINT, lambda *_: (_shutdown(), sys.exit(0)))
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: (_shutdown(), sys.exit(0)))

    use_windows_taskbar = platform.system() == "Windows" and not args.no_taskbar

    if use_windows_taskbar:
        # Run system tray in background thread and keep tkinter taskbar overlay on the main thread
        if not args.no_tray:
            try:
                from .tray import TrayController

                tray = TrayController(service, url, on_quit=_shutdown)
                tray_ref.append(tray)
                tray.run_detached()
            except Exception as exc:
                print(f"System tray unavailable ({exc}); continuing with taskbar overlay")

        try:
            from .taskbar_widget import TaskbarOverlay, _log_taskbar_error

            overlay = TaskbarOverlay(service, url, on_quit=_shutdown)
            taskbar_ref.append(overlay)
            overlay.run_blocking()
            return 0
        except Exception as exc:
            try:
                from .taskbar_widget import _log_taskbar_error

                _log_taskbar_error(f"startup error: {exc!r}")
            except Exception:
                pass
            print(f"Taskbar overlay unavailable ({exc}); falling back to tray/dashboard")

    if not args.no_tray and not tray_ref:
        try:
            from .tray import TrayController

            tray = TrayController(service, url, on_quit=_shutdown)
            tray_ref.append(tray)
            tray.run_blocking()
            return 0
        except Exception as exc:
            print(f"System tray unavailable ({exc}); keeping local dashboard running at {url}")

    try:
        while not shutting_down["flag"]:
            time.sleep(0.5)
    except KeyboardInterrupt:
        _shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
