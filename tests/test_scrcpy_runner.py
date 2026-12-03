"""Tests for scrcpy command builder."""

from __future__ import annotations

import unittest

from pinguin_phone.models import AndroidDevice, DeviceState, MirrorOptions, MirrorQuality
from pinguin_phone.scrcpy_runner import build_scrcpy_command


class TestScrcpyRunner(unittest.TestCase):
    def test_build_command_default_modern_android(self) -> None:
        dev = AndroidDevice(
            serial="ABC123",
            state=DeviceState.READY,
            manufacturer="Google",
            model="Pixel 8",
            android_version="15",
        )
        opts = MirrorOptions(
            quality=MirrorQuality.SMOOTH,
            turn_screen_off=True,
            forward_audio=True,
            stay_awake=True,
        )
        cmd = build_scrcpy_command("/usr/local/bin/scrcpy", dev, opts)
        self.assertIn("--serial", cmd)
        self.assertIn("ABC123", cmd)
        self.assertIn("--max-size=1280", cmd)
        self.assertIn("--turn-screen-off", cmd)
        self.assertIn("--stay-awake", cmd)
        self.assertNotIn("--no-audio", cmd)
        self.assertTrue(any(arg.startswith("--window-title=PinguinPhone") for arg in cmd))

    def test_old_android_disables_audio_automatically(self) -> None:
        dev = AndroidDevice(
            serial="OLD001",
            state=DeviceState.READY,
            model="Galaxy S9",
            android_version="10",
        )
        opts = MirrorOptions(quality=MirrorQuality.HIGH, forward_audio=True)
        cmd = build_scrcpy_command("scrcpy", dev, opts)
        self.assertIn("--max-size=1920", cmd)
        self.assertIn("--no-audio", cmd)


if __name__ == "__main__":
    unittest.main()
