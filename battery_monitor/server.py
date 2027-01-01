"""Local-only HTTP server and SSE live event stream for the Wireless Battery Monitor dashboard."""

from __future__ import annotations

import json
import queue
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .monitor import BatteryMonitorService

WEB_DIR = Path(__file__).parent / "web"


class LocalDashboardServer:
    """Serves the offline-first local dashboard and JSON/SSE API on 127.0.0.1."""

    def __init__(self, monitor: BatteryMonitorService, host: str = "127.0.0.1", port: int = 47821) -> None:
        self.monitor = monitor
        self.host = host
        self.port = port
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        actual_port = self._httpd.server_address[1] if self._httpd else self.port
        return f"http://{self.host}:{actual_port}"

    def start(self) -> str:
        monitor = self.monitor
        index_html_path = WEB_DIR / "index.html"

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                # Silence noisy per-request stderr logs in background tray mode
                return

            def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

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
                    self.send_response(HTTPStatus.OK)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html)))
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    self.wfile.write(html)
                    return

                if path == "/api/status":
                    self._send_json(monitor.get_snapshot())
                    return

                if path == "/api/scan":
                    self._send_json(monitor.scan_hid_devices())
                    return

                if path == "/api/events":
                    self._handle_sse()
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
                            chunk = f"data: {json.dumps(payload)}\n\n".encode("utf-8")
                        except queue.Empty:
                            chunk = b": keepalive\n\n"
                        self.wfile.write(chunk)
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    monitor.unsubscribe(sub)

        class ReusableThreadingHTTPServer(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._httpd = ReusableThreadingHTTPServer((self.host, self.port), Handler)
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
