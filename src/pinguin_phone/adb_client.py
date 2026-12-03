"""ADB & MTP device detection and wired file transfer operations."""

from __future__ import annotations

import hashlib
import os
import posixpath
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .models import (
    AndroidDevice,
    DeviceSnapshot,
    DeviceState,
    MtpMount,
    RemoteFileEntry,
)
from .sysdeps import find_adb, get_tool_status

TransferProgressCallback = Callable[[str, Optional[float]], None]

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif",
    ".bmp",
    ".heic",
    ".heif",
    ".avif",
}

PROTECTED_REMOTE_PATHS = {
    "/",
    "/sdcard",
    "/sdcard/",
    "/storage",
    "/storage/emulated",
    "/storage/emulated/0",
    "/storage/self",
    "/storage/self/primary",
}

_LS_ISO_RE = re.compile(
    r"^(?P<perms>[dlcbps\-][rwxstST\-]{9})\s+"
    r"(?:\d+\s+)?"
    r"\S+\s+\S+\s+"
    r"(?P<size>\d+)\s+"
    r"(?P<date>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})\s+"
    r"(?P<name>.+)$"
)

_LS_POSIX_RE = re.compile(
    r"^(?P<perms>[dlcbps\-][rwxstST\-]{9})\s+"
    r"(?:\d+\s+)?"
    r"\S+\s+\S+\s+"
    r"(?P<size>\d+)\s+"
    r"(?P<date>[A-Z][a-z]{2}\s+\d{1,2}\s+(?:\d{2}:\d{2}|\d{4}))\s+"
    r"(?P<name>.+)$"
)


def _run_adb(
    adb_path: str,
    args: List[str],
    serial: Optional[str] = None,
    timeout: int = 15,
) -> subprocess.CompletedProcess[str]:
    cmd = [adb_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(args)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def parse_adb_devices_output(text: str) -> List[Tuple[str, DeviceState, Dict[str, str]]]:
    """Parse `adb devices -l` output into (serial, state, metadata) tuples."""
    results: List[Tuple[str, DeviceState, Dict[str, str]]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("*") or line.lower().startswith("list of devices"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial = parts[0]
        raw_state = parts[1].lower()
        if raw_state == "device":
            state = DeviceState.READY
        elif raw_state == "unauthorized":
            state = DeviceState.UNAUTHORIZED
        elif raw_state == "offline":
            state = DeviceState.OFFLINE
        else:
            state = DeviceState.DISCONNECTED

        meta: Dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                k, v = token.split(":", 1)
                meta[k] = v
        results.append((serial, state, meta))
    return results


def parse_battery_dumpsys(text: str) -> Tuple[Optional[int], bool]:
    """Parse `adb shell dumpsys battery` output -> (level_percent, is_charging)."""
    level: Optional[int] = None
    charging = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("level:"):
            try:
                level = int(stripped.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif stripped.startswith(("AC powered:", "USB powered:", "Wireless powered:")):
            if stripped.split(":", 1)[1].strip().lower() == "true":
                charging = True
    return level, charging


def normalize_remote_path(path: str) -> str:
    """Normalize a POSIX path on Android."""
    if not path:
        return "/sdcard"
    cleaned = posixpath.normpath(path)
    if not cleaned.startswith("/"):
        cleaned = "/" + cleaned
    return cleaned


def parse_ls_output(output: str, parent_dir: str) -> List[RemoteFileEntry]:
    """Parse `adb shell ls -laL` output into sorted RemoteFileEntry objects."""
    base = normalize_remote_path(parent_dir)
    entries: List[RemoteFileEntry] = []

    for raw_line in output.splitlines():
        line = raw_line.rstrip("\r\n")
        if not line or line.startswith("total "):
            continue
        match = _LS_ISO_RE.match(line) or _LS_POSIX_RE.match(line)
        if not match:
            continue

        perms = match.group("perms")
        raw_name = match.group("name").strip()
        if " -> " in raw_name and perms.startswith("l"):
            raw_name = raw_name.split(" -> ", 1)[0].strip()

        if raw_name in (".", "..") or not raw_name:
            continue

        is_dir = perms.startswith("d")
        try:
            size = int(match.group("size"))
        except ValueError:
            size = 0
        modified = " ".join(match.group("date").split())
        full_path = posixpath.join(base, raw_name)
        entries.append(
            RemoteFileEntry(
                name=raw_name,
                path=full_path,
                is_dir=is_dir,
                size=0 if is_dir else size,
                modified=modified,
            )
        )

    entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
    return entries


def detect_mtp_mounts(gvfs_root: Optional[Path] = None) -> List[MtpMount]:
    """Detect GVFS MTP mounts (when phone is connected in File Transfer mode without ADB)."""
    root = gvfs_root or Path(f"/run/user/{os.getuid()}/gvfs")
    if not root.is_dir():
        return []
    mounts: List[MtpMount] = []
    try:
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            if entry.name.startswith("mtp:"):
                label = entry.name.replace("mtp:host=", "").replace("_", " ").strip() or "Android MTP"
                mounts.append(MtpMount(name=label, path=entry, uri=f"file://{entry}"))
    except OSError:
        return []
    return mounts


def _fetch_device_details(adb_path: str, device: AndroidDevice) -> None:
    if device.state != DeviceState.READY:
        return
    try:
        props = _run_adb(
            adb_path,
            [
                "shell",
                "getprop ro.product.manufacturer; echo '---'; "
                "getprop ro.product.model; echo '---'; "
                "getprop ro.build.version.release",
            ],
            serial=device.serial,
            timeout=5,
        )
        if props.returncode == 0 and "---" in props.stdout:
            parts = [p.strip() for p in props.stdout.split("---")]
            if len(parts) >= 3:
                device.manufacturer = parts[0]
                device.model = parts[1]
                device.android_version = parts[2]
    except Exception:
        pass

    try:
        bat = _run_adb(adb_path, ["shell", "dumpsys battery"], serial=device.serial, timeout=5)
        if bat.returncode == 0:
            device.battery_level, device.battery_charging = parse_battery_dumpsys(bat.stdout)
    except Exception:
        pass


def get_device_snapshot() -> DeviceSnapshot:
    """Collect current tool status, ADB devices, and MTP fallback mounts."""
    tools = get_tool_status()
    mtp_mounts = detect_mtp_mounts()
    if not tools.adb_path:
        return DeviceSnapshot(tools=tools, devices=[], mtp_mounts=mtp_mounts)

    try:
        proc = _run_adb(tools.adb_path, ["devices", "-l"], timeout=8)
    except Exception as exc:
        return DeviceSnapshot(tools=tools, devices=[], mtp_mounts=mtp_mounts, error=str(exc))

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        return DeviceSnapshot(tools=tools, devices=[], mtp_mounts=mtp_mounts, error=err)

    devices: List[AndroidDevice] = []
    for serial, state, meta in parse_adb_devices_output(proc.stdout):
        # Wired USB devices usually do not look like ip:port, though transport_id is present.
        usb_transport = ":" not in serial
        dev = AndroidDevice(
            serial=serial,
            state=state,
            model=meta.get("model", "").replace("_", " "),
            raw_product=meta.get("device", "") or meta.get("product", ""),
            usb_transport=usb_transport,
        )
        _fetch_device_details(tools.adb_path, dev)
        devices.append(dev)

    return DeviceSnapshot(tools=tools, devices=devices, mtp_mounts=mtp_mounts)


def list_remote_dir(serial: str, remote_path: str) -> Tuple[str, List[RemoteFileEntry]]:
    """List files in a remote Android directory via ADB. Returns (normalized_path, entries)."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    norm = normalize_remote_path(remote_path)
    target_with_slash = norm if norm.endswith("/") else f"{norm}/"
    proc = _run_adb(
        adb_path,
        ["shell", f"ls -laL {shlex.quote(target_with_slash)}"],
        serial=serial,
        timeout=15,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "Failed to list directory").strip()
        raise RuntimeError(err)
    return norm, parse_ls_output(proc.stdout, norm)


def remote_path_exists(serial: str, remote_path: str) -> bool:
    """Return True if remote_path exists as a directory on the device."""
    adb_path = find_adb()
    if not adb_path:
        return False
    norm = normalize_remote_path(remote_path)
    proc = _run_adb(
        adb_path,
        ["shell", f"[ -d {shlex.quote(norm)} ] && echo OK"],
        serial=serial,
        timeout=6,
    )
    return proc.returncode == 0 and "OK" in proc.stdout


def push_files(
    serial: str,
    local_paths: List[Path],
    remote_dir: str,
    on_progress: Optional[TransferProgressCallback] = None,
) -> Tuple[int, List[str]]:
    """Push local files or folders to remote_dir via USB ADB. Returns (count, errors)."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    dest_dir = normalize_remote_path(remote_dir)
    dest_arg = dest_dir if dest_dir.endswith("/") else f"{dest_dir}/"

    total = len(local_paths)
    sent = 0
    errors: List[str] = []
    for idx, local_path in enumerate(local_paths, start=1):
        if on_progress:
            on_progress(local_path.name, (idx - 1) / max(1, total))
        proc = _run_adb(
            adb_path,
            ["push", str(local_path), dest_arg],
            serial=serial,
            timeout=600,
        )
        if proc.returncode == 0:
            sent += 1
        else:
            err = (proc.stderr or proc.stdout or f"Failed: {local_path.name}").strip()
            errors.append(f"{local_path.name}: {err}")
    if on_progress:
        on_progress("", 1.0)
    return sent, errors


def pull_entries(
    serial: str,
    remote_paths: List[str],
    local_dest_dir: Path,
    on_progress: Optional[TransferProgressCallback] = None,
) -> Tuple[int, List[str]]:
    """Pull remote files or folders into local_dest_dir via USB ADB."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    local_dest_dir.mkdir(parents=True, exist_ok=True)

    total = len(remote_paths)
    pulled = 0
    errors: List[str] = []
    for idx, rpath in enumerate(remote_paths, start=1):
        name = posixpath.basename(rpath.rstrip("/")) or "item"
        if on_progress:
            on_progress(name, (idx - 1) / max(1, total))
        proc = _run_adb(
            adb_path,
            ["pull", normalize_remote_path(rpath), str(local_dest_dir)],
            serial=serial,
            timeout=600,
        )
        if proc.returncode == 0:
            pulled += 1
        else:
            err = (proc.stderr or proc.stdout or f"Failed: {name}").strip()
            errors.append(f"{name}: {err}")
    if on_progress:
        on_progress("", 1.0)
    return pulled, errors


def make_remote_dir(serial: str, parent_dir: str, folder_name: str) -> str:
    """Create a folder inside parent_dir on the Android device."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    cleaned = folder_name.strip().replace("/", "_")
    if not cleaned or cleaned in (".", ".."):
        raise ValueError("Invalid folder name.")
    target = posixpath.join(normalize_remote_path(parent_dir), cleaned)
    proc = _run_adb(
        adb_path,
        ["shell", f"mkdir -p {shlex.quote(target)}"],
        serial=serial,
        timeout=10,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "Failed to create folder").strip())
    return target


def delete_remote_entry(serial: str, remote_path: str) -> None:
    """Delete a file or directory on the Android device, refusing protected roots."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    norm = normalize_remote_path(remote_path)
    if norm in PROTECTED_REMOTE_PATHS or len(norm.strip("/").split("/")) < 2:
        raise ValueError(f"Refusing to delete protected path: {norm}")
    proc = _run_adb(
        adb_path,
        ["shell", f"rm -rf {shlex.quote(norm)}"],
        serial=serial,
        timeout=20,
    )
    if proc.returncode != 0:
        raise RuntimeError((proc.stderr or proc.stdout or "Delete failed").strip())


def take_screenshot(serial: str, output_file: Path) -> Path:
    """Capture the Android device screen directly to a PNG file on the PC."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    output_file.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [adb_path, "-s", serial, "exec-out", "screencap", "-p"],
        capture_output=True,
        timeout=15,
        check=False,
    )
    if proc.returncode != 0 or not proc.stdout.startswith(b"\x89PNG"):
        err = proc.stderr.decode("utf-8", errors="ignore").strip()
        raise RuntimeError(err or "Could not capture screenshot.")
    output_file.write_bytes(proc.stdout)
    return output_file


def restart_adb_server() -> Tuple[bool, str]:
    """Restart the local ADB server to recover stuck USB connections."""
    adb_path = find_adb()
    if not adb_path:
        return False, "ADB is not installed."
    try:
        subprocess.run([adb_path, "kill-server"], capture_output=True, timeout=6, check=False)
        proc = subprocess.run([adb_path, "start-server"], capture_output=True, text=True, timeout=12, check=False)
        if proc.returncode == 0:
            return True, "ADB server restarted"
        return False, (proc.stderr or proc.stdout or "Failed to restart ADB").strip()
    except Exception as exc:
        return False, str(exc)


def is_image_entry(entry: RemoteFileEntry) -> bool:
    """Return True if the remote entry is a supported image file."""
    if entry.is_dir:
        return False
    return Path(entry.name).suffix.lower() in IMAGE_EXTENSIONS


def preview_cache_key(serial: str, entry: RemoteFileEntry) -> str:
    """Return a deterministic cache key for a remote file version."""
    raw = f"{serial}:{entry.path}:{entry.size}:{entry.modified}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def pull_remote_file_to_path(serial: str, remote_path: str, dest_file: Path) -> Path:
    """Pull a single remote file via ADB into an exact local file path atomically."""
    adb_path = find_adb()
    if not adb_path:
        raise RuntimeError("ADB is not installed.")
    dest_file.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=dest_file.parent,
        prefix=".tmp-pull-",
        suffix=dest_file.suffix,
        delete=False,
    ) as tmp:
        tmp_path = Path(tmp.name)

    try:
        proc = _run_adb(
            adb_path,
            ["pull", normalize_remote_path(remote_path), str(tmp_path)],
            serial=serial,
            timeout=120,
        )
        if proc.returncode != 0 or not tmp_path.is_file():
            err = (proc.stderr or proc.stdout or "Failed to fetch file").strip()
            raise RuntimeError(err)
        tmp_path.replace(dest_file)
        return dest_file
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def fetch_remote_preview_file(
    serial: str,
    entry: RemoteFileEntry,
    cache_dir: Optional[Path] = None,
) -> Path:
    """Return a cached local copy of a remote image file, pulling via ADB if needed."""
    root = cache_dir or (Path.home() / ".cache" / "pinguin-phone" / "previews")
    ext = Path(entry.name).suffix.lower() or ".img"
    target = root / f"{preview_cache_key(serial, entry)}{ext}"
    if target.is_file() and (entry.size == 0 or target.stat().st_size == entry.size):
        return target
    return pull_remote_file_to_path(serial, entry.path, target)
