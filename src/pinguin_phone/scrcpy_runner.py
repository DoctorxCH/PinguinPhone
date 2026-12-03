"""Process manager and command builder for scrcpy screen mirroring."""

from __future__ import annotations

import os
import subprocess
import threading
from typing import Callable, List, Optional

from .models import AndroidDevice, MirrorOptions, MirrorQuality
from .sysdeps import find_adb, find_scrcpy

SessionEndedCallback = Callable[[int, str], None]


def _android_major_version(version_str: str) -> Optional[int]:
    if not version_str:
        return None
    head = version_str.strip().split(".", 1)[0]
    try:
        return int(head)
    except ValueError:
        return None


def build_scrcpy_command(
    scrcpy_path: str,
    device: AndroidDevice,
    options: MirrorOptions,
) -> List[str]:
    """Build a beginner-safe scrcpy command line for the target device and options."""
    cmd = [scrcpy_path, "--serial", device.serial]

    if options.quality == MirrorQuality.HIGH:
        cmd.extend(["--max-size=1920", "--max-fps=60", "--video-bit-rate=16M"])
    elif options.quality == MirrorQuality.LOW_BANDWIDTH:
        cmd.extend(["--max-size=1024", "--max-fps=30", "--video-bit-rate=4M"])
    else:
        cmd.extend(["--max-size=1280", "--max-fps=60", "--video-bit-rate=8M"])

    if options.turn_screen_off:
        cmd.append("--turn-screen-off")
    if options.stay_awake:
        cmd.append("--stay-awake")
    if options.always_on_top:
        cmd.append("--always-on-top")

    major = _android_major_version(device.android_version)
    # Audio forwarding in scrcpy requires Android 11+.
    if not options.forward_audio or (major is not None and major < 11):
        cmd.append("--no-audio")

    cmd.append(f"--window-title=PinguinPhone — {device.display_name}")
    return cmd


class ScrcpySession:
    """Manages an active scrcpy mirroring subprocess."""

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen[str]] = None
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    def start(
        self,
        device: AndroidDevice,
        options: MirrorOptions,
        on_ended: Optional[SessionEndedCallback] = None,
    ) -> None:
        """Start scrcpy in the background and invoke on_ended(returncode, output) when closed."""
        scrcpy_path, _src = find_scrcpy()
        if not scrcpy_path:
            raise RuntimeError("scrcpy is not installed.")
        adb_path = find_adb()

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                raise RuntimeError("Mirroring session is already running.")

            cmd = build_scrcpy_command(scrcpy_path, device, options)
            env = os.environ.copy()
            if adb_path:
                env["ADB"] = adb_path

            self._proc = subprocess.Popen(
                cmd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            proc = self._proc

        def _waiter() -> None:
            output_lines: List[str] = []
            try:
                if proc.stdout is not None:
                    for line in proc.stdout:
                        output_lines.append(line.rstrip())
                rc = proc.wait()
            except Exception as exc:
                rc = -1
                output_lines.append(str(exc))
            finally:
                with self._lock:
                    if self._proc is proc:
                        self._proc = None
            if on_ended is not None:
                on_ended(rc, "\n".join(output_lines[-25:]))

        threading.Thread(target=_waiter, daemon=True).start()

    def stop(self) -> None:
        """Terminate the running scrcpy process gracefully."""
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
