import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinowplaying.sources import SourceDetector, WindowInfo, friendly_app_name, is_browser_aumid  # noqa: E402


class SourceTests(unittest.TestCase):
    def test_native_amazon_music(self):
        d = SourceDetector()
        for aumid in (
            "AmazonMobileLLC.AmazonMusic_kc6t79cpj4tp0!App",
            "Amazon.com.AmazonMusic",
            "Amazon Music.exe",
        ):
            self.assertEqual(d.detect(aumid, "Song"), "Amazon Music", aumid)

    def test_youtube_pwa_named(self):
        d = SourceDetector()
        self.assertEqual(d.detect("YouTube", "Video"), "YouTube")

    def test_browser_window_title_match(self):
        d = SourceDetector()
        wins = [
            WindowInfo("Never Gonna Give You Up - YouTube - Google Chrome", "chrome.exe"),
            WindowInfo("Inbox - Mail", "outlook.exe"),
        ]
        self.assertEqual(d.detect("chrome.exe", "Never Gonna Give You Up", wins, 0), "YouTube")

    def test_amazon_music_web(self):
        d = SourceDetector()
        wins = [WindowInfo("Amazon Music Unlimited - Microsoft Edge", "msedge.exe")]
        self.assertEqual(d.detect("msedge.exe", "Some Song", wins, 0), "Amazon Music")

    def test_tab_switch_keeps_remembered_source(self):
        d = SourceDetector()
        wins = [WindowInfo("Song A - YouTube - Google Chrome", "chrome.exe")]
        self.assertEqual(d.detect("chrome.exe", "Song A", wins, 0), "YouTube")
        # User switched to another tab: window title no longer mentions YouTube.
        switched = [WindowInfo("Some news article - Google Chrome", "chrome.exe")]
        self.assertEqual(d.detect("chrome.exe", "Song A", switched, 5), "YouTube")
        # Next track in the same browser session while still on another tab.
        self.assertEqual(d.detect("chrome.exe", "Song B", switched, 10), "YouTube")

    def test_track_title_match_beats_other_site_window(self):
        d = SourceDetector()
        wins = [
            WindowInfo("Track X - Amazon Music", "chrome.exe"),
            WindowInfo("Other video - YouTube - Google Chrome", "chrome.exe"),
        ]
        self.assertEqual(d.detect("chrome.exe", "Track X", wins, 0), "Amazon Music")

    def test_ambiguous_sites_use_memory_then_browser_name(self):
        d = SourceDetector()
        wins = [WindowInfo("A - YouTube", "chrome.exe"), WindowInfo("Amazon Music", "chrome.exe")]
        self.assertEqual(d.detect("chrome.exe", "Zzz", wins, 0), "Google Chrome")

    def test_firefox_aumid_is_browser(self):
        self.assertTrue(is_browser_aumid("308046B0AF4A39CB"))
        d = SourceDetector()
        self.assertEqual(d.detect("308046B0AF4A39CB", "Song", [], 0), "Firefox")
        wins = [WindowInfo("Song - YouTube — Mozilla Firefox", "firefox.exe")]
        self.assertEqual(d.detect("308046B0AF4A39CB", "Song", wins, 0), "YouTube")

    def test_chromium_pwa_id(self):
        self.assertTrue(is_browser_aumid("Chrome._crx_agimnkijcaahngcdmfeangaknmldooml"))
        d = SourceDetector()
        wins = [WindowInfo("Song - YouTube", "chrome_proxy.exe")]
        self.assertEqual(d.detect("Chrome._crx_agimnkijcaahngcdmfeangaknmldooml", "Song", wins), "YouTube")

    def test_other_apps_human_readable(self):
        d = SourceDetector()
        self.assertEqual(d.detect("Spotify.exe", "Song"), "Spotify")
        self.assertEqual(d.detect("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify", "Song"), "Spotify")
        self.assertEqual(friendly_app_name("vlc.exe"), "VLC")
        self.assertEqual(friendly_app_name("Foo.BarPlayer_1234!App"), "BarPlayer")
        self.assertEqual(d.detect("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"), "Media Player")


if __name__ == "__main__":
    unittest.main()
