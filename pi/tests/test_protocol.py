import base64, io, json, os, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from protocol import HELLO_REPLY, LineAssembler, Session, parse_line, NowPlaying, Artwork, Ignored, Hello
from renderer import render, wrap_text, FontSet
from preview import sample_cover, cover_png_b64
from PIL import Image

def np_line(title="Song", artist="Artist", status="playing", **kw):
    d = {"type": "now_playing", "v": 1, "title": title, "artist": artist, "album": "", "source": "YouTube",
         "status": status, "position": 1, "duration": 100}
    d.update(kw)
    return json.dumps(d).encode()

def art_line(key, data):
    return json.dumps({"type": "artwork", "v": 1, "key": key, "format": "png", "data": data}).encode()

COVER = cover_png_b64(sample_cover())

class ProtocolTests(unittest.TestCase):
    def test_hello_reply_exact(self):
        s = Session()
        self.assertEqual(s.on_line(b'{"type":"hello"}', 0), b'{"type":"hello","device":"pi-now-playing","v":1}\n')
        self.assertEqual(s.on_line(b'{ "type" : "hello" }', 1), HELLO_REPLY)

    def test_lines_split_and_crlf(self):
        a = LineAssembler()
        self.assertEqual(a.feed(b'{"a":1}\r\n{"b"'), [b'{"a":1}'])
        self.assertEqual(a.feed(b':2}\n\n'), [b'{"b":2}'])

    def test_bad_lines_ignored(self):
        self.assertIsInstance(parse_line(b'not json'), Ignored)
        self.assertIsInstance(parse_line(b'[1,2]'), Ignored)
        self.assertIsInstance(parse_line(b'\xff\xfe'), Ignored)
        self.assertIsInstance(parse_line(b'{"type":"other"}'), Ignored)
        s = Session()
        s.on_line(np_line(), 0)
        self.assertIsNone(s.on_line(b'garbage', 10))
        self.assertFalse(s.tick(44))
        self.assertTrue(s.connected)
        # garbage does not count as a message; timeout from last valid message
        self.assertTrue(s.tick(45.5))
        self.assertEqual(s.screen_state().mode, "waiting")

    def test_now_playing_fields(self):
        ev = parse_line(np_line(position=None, duration=None, album=""))
        self.assertIsInstance(ev, NowPlaying)
        self.assertEqual(ev.key, "Song|Artist")
        self.assertIsNone(ev.position)

    def test_states(self):
        s = Session()
        self.assertEqual(s.screen_state().mode, "waiting")
        s.on_line(b'{"type":"hello"}', 0)
        self.assertEqual(s.screen_state().mode, "waiting")
        self.assertTrue(s.screen_state().linked)
        s.on_line(np_line(), 1)
        self.assertEqual(s.screen_state().mode, "playing")
        s.on_line(np_line(status="paused"), 2)
        self.assertEqual(s.screen_state().mode, "paused")
        s.on_line(np_line(status="stopped"), 3)
        self.assertEqual(s.screen_state().mode, "idle")

    def test_artwork_matching_and_stale(self):
        s = Session()
        s.on_line(np_line("A", "X"), 0)
        self.assertTrue(s.artwork_pending())
        s.on_line(art_line("A|X", COVER), 0.1)
        self.assertFalse(s.artwork_pending())
        self.assertIsNotNone(s.screen_state().artwork)
        # Track changes: old cover must not be shown
        s.on_line(np_line("B", "Y"), 1)
        self.assertIsNone(s.screen_state().artwork)
        self.assertTrue(s.artwork_pending())
        # Late artwork for previous track is ignored
        s.on_line(art_line("A|X", COVER), 1.1)
        self.assertIsNone(s.screen_state().artwork)
        # No artwork for B
        s.on_line(art_line("B|Y", None), 1.2)
        self.assertIsNone(s.screen_state().artwork)
        self.assertFalse(s.artwork_pending())
        # Heartbeat keeps artwork
        s.on_line(np_line("B", "Y"), 16)
        self.assertFalse(s.artwork_pending())
        # Artwork arriving before its now_playing is used once the track arrives
        s.on_line(art_line("C|Z", COVER), 17)
        self.assertIsNone(s.screen_state().artwork)
        s.on_line(np_line("C", "Z"), 17.1)
        self.assertIsNotNone(s.screen_state().artwork)

    def test_artwork_cleared_on_disconnect(self):
        s = Session()
        s.on_line(np_line("A", "X"), 0)
        s.on_line(art_line("A|X", COVER), 0)
        s.tick(46)
        self.assertEqual(s.screen_state().mode, "waiting")
        s.on_line(b'{"type":"hello"}', 50)
        s.on_line(np_line("A", "X"), 50)
        self.assertIsNone(s.screen_state().artwork)

    def test_bad_artwork(self):
        s = Session()
        s.on_line(np_line("A", "X"), 0)
        s.on_line(art_line("A|X", base64.b64encode(b"not a png").decode()), 0)
        self.assertIsNone(s.screen_state().artwork)
        self.assertFalse(s.artwork_pending())

class RenderTests(unittest.TestCase):
    def test_sizes_and_palette(self):
        for size in [(250, 122), (212, 104)]:
            im = render(__import__('protocol').ScreenState("playing", "T", "A", artwork=sample_cover()), *size)
            self.assertEqual(im.size, size)
            colors = set(im.getdata())
            self.assertTrue(colors <= {(0, 0, 0), (255, 255, 255)}, colors)
        im = render(__import__('protocol').ScreenState("playing", "T", "A", artwork=sample_cover()), palette="bwr")
        self.assertTrue(set(im.getdata()) <= {(0, 0, 0), (255, 255, 255), (255, 0, 0)})

    def test_wrap_ellipsis(self):
        f = FontSet(16, bold=True)
        lines = wrap_text(f, "word " * 60, 110, 3)
        self.assertLessEqual(len(lines), 3)
        self.assertTrue(lines[-1].endswith("\u2026"))
        for ln in lines:
            self.assertLessEqual(f.width(ln), 110)
        lines = wrap_text(f, "Supercalifragilisticexpialidocious" * 3, 110, 2)
        for ln in lines:
            self.assertLessEqual(f.width(ln), 110)

if __name__ == "__main__":
    unittest.main()
