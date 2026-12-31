"""Synced lyrics from LRCLIB. Results are cached in memory per track."""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.parse
import urllib.request
from typing import Optional

from .coverlookup import USER_AGENT, clean_for_search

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


def fetch_synced(title: str, artist: str, album: str = "", duration: Optional[int] = None,
                 getter=None) -> list[tuple[float, str]]:
    getter = getter or _get
    s_title, s_artist = clean_for_search(title, artist)
    params = {"track_name": s_title or title, "artist_name": s_artist or artist}
    if album:
        params["album_name"] = album
    if duration:
        params["duration"] = str(int(duration))
    try:
        data = getter(GET_URL + "?" + urllib.parse.urlencode(params))
        if isinstance(data, dict) and data.get("syncedLyrics"):
            return parse_synced(data["syncedLyrics"])
    except Exception as exc:
        log.info("LRCLIB get failed: %s", exc)
    try:
        data = getter(SEARCH_URL + "?" + urllib.parse.urlencode({
            "track_name": params["track_name"], "artist_name": params["artist_name"],
        }))
        if isinstance(data, list):
            for item in data:
                if isinstance(item, dict) and item.get("syncedLyrics"):
                    return parse_synced(item["syncedLyrics"])
    except Exception as exc:
        log.info("LRCLIB search failed: %s", exc)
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
