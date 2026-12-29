"""Identify the source app of a Windows media session (YouTube, Amazon Music, ...).

Pure logic: the Windows-specific gathering of window titles lives in winmedia.py
and is passed in as a list of WindowInfo.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Iterable, Optional

YOUTUBE = "YouTube"
AMAZON_MUSIC = "Amazon Music"


@dataclass(frozen=True)
class WindowInfo:
    title: str
    exe: str = ""  # executable file name, e.g. "chrome.exe" (may be empty)


# Browser executables (desktop browsers report their exe name as the AUMID).
BROWSER_EXES = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "opera.exe": "Opera",
    "opera_gx.exe": "Opera GX",
    "vivaldi.exe": "Vivaldi",
    "chromium.exe": "Chromium",
    "librewolf.exe": "LibreWolf",
    "waterfox.exe": "Waterfox",
    "arc.exe": "Arc",
    "thorium.exe": "Thorium",
}

# Known browser AUMIDs that are not exe names.
KNOWN_BROWSER_AUMIDS = {
    "308046b0af4a39cb": "Firefox",  # Firefox reports this opaque id to SMTC
    "chrome": "Google Chrome",
    "msedge": "Microsoft Edge",
}

KNOWN_APP_NAMES = {
    "spotify.exe": "Spotify",
    "vlc.exe": "VLC",
    "wmplayer.exe": "Windows Media Player",
    "itunes.exe": "iTunes",
    "foobar2000.exe": "foobar2000",
    "musicbee.exe": "MusicBee",
    "aimp.exe": "AIMP",
    "microsoft.zunemusic": "Media Player",
    "microsoft.media.player": "Media Player",
    "appleinc.applemusicwin": "Apple Music",
    "appleinc.itunes": "iTunes",
    "spotifyab.spotifymusic": "Spotify",
}


def _norm(s: Optional[str]) -> str:
    return (s or "").strip().lower()


def _base(aumid: str) -> str:
    return os.path.basename(_norm(aumid).replace("\\", "/"))


def is_browser_aumid(aumid: str) -> bool:
    a = _norm(aumid)
    if not a:
        return False
    if _base(a) in BROWSER_EXES or a in KNOWN_BROWSER_AUMIDS:
        return True
    # Chromium/Edge installed web apps (PWAs): "Chrome._crx_<id>", "MSEdge._crx_<id>"
    if "_crx_" in a:
        return True
    if a.startswith(("chrome.", "msedge.", "brave.")) and not a.endswith(".exe"):
        return True
    return False


def browser_name(aumid: str) -> str:
    a = _norm(aumid)
    base = _base(a)
    if base in BROWSER_EXES:
        return BROWSER_EXES[base]
    if a in KNOWN_BROWSER_AUMIDS:
        return KNOWN_BROWSER_AUMIDS[a]
    if a.startswith("msedge"):
        return "Microsoft Edge"
    if a.startswith("brave"):
        return "Brave"
    if a.startswith("chrome"):
        return "Google Chrome"
    return "Web browser"


def friendly_app_name(aumid: str) -> str:
    """Human-readable name for an arbitrary AUMID."""
    a = (aumid or "").strip()
    if not a:
        return "Unknown"
    low = a.lower()
    base = _base(low)
    if base in BROWSER_EXES:
        return BROWSER_EXES[base]
    if low in KNOWN_BROWSER_AUMIDS:
        return KNOWN_BROWSER_AUMIDS[low]
    if base in KNOWN_APP_NAMES:
        return KNOWN_APP_NAMES[base]
    family = low.split("!")[0].split("_")[0]
    family_cased = a.split("!")[0].split("_")[0]
    if family in KNOWN_APP_NAMES:
        return KNOWN_APP_NAMES[family]
    if is_browser_aumid(a):
        return browser_name(a)
    if "!" in a:
        # Packaged app: use the application id after '!', else the package name.
        tail = a.split("!", 1)[1]
        name = tail.split(".")[-1] if tail else family.split(".")[-1]
        if name.lower() in ("app", "application"):
            name = family_cased.split(".")[-1]
    else:
        name = base[:-4] if base.endswith(".exe") else base
        name = a[:-4] if (a.lower().endswith(".exe") and "\\" not in a and "/" not in a) else name
    name = re.sub(r"[_.]+", " ", name).strip()
    if not name:
        return "Unknown"
    return name[:1].upper() + name[1:]


def site_from_text(text: str) -> Optional[str]:
    t = _norm(text)
    if not t:
        return None
    if "amazon music" in t or "music.amazon." in t:
        return AMAZON_MUSIC
    if "youtube" in t:
        return YOUTUBE
    return None


def source_from_aumid(aumid: str) -> Optional[str]:
    """Direct identification from the AUMID (native apps and named PWAs)."""
    a = _norm(aumid)
    if not a:
        return None
    if "amazon" in a and "music" in a:
        return AMAZON_MUSIC
    if "youtube" in a:
        return YOUTUBE
    return None


def _title_matches(window_title: str, media_title: str) -> bool:
    m = _norm(media_title)
    return len(m) >= 2 and m in _norm(window_title)


def _is_browser_window(w: WindowInfo) -> bool:
    exe = _norm(w.exe)
    if not exe:
        return True
    return exe in BROWSER_EXES or "chrome_proxy" in exe or "pwa" in exe


class SourceDetector:
    """Detects YouTube / Amazon Music, remembering results per browser session/track."""

    def __init__(self, memory_ttl: float = 6 * 3600.0):
        self.memory_ttl = memory_ttl
        self._by_track: dict[tuple[str, str], tuple[str, float]] = {}
        self._by_session: dict[str, tuple[str, float]] = {}

    def _remember(self, aumid: str, title: str, source: str, now: float) -> None:
        self._by_track[(_norm(aumid), _norm(title))] = (source, now)
        self._by_session[_norm(aumid)] = (source, now)

    def _recall(self, aumid: str, title: str, now: float) -> Optional[str]:
        hit = self._by_track.get((_norm(aumid), _norm(title)))
        if hit and now - hit[1] <= self.memory_ttl:
            return hit[0]
        hit = self._by_session.get(_norm(aumid))
        if hit and now - hit[1] <= self.memory_ttl:
            return hit[0]
        return None

    def detect(
        self,
        aumid: str,
        media_title: str = "",
        windows: Iterable[WindowInfo] = (),
        now: float = 0.0,
    ) -> str:
        direct = source_from_aumid(aumid)
        if direct:
            return direct

        if not is_browser_aumid(aumid):
            return friendly_app_name(aumid)

        wins = [w for w in windows if _is_browser_window(w)]
        detected: Optional[str] = None

        # 1) A browser window whose title contains the media title and names the
        #    site, e.g. "Song name - YouTube - Google Chrome".
        if media_title:
            hits = {
                site_from_text(w.title)
                for w in wins
                if _title_matches(w.title, media_title) and site_from_text(w.title)
            }
            if len(hits) == 1:
                detected = hits.pop()

        # 2) Otherwise, if the browser windows name exactly one of the sites.
        if detected is None:
            sites = {s for s in (site_from_text(w.title) for w in wins) if s}
            if len(sites) == 1:
                detected = sites.pop()

        if detected:
            self._remember(aumid, media_title, detected, now)
            return detected

        remembered = self._recall(aumid, media_title, now)
        if remembered:
            self._by_track[(_norm(aumid), _norm(media_title))] = (remembered, now)
            return remembered

        return browser_name(aumid)
