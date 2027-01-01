"""Cross-platform native desktop notifications for low-battery alerts."""

from __future__ import annotations

import platform
import shutil
import subprocess


def send_desktop_notification(title: str, message: str, urgent: bool = False) -> bool:
    """Send a best-effort native OS notification without extra heavy dependencies."""
    system = platform.system()
    try:
        if system == "Windows":
            return _notify_windows(title, message)
        if system == "Linux":
            return _notify_linux(title, message, urgent=urgent)
        if system == "Darwin":
            return _notify_macos(title, message)
    except Exception:
        return False
    return False


def _notify_windows(title: str, message: str) -> bool:
    safe_title = title.replace("'", "''")
    safe_msg = message.replace("'", "''")
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
        "[Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$nodes = $xml.GetElementsByTagName('text');"
        f"$nodes.Item(0).AppendChild($xml.CreateTextNode('{safe_title}')) > $null;"
        f"$nodes.Item(1).AppendChild($xml.CreateTextNode('{safe_msg}')) > $null;"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($xml);"
        "$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Wireless Battery Monitor');"
        "$notifier.Show($toast);"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True,
        timeout=5,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return proc.returncode == 0


def _notify_linux(title: str, message: str, urgent: bool = False) -> bool:
    notify_send = shutil.which("notify-send")
    if not notify_send:
        return False
    urgency = "critical" if urgent else "normal"
    proc = subprocess.run(
        [notify_send, "-u", urgency, "-a", "Wireless Battery Monitor", title, message],
        capture_output=True,
        timeout=5,
    )
    return proc.returncode == 0


def _notify_macos(title: str, message: str) -> bool:
    safe_title = title.replace('"', '\\"')
    safe_msg = message.replace('"', '\\"')
    proc = subprocess.run(
        ["osascript", "-e", f'display notification "{safe_msg}" with title "{safe_title}"'],
        capture_output=True,
        timeout=5,
    )
    return proc.returncode == 0
