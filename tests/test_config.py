import tempfile
import unittest
from pathlib import Path

from threadstudio.core.config import AppSettings


class AppSettingsLoadTests(unittest.TestCase):
    def test_invalid_json_logs_warning_and_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "settings.json"
            config_path.write_text("{invalid", encoding="utf-8")

            with self.assertLogs("threadstudio.core.config", level="WARNING") as captured:
                settings = AppSettings.load(config_path)

        self.assertEqual(settings.max_comments, 6)
        self.assertIn(str(config_path), captured.output[0])

    def test_invalid_utf8_logs_warning_and_uses_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "settings.json"
            config_path.write_bytes(b"\xff")

            with self.assertLogs("threadstudio.core.config", level="WARNING") as captured:
                settings = AppSettings.load(config_path)

        self.assertEqual(settings.max_comments, 6)
        self.assertIn(str(config_path), captured.output[0])


if __name__ == "__main__":
    unittest.main()
