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


def _ps_quote(value: str) -> str:
    """Wrap a string in single quotes for PowerShell, escaping embedded single quotes."""
    return "'" + value.replace("'", "''") + "'"


def clean_restart_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return an environment dictionary stripped of PyInstaller/Tk variables from the dying process.

    In PyInstaller --onefile builds, inheriting `_PYI_*`, `_MEIPASS*`, `TCL_LIBRARY`, or `TK_LIBRARY`
    into a newly launched executable makes the new bootloader point at the deleted temp folder and crash.
    """
    env = dict(os.environ if base_env is None else base_env)
    meipass = str(getattr(sys, "_MEIPASS", "") or "")

    drop_exact = {"_MEIPASS", "_MEIPASS2", "TCL_LIBRARY", "TK_LIBRARY", "PYTHONHOME", "PYTHONPATH"}
    for key in list(env.keys()):
        upper = key.upper()
        if upper in drop_exact or upper.startswith("_PYI_"):
            env.pop(key, None)

    if meipass:
        meipass_norm = os.path.normcase(os.path.normpath(meipass))
        for path_key in ("PATH", "Path"):
            if path_key in env:
                parts = env[path_key].split(os.pathsep)
                filtered = [
                    p for p in parts
                    if p and os.path.normcase(os.path.normpath(p)) != meipass_norm
                ]
                env[path_key] = os.pathsep.join(filtered)
    return env


def _windows_hidden_creationflags() -> int:
    """Return valid Windows creationflags for a hidden background child process.

    NOTE: DETACHED_PROCESS and CREATE_NO_WINDOW are mutually exclusive in Win32 CreateProcessW;
    never combine them or cmd.exe/powershell.exe child processes can fail silently.
    """
    return (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    )


def _find_powershell_exe() -> str | None:
    system_root = os.environ.get("SystemRoot") or os.environ.get("WINDIR") or r"C:\Windows"
    default_ps = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if default_ps.is_file():
        return str(default_ps)
    return shutil.which("powershell.exe") or shutil.which("powershell")


def build_windows_ps_updater_script(
    current_exe: Path,
    staged_exe: Path,
    child_pid: int,
    parent_pid: int,
    log_file: Path,
) -> str:
    """Build a resilient PowerShell helper script that waits/kills old PIDs, swaps the .exe, and relaunches."""
    target_q = _ps_quote(str(current_exe))
    staged_q = _ps_quote(str(staged_exe))
    workdir_q = _ps_quote(str(current_exe.parent))
    log_q = _ps_quote(str(log_file))

    return "\r\n".join(
        [
            "$ErrorActionPreference = 'SilentlyContinue'",
            f"$targetExe = {target_q}",
            f"$stagedExe = {staged_q}",
            f"$workDir   = {workdir_q}",
            f"$logFile   = {log_q}",
            f"$childPid  = {int(child_pid)}",
            f"$parentPid = {int(parent_pid)}",
            "",
            "function Write-Log([string]$msg) {",
            "    try {",
            "        $dir = Split-Path -Parent $logFile",
            "        if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }",
            "        $ts = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss.fff')",
            '        Add-Content -LiteralPath $logFile -Value "[$ts] $msg" -Encoding UTF8',
            "    } catch {}",
            "}",
            "",
            'Write-Log "Updater started (childPid=$childPid, parentPid=$parentPid, target=$targetExe)"',
            "",
            "# 1. Wait up to 4s for Python child process to exit cleanly, then force-stop if stuck",
            "for ($i = 0; $i -lt 16; $i++) {",
            "    if (-not (Get-Process -Id $childPid -ErrorAction SilentlyContinue)) { break }",
            "    Start-Sleep -Milliseconds 250",
            "}",
            "if (Get-Process -Id $childPid -ErrorAction SilentlyContinue) {",
            '    Write-Log "Force-stopping child PID $childPid"',
            "    Stop-Process -Id $childPid -Force -ErrorAction SilentlyContinue",
            "    Start-Sleep -Milliseconds 300",
            "}",
            "",
            "# 2. Wait for PyInstaller onefile parent bootloader (if same executable) to finish cleanup and exit",
            "if ($parentPid -gt 0 -and $parentPid -ne $childPid) {",
            "    $parentProc = Get-Process -Id $parentPid -ErrorAction SilentlyContinue",
            "    if ($parentProc -and $parentProc.Path -and ($parentProc.Path.ToLowerInvariant() -eq $targetExe.ToLowerInvariant())) {",
            '        Write-Log "Waiting for bootloader PID $parentPid"',
            "        for ($i = 0; $i -lt 20; $i++) {",
            "            if (-not (Get-Process -Id $parentPid -ErrorAction SilentlyContinue)) { break }",
            "            Start-Sleep -Milliseconds 250",
            "        }",
            "        if (Get-Process -Id $parentPid -ErrorAction SilentlyContinue) {",
            '            Write-Log "Force-stopping bootloader PID $parentPid"',
            "            Stop-Process -Id $parentPid -Force -ErrorAction SilentlyContinue",
            "            Start-Sleep -Milliseconds 300",
            "        }",
            "    }",
            "}",
            "",
            "# 3. Stop any other lingering instance running from the exact same executable path",
            "$others = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {",
            "    $_.Id -ne $PID -and $_.Path -and ($_.Path.ToLowerInvariant() -eq $targetExe.ToLowerInvariant())",
            "})",
            "foreach ($p in $others) {",
            '    Write-Log "Stopping lingering instance PID $($p.Id)"',
            "    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue",
            "}",
            "if ($others.Count -gt 0) { Start-Sleep -Milliseconds 400 }",
            "",
            "# 4. Replace target executable with retries (handles bootloader cleanup & AV locks)",
            "$swapped = $false",
            "for ($attempt = 1; $attempt -le 40; $attempt++) {",
            "    if (-not (Test-Path -LiteralPath $stagedExe)) {",
            "        $swapped = Test-Path -LiteralPath $targetExe",
            "        break",
            "    }",
            "    try {",
            "        Move-Item -LiteralPath $stagedExe -Destination $targetExe -Force -ErrorAction Stop",
            "        $swapped = $true",
            '        Write-Log "Replaced executable via Move-Item on attempt $attempt"',
            "        break",
            "    } catch {",
            "        try {",
            "            Copy-Item -LiteralPath $stagedExe -Destination $targetExe -Force -ErrorAction Stop",
            "            Remove-Item -LiteralPath $stagedExe -Force -ErrorAction SilentlyContinue",
            "            $swapped = $true",
            '            Write-Log "Replaced executable via Copy-Item on attempt $attempt"',
            "            break",
            "        } catch {",
            "            if ($attempt -eq 1 -or ($attempt % 10) -eq 0) {",
            '                Write-Log "Swap attempt $attempt failed: $($_.Exception.Message)"',
            "            }",
            "        }",
            "    }",
            "    Start-Sleep -Milliseconds 500",
            "}",
            "",
            "if (-not $swapped) {",
            '    Write-Log "ERROR: Could not replace $targetExe after 40 attempts"',
            "}",
            "",
            "# 5. Clear PyInstaller/Tk env vars before launching updated binary",
            "foreach ($name in @('_MEIPASS', '_MEIPASS2', 'TCL_LIBRARY', 'TK_LIBRARY', 'PYTHONHOME', 'PYTHONPATH')) {",
            '    Remove-Item "Env:$name" -ErrorAction SilentlyContinue',
            "}",
            "Get-ChildItem Env: | Where-Object { $_.Name -like '_PYI_*' } | ForEach-Object {",
            '    Remove-Item "Env:$($_.Name)" -ErrorAction SilentlyContinue',
            "}",
            "",
            "# 6. Relaunch updated application with --post-update",
            "Start-Sleep -Milliseconds 300",
            "if (Test-Path -LiteralPath $targetExe) {",
            '    Write-Log "Launching updated executable: $targetExe --post-update"',
            "    try {",
            "        Start-Process -FilePath $targetExe -ArgumentList '--post-update' -WorkingDirectory $workDir -ErrorAction Stop",
            '        Write-Log "Launch succeeded"',
            "    } catch {",
            '        Write-Log "ERROR launching updated executable: $($_.Exception.Message)"',
            "    }",
            "}",
            "",
            "Remove-Item -LiteralPath $PSCommandPath -Force -ErrorAction SilentlyContinue",
            "",
        ]
    )


def build_windows_bat_updater_script(
    current_exe: Path,
    staged_exe: Path,
    child_pid: int,
    parent_pid: int,
) -> str:
    """Fallback cmd.exe batch updater if PowerShell is unavailable."""
    return (
        "@echo off\r\n"
        "chcp 65001 >NUL\r\n"
        "setlocal EnableDelayedExpansion\r\n"
        "set /a waitcount=0\r\n"
        ":waitloop\r\n"
        f'tasklist /NH /FO CSV /FI "PID eq {int(child_pid)}" 2>NUL | find /I "{int(child_pid)}" >NUL\r\n'
        "if not errorlevel 1 (\r\n"
        "  set /a waitcount+=1\r\n"
        "  if !waitcount! GEQ 5 (\r\n"
        f"    taskkill /F /PID {int(child_pid)} >NUL 2>&1\r\n"
        "  ) else (\r\n"
        "    ping -n 2 127.0.0.1 >NUL\r\n"
        "    goto waitloop\r\n"
        "  )\r\n"
        ")\r\n"
        "set /a tries=0\r\n"
        ":swaploop\r\n"
        f'move /Y "{staged_exe}" "{current_exe}" >NUL 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "  set /a tries+=1\r\n"
        "  if !tries! LSS 30 (\r\n"
        "    ping -n 2 127.0.0.1 >NUL\r\n"
        "    goto swaploop\r\n"
        "  )\r\n"
        ")\r\n"
        f'start "" /D "{current_exe.parent}" "{current_exe}" --post-update\r\n'
        'del "%~f0"\r\n'
    )


def _updater_log_path() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return base / "WirelessBatteryMonitor" / "updater.log"
    return Path(tempfile.gettempdir()) / "wbm_updater.log"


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
    except PermissionError:
        return {
            "ok": False,
            "method": "exe",
            "error": (
                f"Cannot write to {current_exe.parent}. Move {current_exe.name} to a writable folder "
                "(like Desktop or Downloads) or run as Administrator."
            ),
        }
    except Exception as exc:
        return {"ok": False, "method": "exe", "error": f"Failed to download new executable: {exc}"}

    child_pid = os.getpid()
    parent_pid = os.getppid()
    log_file = _updater_log_path()
    clean_env = clean_restart_env()

    ps_exe = _find_powershell_exe()
    if ps_exe:
        helper_ps1 = Path(tempfile.gettempdir()) / f"wbm_update_{child_pid}.ps1"
        ps_script = build_windows_ps_updater_script(
            current_exe=current_exe,
            staged_exe=staged_exe,
            child_pid=child_pid,
            parent_pid=parent_pid,
            log_file=log_file,
        )
        # UTF-8 with BOM so Windows PowerShell 5.1 handles non-ASCII paths properly
        helper_ps1.write_text(ps_script, encoding="utf-8-sig")
        cmd = [
            ps_exe,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(helper_ps1),
        ]
    else:
        helper_bat = Path(tempfile.gettempdir()) / f"wbm_update_{child_pid}.bat"
        bat_script = build_windows_bat_updater_script(
            current_exe=current_exe,
            staged_exe=staged_exe,
            child_pid=child_pid,
            parent_pid=parent_pid,
        )
        helper_bat.write_text(bat_script, encoding="utf-8")
        cmd = ["cmd.exe", "/c", str(helper_bat)]

    try:
        subprocess.Popen(
            cmd,
            cwd=str(tempfile.gettempdir()),
            env=clean_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=_windows_hidden_creationflags(),
        )
    except Exception as exc:
        return {"ok": False, "method": "exe", "error": f"Failed to launch update helper: {exc}"}

    return {
        "ok": True,
        "method": "exe",
        "self_restarting": True,
        "target_version": check.get("remote_version"),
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


def spawn_restarted_process(
    repo_dir: Path | None = None,
    open_browser: bool = False,
    post_update: bool = False,
) -> None:
    """Launch a fresh copy of Wireless Battery Monitor so the updated code takes over."""
    if getattr(sys, "frozen", False):
        cmd = [sys.executable]
        if post_update:
            cmd.append("--post-update")
        elif not open_browser:
            cmd.append("--no-open")
        cwd = str(Path(sys.executable).resolve().parent)
    else:
        root = repo_dir or default_repo_dir()
        cmd = [sys.executable, "-m", "battery_monitor"]
        if post_update:
            cmd.append("--post-update")
        elif open_browser:
            cmd.append("--open")
        cwd = str(root)

    kwargs: dict[str, Any] = {
        "cwd": cwd,
        "env": clean_restart_env(),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if platform.system() == "Windows":
        kwargs["creationflags"] = _windows_hidden_creationflags()
    else:
        kwargs["start_new_session"] = True

    subprocess.Popen(cmd, **kwargs)

