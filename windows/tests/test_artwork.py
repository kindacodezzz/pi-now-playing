import asyncio
import base64
import io
from unittest import mock
import json
import os
import sys
import unittest

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_serial import FakeClock, FakeSerial, pi_reply  # noqa: E402
from pinowplaying.app import Companion  # noqa: E402
from pinowplaying.artwork import ArtworkTracker, artwork_key, encode_artwork, make_artwork_png  # noqa: E402
from pinowplaying.media import PB_PLAYING, SessionSnapshot  # noqa: E402
from pinowplaying.protocol import NowPlaying  # noqa: E402
from pinowplaying.serial_link import PiLink, PortInfo  # noqa: E402


def image_bytes(w, h, fmt="JPEG", painter=None):
    im = Image.new("RGB", (w, h), (0, 0, 0))
    if painter:
        painter(im)
    buf = io.BytesIO()
    im.save(buf, format=fmt)
    return buf.getvalue()


class ArtworkImageTests(unittest.TestCase):
    def test_output_is_122_png(self):
        png = make_artwork_png(image_bytes(300, 300))
        im = Image.open(io.BytesIO(png))
        self.assertEqual(im.format, "PNG")
        self.assertEqual(im.size, (122, 122))

    def test_wide_thumbnail_center_cropped_not_stretched(self):
        # 16:9 image: outer ~22% on each side red/blue, middle green. The center
        # square spans x in [140, 500) of 640, so a correct center crop is all green,
        # while a stretch would keep the red and blue edges.
        def paint(im):
            w, h = im.size
            for x in range(w):
                color = (255, 0, 0) if x < 140 else (0, 0, 255) if x >= 500 else (0, 255, 0)
                for y in range(h):
                    im.putpixel((x, y), color)
        png = make_artwork_png(image_bytes(640, 360, "PNG", paint))
        im = Image.open(io.BytesIO(png)).convert("RGB")
        self.assertEqual(im.size, (122, 122))
        # Center square of a 16:9 image is entirely within the middle third -> green everywhere.
        colors = {im.getpixel((x, y)) for x in range(3, 119, 7) for y in range(3, 119, 7)}
        self.assertEqual(colors, {(0, 255, 0)})

    def test_tall_thumbnail(self):
        png = make_artwork_png(image_bytes(200, 500))
        self.assertEqual(Image.open(io.BytesIO(png)).size, (122, 122))

    def test_bad_or_missing(self):
        self.assertIsNone(make_artwork_png(None))
        self.assertIsNone(make_artwork_png(b""))
        self.assertIsNone(make_artwork_png(b"not an image"))

    def test_message_format(self):
        png = make_artwork_png(image_bytes(50, 50))
        line = encode_artwork("Song|Artist", png)
        self.assertTrue(line.endswith(b"\n"))
        obj = json.loads(line)
        self.assertEqual(list(obj), ["type", "v", "key", "format", "data"])
        self.assertEqual((obj["type"], obj["v"], obj["key"], obj["format"]), ("artwork", 1, "Song|Artist", "png"))
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(obj["data"]))).size, (122, 122))
        self.assertIsNone(json.loads(encode_artwork("|", None))["data"])

    def test_key_uses_sent_values(self):
        self.assertEqual(artwork_key(NowPlaying(" Song ", "Artist")), "Song|Artist")
        self.assertEqual(artwork_key(NowPlaying()), "|")


class TrackerTests(unittest.TestCase):
    def test_late_artwork(self):
        t = ArtworkTracker(late_window=10)
        art = image_bytes(64, 64)
        t.observe("A|B", None, 0)
        self.assertTrue(t.needs_send())
        t.mark_sent()
        self.assertFalse(t.needs_send())
        t.observe("A|B", art, 3)
        self.assertTrue(t.needs_send())
        self.assertIsNotNone(t.png)

    def test_same_artwork_new_track_resends(self):
        t = ArtworkTracker()
        art = image_bytes(64, 64)
        t.observe("A|B", art, 0)
        t.mark_sent()
        t.observe("C|B", art, 20)
        self.assertTrue(t.needs_send())


class FakeReader:
    def __init__(self):
        self.sessions = []

    async def read_sessions(self):
        return list(self.sessions)


class CompanionArtworkTests(unittest.TestCase):
    def mono(self):
        return self.mono_t

    def setUp(self):
        self.mono_t = 1000.0
        self.clock = FakeClock()
        self.pi = None
        self.present = True

        def opener(device):
            self.pi = FakeSerial(device, pi_reply, self.clock)
            return self.pi

        self.link = PiLink(
            port_lister=lambda: [PortInfo("COM7", 0x0525, 0xA4A7)] if self.present else [],
            opener=opener, handshake_timeout=1.0, retry_interval=0.0, clock=self.clock,
        )
        self.reader = FakeReader()
        self.comp = Companion(self.reader, lambda: [], self.link)
        patcher = mock.patch("pinowplaying.app.time.monotonic", side_effect=self.mono)
        patcher.start()
        self.addCleanup(patcher.stop)

    def step(self):
        asyncio.run(self.comp.step())

    def sent(self):
        return self.pi.lines()

    def test_flow(self):
        art1 = image_bytes(640, 360)
        art2 = image_bytes(300, 300, painter=lambda im: im.putpixel((0, 0), (255, 255, 255)))
        # Track 1 playing, thumbnail not yet delivered by the browser.
        self.reader.sessions = [SessionSnapshot("chrome.exe", "Song1", "Artist", playback_status=PB_PLAYING,
                                                is_current=True)]
        self.step()
        msgs = self.sent()
        types = [m["type"] for m in msgs]
        self.assertEqual(types[:3], ["hello", "now_playing", "artwork"])
        self.assertEqual(msgs[2]["key"], "Song1|Artist")
        self.assertIsNone(msgs[2]["data"])

        # Late thumbnail arrives.
        self.reader.sessions[0].thumbnail = art1
        self.step()
        msgs = self.sent()
        art_idx = max(i for i, m in enumerate(msgs) if m["type"] == "artwork")
        self.assertEqual(msgs[art_idx - 1]["type"], "now_playing")
        self.assertIsNotNone(msgs[art_idx]["data"])
        self.assertEqual(msgs[art_idx]["key"], "Song1|Artist")

        # Heartbeats resend now_playing but never artwork.
        count_before = len(msgs)
        for _ in range(40):
            self.mono_t += 1
            self.step()
        msgs = self.sent()
        later = msgs[count_before:]
        self.assertTrue(later)
        self.assertTrue(all(m["type"] in ("now_playing", "time") for m in later))
        self.assertGreaterEqual(sum(1 for m in later if m["type"] == "now_playing"), 2)
        self.assertFalse(any(m["type"] == "artwork" for m in later))

        # Track change with new artwork: now_playing then artwork.
        self.reader.sessions = [SessionSnapshot("chrome.exe", "Song2", "Artist", playback_status=PB_PLAYING,
                                                is_current=True, thumbnail=art2)]
        self.step()
        msgs = self.sent()
        art_idx = max(i for i, m in enumerate(msgs) if m["type"] == "artwork")
        self.assertEqual(msgs[art_idx - 1]["type"], "now_playing")
        self.assertEqual(msgs[art_idx - 1]["title"], "Song2")
        self.assertEqual(msgs[art_idx]["key"], "Song2|Artist")

        # Unplug, replug: after new handshake, current state then current artwork.
        self.pi.unplugged = True
        self.step()
        self.assertFalse(self.link.connected)
        old = self.pi
        self.clock.t += 1
        self.step()
        self.assertTrue(self.link.connected)
        self.assertIsNot(self.pi, old)
        msgs = self.sent()
        self.assertEqual([m["type"] for m in msgs[:3]], ["hello", "now_playing", "artwork"])
        self.assertEqual(msgs[2]["key"], "Song2|Artist")
        self.assertIsNotNone(msgs[2]["data"])

    def test_nothing_playing_sends_stopped_and_null_artwork(self):
        self.reader.sessions = []
        self.step()
        msgs = self.sent()
        self.assertEqual(msgs[1]["status"], "stopped")
        self.assertEqual(msgs[2]["type"], "artwork")
        self.assertIsNone(msgs[2]["data"])


if __name__ == "__main__":
    unittest.main()
