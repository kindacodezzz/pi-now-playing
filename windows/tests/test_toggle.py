import asyncio
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying import app, toggle  # noqa: E402

INSTALL = r"C:\Users\me\AppData\Local\PiNowPlaying"
BASE = r"C:\Users\me\AppData\Local\Programs\Python\Python312\pythonw.exe"


def proc(pid, ppid, exe, cmd):
    return {"ProcessId": pid, "ParentProcessId": ppid, "ExecutablePath": exe, "CommandLine": cmd}


class MarkerTests(unittest.TestCase):
    def test_marker_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            self.assertFalse(toggle.is_switched_off(base))
            toggle.set_switched_off(base, True)
            self.assertTrue(toggle.is_switched_off(base))
            self.assertEqual(toggle.marker_path(base).name, "disabled")
            toggle.set_switched_off(base, False)
            self.assertFalse(toggle.is_switched_off(base))
            toggle.set_switched_off(base, False)  # already gone: no error


class ProcessSelectionTests(unittest.TestCase):
    def test_venv_pair_selected_unrelated_spared(self):
        procs = [
            proc(100, 1, INSTALL + r"\venv\Scripts\pythonw.exe",
                 '"' + INSTALL + r'\venv\Scripts\pythonw.exe" -m pinowplaying'),
            proc(101, 100, BASE, '"' + BASE + '" -m pinowplaying'),
            # unrelated python running another module
            proc(200, 1, BASE, '"' + BASE + '" -m http.server'),
            # unrelated python whose command line merely mentions the words
            proc(201, 1, BASE, '"' + BASE + '" script.py pinowplaying'),
            # another install of python running -m pinowplaying elsewhere, not ours
            proc(300, 1, r"D:\other\pythonw.exe", r'"D:\other\pythonw.exe" -m pinowplaying'),
            # the toggle itself
            proc(400, 1, INSTALL + r"\venv\Scripts\pythonw.exe",
                 '"' + INSTALL + r'\venv\Scripts\pythonw.exe" -m pinowplaying --toggle'),
            proc(401, 400, BASE, '"' + BASE + '" -m pinowplaying --toggle --quiet'),
            # check run
            proc(500, 1, INSTALL + r"\venv\Scripts\python.exe",
                 '"' + INSTALL + r'\venv\Scripts\python.exe" -m pinowplaying --check'),
            # explorer
            proc(1, 0, r"C:\Windows\explorer.exe", "explorer.exe"),
        ]
        self.assertEqual(toggle.companion_pids(procs, Path(INSTALL), set()), [100, 101])

    def test_case_insensitive_and_excluded(self):
        procs = [
            proc(100, 1, INSTALL.upper() + r"\venv\Scripts\pythonw.exe", "x -m pinowplaying"),
            proc(101, 100, BASE, "x -m pinowplaying"),
        ]
        self.assertEqual(toggle.companion_pids(procs, Path(INSTALL), {101}), [100])

    def test_similar_folder_name_not_matched(self):
        procs = [proc(100, 1, INSTALL + r"Other\venv\Scripts\pythonw.exe", "x -m pinowplaying")]
        self.assertEqual(toggle.companion_pids(procs, Path(INSTALL), set()), [])

    def test_null_fields(self):
        procs = [proc(100, 1, None, None), {"ProcessId": 5}]
        self.assertEqual(toggle.companion_pids(procs, Path(INSTALL), set()), [])


class FakeMachine:
    """Simulates the running state, marker effects and process control."""

    def __init__(self, base, running=True, graceful=True, has_event=True):
        self.base = base
        self.running = running
        self.graceful = graceful
        self.has_event = has_event
        self.started = 0
        self.forced = 0
        self.stop_requests = 0
        self.start_succeeds = True

    def install(self, case):
        patches = [
            mock.patch.object(toggle, "instance_running", side_effect=lambda: self.running),
            mock.patch.object(toggle, "request_stop", side_effect=self.request_stop),
            mock.patch.object(toggle, "force_stop", side_effect=self.force_stop),
            mock.patch.object(toggle, "start_companion", side_effect=self.start),
            mock.patch.object(toggle, "GRACEFUL_WAIT_SECONDS", 0.3),
            mock.patch.object(toggle, "FORCE_WAIT_SECONDS", 0.3),
            mock.patch.object(toggle, "START_WAIT_SECONDS", 0.3),
        ]
        for p in patches:
            p.start()
            case.addCleanup(p.stop)

    def request_stop(self):
        self.stop_requests += 1
        if not self.has_event:
            return False
        if self.graceful:
            self.running = False
        return True

    def force_stop(self, base):
        self.forced += 1
        self.running = False
        return [1]

    def start(self, base):
        self.started += 1
        if self.start_succeeds:
            self.running = True


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.now = 1000.0

    def clock(self):
        return self.now

    def apply(self, action="toggle"):
        return toggle.apply(self.base, action, clock=self.clock)

    def test_toggle_off_gracefully(self):
        m = FakeMachine(self.base, running=True)
        m.install(self)
        r = self.apply()
        self.assertTrue(r["ok"])
        self.assertFalse(r["on"])
        self.assertFalse(m.running)
        self.assertEqual(m.stop_requests, 1)
        self.assertEqual(m.forced, 0)
        self.assertTrue(toggle.is_switched_off(self.base))
        self.assertIn("now OFF", toggle.message_for(r))

    def test_toggle_on_removes_marker_and_starts(self):
        toggle.set_switched_off(self.base, True)
        m = FakeMachine(self.base, running=False)
        m.install(self)
        r = self.apply()
        self.assertTrue(r["ok"])
        self.assertTrue(r["on"])
        self.assertEqual(m.started, 1)
        self.assertFalse(toggle.is_switched_off(self.base))
        self.assertEqual(toggle.message_for(r), "Pi Now-Playing is now ON.")

    def test_fallback_when_no_stop_event(self):
        m = FakeMachine(self.base, running=True, has_event=False)
        m.install(self)
        r = self.apply("off")
        self.assertTrue(r["ok"])
        self.assertEqual(m.forced, 1)
        self.assertFalse(m.running)

    def test_fallback_when_graceful_stop_hangs(self):
        m = FakeMachine(self.base, running=True, graceful=False)
        m.install(self)
        r = self.apply("off")
        self.assertTrue(r["ok"])
        self.assertEqual(m.forced, 1)

    def test_off_reports_failure_if_still_running(self):
        m = FakeMachine(self.base, running=True, graceful=False)
        m.install(self)
        m.force_stop = lambda base: None
        with mock.patch.object(toggle, "force_stop", side_effect=lambda base: None):
            r = self.apply("off")
        self.assertFalse(r["ok"])
        self.assertIn("could not be switched OFF", toggle.message_for(r))
        # Marker stays, so it will not come back at the next login.
        self.assertTrue(toggle.is_switched_off(self.base))

    def test_on_reports_failure_if_not_started(self):
        m = FakeMachine(self.base, running=False)
        m.start_succeeds = False
        m.install(self)
        r = self.apply("on")
        self.assertFalse(r["ok"])
        self.assertIn("could not be switched ON", toggle.message_for(r))

    def test_off_when_already_stopped_sets_marker(self):
        m = FakeMachine(self.base, running=False)
        m.install(self)
        r = self.apply("off")
        self.assertTrue(r["ok"])
        self.assertTrue(toggle.is_switched_off(self.base))
        self.assertEqual(m.stop_requests, 0)

    def test_on_when_running_does_not_start_again(self):
        m = FakeMachine(self.base, running=True)
        m.install(self)
        r = self.apply("on")
        self.assertTrue(r["on"])
        self.assertEqual(m.started, 0)

    def test_repeated_quick_click_ignored(self):
        m = FakeMachine(self.base, running=True)
        m.install(self)
        first = self.apply()
        self.assertFalse(first["on"])
        self.now += 0.5
        second = self.apply()
        self.assertTrue(second["ignored"])
        self.assertFalse(second["on"])
        self.assertFalse(m.running)
        self.assertEqual(m.started, 0)
        self.assertEqual(toggle.message_for(second), "Pi Now-Playing is OFF.")
        # After the debounce window a click toggles again.
        self.now += toggle.DEBOUNCE_SECONDS + 0.1
        third = self.apply()
        self.assertFalse(third["ignored"])
        self.assertTrue(third["on"])
        self.assertEqual(m.started, 1)

    def test_explicit_on_off_not_debounced(self):
        m = FakeMachine(self.base, running=True)
        m.install(self)
        self.apply("off")
        self.now += 0.2
        r = self.apply("on")
        self.assertTrue(r["on"])
        self.assertFalse(r["ignored"])

    def test_status_text(self):
        m = FakeMachine(self.base, running=True)
        m.install(self)
        self.assertIn("State: ON", toggle.status(self.base))
        toggle.set_switched_off(self.base, True)
        self.assertIn("State: OFF", toggle.status(self.base))


class StartupTests(unittest.TestCase):
    def test_normal_start_exits_when_switched_off(self):
        with tempfile.TemporaryDirectory() as d:
            toggle.set_switched_off(Path(d), True)
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(app, "data_dir", return_value=Path(d)), \
                 mock.patch.object(app, "setup_logging"), \
                 mock.patch.object(app, "SingleInstance") as si:
                rc = app.main([])
            self.assertEqual(rc, 0)
            si.assert_not_called()

    def test_control_flags_dispatch(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(app, "data_dir", return_value=Path(d)), \
                 mock.patch.object(app, "setup_logging"), \
                 mock.patch.object(toggle, "run_cli", return_value=0) as cli:
                app.main(["--toggle", "--quiet"])
                app.main(["--status"])
                app.main(["--off"])
            calls = [(c.args[1], c.kwargs["quiet"]) for c in cli.call_args_list]
            self.assertEqual(calls, [("toggle", True), ("status", True), ("off", False)])

    def test_toggle_without_quiet_opens_control_window(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(sys, "platform", "win32"), \
                 mock.patch.object(app, "data_dir", return_value=Path(d)), \
                 mock.patch.object(app, "setup_logging"), \
                 mock.patch("pinowplaying.control.run", return_value=0) as ui:
                rc = app.main(["--toggle"])
            self.assertEqual(rc, 0)
            ui.assert_called_once()


class StopLoopTests(unittest.TestCase):
    def test_run_exits_when_stop_set_and_disconnects(self):
        link = mock.Mock()
        link.ensure_connected.return_value = False
        link.connected = False
        comp = app.Companion(None, None, link, poll=1.0)

        async def fake_step():
            return None

        comp.step = fake_step
        stop = threading.Event()
        threading.Timer(0.3, stop.set).start()
        t0 = time.monotonic()
        asyncio.run(comp.run(stop))
        self.assertLess(time.monotonic() - t0, 1.5)


class ScriptTests(unittest.TestCase):
    root = Path(__file__).resolve().parent.parent

    def test_install_creates_shortcuts_and_clears_marker(self):
        s = (self.root / "install.bat").read_text()
        self.assertIn("Pi Now-Playing On-Off.lnk", s)
        self.assertIn("[Environment]::GetFolderPath('Desktop')", s)
        self.assertIn("[Environment]::GetFolderPath('Programs')", s)
        self.assertIn("-m pinowplaying --toggle", s)
        self.assertIn('del /f /q "%TARGET%\\disabled"', s)
        self.assertIn("/nopause", s)
        self.assertNotIn("OneDrive", s)

    def test_uninstall_removes_shortcuts(self):
        s = (self.root / "uninstall.bat").read_text()
        self.assertIn("Pi Now-Playing On-Off.lnk", s)
        self.assertIn("[Environment]::GetFolderPath('Desktop')", s)
        self.assertIn("[Environment]::GetFolderPath('Programs')", s)

    def test_icon_shipped(self):
        self.assertTrue((self.root / "toggle.ico").is_file())

    def test_batch_files_crlf(self):
        for name in ("install.bat", "uninstall.bat"):
            data = (self.root / name).read_bytes()
            self.assertNotIn(b"\n", data.replace(b"\r\n", b""), name)


if __name__ == "__main__":
    unittest.main()
