import asyncio
import io
import os
import sys
import time
import unittest
from unittest import mock

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_serial import FakeClock, FakeSerial, pi_reply  # noqa: E402
from pinowplaying.app import Companion  # noqa: E402
from pinowplaying.coverlookup import CoverLookupService  # noqa: E402
from pinowplaying.media import PB_PLAYING, SessionSnapshot  # noqa: E402
from pinowplaying.serial_link import PiLink, PortInfo  # noqa: E402


def png():
    b = io.BytesIO()
    Image.new("RGB", (300, 300), (50, 90, 160)).save(b, format="PNG")
    return b.getvalue()


class Reader:
    def __init__(self):
        self.sessions = []

    async def read_sessions(self):
        return list(self.sessions)


class OnlineCompanionTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.mono_t = 500.0
        p = mock.patch("pinowplaying.app.time.monotonic", side_effect=lambda: self.mono_t)
        p.start()
        self.addCleanup(p.stop)
        self.link = PiLink(port_lister=lambda: [PortInfo("COM7", 0x0525)],
                           opener=lambda d: setattr(self, "pi", FakeSerial(d, pi_reply, self.clock)) or self.pi,
                           handshake_timeout=1.0, retry_interval=0.0, clock=self.clock)
        self.reader = Reader()

    def wait_result(self, svc, key):
        for _ in range(100):
            if svc.result(key)[0]:
                return
            time.sleep(0.02)

    def test_online_cover_sent_when_windows_has_none(self):
        calls = []

        def lookup(title, artist, album=""):
            calls.append((title, artist))
            time.sleep(0.2)
            return png()

        svc = CoverLookupService(lookup=lookup)
        comp = Companion(self.reader, lambda: [], self.link, lookup=svc)
        title = "Queen - Bohemian Rhapsody (Official Video)"
        self.reader.sessions = [SessionSnapshot("Amazon Music.exe", title, "Queen", playback_status=PB_PLAYING,
                                                is_current=True)]
        asyncio.run(comp.step())
        msgs = self.pi.lines()
        types = [m["type"] for m in msgs]
        self.assertEqual(types[0], "hello")
        self.assertIn("now_playing", types)
        self.assertIn("artwork", types)
        self.assertIn("settings", types)
        self.assertIn("time", types)
        art = next(m for m in msgs if m["type"] == "artwork")
        self.assertIsNone(art["data"])
        self.assertEqual(calls, [])  # waits a moment for a late Windows thumbnail
        self.mono_t += 4
        t0 = time.monotonic()
        asyncio.run(comp.step())
        self.assertLess(time.monotonic() - t0, 0.15)  # lookup does not block the loop
        self.wait_result(svc, f"{title}|Queen")
        self.mono_t += 1
        asyncio.run(comp.step())
        msgs = self.pi.lines()
        art_idx = max(i for i, m in enumerate(msgs) if m["type"] == "artwork" and m.get("data"))
        self.assertEqual(msgs[art_idx - 1]["type"], "now_playing")
        self.assertEqual(msgs[art_idx]["key"], f"{title}|Queen")  # original key, not cleaned
        self.assertIsNotNone(msgs[art_idx]["data"])
        self.assertEqual(calls, [(title, "Queen")])
        # heartbeats afterwards do not resend artwork
        n = len(msgs)
        for _ in range(20):
            self.mono_t += 1
            asyncio.run(comp.step())
        self.assertTrue(all(m["type"] in ("now_playing", "time") for m in self.pi.lines()[n:]))
        svc.close()

    def test_windows_thumbnail_preferred(self):
        calls = []
        svc = CoverLookupService(lookup=lambda *a: calls.append(a) or png())
        comp = Companion(self.reader, lambda: [], self.link, lookup=svc)
        self.reader.sessions = [SessionSnapshot("Spotify.exe", "Song", "Artist", playback_status=PB_PLAYING,
                                                is_current=True, thumbnail=png())]
        asyncio.run(comp.step())
        self.mono_t += 10
        asyncio.run(comp.step())
        self.assertEqual(calls, [])
        svc.close()


if __name__ == "__main__":
    unittest.main()
