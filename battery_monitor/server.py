"""Local-only HTTP server and SSE live event stream for the Wireless Battery Monitor dashboard."""

from __future__ import annotations

import base64
import json
import platform
import queue
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

from .monitor import BatteryMonitorService
from .updater import apply_update, check_for_updates

_BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
WEB_DIR = _BUNDLE_ROOT / "battery_monitor" / "web"
THEMES_DIR = WEB_DIR / "themes"
ASSETS_DIR = _BUNDLE_ROOT / "assets"
MAX_WALLPAPER_BYTES = 10 * 1024 * 1024


def _detect_image_mime(data: bytes) -> str | None:
    if len(data) < 12:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    return None


class LocalDashboardServer:
    """Serves the offline-first local dashboard and JSON/SSE API on 127.0.0.1."""

    def __init__(
        self,
        monitor: BatteryMonitorService,
        host: str = "127.0.0.1",
        port: int = 47821,
        on_shutdown_request: Callable[[], None] | None = None,
        on_restart_request: Callable[[], None] | None = None,
        on_update_exit: Callable[[], None] | None = None,
    ) -> None:
        self.monitor = monitor
        self.host = host
        self.port = port
        self._on_shutdown_request = on_shutdown_request
        self._on_restart_request = on_restart_request
        self._on_update_exit = on_update_exit or on_shutdown_request
        self._dashboard_served = threading.Event()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        actual_port = self._httpd.server_address[1] if self._httpd else self.port
        return f"http://{self.host}:{actual_port}"

    def has_served_dashboard(self) -> bool:
        """Return True if a browser/app window has loaded the dashboard HTML from this server instance."""
        return self._dashboard_served.is_set()

    def start(self) -> str:
        monitor = self.monitor
        on_shutdown_request = self._on_shutdown_request
        on_restart_request = self._on_restart_request
        on_update_exit = self._on_update_exit
        dashboard_served = self._dashboard_served
        index_html_path = WEB_DIR / "index.html"
        favicon_path = ASSETS_DIR / "app.ico"

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                self.wfile.flush()

            def _read_json_body(self) -> dict[str, Any]:
                length = int(self.headers.get("Content-Length") or 0)
                if length <= 0 or length > 65536:
                    return {}
                raw = self.rfile.read(length)
                return json.loads(raw.decode("utf-8"))

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                path = parsed.path

                if path in ("/", "/index.html"):
                    try:
                        html = index_html_path.read_bytes()
                    except FileNotFoundError:
                        self.send_error(HTTPStatus.NOT_FOUND, "Dashboard UI missing")
                        return
                    dashboard_served.set()
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                    self.end_headers()
                    self.wfile.write(html)
                    self.wfile.flush()
                    return

                if path == "/favicon.ico":
                    if favicon_path.exists():
                        data = favicon_path.read_bytes()
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", "image/x-icon")
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "public, max-age=86400")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return

                if path == "/manifest.json":
                    self._send_json(
                        {
                            "name": "Wireless Battery Monitor",
                            "short_name": "Battery Monitor",
                            "start_url": "/",
                            "display": "standalone",
                            "display_override": ["window-controls-overlay", "standalone"],
                            "background_color": "#090d16",
                            "theme_color": "#090d16",
                            "icons": [{"src": "/favicon.ico", "sizes": "64x64 128x128 256x256", "type": "image/x-icon"}],
                        }
                    )
                    return

                if path.startswith("/themes/"):
                    fname = path[len("/themes/") :]
                    if "/" not in fname and "\\" not in fname and ".." not in fname:
                        target = THEMES_DIR / fname
                        if target.is_file() and target.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                            data = target.read_bytes()
                            mime = _detect_image_mime(data) or "image/jpeg"
                            self.send_response(HTTPStatus.OK)
                            self.send_header("Content-Type", mime)
                            self.send_header("Content-Length", str(len(data)))
                            self.send_header("Cache-Control", "public, max-age=86400")
                            self.end_headers()
                            self.wfile.write(data)
                            return
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return

                if path == "/api/wallpaper":
                    if monitor.has_custom_wallpaper:
                        data = monitor.custom_wallpaper_path.read_bytes()
                        mime = _detect_image_mime(data) or "image/jpeg"
                        self.send_response(HTTPStatus.OK)
                        self.send_header("Content-Type", mime)
                        self.send_header("Content-Length", str(len(data)))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return

                if path == "/api/status":
                    self._send_json(monitor.get_snapshot())
                    return

                if path == "/api/scan":
                    self._send_json(monitor.scan_hid_devices())
                    return

                if path == "/api/update/check":
                    self._send_json(check_for_updates())
                    return

                if path == "/api/events":
                    self._handle_sse()
                    return

                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

            def do_DELETE(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path == "/api/wallpaper":
                    monitor.delete_custom_wallpaper()
                    self._send_json({"ok": True})
                    return
                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                path = parsed.path

                if path == "/api/refresh":
                    snapshot = monitor.trigger_refresh()
                    self._send_json(snapshot)
                    return

                if path == "/api/config":
                    try:
                        updates = self._read_json_body()
                    except Exception:
                        self._send_json({"error": "Invalid JSON"}, status=HTTPStatus.BAD_REQUEST)
                        return
                    cfg = monitor.save_config(updates)
                    self._send_json({"ok": True, "config": cfg.to_dict()})
                    return

                if path == "/api/wallpaper":
                    try:
                        length = int(self.headers.get("Content-Length") or 0)
                        if length <= 0 or length > int(MAX_WALLPAPER_BYTES * 1.45):
                            self._send_json({"ok": False, "error": "Image too large (max 10 MB)"}, status=HTTPStatus.BAD_REQUEST)
                            return
                        raw_body = self.rfile.read(length)
                        payload = json.loads(raw_body.decode("utf-8"))
                        data_url = str(payload.get("data_url", ""))
                        if "," not in data_url:
                            self._send_json({"ok": False, "error": "Invalid image payload"}, status=HTTPStatus.BAD_REQUEST)
                            return
                        img_bytes = base64.b64decode(data_url.split(",", 1)[1], validate=True)
                        if len(img_bytes) > MAX_WALLPAPER_BYTES or _detect_image_mime(img_bytes) is None:
                            self._send_json({"ok": False, "error": "Unsupported image format (use PNG, JPG, WebP, or GIF)"}, status=HTTPStatus.BAD_REQUEST)
                            return
                        monitor.save_custom_wallpaper(img_bytes)
                        self._send_json({"ok": True})
                    except Exception as exc:
                        self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                    return

                if path == "/api/update/apply":
                    result = apply_update()
                    self._send_json(result, status=HTTPStatus.OK if result.get("ok") else HTTPStatus.BAD_REQUEST)
                    if result.get("ok"):
                        if result.get("self_restarting") and on_update_exit:
                            threading.Timer(0.35, on_update_exit).start()
                        elif on_restart_request:
                            threading.Timer(0.35, on_restart_request).start()
                    return

                if path == "/api/shutdown":
                    self._send_json({"ok": True})
                    if on_update_exit:
                        threading.Timer(0.15, on_update_exit).start()
                    elif on_shutdown_request:
                        threading.Thread(target=on_shutdown_request, daemon=True).start()
                    return

                self._send_json({"error": "Not found"}, status=HTTPStatus.NOT_FOUND)

            def _handle_sse(self) -> None:
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                sub = monitor.subscribe()
                try:
                    initial = f"data: {json.dumps(monitor.get_snapshot())}\n\n".encode("utf-8")
                    self.wfile.write(initial)
                    self.wfile.flush()

                    while True:
                        try:
                            payload = sub.get(timeout=15.0)
                            if payload is None:
                                break
                            chunk = f"data: {json.dumps(payload)}\n\n".encode("utf-8")
                        except queue.Empty:
                            chunk = b": keepalive\n\n"
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    monitor.unsubscribe(sub)

        class SafeThreadingHTTPServer(ThreadingHTTPServer):
            # Never enable SO_REUSEADDR on Windows: Windows allows two servers to share the same port,
            # which causes stale background instances to hijack requests after updates.
            allow_reuse_address = platform.system() != "Windows"
            daemon_threads = True

        self._httpd = SafeThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, name="dashboard-http", daemon=True)
        self._thread.start()
        return self.url

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
