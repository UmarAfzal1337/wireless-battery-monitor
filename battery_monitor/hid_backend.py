"""Cross-platform HID backend wrapper supporting both `hidapi` (cython-hidapi) and `pyhidapi`."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class HidDeviceInfo:
    vendor_id: int
    product_id: int
    path: bytes | str
    interface_number: int = -1
    usage_page: int = 0
    usage: int = 0
    manufacturer_string: str = ""
    product_string: str = ""
    serial_number: str = ""

    @property
    def vid_hex(self) -> str:
        return f"{self.vendor_id:04X}"

    @property
    def pid_hex(self) -> str:
        return f"{self.product_id:04X}"

    @property
    def vid_pid(self) -> str:
        return f"{self.vid_hex}:{self.pid_hex}"

    def to_dict(self) -> dict[str, Any]:
        path_str = self.path.decode("utf-8", errors="replace") if isinstance(self.path, bytes) else str(self.path)
        return {
            "vid": self.vid_hex,
            "pid": self.pid_hex,
            "vid_pid": self.vid_pid,
            "interface_number": self.interface_number,
            "usage_page": f"0x{self.usage_page:04X}",
            "usage": f"0x{self.usage:04X}",
            "manufacturer": self.manufacturer_string,
            "product": self.product_string,
            "path": path_str,
        }


class HidHandle(Protocol):
    def send_feature_report(self, data: bytes) -> int: ...
    def get_feature_report(self, report_id: int, length: int) -> bytes: ...
    def write(self, data: bytes) -> int: ...
    def read(self, length: int, timeout_ms: int = 500) -> bytes: ...
    def close(self) -> None: ...


class HidBackend(Protocol):
    @property
    def available(self) -> bool: ...
    @property
    def error_message(self) -> str | None: ...
    def enumerate(self, vendor_id: int = 0, product_id: int = 0) -> list[HidDeviceInfo]: ...
    def open_path(self, path: bytes | str) -> HidHandle: ...


class _CythonHidHandle:
    """Adapter for `hidapi` (`hid.device()`)."""

    def __init__(self, dev: Any) -> None:
        self._dev = dev

    def send_feature_report(self, data: bytes) -> int:
        return int(self._dev.send_feature_report(list(data)))

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        raw = self._dev.get_feature_report(report_id, length)
        return bytes(raw) if raw else b""

    def write(self, data: bytes) -> int:
        return int(self._dev.write(list(data)))

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        raw = self._dev.read(length, timeout_ms)
        return bytes(raw) if raw else b""

    def close(self) -> None:
        try:
            self._dev.close()
        except Exception:
            pass


class _PyHidHandle:
    """Adapter for `hid` (`hid.Device(path=...)`)."""

    def __init__(self, dev: Any) -> None:
        self._dev = dev

    def send_feature_report(self, data: bytes) -> int:
        return int(self._dev.send_feature_report(bytes(data)))

    def get_feature_report(self, report_id: int, length: int) -> bytes:
        raw = self._dev.get_feature_report(report_id, length)
        return bytes(raw) if raw else b""

    def write(self, data: bytes) -> int:
        return int(self._dev.write(bytes(data)))

    def read(self, length: int, timeout_ms: int = 500) -> bytes:
        raw = self._dev.read(length, timeout=timeout_ms)
        return bytes(raw) if raw else b""

    def close(self) -> None:
        try:
            self._dev.close()
        except Exception:
            pass


class SystemHidBackend:
    """Real HID backend using whichever `hid` binding (`hidapi` or `pyhidapi`) is installed."""

    def __init__(self) -> None:
        self._hid: Any = None
        self._error: str | None = None
        try:
            import hid  # type: ignore[import-not-found]

            self._hid = hid
        except Exception as exc:
            self._error = f"HID library unavailable ({exc}). Install with: pip install hidapi"

    @property
    def available(self) -> bool:
        return self._hid is not None

    @property
    def error_message(self) -> str | None:
        return self._error

    def enumerate(self, vendor_id: int = 0, product_id: int = 0) -> list[HidDeviceInfo]:
        if not self._hid:
            return []
        try:
            entries = self._hid.enumerate(vendor_id, product_id)
        except Exception:
            return []
        devices: list[HidDeviceInfo] = []
        for item in entries:
            devices.append(
                HidDeviceInfo(
                    vendor_id=int(item.get("vendor_id", 0) or 0),
                    product_id=int(item.get("product_id", 0) or 0),
                    path=item.get("path", b""),
                    interface_number=int(item["interface_number"]) if item.get("interface_number") is not None else -1,
                    usage_page=int(item.get("usage_page", 0) or 0),
                    usage=int(item.get("usage", 0) or 0),
                    manufacturer_string=str(item.get("manufacturer_string") or ""),
                    product_string=str(item.get("product_string") or ""),
                    serial_number=str(item.get("serial_number") or ""),
                )
            )
        return devices

    def open_path(self, path: bytes | str) -> HidHandle:
        if not self._hid:
            raise RuntimeError(self._error or "HID backend unavailable")
        if hasattr(self._hid, "device"):
            dev = self._hid.device()
            raw_path = path.encode("utf-8") if isinstance(path, str) else path
            dev.open_path(raw_path)
            return _CythonHidHandle(dev)
        if hasattr(self._hid, "Device"):
            raw_path = path.encode("utf-8") if isinstance(path, str) else path
            dev = self._hid.Device(path=raw_path)
            return _PyHidHandle(dev)
        raise RuntimeError("Unsupported `hid` module API")
