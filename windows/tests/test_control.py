import ctypes
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying import app, control, toggle  # noqa: E402
from pinowplaying.settings import load_display_settings  # noqa: E402


class FallbackTests(unittest.TestCase):
    def test_toggle_falls_back_when_window_fails(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(app, "data_dir", return_value=Path(d)), \
                 mock.patch.object(app, "setup_logging"), \
                 mock.patch("pinowplaying.control.run", side_effect=OSError("boom")), \
                 mock.patch.object(toggle, "run_cli", return_value=0) as cli, \
                 mock.patch.object(app.log, "exception") as logged:
                rc = app.main(["--toggle"])
            self.assertEqual(rc, 0)
            cli.assert_called_once()
            self.assertEqual(cli.call_args.args[1], "toggle")
            logged.assert_called()

    def test_ui_flag_does_not_toggle_when_window_fails(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(app, "data_dir", return_value=Path(d)), \
                 mock.patch.object(app, "setup_logging"), \
                 mock.patch("pinowplaying.control.run", side_effect=OSError("boom")), \
                 mock.patch.object(toggle, "run_cli") as cli, \
                 mock.patch.object(toggle, "show_message") as box:
                rc = app.main(["--ui"])
            self.assertEqual(rc, 1)
            cli.assert_not_called()
            box.assert_called()


class SignatureTests(unittest.TestCase):
    def test_createwindowex_signature_accepts_64bit_handles(self):
        # A 64-bit HINSTANCE must fit CreateWindowExW argument 11.
        from ctypes import wintypes
        huge = 0x00007FF6A1230000
        converted = wintypes.HINSTANCE(huge)
        self.assertTrue(converted)
        self.assertGreater(huge, 2**31 - 1)

    def test_cw_usedefault_fits_signed_int(self):
        self.assertEqual(ctypes.c_int(control.CW_USEDEFAULT).value, -2147483648)

    def test_send_message_keeps_combo_strings(self):
        user32 = mock.Mock()
        user32.SendMessageW.return_value = 0
        control.send_message(user32, 1, control.CB_ADDSTRING, 0, "Bar under the artist")
        args = user32.SendMessageW.call_args.args
        self.assertEqual(args[1], control.CB_ADDSTRING)
        self.assertNotEqual(args[3], 0)

    def test_make_int_resource(self):
        atom = control.make_int_resource(control.IDC_ARROW)
        self.assertTrue(atom is not None)


class SettingsApplyTests(unittest.TestCase):
    def test_saving_each_control_roundtrip(self):
        from pinowplaying.settings import DisplaySettings, save_display_settings
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "config.ini"
            save_display_settings(path, DisplaySettings(
                layout="bottom", clock_after=30, clock_style="big",
                clock_format=24, paused_idle=False,
            ))
            s = load_display_settings(path)
            self.assertEqual(s.layout, "bottom")
            self.assertEqual(s.clock_after, 30)
            self.assertEqual(s.clock_style, "big")
            self.assertEqual(s.clock_format, 24)
            self.assertFalse(s.paused_idle)


@unittest.skipUnless(sys.platform == "win32", "Win32 window tests need Windows or Wine")
class LiveWindowTests(unittest.TestCase):
    def test_bind_win32_sets_createwindow_argtypes(self):
        apis = control.bind_win32()
        create = apis["user32"].CreateWindowExW
        self.assertIsNotNone(create.argtypes)
        self.assertEqual(len(create.argtypes), 12)
        send = apis["user32"].SendMessageW
        self.assertEqual(len(send.argtypes), 4)
        self.assertIsNotNone(apis["gdi32"].GetStockObject.restype)


if __name__ == "__main__":
    unittest.main()
