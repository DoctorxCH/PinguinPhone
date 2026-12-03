"""Tests for distro detection, package commands, and safe archive extraction."""

from __future__ import annotations

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from pinguin_phone import sysdeps


class TestSysdeps(unittest.TestCase):
    def test_detect_distro_fedora_and_ubuntu(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "os-release"
            p.write_text('NAME="Fedora Linux"\nID=fedora\nPRETTY_NAME="Fedora Linux 44 (Workstation Edition)"\n', encoding="utf-8")
            family, pretty = sysdeps.detect_distro(p)
            self.assertEqual(family, "fedora")
            self.assertIn("Fedora", pretty)

            p.write_text('NAME="Ubuntu"\nID=ubuntu\nID_LIKE=debian\nPRETTY_NAME="Ubuntu 24.04 LTS"\n', encoding="utf-8")
            family, _ = sysdeps.detect_distro(p)
            self.assertEqual(family, "debian")

    def test_install_commands(self) -> None:
        self.assertEqual(sysdeps.get_adb_install_command("fedora"), ["pkexec", "dnf", "install", "-y", "android-tools"])
        self.assertEqual(sysdeps.get_scrcpy_package_command("debian"), ["pkexec", "apt-get", "install", "-y", "scrcpy"])
        self.assertIsNone(sysdeps.get_scrcpy_package_command("fedora"))

    def test_safe_extract_tar_gz_strips_top_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tar_path = tmp_path / "scrcpy.tar.gz"
            out_dir = tmp_path / "out"

            with tarfile.open(tar_path, "w:gz") as tf:
                data = b"#!/bin/sh\necho ok\n"
                info = tarfile.TarInfo("scrcpy-linux-x86_64-v3.1/scrcpy")
                info.size = len(data)
                info.mode = 0o755
                tf.addfile(info, io.BytesIO(data))

            sysdeps._safe_extract_tar_gz(tar_path, out_dir)
            extracted = out_dir / "scrcpy"
            self.assertTrue(extracted.is_file())
            self.assertIn("echo ok", extracted.read_text(encoding="utf-8"))

    def test_safe_extract_blocks_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tar_path = tmp_path / "evil.tar.gz"
            out_dir = tmp_path / "out"

            with tarfile.open(tar_path, "w:gz") as tf:
                data = b"evil"
                info = tarfile.TarInfo("../../evil.txt")
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))

            with self.assertRaises(ValueError):
                sysdeps._safe_extract_tar_gz(tar_path, out_dir)


if __name__ == "__main__":
    unittest.main()
