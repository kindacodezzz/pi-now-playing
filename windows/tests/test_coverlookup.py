import io
import json
import os
import sys
import threading
import time
import unittest
import urllib.error

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying.artwork import ArtworkTracker, artwork_key  # noqa: E402
from pinowplaying.config import load_config  # noqa: E402
from pinowplaying.coverlookup import (  # noqa: E402
    CoverLookupService, clean_for_search, lookup_cover, lookup_itunes, lookup_musicbrainz,
)
from pinowplaying.protocol import NowPlaying  # noqa: E402


def png_bytes(color=(200, 30, 30), size=(300, 300)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


class CleanupTests(unittest.TestCase):
    def test_cleanup(self):
        cases = {
            ("Blinding Lights (Official Video)", "TheWeekndVEVO"): ("Blinding Lights", "TheWeeknd"),
            ("Song Name (Official Audio)", "Some Artist"): ("Song Name", "Some Artist"),
            ("Song Name [Lyrics]", "Some Artist"): ("Song Name", "Some Artist"),
            ("Daft Punk - Get Lucky (Official Audio) [HD]", "Daft Punk"): ("Get Lucky", "Daft Punk"),
            ("Redbone", "Childish Gambino - Topic"): ("Redbone", "Childish Gambino"),
            ("Queen - Bohemian Rhapsody (Official Video Remastered)", "Queen Official"): ("Bohemian Rhapsody", "Queen"),
            ("Song | Artist", "Artist"): ("Song", "Artist"),
            ("Hey Ya! (Official HD Video)", "Outkast"): ("Hey Ya!", "Outkast"),
            ("Plain Song", "Plain Artist"): ("Plain Song", "Plain Artist"),
            ("Song (feat. Someone)", "Artist"): ("Song", "Artist"),
            ("Death Cup [Explicit]", "Mom Jeans."): ("Death Cup", "Mom Jeans."),
            ("*Death Cup*", "Mom Jeans."): ("Death Cup", "Mom Jeans."),
            ("Song - Remastered 2011", "Artist"): ("Song", "Artist"),
        }
        for (t, a), want in cases.items():
            self.assertEqual(clean_for_search(t, a), want, (t, a))

    def test_keeps_meaningful_parentheses_and_dashes(self):
        self.assertEqual(clean_for_search("Time (You and I)", "Kylie")[0], "Time (You and I)")
        # A dash that is not an artist prefix is kept.
        self.assertEqual(clean_for_search("Mission - Part Two", "Artist")[0], "Mission - Part Two")

    def test_artwork_key_stays_original(self):
        st = NowPlaying("Queen - Bohemian Rhapsody (Official Video)", "QueenVEVO")
        self.assertEqual(artwork_key(st), "Queen - Bohemian Rhapsody (Official Video)|QueenVEVO")


class FakeFetch:
    def __init__(self, routes):
        self.routes = routes
        self.urls = []

    def __call__(self, url, max_bytes):
        self.urls.append(url)
        for prefix, value in self.routes.items():
            if url.startswith(prefix):
                if isinstance(value, Exception):
                    raise value
                return value
        raise urllib.error.HTTPError(url, 404, "not found", None, None)


def itunes_payload(results):
    return json.dumps({"results": results}).encode()


class LookupTests(unittest.TestCase):
    def test_itunes_confident_match(self):
        img = png_bytes()
        f = FakeFetch({
            "https://itunes.apple.com/search": itunes_payload([
                {"trackName": "Bohemian Rhapsody", "artistName": "Queen",
                 "artworkUrl100": "https://img.example/a/100x100bb.jpg"},
            ]),
            "https://img.example/": img,
        })
        self.assertEqual(lookup_itunes("Bohemian Rhapsody", "Queen", f), img)
        self.assertIn("600x600bb", f.urls[-1])

    def test_itunes_rejects_unrelated(self):
        f = FakeFetch({
            "https://itunes.apple.com/search": itunes_payload([
                {"trackName": "Something Else", "artistName": "Other", "artworkUrl100": "https://img.example/x/100x100bb.jpg"},
            ]),
        })
        self.assertIsNone(lookup_itunes("How to fix a leaky faucet", "DIY Channel", f))

    def test_itunes_rejects_same_title_wrong_artist(self):
        f = FakeFetch({
            "https://itunes.apple.com/search": itunes_payload([
                {"trackName": "Hello", "artistName": "Adele", "artworkUrl100": "https://img.example/x/100x100bb.jpg"},
            ]),
        })
        self.assertIsNone(lookup_itunes("Hello", "Lionel Richie", f))

    def test_musicbrainz_backup_when_itunes_fails(self):
        img = png_bytes((10, 200, 10))
        mb = json.dumps({"recordings": [{
            "title": "Get Lucky",
            "artist-credit": [{"name": "Daft Punk", "joinphrase": " feat. "}],
            "releases": [{"id": "rel-1", "release-group": {"id": "rg-1"}}],
        }]}).encode()
        f = FakeFetch({
            "https://itunes.apple.com/search": urllib.error.URLError("down"),
            "https://musicbrainz.org/": mb,
            "https://coverartarchive.org/release/rel-1": urllib.error.HTTPError("u", 404, "nf", None, None),
            "https://coverartarchive.org/release-group/rg-1": img,
        })
        self.assertEqual(lookup_cover("Daft Punk - Get Lucky (Official Audio)", "Daft Punk", fetch=f), img)
        mb_urls = [u for u in f.urls if "musicbrainz" in u]
        self.assertEqual(len(mb_urls), 1)
        self.assertIn("Get+Lucky", mb_urls[0])

    def test_musicbrainz_rejects_bad_match(self):
        mb = json.dumps({"recordings": [{
            "title": "Completely Different", "artist-credit": [{"name": "Nobody"}],
            "releases": [{"id": "rel-1"}],
        }]}).encode()
        f = FakeFetch({"https://musicbrainz.org/": mb, "https://coverartarchive.org/": png_bytes()})
        self.assertIsNone(lookup_musicbrainz("Song", "Artist", f))

    def test_no_artist_and_no_split_returns_none(self):
        f = FakeFetch({})
        self.assertIsNone(lookup_cover("Some video", "", fetch=f))
        self.assertTrue(f.urls)

    def test_artist_equals_title_uses_title_only(self):
        img = png_bytes()
        f = FakeFetch({
            "https://itunes.apple.com/search": itunes_payload([
                {"trackName": "Edward 40hands", "artistName": "Mom Jeans.",
                 "artworkUrl100": "https://img.example/a/100x100bb.jpg",
                 "trackTimeMillis": 180000},
            ]),
            "https://img.example/": img,
        })
        self.assertEqual(lookup_cover("Edward 40hands", "Edward 40hands", fetch=f), img)
        self.assertIn("term=Edward", f.urls[0])
        self.assertNotIn("Edward+40hands+Edward", f.urls[0])
        from pinowplaying.coverlookup import lookup_itunes_duration
        self.assertEqual(lookup_itunes_duration("Edward 40hands", "Edward 40hands", fetch=f), 180)

    def test_service_background_and_cache(self):
        calls = []

        def slow(title, artist, album=""):
            calls.append((title, artist))
            time.sleep(0.3)
            return b"img"

        svc = CoverLookupService(lookup=slow)
        t0 = time.monotonic()
        svc.request("T|A", "T", "A")
        svc.request("T|A", "T", "A")
        self.assertLess(time.monotonic() - t0, 0.2)  # does not block
        self.assertEqual(svc.result("T|A"), (False, None))
        for _ in range(50):
            if svc.result("T|A")[0]:
                break
            time.sleep(0.05)
        self.assertEqual(svc.result("T|A"), (True, b"img"))
        svc.request("T|A", "T", "A")
        time.sleep(0.1)
        self.assertEqual(len(calls), 1)
        svc.close()

    def test_service_disabled(self):
        svc = CoverLookupService(lookup=lambda *a: b"x", enabled=False)
        svc.request("T|A", "T", "A")
        time.sleep(0.1)
        self.assertEqual(svc.result("T|A"), (False, None))


class TrackerKeepTests(unittest.TestCase):
    def test_keeps_cover_when_later_read_empty(self):
        t = ArtworkTracker(late_window=10)
        t.observe("A|B", png_bytes(), 0)
        self.assertIsNotNone(t.png)
        t.mark_sent()
        t.observe("A|B", None, 60)  # long after the late window
        self.assertIsNotNone(t.png)
        self.assertFalse(t.needs_send())
        t.observe("A|B", b"garbage not image", 61)
        self.assertIsNotNone(t.png)

    def test_online_does_not_override_windows(self):
        t = ArtworkTracker()
        t.observe("A|B", png_bytes((1, 2, 3)), 0)
        before = t.png
        self.assertFalse(t.set_online("A|B", b"other"))
        self.assertEqual(t.png, before)

    def test_windows_overrides_online(self):
        t = ArtworkTracker()
        t.observe("A|B", None, 0)
        t.set_online("A|B", png_bytes((9, 9, 9)))
        self.assertEqual(t.source, "online")
        t.observe("A|B", png_bytes((1, 2, 3)), 5)
        self.assertEqual(t.source, "windows")


class ConfigTests(unittest.TestCase):
    def test_default_created_and_toggle(self):
        import tempfile
        from pathlib import Path
        d = Path(tempfile.mkdtemp())
        p = d / "config.ini"
        self.assertTrue(load_config(p).online_lookup)
        self.assertTrue(p.exists())
        p.write_text("[artwork]\nonline_lookup = no\n")
        self.assertFalse(load_config(p).online_lookup)
        self.assertIn("online_lookup = no", p.read_text())  # not overwritten


if __name__ == "__main__":
    unittest.main()
