import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying.media import (  # noqa: E402
    PB_PAUSED, PB_PLAYING, PB_STOPPED, SessionSnapshot, build_state, choose_session,
    compute_times, map_status,
)
from pinowplaying.sources import SourceDetector  # noqa: E402

T0 = datetime(2026, 12, 27, 12, 0, 0, tzinfo=timezone.utc)


class MediaTests(unittest.TestCase):
    def test_status_mapping(self):
        self.assertEqual(map_status(PB_PLAYING), "playing")
        self.assertEqual(map_status(PB_PAUSED), "paused")
        for s in (PB_STOPPED, 0, 1, 2, None):
            self.assertEqual(map_status(s), "stopped")

    def test_prefers_playing_over_current_paused(self):
        paused = SessionSnapshot("Spotify.exe", "P", playback_status=PB_PAUSED, is_current=True)
        playing = SessionSnapshot("chrome.exe", "Y", playback_status=PB_PLAYING)
        self.assertIs(choose_session([paused, playing]), playing)

    def test_falls_back_to_current(self):
        a = SessionSnapshot("a.exe", "A", playback_status=PB_PAUSED)
        b = SessionSnapshot("b.exe", "B", playback_status=PB_PAUSED, is_current=True)
        self.assertIs(choose_session([a, b]), b)

    def test_nothing_is_stopped(self):
        st = build_state([], SourceDetector())
        self.assertEqual(st.status, "stopped")
        self.assertEqual(st.title, "")
        self.assertIsNone(st.position)

    def test_extrapolates_while_playing(self):
        s = SessionSnapshot(position=42.4, start=0, end=215.0, last_updated=T0, playback_status=PB_PLAYING)
        pos, dur = compute_times(s, T0 + timedelta(seconds=3.2))
        self.assertEqual((pos, dur), (45, 215))

    def test_no_extrapolation_when_paused(self):
        s = SessionSnapshot(position=42.9, start=0, end=215.0, last_updated=T0, playback_status=PB_PAUSED)
        self.assertEqual(compute_times(s, T0 + timedelta(seconds=30))[0], 42)

    def test_clamps_to_duration_and_rate(self):
        s = SessionSnapshot(position=210, start=0, end=215, last_updated=T0, playback_status=PB_PLAYING)
        self.assertEqual(compute_times(s, T0 + timedelta(seconds=30))[0], 215)
        s = SessionSnapshot(position=10, start=0, end=215, last_updated=T0, playback_status=PB_PLAYING,
                            playback_rate=2.0)
        self.assertEqual(compute_times(s, T0 + timedelta(seconds=5))[0], 20)

    def test_unknown_times(self):
        s = SessionSnapshot(position=None, start=0, end=0, playback_status=PB_PLAYING)
        self.assertEqual(compute_times(s, T0), (None, None))
        s = SessionSnapshot(position=5, start=0, end=0, playback_status=PB_PAUSED)
        self.assertEqual(compute_times(s, T0), (5, None))

    def test_nonzero_start(self):
        s = SessionSnapshot(position=15, start=10, end=110, playback_status=PB_PAUSED)
        self.assertEqual(compute_times(s, T0), (5, 100))

    def test_bogus_last_updated_ignored(self):
        s = SessionSnapshot(position=5, end=100, last_updated=datetime(1601, 1, 1, tzinfo=timezone.utc),
                            playback_status=PB_PLAYING)
        self.assertEqual(compute_times(s, T0)[0], 5)

    def test_build_state_fields(self):
        s = SessionSnapshot("chrome.exe", "Song", "Artist", "Album", PB_PLAYING, 10, 0, 200, T0,
                            is_current=True)
        st = build_state([s], SourceDetector(), [], now=T0)
        self.assertEqual((st.title, st.artist, st.album, st.source, st.status, st.position, st.duration),
                         ("Song", "Artist", "Album", "Google Chrome", "playing", 10, 200))


if __name__ == "__main__":
    unittest.main()
