import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying.settings import (  # noqa: E402
    DEFAULTS, DisplaySettings, load_display_settings, save_display_settings,
)


class SettingsFileTests(unittest.TestCase):
    def test_missing_file_uses_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            s = load_display_settings(Path(d) / "config.ini")
            self.assertEqual(s, DEFAULTS)
            self.assertEqual(s.layout, "side")
            self.assertEqual(s.clock_after, 120)
            self.assertEqual(s.clock_style, "split")
            self.assertEqual(s.clock_format, 12)
            self.assertTrue(s.paused_idle)
            self.assertEqual(s.update_seconds, 1)

    def test_old_config_without_display_section(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.ini"
            path.write_text("[artwork]\nonline_lookup = yes\n", encoding="utf-8")
            s = load_display_settings(path)
            self.assertEqual(s.layout, "side")
            self.assertTrue(s.send_time)

    def test_roundtrip_keeps_artwork_setting(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.ini"
            path.write_text("[artwork]\nonline_lookup = no\n", encoding="utf-8")
            save_display_settings(path, DisplaySettings(layout="bottom", clock_after=0,
                                                        clock_style="big", clock_format=24,
                                                        paused_idle=False, update_seconds=15))
            text = path.read_text(encoding="utf-8")
            self.assertIn("online_lookup = no", text)
            s = load_display_settings(path)
            self.assertEqual(s.layout, "bottom")
            self.assertEqual(s.clock_after, 0)
            self.assertEqual(s.clock_style, "big")
            self.assertEqual(s.clock_format, 24)
            self.assertFalse(s.paused_idle)
            self.assertEqual(s.update_seconds, 15)
            msg = s.to_message()
            self.assertEqual(msg["type"], "settings")
            self.assertEqual(msg["clock"], "off")
            self.assertEqual(msg["update_seconds"], 15)


if __name__ == "__main__":
    unittest.main()
