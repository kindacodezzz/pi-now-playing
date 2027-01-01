import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from clock import Clock, format_clock, valid_offset, valid_unix
from preview import sample_cover
from progress import estimate_position, format_left, is_seek, show_progress, usable_duration
from protocol import ScreenState, Session, parse_line, TimeSync, SettingsMsg
from renderer import render
from settings import DisplaySettings, SettingsStore, from_config
import configparser


class ProgressTests(unittest.TestCase):
    def test_estimate_advances_only_while_playing(self):
        self.assertEqual(estimate_position(10, 100, "playing", 0.0, 5.2), 15)
        self.assertEqual(estimate_position(10, 100, "paused", 0.0, 50.0), 10)
        self.assertEqual(estimate_position(98, 100, "playing", 0.0, 10.0), 100)

    def test_seek_threshold(self):
        self.assertFalse(is_seek(20, 22))
        self.assertTrue(is_seek(20, 30))

    def test_unknown_duration_hides_bar(self):
        self.assertIsNone(usable_duration(None))
        self.assertIsNone(usable_duration(0))
        self.assertFalse(show_progress(None, "side"))
        self.assertTrue(show_progress(200, "side"))
        self.assertFalse(show_progress(200, "off"))

    def test_time_left_format(self):
        self.assertEqual(format_left(120), "-2:00")
        self.assertEqual(format_left(3661), "-1:01:01")


class ProtocolFeatureTests(unittest.TestCase):
    def test_time_and_settings_parsed(self):
        ev = parse_line(b'{"type":"time","v":1,"unix":1798522860,"utc_offset":-360,"tz":"CST"}')
        self.assertIsInstance(ev, TimeSync)
        self.assertEqual(ev.unix, 1798522860)
        self.assertEqual(ev.utc_offset, -360)
        ev = parse_line(b'{"type":"settings","v":1,"layout":"bottom"}')
        self.assertIsInstance(ev, SettingsMsg)
        self.assertEqual(ev.data["layout"], "bottom")

    def test_unknown_type_still_ignored(self):
        s = Session()
        s.on_line(b'{"type":"hello"}', 0)
        self.assertIsNone(s.on_line(b'{"type":"future"}', 1))
        self.assertTrue(s.connected)

    def test_screen_state_keeps_timeline(self):
        s = Session()
        line = json.dumps({"type": "now_playing", "v": 1, "title": "Song", "artist": "A",
                           "status": "playing", "position": 12, "duration": 90}).encode()
        s.on_line(line, 3.5)
        st = s.screen_state()
        self.assertEqual(st.position, 12)
        self.assertEqual(st.duration, 90)
        self.assertEqual(s.now_playing_rx, 3.5)

    def test_old_pi_style_unknown_settings_do_not_break_now_playing(self):
        s = Session()
        s.on_line(b'{"type":"settings","layout":"side"}', 1)
        self.assertTrue(s.connected)
        self.assertEqual(s.screen_state().mode, "waiting")


class RenderFeatureTests(unittest.TestCase):
    def test_layouts_and_clocks_are_1bit(self):
        cover = sample_cover()
        frames = [
            ScreenState("playing", "Paper Lanterns", "June Hollow", artwork=cover,
                        position=102, duration=222, layout="side", show_progress=True),
            ScreenState("playing", "Paper Lanterns", "June Hollow", artwork=cover,
                        position=102, duration=222, layout="bottom", show_progress=True),
            ScreenState("playing", "Paper Lanterns", "June Hollow", artwork=cover,
                        position=102, duration=222, layout="off", show_progress=False),
            ScreenState("playing", "Song", "Artist", artwork=cover,
                        position=10, duration=None, layout="side", show_progress=False),
            ScreenState(mode="clock", clock_hhmm="9:41", clock_ampm="PM", clock_day="Tuesday",
                        clock_date="Dec 29", clock_style="split"),
            ScreenState(mode="clock", clock_hhmm="9:41", clock_ampm="PM",
                        clock_long_date="Tuesday, December 29", clock_style="big"),
            ScreenState(mode="clock", clock_hhmm="21:41", clock_day="Tuesday",
                        clock_date="Dec 29", clock_style="split"),
        ]
        for st in frames:
            im = render(st)
            self.assertEqual(im.size, (250, 122))
            self.assertTrue(set(im.getdata()) <= {(0, 0, 0), (255, 255, 255)})

    def test_unknown_duration_matches_no_bar_layout(self):
        cover = sample_cover()
        hidden = render(ScreenState("playing", "Song", "Artist", artwork=cover,
                                    position=10, duration=None, layout="side", show_progress=False))
        plain = render(ScreenState("playing", "Song", "Artist", artwork=cover,
                                   layout="off", show_progress=False))
        self.assertEqual(hidden.tobytes(), plain.tobytes())

    def test_side_bar_changes_with_position(self):
        cover = sample_cover()
        a = render(ScreenState("playing", "Song", "Artist", artwork=cover,
                               position=10, duration=100, layout="side", show_progress=True))
        b = render(ScreenState("playing", "Song", "Artist", artwork=cover,
                               position=80, duration=100, layout="side", show_progress=True))
        self.assertNotEqual(a.tobytes(), b.tobytes())


class ClockTests(unittest.TestCase):
    def test_format_12_and_24(self):
        dt = datetime(2026, 12, 29, 21, 41, tzinfo=timezone.utc)
        face = format_clock(dt, 12, "split")
        self.assertEqual(face["hhmm"], "9:41")
        self.assertEqual(face["ampm"], "PM")
        self.assertEqual(face["day"], "Tuesday")
        self.assertEqual(face["date"], "Dec 29")
        face24 = format_clock(dt, 24, "split")
        self.assertEqual(face24["hhmm"], "21:41")
        self.assertEqual(face24["ampm"], "")

    def test_untrusted_face(self):
        face = format_clock(None)
        self.assertEqual(face["hhmm"], "--:--")
        self.assertFalse(face["trusted"])

    def test_pc_time_is_used_without_setting_clock(self):
        with tempfile.TemporaryDirectory() as d:
            clk = Clock(d, set_clock=False)
            self.assertIsNone(clk.local_datetime(0))
            self.assertTrue(clk.apply_pc_time(1798522860, -360, now_mono=10))
            local = clk.local_datetime(10)
            self.assertIsNotNone(local)
            self.assertEqual(local.hour, datetime.fromtimestamp(1798522860 - 360 * 60, tz=timezone.utc).hour)
            later = clk.utc_now(40)
            self.assertAlmostEqual(later, 1798522890, delta=0.01)

    def test_rejects_bad_time(self):
        self.assertIsNone(valid_unix(100))
        self.assertIsNone(valid_offset(9999))
        with tempfile.TemporaryDirectory() as d:
            clk = Clock(d, set_clock=False)
            self.assertFalse(clk.apply_pc_time(100, -360))


class AppIdleClockTests(unittest.TestCase):
    def test_clock_appears_after_idle_and_song_returns(self):
        import now_playing
        from display import Panel
        with tempfile.TemporaryDirectory() as d:
            cfg_path = os.path.join(d, "config.ini")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                fh.write("[display]\ndriver = sim\nsim_dir = %s\nstate_dir = %s\nsleep_when_idle = no\n"
                         "[clock]\nafter_seconds = 2\n[timing]\nartwork_wait_seconds = 0\n" % (d, d))
            cfg = now_playing.load_config(cfg_path)
            panel = Panel("sim", sim_dir=d, sim_size=(250, 122))
            app = now_playing.App(cfg, panel)
            app.clock.apply_pc_time(1798522860, -360, now_mono=0)
            app.session.on_line(
                b'{"type":"now_playing","title":"Song","artist":"A","status":"playing","position":1,"duration":90}',
                0)
            app.session.on_line(b'{"type":"artwork","key":"Song|A","data":null}', 0)
            app.update_display(0.1)
            self.assertEqual(app.last_kind, "song")
            app.session.on_line(
                b'{"type":"now_playing","title":"","artist":"","status":"stopped"}', 1)
            app.update_display(1.1)
            self.assertEqual(app.last_kind, "idle")
            app.update_display(3.2)
            self.assertEqual(app.last_kind, "clock")
            app.session.on_line(
                b'{"type":"now_playing","title":"Song","artist":"A","status":"playing","position":2,"duration":90}',
                3.3)
            app.session.on_line(b'{"type":"artwork","key":"Song|A","data":null}', 3.3)
            app.update_display(3.4)
            self.assertEqual(app.last_kind, "song")

    def test_bar_ticks_only_when_picture_changes_and_track_change_is_full(self):
        import now_playing
        from display import Panel
        with tempfile.TemporaryDirectory() as d:
            cfg_path = os.path.join(d, "config.ini")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                fh.write("[display]\ndriver = sim\nsim_dir = %s\nstate_dir = %s\n"
                         "[timing]\nartwork_wait_seconds = 0\n"
                         "[progress]\nupdate_seconds = 1\n" % (d, d))
            cfg = now_playing.load_config(cfg_path)
            panel = Panel("sim", sim_dir=d, sim_size=(250, 122))
            app = now_playing.App(cfg, panel)
            app.session.on_line(
                b'{"type":"now_playing","title":"Song","artist":"A","status":"playing","position":0,"duration":200}',
                0)
            app.session.on_line(b'{"type":"artwork","key":"Song|A","data":null}', 0)
            app.update_display(0.1)
            first = panel.impl.count
            # Same second: no new refresh.
            app.update_display(0.4)
            self.assertEqual(panel.impl.count, first)
            # One second later the time text changes, so one partial refresh.
            app.update_display(1.2)
            self.assertEqual(panel.impl.count, first + 1)
            self.assertEqual(panel.impl.refreshes[-1], "partial")
            weight_before = panel.partial_weight
            self.assertGreater(weight_before, 0)
            self.assertLess(weight_before, 1)
            # Pause freezes; same picture is not refreshed again.
            app.session.on_line(
                b'{"type":"now_playing","title":"Song","artist":"A","status":"paused","position":1,"duration":200}',
                1.3)
            app.update_display(1.4)
            paused_count = panel.impl.count
            app.update_display(3.0)
            self.assertEqual(panel.impl.count, paused_count)
            # A new song is a full refresh and resets the ghosting counters.
            app.session.on_line(
                b'{"type":"now_playing","title":"Next","artist":"B","status":"playing","position":0,"duration":180}',
                3.1)
            app.session.on_line(b'{"type":"artwork","key":"Next|B","data":null}', 3.1)
            app.update_display(3.2)
            self.assertEqual(panel.impl.refreshes[-1], "full")
            self.assertEqual(panel.partial_weight, 0)
            self.assertEqual(panel.partials, 0)
            # Many bar-only partials must not force a count-based full refresh.
            panel.partial_weight = 1000
            panel.partials = 1000
            app.session.on_line(
                b'{"type":"now_playing","title":"Next","artist":"B","status":"playing","position":20,"duration":180}',
                4.0)
            app.update_display(4.3)
            self.assertEqual(panel.impl.refreshes[-1], "partial")

    def test_old_five_second_default_becomes_one(self):
        cfg = configparser.ConfigParser()
        cfg.read_dict({"progress": {"update_seconds": "5"}})
        self.assertEqual(from_config(cfg).update_seconds, 1)

    def test_settings_message_changes_layout(self):
        import now_playing
        from display import Panel
        with tempfile.TemporaryDirectory() as d:
            cfg_path = os.path.join(d, "config.ini")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                fh.write("[display]\ndriver = sim\nsim_dir = %s\nstate_dir = %s\n"
                         "[timing]\nartwork_wait_seconds = 0\n" % (d, d))
            cfg = now_playing.load_config(cfg_path)
            app = now_playing.App(cfg, Panel("sim", sim_dir=d))
            app.handle_bytes(b'{"type":"settings","layout":"bottom","clock_style":"big"}\n', 1, None)
            self.assertEqual(app.store.settings.layout, "bottom")
            self.assertEqual(app.store.settings.clock_style, "big")


class SettingsTests(unittest.TestCase):
    def test_defaults_and_old_config(self):
        cfg = configparser.ConfigParser()
        cfg.read_dict({"display": {"driver": "sim"}})
        s = from_config(cfg)
        self.assertEqual(s.layout, "side")
        self.assertTrue(s.clock_enabled)
        self.assertEqual(s.clock_after_seconds, 120)
        self.assertEqual(s.clock_style, "split")
        self.assertEqual(s.clock_format, 12)
        self.assertEqual(s.update_seconds, 1)

    def test_persist_and_message(self):
        with tempfile.TemporaryDirectory() as d:
            store = SettingsStore(d, DisplaySettings())
            store.apply_message({"layout": "bottom", "clock_after": 30, "clock_style": "big",
                                 "clock_format": 24, "paused_idle": False, "update_seconds": 15})
            again = SettingsStore(d, DisplaySettings())
            self.assertEqual(again.settings.layout, "bottom")
            self.assertEqual(again.settings.clock_after_seconds, 30)
            self.assertEqual(again.settings.clock_style, "big")
            self.assertEqual(again.settings.clock_format, 24)
            self.assertFalse(again.settings.paused_counts_as_idle)
            self.assertEqual(again.settings.update_seconds, 15)

    def test_phone_fields_and_avrcp(self):
        from bluetooth import parse_avrcp
        s = DisplaySettings.from_mapping({"display": False, "bluetooth": True, "lyrics_lead_ms": 750})
        self.assertFalse(s.display_enabled)
        self.assertTrue(s.bluetooth)
        self.assertEqual(s.lyrics_lead_ms, 750)
        msg = parse_avrcp({"Title": "Kiss Me More", "Artist": "Doja Cat", "Duration": 209000},
                          "playing", 15000)
        self.assertEqual(msg["position"], 15)
        self.assertEqual(msg["duration"], 209)
        self.assertEqual(msg["source"], "Bluetooth")

    def test_config_write_does_not_duplicate_display(self):
        from settings import write_config
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.ini")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[display]\ndriver = epd2in13_V4\n\n[display]\nenabled = no\n")
            write_config(path, DisplaySettings(display_enabled=True))
            text = open(path, encoding="utf-8").read()
            self.assertEqual(text.count("[display]"), 1)
            self.assertIn("enabled = yes", text)
            self.assertIn("driver = epd2in13_V4", text)

    def test_clock_off(self):
        s = DisplaySettings.from_mapping({"clock": "off", "clock_after": 0})
        self.assertFalse(s.clock_enabled)


if __name__ == "__main__":
    unittest.main()
