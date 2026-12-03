"""Tests for ADB parsers, MTP detection, and protected path guards."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pinguin_phone import adb_client
from pinguin_phone.models import DeviceState, RemoteFileEntry


class TestAdbClient(unittest.TestCase):
    def test_parse_adb_devices_output(self) -> None:
        sample = (
            "List of devices attached\n"
            "* daemon started successfully\n"
            "3A121FDH3001XY         device usb:1-2 product:shiba model:Pixel_8 device:shiba transport_id:4\n"
            "R5CR90ABCDE            unauthorized usb:1-3 transport_id:5\n"
            "emulator-5554          offline\n"
        )
        parsed = adb_client.parse_adb_devices_output(sample)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0][0], "3A121FDH3001XY")
        self.assertEqual(parsed[0][1], DeviceState.READY)
        self.assertEqual(parsed[0][2]["model"], "Pixel_8")
        self.assertEqual(parsed[1][1], DeviceState.UNAUTHORIZED)
        self.assertEqual(parsed[2][1], DeviceState.OFFLINE)

    def test_parse_battery_dumpsys(self) -> None:
        sample = (
            "Current Battery Service state:\n"
            "  AC powered: false\n"
            "  USB powered: true\n"
            "  Wireless powered: false\n"
            "  level: 87\n"
            "  scale: 100\n"
        )
        level, charging = adb_client.parse_battery_dumpsys(sample)
        self.assertEqual(level, 87)
        self.assertTrue(charging)

    def test_parse_ls_output_handles_dirs_spaces_and_symlinks(self) -> None:
        sample = (
            "total 64\n"
            "drwxrwx--- 2 root everybody 4096 2026-12-01 09:15 .\n"
            "drwxrwx--- 2 root everybody 4096 2026-12-01 09:15 ..\n"
            "drwxrwx--- 4 root everybody 4096 2026-11-20 14:30 DCIM\n"
            "-rw-rw---- 1 root everybody 123456 2026-12-02 18:05 Holiday Photo 01.jpg\n"
            "lrwxrwxrwx 1 root everybody 12 2026-12-02 18:06 Latest -> DCIM\n"
            "-rw-rw---- 1 root everybody 999 Dec  3 22:10 notes.txt\n"
        )
        entries = adb_client.parse_ls_output(sample, "/sdcard")
        self.assertEqual([e.name for e in entries], ["DCIM", "Holiday Photo 01.jpg", "Latest", "notes.txt"])
        self.assertTrue(entries[0].is_dir)
        self.assertEqual(entries[0].path, "/sdcard/DCIM")
        self.assertFalse(entries[1].is_dir)
        self.assertEqual(entries[1].size, 123456)
        self.assertEqual(entries[2].path, "/sdcard/Latest")

    def test_detect_mtp_mounts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            gvfs = Path(tmp)
            (gvfs / "mtp:host=Google_Pixel_8_3A12").mkdir()
            (gvfs / "sftp:host=other").mkdir()
            mounts = adb_client.detect_mtp_mounts(gvfs_root=gvfs)
            self.assertEqual(len(mounts), 1)
            self.assertIn("Google Pixel 8", mounts[0].name)

    def test_delete_refuses_protected_paths(self) -> None:
        with mock.patch("pinguin_phone.adb_client.find_adb", return_value="/usr/bin/adb"):
            for bad in ("/", "/sdcard", "/storage/emulated/0"):
                with self.assertRaises(ValueError):
                    adb_client.delete_remote_entry("ABC123", bad)

    def test_is_image_entry_and_cache_key(self) -> None:
        photo = RemoteFileEntry(name="IMG_001.JPG", path="/sdcard/DCIM/IMG_001.JPG", is_dir=False, size=1024, modified="2026-12-03 10:00")
        doc = RemoteFileEntry(name="notes.pdf", path="/sdcard/Documents/notes.pdf", is_dir=False, size=500)
        folder = RemoteFileEntry(name="Photos.jpg", path="/sdcard/Photos.jpg", is_dir=True)

        self.assertTrue(adb_client.is_image_entry(photo))
        self.assertFalse(adb_client.is_image_entry(doc))
        self.assertFalse(adb_client.is_image_entry(folder))

        key1 = adb_client.preview_cache_key("SER1", photo)
        key2 = adb_client.preview_cache_key("SER1", RemoteFileEntry(name="IMG_001.JPG", path="/sdcard/DCIM/IMG_001.JPG", is_dir=False, size=2048, modified="2026-12-03 10:00"))
        self.assertNotEqual(key1, key2)

    def test_fetch_remote_preview_file_uses_cache(self) -> None:
        photo = RemoteFileEntry(name="pic.png", path="/sdcard/pic.png", is_dir=False, size=4, modified="2026-12-03 10:00")
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp)
            key = adb_client.preview_cache_key("SER1", photo)
            cached = cache_dir / f"{key}.png"
            cached.write_bytes(b"1234")

            with mock.patch("pinguin_phone.adb_client.pull_remote_file_to_path") as mock_pull:
                res = adb_client.fetch_remote_preview_file("SER1", photo, cache_dir=cache_dir)
                self.assertEqual(res, cached)
                mock_pull.assert_not_called()


if __name__ == "__main__":
    unittest.main()
