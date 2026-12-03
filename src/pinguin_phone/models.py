"""Data models for PinguinPhone."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional


class DeviceState(str, Enum):
    """Connection state of an Android device."""

    READY = "ready"
    UNAUTHORIZED = "unauthorized"
    OFFLINE = "offline"
    MTP_ONLY = "mtp_only"
    DISCONNECTED = "disconnected"


class MirrorQuality(str, Enum):
    """Beginner-friendly video quality presets for scrcpy."""

    SMOOTH = "smooth"
    HIGH = "high"
    LOW_BANDWIDTH = "low_bandwidth"


@dataclass(slots=True)
class AndroidDevice:
    """Represents a connected Android phone detected via ADB."""

    serial: str
    state: DeviceState
    model: str = ""
    manufacturer: str = ""
    android_version: str = ""
    battery_level: Optional[int] = None
    battery_charging: bool = False
    usb_transport: bool = True
    raw_product: str = ""

    @property
    def display_name(self) -> str:
        """Human-friendly device title."""
        parts = [p.strip() for p in (self.manufacturer, self.model) if p and p.strip()]
        if parts:
            # Avoid duplicating manufacturer if model already starts with it.
            if len(parts) == 2 and parts[1].lower().startswith(parts[0].lower()):
                return parts[1]
            return " ".join(parts)
        if self.raw_product:
            return self.raw_product
        return self.serial


@dataclass(slots=True)
class MtpMount:
    """Represents a GVFS MTP mount for an Android phone without USB debugging."""

    name: str
    path: Path
    uri: str = ""


@dataclass(slots=True)
class RemoteFileEntry:
    """Single file or directory entry on the Android device."""

    name: str
    path: str
    is_dir: bool
    size: int = 0
    modified: str = ""


@dataclass(slots=True)
class MirrorOptions:
    """Simplified scrcpy mirroring options."""

    quality: MirrorQuality = MirrorQuality.SMOOTH
    turn_screen_off: bool = False
    forward_audio: bool = True
    stay_awake: bool = True
    always_on_top: bool = False


@dataclass(slots=True)
class ToolStatus:
    """Availability and version info for adb and scrcpy."""

    adb_path: Optional[str] = None
    adb_version: str = ""
    scrcpy_path: Optional[str] = None
    scrcpy_version: str = ""
    scrcpy_source: str = ""

    @property
    def is_ready(self) -> bool:
        """True when both adb and scrcpy are available."""
        return bool(self.adb_path and self.scrcpy_path)


@dataclass(slots=True)
class DeviceSnapshot:
    """Combined snapshot of ADB devices, MTP mounts, and tool status."""

    tools: ToolStatus = field(default_factory=ToolStatus)
    devices: list[AndroidDevice] = field(default_factory=list)
    mtp_mounts: list[MtpMount] = field(default_factory=list)
    error: str = ""
