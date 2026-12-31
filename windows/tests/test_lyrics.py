import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying.coverlookup import clean_artist, clean_for_search  # noqa: E402
from pinowplaying.lyrics import choose_search_result  # noqa: E402


class ArtistCleanTests(unittest.TestCase):
    def test_strips_topic_vevo_official(self):
        self.assertEqual(clean_artist("Doja Cat - Topic"), "Doja Cat")
        self.assertEqual(clean_artist("Doja CatVEVO"), "Doja Cat")
        self.assertEqual(clean_artist("Doja Cat Official"), "Doja Cat")

    def test_channel_artist_splits_artist_title(self):
        title, artist = clean_for_search("Doja Cat - Kiss Me More (feat. SZA)", "Doja Cat - Topic")
        self.assertEqual(title, "Kiss Me More")
        self.assertEqual(artist, "Doja Cat")


class SelectionTests(unittest.TestCase):
    def test_prefers_synced_artist_and_close_duration(self):
        results = [
            {"trackName": "Kiss Me More", "artistName": "Doja Cat", "duration": 209,
             "syncedLyrics": None, "plainLyrics": "x"},
            {"trackName": "Kiss Me More (feat. SZA)", "artistName": "Doja Cat", "duration": 209,
             "syncedLyrics": "[00:01.00] Kiss"},
            {"trackName": "Kiss Me More (feat. SZA)", "artistName": "Doja Cat", "duration": 240,
             "syncedLyrics": "[00:01.00] Other"},
            {"trackName": "Other Song", "artistName": "Doja Cat", "duration": 209,
             "syncedLyrics": "[00:01.00] No"},
        ]
        hit = choose_search_result(results, "Kiss Me More", "Doja Cat", 209)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["duration"], 209)
        self.assertIn("Kiss", hit["syncedLyrics"])

    def test_rejects_duration_more_than_five_seconds_off(self):
        results = [{
            "trackName": "Kiss Me More", "artistName": "Doja Cat", "duration": 220,
            "syncedLyrics": "[00:01.00] Kiss",
        }]
        self.assertIsNone(choose_search_result(results, "Kiss Me More", "Doja Cat", 209))


if __name__ == "__main__":
    unittest.main()
