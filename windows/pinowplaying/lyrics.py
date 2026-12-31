"""Synced lyrics from LRCLIB. Results are cached in memory per track."""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.parse
import urllib.request
from typing import Optional

from .coverlookup import USER_AGENT, clean_artist, clean_for_search, clean_title, normalize

log = logging.getLogger("pinowplaying.lyrics")

GET_URL = "https://lrclib.net/api/get"
SEARCH_URL = "https://lrclib.net/api/search"
TIMEOUT = 12.0
_STAMP = re.compile(r"\[(\d+):(\d+(?:\.\d+)?)\]")


def parse_synced(text: str) -> list[tuple[float, str]]:
    lines = []
    for raw in (text or "").splitlines():
        stamps = list(_STAMP.finditer(raw))
        if not stamps:
            continue
        lyric = _STAMP.sub("", raw).strip()
        for m in stamps:
            lines.append((int(m.group(1)) * 60 + float(m.group(2)), lyric))
    lines.sort(key=lambda item: item[0])
    return lines


def line_at(lines: list[tuple[float, str]], position: float) -> str:
    current = ""
    for start, text in lines:
        if start <= position:
            current = text
        else:
            break
    return current


def _get(url: str) -> Optional[object]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read(2 * 1024 * 1024).decode("utf-8"))


def _title_ok(want: str, got: str) -> bool:
    a, b = normalize(clean_title(want)), normalize(clean_title(got))
    if not a or not b:
        return False
    return a == b or a in b or b in a


def _artist_ok(want: str, got: str) -> bool:
    a, b = normalize(clean_artist(want)), normalize(clean_artist(got))
    if not a or not b:
        return False
    return a == b or a in b or b in a


def choose_search_result(results, title: str, artist: str, duration: Optional[int] = None):
    """Pick the best synced search hit, or None."""
    candidates = []
    for item in results or []:
        if not isinstance(item, dict) or not item.get("syncedLyrics"):
            continue
        if not _title_ok(title, item.get("trackName") or item.get("name") or ""):
            continue
        item_dur = item.get("duration")
        try:
            item_dur = int(round(float(item_dur))) if item_dur is not None else None
        except (TypeError, ValueError):
            item_dur = None
        if duration and item_dur is not None and abs(item_dur - int(duration)) > 5:
            continue
        artist_hit = _artist_ok(artist, item.get("artistName") or "")
        delta = abs(item_dur - int(duration)) if duration and item_dur is not None else 9999
        candidates.append((0 if artist_hit else 1, delta, item))
    if not candidates:
        return None
    candidates.sort(key=lambda row: (row[0], row[1]))
    return candidates[0][2]


def _get_synced(getter, title: str, artist: str, album: str, duration: Optional[int], label: str):
    params = {"track_name": title, "artist_name": artist}
    if album:
        params["album_name"] = album
    if duration:
        params["duration"] = str(int(duration))
    try:
        data = getter(GET_URL + "?" + urllib.parse.urlencode(params))
    except Exception as exc:
        log.info("Lyrics %s: no synced lyrics (%s)", label, exc)
        return None
    if isinstance(data, dict) and data.get("syncedLyrics"):
        log.info("Lyrics matched via %s for %r - %r", label, artist, title)
        return parse_synced(data["syncedLyrics"])
    log.info("Lyrics %s: no synced lyrics", label)
    return None


def _search_synced(getter, params: dict, title: str, artist: str, duration: Optional[int], label: str):
    try:
        data = getter(SEARCH_URL + "?" + urllib.parse.urlencode(params))
    except Exception as exc:
        log.info("Lyrics %s: no synced lyrics (%s)", label, exc)
        return None
    hit = choose_search_result(data if isinstance(data, list) else [], title, artist, duration)
    if hit:
        log.info("Lyrics matched via %s for %r - %r", label, artist, title)
        return parse_synced(hit["syncedLyrics"])
    log.info("Lyrics %s: no synced lyrics", label)
    return None


def fetch_synced(title: str, artist: str, album: str = "", duration: Optional[int] = None,
                 getter=None) -> list[tuple[float, str]]:
    getter = getter or _get
    s_title, s_artist = clean_for_search(title, artist)
    s_artist = clean_artist(s_artist or artist)
    original_artist = clean_artist(artist) or artist
    log.info("Lyrics lookup start: %r - %r", artist, title)

    found = _get_synced(getter, title, original_artist, album, duration, "get original")
    if found:
        return found
    if (s_title or title) != title or (s_artist or artist) != original_artist:
        found = _get_synced(getter, s_title or title, s_artist or original_artist, album, duration,
                            "get normalized")
        if found:
            return found
    else:
        log.info("Lyrics get normalized: skipped, title and artist already clean")

    found = _search_synced(
        getter,
        {"track_name": s_title or title, "artist_name": s_artist or original_artist},
        s_title or title, s_artist or original_artist, duration, "search track+artist")
    if found:
        return found
    q = ("%s %s" % (s_title or title, s_artist or original_artist)).strip()
    found = _search_synced(getter, {"q": q}, s_title or title, s_artist or original_artist,
                           duration, "search q")
    if found:
        return found
    log.info("Lyrics: no synced lyrics for %r - %r", artist, title)
    return []


class LyricsCache:
    def __init__(self, fetch=fetch_synced):
        self.fetch = fetch
        self._cache: dict[str, list[tuple[float, str]]] = {}
        self._pending: set[str] = set()
        self._lock = threading.Lock()

    def request(self, key: str, title: str, artist: str, album: str, duration: Optional[int]) -> None:
        with self._lock:
            if key in self._cache or key in self._pending:
                return
            self._pending.add(key)

        def run():
            try:
                lines = self.fetch(title, artist, album, duration)
            except Exception as exc:
                log.info("Lyrics lookup failed: %s", exc)
                lines = []
            with self._lock:
                self._pending.discard(key)
                self._cache[key] = lines

        threading.Thread(target=run, name="lyrics", daemon=True).start()

    def lines(self, key: str) -> Optional[list[tuple[float, str]]]:
        with self._lock:
            return self._cache.get(key)
