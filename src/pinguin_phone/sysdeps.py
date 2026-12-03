"""On-demand Linux dependency detection and beginner-friendly setup for adb & scrcpy."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import APP_NAME, __version__
from .models import ToolStatus

ProgressCallback = Callable[[str], None]

LOCAL_TOOLS_DIR = Path.home() / ".local" / "share" / "pinguin-phone" / "tools"
LOCAL_SCRCPY_DIR = LOCAL_TOOLS_DIR / "scrcpy"
SCRCPY_GITHUB_API = "https://api.github.com/repos/Genymobile/scrcpy/releases/latest"


def detect_distro(os_release_path: Optional[Path] = None) -> Tuple[str, str]:
    """Return (distro_family, pretty_name) parsed from /etc/os-release."""
    path = os_release_path or Path("/etc/os-release")
    if not path.is_file():
        return "unknown", "Linux"

    data: Dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        return "unknown", "Linux"

    pretty = data.get("PRETTY_NAME") or data.get("NAME") or "Linux"
    distro_id = data.get("ID", "").lower()
    id_like = data.get("ID_LIKE", "").lower()
    tokens = f"{distro_id} {id_like}".split()

    if any(t in tokens for t in ("fedora", "rhel", "centos", "rocky", "alma")):
        return "fedora", pretty
    if any(t in tokens for t in ("debian", "ubuntu", "linuxmint", "pop", "elementary", "zorin")):
        return "debian", pretty
    if any(t in tokens for t in ("arch", "manjaro", "endeavouros", "cachyos")):
        return "arch", pretty
    if any(t in tokens for t in ("opensuse", "suse", "sles", "opensuse-tumbleweed", "opensuse-leap")):
        return "suse", pretty
    return distro_id or "unknown", pretty


def find_adb() -> Optional[str]:
    """Locate the adb executable in PATH or local PinguinPhone tools directory."""
    sys_adb = shutil.which("adb")
    if sys_adb:
        return sys_adb
    candidates = [
        LOCAL_TOOLS_DIR / "platform-tools" / "adb",
        LOCAL_SCRCPY_DIR / "adb",
    ]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return None


def find_scrcpy() -> Tuple[Optional[str], str]:
    """Locate scrcpy executable and return (path, source_label)."""
    sys_scrcpy = shutil.which("scrcpy")
    if sys_scrcpy:
        return sys_scrcpy, "system"
    local_bin = LOCAL_SCRCPY_DIR / "scrcpy"
    if local_bin.is_file() and os.access(local_bin, os.X_OK):
        return str(local_bin), "local"
    return None, ""


def _read_binary_version(cmd: List[str]) -> str:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=4, check=False)
        out = (proc.stdout or proc.stderr or "").strip()
        if not out:
            return ""
        return out.splitlines()[0].strip()
    except Exception:
        return ""


def get_tool_status() -> ToolStatus:
    """Return current availability and version strings for adb and scrcpy."""
    adb_path = find_adb()
    scrcpy_path, scrcpy_src = find_scrcpy()
    adb_ver = _read_binary_version([adb_path, "--version"]) if adb_path else ""
    scrcpy_ver = _read_binary_version([scrcpy_path, "--version"]) if scrcpy_path else ""
    return ToolStatus(
        adb_path=adb_path,
        adb_version=adb_ver,
        scrcpy_path=scrcpy_path,
        scrcpy_version=scrcpy_ver,
        scrcpy_source=scrcpy_src,
    )


def get_adb_install_command(distro_family: str) -> Optional[List[str]]:
    """Return a pkexec command to install adb/android-tools for the given distro family."""
    if distro_family == "fedora":
        return ["pkexec", "dnf", "install", "-y", "android-tools"]
    if distro_family == "debian":
        return ["pkexec", "apt-get", "install", "-y", "adb"]
    if distro_family == "arch":
        return ["pkexec", "pacman", "-S", "--noconfirm", "android-tools"]
    if distro_family == "suse":
        return ["pkexec", "zypper", "--non-interactive", "install", "android-tools"]
    return None


def get_scrcpy_package_command(distro_family: str) -> Optional[List[str]]:
    """Return a pkexec command for distros that ship scrcpy in official repositories."""
    if distro_family == "debian":
        return ["pkexec", "apt-get", "install", "-y", "scrcpy"]
    if distro_family == "arch":
        return ["pkexec", "pacman", "-S", "--noconfirm", "scrcpy"]
    return None


def install_adb_on_demand(on_progress: Optional[ProgressCallback] = None) -> Tuple[bool, str]:
    """Install android-tools / adb using pkexec."""
    distro_family, pretty = detect_distro()
    cmd = get_adb_install_command(distro_family)
    if cmd is None:
        return False, f"Unsupported distribution for automatic ADB install: {pretty}"
    if on_progress:
        on_progress("Installing Android USB tools (adb)...")
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300, check=False)
        if proc.returncode == 0 and find_adb():
            return True, "adb installed"
        err = (proc.stderr or proc.stdout or f"Exit code {proc.returncode}").strip()
        return False, err
    except subprocess.TimeoutExpired:
        return False, "Installation timed out."
    except Exception as exc:
        return False, str(exc)


def _safe_extract_tar_gz(archive_path: Path, target_dir: Path) -> None:
    """Safely extract a scrcpy release tarball into target_dir, stripping the top folder."""
    if target_dir.exists():
        shutil.rmtree(target_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    target_root = target_dir.resolve()

    with tarfile.open(archive_path, "r:gz") as tf:
        members = tf.getmembers()
        if not members:
            raise ValueError("Empty scrcpy archive")

        def _clean_rel(name: str) -> str:
            if name.startswith("/"):
                raise ValueError(f"Unsafe tar path: {name}")
            cleaned = name
            while cleaned.startswith("./"):
                cleaned = cleaned[2:]
            if ".." in Path(cleaned).parts:
                raise ValueError(f"Unsafe tar path: {name}")
            return cleaned

        cleaned_names = [_clean_rel(m.name) for m in members if m.name not in (".", "./")]
        top_parts = {n.split("/", 1)[0] for n in cleaned_names if n}
        strip_prefix = next(iter(top_parts)) if len(top_parts) == 1 else ""
        if strip_prefix in ("", ".", ".."):
            strip_prefix = ""

        for member in members:
            if member.name in (".", "./"):
                continue
            rel_name = _clean_rel(member.name)
            if strip_prefix and (rel_name == strip_prefix or rel_name.startswith(f"{strip_prefix}/")):
                rel_name = rel_name[len(strip_prefix):].lstrip("/")
            if not rel_name:
                continue

            dest = (target_dir / rel_name).resolve()
            if dest != target_root and target_root not in dest.parents:
                raise ValueError(f"Unsafe tar path: {member.name}")

            if member.isdir():
                dest.mkdir(parents=True, exist_ok=True)
            elif member.issym():
                # Skip symlinks pointing outside target_dir
                dest.parent.mkdir(parents=True, exist_ok=True)
                link_target = member.linkname
                if os.path.isabs(link_target) or ".." in Path(link_target).parts:
                    continue
                if dest.exists() or dest.is_symlink():
                    dest.unlink()
                os.symlink(link_target, dest)
            elif member.isfile():
                dest.parent.mkdir(parents=True, exist_ok=True)
                src_file = tf.extractfile(member)
                if src_file is None:
                    continue
                with src_file, dest.open("wb") as out:
                    shutil.copyfileobj(src_file, out)
                mode = member.mode & 0o777
                if mode:
                    dest.chmod(mode)


def _fetch_latest_scrcpy_release() -> Tuple[str, str, Optional[str]]:
    """Query GitHub API for latest scrcpy Linux x86_64 tarball URL, filename, and sha256 URL."""
    req = urllib.request.Request(
        SCRCPY_GITHUB_API,
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"{APP_NAME}/{__version__}"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assets = data.get("assets", [])
    tar_url = ""
    tar_name = ""
    sha_url: Optional[str] = None
    for asset in assets:
        name = str(asset.get("name", ""))
        url = str(asset.get("browser_download_url", ""))
        if name.startswith("scrcpy-linux-x86_64-") and name.endswith(".tar.gz"):
            tar_url = url
            tar_name = name
        elif name == "SHA256SUMS.txt":
            sha_url = url

    if not tar_url:
        raise RuntimeError("Could not find scrcpy-linux-x86_64 tarball in latest GitHub release.")
    return tar_url, tar_name, sha_url


def _verify_sha256_if_available(file_path: Path, asset_name: str, sha_url: Optional[str]) -> None:
    if not sha_url:
        return
    req = urllib.request.Request(sha_url, headers={"User-Agent": f"{APP_NAME}/{__version__}"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        sums_text = resp.read().decode("utf-8", errors="ignore")

    expected = ""
    for line in sums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1].lstrip("*") == asset_name:
            expected = parts[0].lower()
            break
    if not expected:
        return

    digest = hashlib.sha256()
    with file_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    actual = digest.hexdigest().lower()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {asset_name}: expected {expected}, got {actual}")


def install_scrcpy_on_demand(on_progress: Optional[ProgressCallback] = None) -> Tuple[bool, str]:
    """Install scrcpy cleanly via distro package or official Linux binary into ~/.local."""
    distro_family, _pretty = detect_distro()
    pkg_cmd = get_scrcpy_package_command(distro_family)
    if pkg_cmd is not None:
        if on_progress:
            on_progress("Installing scrcpy from system repository...")
        proc = subprocess.run(pkg_cmd, capture_output=True, text=True, timeout=300, check=False)
        if proc.returncode == 0 and find_scrcpy()[0]:
            return True, "scrcpy installed from repository"

    arch = platform.machine().lower()
    if arch not in ("x86_64", "amd64"):
        return False, f"No prebuilt scrcpy binary for architecture '{arch}'. Please install scrcpy manually."

    try:
        if on_progress:
            on_progress("Checking latest official scrcpy release...")
        tar_url, tar_name, sha_url = _fetch_latest_scrcpy_release()

        with tempfile.TemporaryDirectory(prefix="pinguin-phone-scrcpy-") as tmp:
            archive_path = Path(tmp) / tar_name
            if on_progress:
                on_progress(f"Downloading {tar_name}...")
            req = urllib.request.Request(tar_url, headers={"User-Agent": f"{APP_NAME}/{__version__}"})
            with urllib.request.urlopen(req, timeout=120) as resp, archive_path.open("wb") as out:
                shutil.copyfileobj(resp, out)

            if on_progress:
                on_progress("Verifying download...")
            _verify_sha256_if_available(archive_path, tar_name, sha_url)

            if on_progress:
                on_progress("Extracting scrcpy...")
            _safe_extract_tar_gz(archive_path, LOCAL_SCRCPY_DIR)

        scrcpy_bin = LOCAL_SCRCPY_DIR / "scrcpy"
        if scrcpy_bin.is_file():
            scrcpy_bin.chmod(scrcpy_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
            return True, f"Installed {tar_name}"
        return False, "scrcpy binary missing after extraction."
    except Exception as exc:
        return False, str(exc)


def setup_all_tools(on_progress: Optional[ProgressCallback] = None) -> Tuple[bool, str]:
    """Ensure both adb and scrcpy are installed."""
    if not find_adb():
        ok, msg = install_adb_on_demand(on_progress=on_progress)
        if not ok:
            return False, msg
    if not find_scrcpy()[0]:
        ok, msg = install_scrcpy_on_demand(on_progress=on_progress)
        if not ok:
            return False, msg
    return True, "All tools ready"


def collect_system_info() -> str:
    """Return non-sensitive diagnostic info for bug reports."""
    _family, pretty = detect_distro()
    status = get_tool_status()
    desktop = os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or "unknown"
    session = os.environ.get("XDG_SESSION_TYPE") or "unknown"
    lines = [
        f"- App: {APP_NAME} {__version__}",
        f"- Distro: {pretty}",
        f"- Desktop: {desktop} ({session})",
        f"- Python: {platform.python_version()} ({platform.machine()})",
        f"- adb: {status.adb_version or 'not installed'}",
        f"- scrcpy: {status.scrcpy_version or 'not installed'} ({status.scrcpy_source or 'n/a'})",
    ]
    return "\n".join(lines)
