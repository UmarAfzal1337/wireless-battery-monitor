"""In-app GitHub update checker and one-click updater for Wireless Battery Monitor."""

from __future__ import annotations

import io
import json
import platform
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Callable

from . import __version__

GITHUB_OWNER = "UmarAfzal1337"
GITHUB_REPO = "wireless-battery-monitor"
GITHUB_BRANCH = "main"
REPO_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
COMMITS_API_URL = f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/commits/{GITHUB_BRANCH}"
RAW_INIT_URL = f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/{GITHUB_BRANCH}/battery_monitor/__init__.py"
ARCHIVE_ZIP_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/archive/refs/heads/{GITHUB_BRANCH}.zip"

_USER_AGENT = f"WirelessBatteryMonitor/{__version__}"


def default_repo_dir() -> Path:
    """Return the root directory containing the `battery_monitor` package."""
    return Path(__file__).resolve().parent.parent


def parse_version_tuple(version: str) -> tuple[int, ...]:
    """Parse a semantic version string like '1.3.0' into a comparable integer tuple."""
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


def check_for_updates(
    repo_dir: Path | None = None,
    fetch_fn: Callable[[str, float], bytes] = _http_get_bytes,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Query GitHub for the latest version/commit on main and compare with the local install."""
    root = repo_dir or default_repo_dir()
    local_sha = get_local_git_sha(root)
    is_frozen = bool(getattr(sys, "frozen", False))
    install_method = "exe" if is_frozen else ("git" if (root / ".git").exists() and shutil.which("git") else "zip")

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
            "can_auto_update": not is_frozen,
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
        "can_auto_update": not is_frozen,
        "install_method": install_method,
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


def apply_update(
    repo_dir: Path | None = None,
    fetch_fn: Callable[[str, float], bytes] = _http_get_bytes,
) -> dict[str, Any]:
    """Pull the latest code via git (or GitHub zip archive) and sync dependencies."""
    if getattr(sys, "frozen", False):
        return {
            "ok": False,
            "error": "Standalone .exe builds cannot self-update automatically. Download the latest version from GitHub.",
            "repo_url": REPO_URL,
        }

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

    # Sync Python dependencies if requirements.txt exists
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

    return {"ok": True, "method": method, "message": message}


def spawn_restarted_process(repo_dir: Path | None = None, open_browser: bool = False) -> None:
    """Launch a fresh copy of Wireless Battery Monitor so the updated code takes over."""
    root = repo_dir or default_repo_dir()
    cmd = [sys.executable, "-m", "battery_monitor"]
    if open_browser:
        cmd.append("--open")

    kwargs: dict[str, Any] = {"cwd": str(root)}
    if platform.system() == "Windows":
        kwargs["creationflags"] = (
            getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        kwargs["start_new_session"] = True

    subprocess.Popen(cmd, **kwargs)
