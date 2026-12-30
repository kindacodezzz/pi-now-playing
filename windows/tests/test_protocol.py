import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying.protocol import (  # noqa: E402
    NOW_PLAYING_FIELDS, NowPlaying, SendScheduler, encode_hello, encode_now_playing,
    encode_settings, encode_time, is_hello_reply, parse_line,
)


class ProtocolTests(unittest.TestCase):
    def test_now_playing_exact_fields_and_newline(self):
        data = encode_now_playing(NowPlaying("Song", "Artist", "Album", "YouTube", "playing", 42, 215))
        self.assertTrue(data.endswith(b"\n"))
        self.assertEqual(data.count(b"\n"), 1)
        obj = json.loads(data.decode("utf-8"))
        self.assertEqual(tuple(obj.keys()), NOW_PLAYING_FIELDS)
        self.assertEqual(obj, {"type": "now_playing", "v": 1, "title": "Song", "artist": "Artist",
                              "album": "Album", "source": "YouTube", "status": "playing",
                              "position": 42, "duration": 215})

    def test_utf8_not_escaped(self):
        data = encode_now_playing(NowPlaying("Beyoncé – Déjà Vu", "Sigur Rós"))
        self.assertIn("Beyoncé".encode("utf-8"), data)
        self.assertNotIn(b"\\u", data)

    def test_nulls_and_invalid_status(self):
        obj = json.loads(encode_now_playing(NowPlaying(status="weird", position=None, duration=None)))
        self.assertEqual(obj["status"], "stopped")
        self.assertIsNone(obj["position"])
        self.assertIsNone(obj["duration"])

    def test_control_chars_stripped(self):
        obj = json.loads(encode_now_playing(NowPlaying("a\nb\r", "c\x00")))
        self.assertEqual(obj["title"], "ab")
        self.assertEqual(obj["artist"], "c")

    def test_hello(self):
        self.assertEqual(encode_hello(), b'{"type":"hello"}\n')
        self.assertTrue(is_hello_reply(parse_line(b'{"type":"hello","device":"pi-now-playing","v":1}\r\n')))
        self.assertFalse(is_hello_reply(parse_line(b'{"type":"hello","device":"other","v":1}')))
        self.assertFalse(is_hello_reply(parse_line(b'{"type":"hello","device":"pi-now-playing","v":2}')))
        self.assertFalse(is_hello_reply(parse_line(b"garbage")))
        self.assertFalse(is_hello_reply(parse_line(b"[1,2]")))

    def test_time_and_settings_lines(self):
        t = json.loads(encode_time(1798522860, -360, "Central Standard Time").decode())
        self.assertEqual(t["type"], "time")
        self.assertEqual(t["unix"], 1798522860)
        self.assertEqual(t["utc_offset"], -360)
        s = json.loads(encode_settings({"layout": "bottom", "clock_after": 60}).decode())
        self.assertEqual(s["type"], "settings")
        self.assertEqual(s["v"], 1)
        self.assertEqual(s["layout"], "bottom")

    def test_scheduler(self):
        s = SendScheduler(heartbeat=15)
        a = NowPlaying("A", "X", status="playing", position=1)
        self.assertTrue(s.should_send(a, 0))
        s.mark_sent(a, 0)
        # position change alone is not a content change
        b = NowPlaying("A", "X", status="playing", position=5)
        self.assertFalse(s.should_send(b, 5))
        self.assertTrue(s.should_send(b, 15))
        for changed in (
            NowPlaying("B", "X", status="playing"),
            NowPlaying("A", "Y", status="playing"),
            NowPlaying("A", "X", album="Z", status="playing"),
            NowPlaying("A", "X", source="YouTube", status="playing"),
            NowPlaying("A", "X", status="paused"),
        ):
            self.assertTrue(s.should_send(changed, 1))
        s.reset()
        self.assertTrue(s.should_send(b, 1))

    def test_seek_sends_immediately(self):
        s = SendScheduler(heartbeat=15)
        a = NowPlaying("A", "X", status="playing", position=10, duration=200)
        s.mark_sent(a, 0)
        drifted = NowPlaying("A", "X", status="playing", position=12, duration=200)
        self.assertFalse(s.should_send(drifted, 2))
        seek = NowPlaying("A", "X", status="playing", position=80, duration=200)
        self.assertTrue(s.should_send(seek, 3))
        paused = NowPlaying("A", "X", status="paused", position=10, duration=200)
        s.mark_sent(paused, 4)
        paused_seek = NowPlaying("A", "X", status="paused", position=40, duration=200)
        self.assertTrue(s.should_send(paused_seek, 5))


if __name__ == "__main__":
    unittest.main()
