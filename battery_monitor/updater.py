"""In-app GitHub update checker and one-click updater (supports Git, ZIP, and standalone Windows .exe)."""

from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import __version__

GITHUB_OWNER = "UmarAfzal1337"
GITHUB_REPO = "wireless-battery-monitor"
GITHUB_BRANCH = "main"
REPO_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
RELEASES_URL = f"{REPO_URL}/releases/latest"
LATEST_RELEASE_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
COMMITS_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/commits/{GITHUB_BRANCH}"
RAW_INIT_URL = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/{GITHUB_BRANCH}/battery_monitor/__init__.py"
ARCHIVE_ZIP_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"
EXE_ASSET_NAME = "WirelessBatteryMonitor.exe"

_USER_AGENT = f"WirelessBatteryMonitor/{__version__}"


def default_repo_dir() -> Path:
    """Return the root directory containing the `battery_monitor` package."""
    return Path(__file__).resolve().parent.parent


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v1.4.0' or '1.4.0' into a comparable integer tuple."""
    nums = re.findall(r"\d+", version or "")
    return tuple(int(n) for n in nums) if nums else (0,)


def extract_version_from_init(source: str) -> str | None:
    match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', source)
    return match.group(1).strip() if match else None


def get_local_git_sha(repo_dir: Path | None = None) -> str | None:
    root = repo_dir or default_repo_dir()
    if not (root / ".git").exists() or not shutil.which("git"):
        return None
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            return proc.stdout.strip()
    except Exception:
        pass
    return None


def _http_get_bytes(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "application/vnd.github+json",
            "Cache-Control": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def is_update_available(
    current_version: str,
    remote_version: str | None,
    current_sha: str | None,
    remote_sha: str | None,
) -> bool:
    """Determine if a newer version or commit is available on GitHub."""
    if remote_version and parse_version_tuple(remote_version) > parse_version_tuple(current_version):
        return True
    if remote_version and parse_version_tuple(remote_version) < parse_version_tuple(current_version):
        return False
    if current_sha and remote_sha and not remote_sha.startswith(current_sha) and not current_sha.startswith(remote_sha):
        return True
    return False


def _find_exe_asset_url(release_data: dict[str, Any]) -> str | None:
    for asset in release_data.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.lower() == EXE_ASSET_NAME.lower() and url:
            return url
    for asset in release_data.get("assets") or []:
        name = str(asset.get("name") or "")
        url = str(asset.get("browser_download_url") or "")
        if name.lower().endswith(".exe") and url:
            return url
    return None


def check_for_updates(
    repo_dir: Path | None = None,
    fetch_fn: Callable[[str, float], bytes] = _http_get_bytes,
    timeout: float = 8.0,
    frozen_override: bool | None = None,
) -> dict[str, Any]:
    """Query GitHub for the latest release (for .exe) or commit (for git/zip) and compare locally."""
    is_frozen = bool(getattr(sys, "frozen", False)) if frozen_override is None else frozen_override

    if is_frozen:
        return _check_exe_release_update(fetch_fn=fetch_fn, timeout=timeout)

    root = repo_dir or default_repo_dir()
    local_sha = get_local_git_sha(root)
    install_method = "git" if (root / ".git").exists() and shutil.which("git") else "zip"

    try:
        commit_raw = fetch_fn(COMMITS_API_URL, timeout)
        commit_data = json.loads(commit_raw.decode("utf-8"))
        remote_sha = str(commit_data.get("sha") or "")
        commit_obj = commit_data.get("commit") or {}
        commit_message = str(commit_obj.get("message") or "").splitlines()[0].strip()
        commit_date = str((commit_obj.get("committer") or {}).get("date") or "")
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Could not reach GitHub ({exc})",
            "current_version": __version__,
            "current_sha": local_sha[:7] if local_sha else None,
            "update_available": False,
            "repo_url": REPO_URL,
            "can_auto_update": True,
            "install_method": install_method,
        }

    remote_version: str | None = None
    try:
        init_src = fetch_fn(RAW_INIT_URL, timeout).decode("utf-8", errors="replace")
        remote_version = extract_version_from_init(init_src)
    except Exception:
        remote_version = None

    available = is_update_available(__version__, remote_version, local_sha, remote_sha)

    return {
        "ok": True,
        "error": None,
        "current_version": __version__,
        "remote_version": remote_version or __version__,
        "current_sha": local_sha[:7] if local_sha else None,
        "remote_sha": remote_sha[:7] if remote_sha else None,
        "update_available": available,
        "commit_message": commit_message,
        "commit_date": commit_date,
        "repo_url": REPO_URL,
        "can_auto_update": True,
        "install_method": install_method,
    }


def _check_exe_release_update(
    fetch_fn: Callable[[str, float], bytes] = _http_get_bytes,
    timeout: float = 8.0,
) -> dict[str, Any]:
    try:
        raw = fetch_fn(LATEST_RELEASE_API_URL, timeout)
        rel = json.loads(raw.decode("utf-8"))
        tag = str(rel.get("tag_name") or "").lstrip("vV").strip()
        name = str(rel.get("name") or f"v{tag}").strip()
        html_url = str(rel.get("html_url") or RELEASES_URL)
        exe_url = _find_exe_asset_url(rel)
        published = str(rel.get("published_at") or "")
    except Exception as exc:
        return {
            "ok": False,
            "error": f"Could not check GitHub Releases ({exc})",
            "current_version": __version__,
            "current_sha": None,
            "update_available": False,
            "repo_url": RELEASES_URL,
            "can_auto_update": False,
            "install_method": "exe",
        }

    available = is_update_available(__version__, tag or None, None, None)
    return {
        "ok": True,
        "error": None,
        "current_version": __version__,
        "remote_version": tag or __version__,
        "current_sha": None,
        "remote_sha": None,
        "update_available": available,
        "commit_message": name,
        "commit_date": published,
        "repo_url": html_url,
        "download_url": exe_url,
        "can_auto_update": bool(exe_url and platform.system() == "Windows"),
        "install_method": "exe",
    }


def extract_zip_safely(zip_bytes: bytes, dest_dir: Path) -> int:
    """Safely extract a GitHub archive zip into dest_dir, stripping the top-level repo folder."""
    dest_resolved = dest_dir.resolve()
    extracted = 0
    skip_prefixes = (".venv/", ".git/", "__pycache__/")

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            parts = Path(member.filename).parts
            if len(parts) <= 1:
                continue
            rel = Path(*parts[1:])
            rel_posix = rel.as_posix()
            if any(rel_posix.startswith(p) for p in skip_prefixes):
                continue
            target = (dest_resolved / rel).resolve()
            if not str(target).startswith(str(dest_resolved)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted += 1
    return extracted


def _apply_exe_update(fetch_fn: Callable[[str, float], bytes] = _http_get_bytes) -> dict[str, Any]:
    check = _check_exe_release_update(fetch_fn=fetch_fn, timeout=10.0)
    if not check.get("ok"):
        return {"ok": False, "method": "exe", "error": check.get("error") or "Release lookup failed"}
    download_url = check.get("download_url")
    if not download_url:
        return {"ok": False, "method": "exe", "error": "No Windows .exe asset found in the latest GitHub Release."}

    current_exe = Path(sys.executable).resolve()
    staged_exe = current_exe.with_suffix(".exe.new")

    try:
        payload = fetch_fn(download_url, 90.0)
        if len(payload) < 500_000 or not payload.startswith(b"MZ"):
            return {"ok": False, "method": "exe", "error": "Downloaded file does not look like a valid Windows executable."}
        staged_exe.write_bytes(payload)
    except Exception as exc:
        return {"ok": False, "method": "exe", "error": f"Failed to download new executable: {exc}"}

    # Launch a tiny hidden batch helper that waits for this PID to exit, swaps the .exe, and relaunches
    helper_bat = Path(tempfile.gettempdir()) / f"wbm_update_{os.getpid()}.bat"
    pid = os.getpid()
    bat_script = (
        "@echo off\r\n"
        f":waitloop\r\n"
        f'tasklist /FI "PID eq {pid}" 2>NUL | find /I "{pid}" >NUL\r\n'
        "if not errorlevel 1 (\r\n"
        "  ping -n 2 127.0.0.1 >NUL\r\n"
        "  goto waitloop\r\n"
        ")\r\n"
        f'move /Y "{staged_exe}" "{current_exe}" >NUL\r\n'
        f'start "" "{current_exe}" --no-open\r\n'
        'del "%~f0"\r\n'
    )
    helper_bat.write_text(bat_script, encoding="utf-8")

    subprocess.Popen(
        ["cmd.exe", "/c", str(helper_bat)],
        creationflags=(
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        ),
    )
    return {
        "ok": True,
        "method": "exe",
        "self_restarting": True,
        "message": f"Downloaded v{check.get('remote_version')} — replacing executable and restarting.",
    }


def apply_update(
    repo_dir: Path | None = None,
    fetch_fn: Callable[[str, float], bytes] = _http_get_bytes,
) -> dict[str, Any]:
    """Apply the latest update via standalone .exe release swap, git pull, or GitHub zip archive."""
    if getattr(sys, "frozen", False):
        return _apply_exe_update(fetch_fn=fetch_fn)

    root = repo_dir or default_repo_dir()
    is_git = (root / ".git").exists() and bool(shutil.which("git"))
    method = "git" if is_git else "zip"

    if is_git:
        try:
            proc = subprocess.run(
                ["git", "pull", "--ff-only", "origin", GITHUB_BRANCH],
                cwd=str(root),
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip() or "git pull failed"
                return {"ok": False, "method": "git", "error": detail}
            message = (proc.stdout or "Updated via git pull").strip()
        except Exception as exc:
            return {"ok": False, "method": "git", "error": str(exc)}
    else:
        try:
            archive = fetch_fn(ARCHIVE_ZIP_URL, 25.0)
            count = extract_zip_safely(archive, root)
            message = f"Downloaded and updated {count} files from GitHub"
        except Exception as exc:
            return {"ok": False, "method": "zip", "error": f"Zip update failed: {exc}"}

    req_file = root / "requirements.txt"
    if req_file.exists():
        try:
            subprocess.run(
                [sys.executable, "-m", "pip", "install", "-q", "-r", str(req_file)],
                cwd=str(root),
                capture_output=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except Exception:
            pass

    return {"ok": True, "method": method, "self_restarting": False, "message": message}


def spawn_restarted_process(repo_dir: Path | None = None, open_browser: bool = False) -> None:
    """Launch a fresh copy of Wireless Battery Monitor so the updated code takes over."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
        if not open_browser:
            cmd.append("--no-open")
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        root = repo_dir or default_repo_dir()
        cmd = [sys.executable, "-m", "battery_monitor"]
        if open_browser:
            cmd.append("--open")
        cwd = str(root)

    kwargs: dict[str, Any] = {"cwd": cwd}
    if platform.system() == "Windows":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        kwargs["start_new_session"] = True

    subprocess.Popen(cmd, **kwargs)
