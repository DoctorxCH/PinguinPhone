"""Tests for bilingual i18n JSON files and helper functions."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from pinguin_phone import i18n

LOCALES_DIR = Path(__file__).resolve().parents[1] / "src" / "pinguin_phone" / "locales"


class TestI18n(unittest.TestCase):
    def test_de_and_en_key_parity(self) -> None:
        en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
        de = json.loads((LOCALES_DIR / "de.json").read_text(encoding="utf-8"))

        en_keys = {k for k in en if not k.startswith("_")}
        de_keys = {k for k in de if not k.startswith("_")}

        self.assertEqual(en_keys, de_keys)
        self.assertTrue(en.get("_language_name"))
        self.assertTrue(de.get("_language_name"))
        self.assertTrue(en.get("_flag"))
        self.assertTrue(de.get("_flag"))

    def test_switching_languages_and_formatting(self) -> None:
        i18n.set_language("de")
        self.assertEqual(i18n.get_language(), "de")
        self.assertIn("80", i18n.t("device.battery", level=80))

        i18n.set_language("en")
        self.assertEqual(i18n.get_language(), "en")
        self.assertIn("80%", i18n.t("device.battery", level=80))


if __name__ == "__main__":
    unittest.main()
