"""Unit tests for CamoufoxProvider persistent fingerprint & persona locking."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from threadstudio.services.camoufox_provider import CamoufoxProvider


class TestCamoufoxFingerprintPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.provider = CamoufoxProvider(profiles_root=self.root)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_create_profile_persists_fingerprint_and_persona(self) -> None:
        fake_fp = {"navigator.userAgent": "Mozilla/5.0 (Macintosh)", "screen.width": 1440}
        with patch(
            "threadstudio.services.camoufox_provider._generate_camoufox_fingerprint",
            return_value=fake_fp,
        ) as mock_gen:
            prof = self.provider.create_profile("Test Profile", os_name="macos")

        mock_gen.assert_called_once_with("macos")
        fp_path = self.root / prof.id / "fingerprint.json"
        persona_path = self.root / prof.id / "persona.json"
        self.assertTrue(fp_path.exists())
        self.assertTrue(persona_path.exists())
        self.assertEqual(json.loads(fp_path.read_text(encoding="utf-8")), fake_fp)

        persona = json.loads(persona_path.read_text(encoding="utf-8"))
        self.assertEqual(persona["seed"], prof.id)
        self.assertGreaterEqual(persona["typing_wpm"], 35.0)

        # Calling ensure_fingerprint again must reuse the saved file without regenerating
        with patch(
            "threadstudio.services.camoufox_provider._generate_camoufox_fingerprint",
            side_effect=AssertionError("Should not regenerate existing fingerprint"),
        ):
            reloaded = self.provider.ensure_fingerprint(prof.id, "macos")
        self.assertEqual(reloaded, fake_fp)

    def test_legacy_profile_auto_migrates_fingerprint_and_persona(self) -> None:
        pid = "legacy-profile-001"
        pdir = self.root / pid
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "profile.json").write_text(
            json.dumps({"id": pid, "name": "Legacy", "proxy": "", "os": "windows"}),
            encoding="utf-8",
        )
        fake_fp = {"navigator.platform": "Win32", "navigator.hardwareConcurrency": 8}
        with patch(
            "threadstudio.services.camoufox_provider._generate_camoufox_fingerprint",
            return_value=fake_fp,
        ) as mock_gen:
            fp1 = self.provider.ensure_fingerprint(pid, "windows")
            fp2 = self.provider.ensure_fingerprint(pid, "windows")

        mock_gen.assert_called_once_with("windows")
        self.assertEqual(fp1, fake_fp)
        self.assertEqual(fp2, fake_fp)

        persona1 = self.provider.get_persona(pid)
        persona2 = self.provider.get_persona(pid)
        self.assertEqual(persona1, persona2)

    def test_update_profile_os_change_regenerates_fingerprint(self) -> None:
        fp_mac = {"navigator.platform": "MacIntel"}
        fp_win = {"navigator.platform": "Win32"}
        with patch(
            "threadstudio.services.camoufox_provider._generate_camoufox_fingerprint",
            side_effect=[fp_mac, fp_win],
        ) as mock_gen:
            prof = self.provider.create_profile("OS Switch", os_name="macos")
            self.assertEqual(self.provider.ensure_fingerprint(prof.id, "macos"), fp_mac)

            self.provider.update_profile(prof.id, os_name="windows")
            self.assertEqual(self.provider.ensure_fingerprint(prof.id, "windows"), fp_win)

        self.assertEqual(mock_gen.call_count, 2)

    def test_regenerate_fingerprint_replaces_saved_fingerprint(self) -> None:
        fp1 = {"id": "first"}
        fp2 = {"id": "second"}
        with patch(
            "threadstudio.services.camoufox_provider._generate_camoufox_fingerprint",
            side_effect=[fp1, fp2],
        ):
            prof = self.provider.create_profile("Regen", os_name="macos")
            updated = self.provider.regenerate_fingerprint(prof.id)

        self.assertEqual(updated, fp2)
        self.assertEqual(self.provider.ensure_fingerprint(prof.id, "macos"), fp2)


if __name__ == "__main__":
    unittest.main()
