"""Online cover-art fallback: iTunes Search API first, MusicBrainz + Cover Art Archive backup.

Both are free and need no API key. Used only when Windows supplies no usable
thumbnail. A result is accepted only if both its title and artist closely match
the playing track. Lookups run in a background thread so sending and heartbeats
are never blocked, and results are cached.

The artwork key is never changed by this module: cleaned titles/artists are used
only to build the search.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Optional

log = logging.getLogger("pinowplaying.coverlookup")

ITUNES_URL = "https://itunes.apple.com/search"
MUSICBRAINZ_URL = "https://musicbrainz.org/ws/2/recording/"
CAA_RELEASE_URL = "https://coverartarchive.org/release/{mbid}/front-500"
CAA_GROUP_URL = "https://coverartarchive.org/release-group/{mbid}/front-500"
# MusicBrainz asks for a meaningful User-Agent identifying the application.
USER_AGENT = "PiNowPlayingCompanion/1.0 (Windows; personal now-playing display)"
MB_USER_AGENT = "PiNowPlaying/1.x ( https://github.com/kindacodezzz/pi-now-playing )"
HTTP_TIMEOUT = 15.0
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MUSICBRAINZ_MIN_INTERVAL = 1.1  # seconds between MusicBrainz requests (~1 req/s)

TITLE_THRESHOLD = 0.88
ARTIST_THRESHOLD = 0.85

# Bracketed / trailing decorations common in YouTube titles.
_DECORATION_WORDS = (
    r"official|lyrics?|audio|video|visuali[sz]er|hd|hq|4k|8k|mv|m/v|explicit|clean|"
    r"remaster(?:ed)?|music|clip|performance|version|edit|color\s*coded|eng|sub|"
    r"with\s+lyrics|letra|paroles|full|stream|premiere|high\s+quality"
)
_BRACKETED = re.compile(r"[\(\[]([^\)\]]*)[\)\]]")
_TRAILING_DASH = re.compile(
    r"\s[-|:]\s(?:" + _DECORATION_WORDS + r")[\w\s]*$", re.IGNORECASE
)
_FEAT = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_SEPARATORS = (" - ", " – ", " — ", " | ", " -- ")


def _is_decoration(text: str) -> bool:
    t = text.strip().lower()
    if not t:
        return True
    words = re.findall(r"[\w/]+", t)
    if not words:
        return True
    return all(re.fullmatch(_DECORATION_WORDS, w, re.IGNORECASE) or w.isdigit() for w in words)


def clean_artist(artist: str) -> str:
    a = " ".join((artist or "").split())
    a = re.sub(r"\s*-\s*Topic$", "", a, flags=re.IGNORECASE)
    a = re.sub(r"VEVO$", "", a, flags=re.IGNORECASE)
    a = re.sub(r"\s*Official(\s+Channel)?$", "", a, flags=re.IGNORECASE)
    return a.strip(" -–—|")


def clean_title(title: str) -> str:
    t = " ".join((title or "").split())

    def repl(m):
        return " " if _is_decoration(m.group(1)) else m.group(0)

    prev = None
    while prev != t:
        prev = t
        t = _BRACKETED.sub(repl, t)
        t = _TRAILING_DASH.sub("", t)
    t = _FEAT.sub("", t)
    t = re.sub(r"\s*[\(\[]\s*(?:feat\.?|ft\.?|featuring)\b[^\)\]]*[\)\]]", "", t, flags=re.IGNORECASE)
    t = re.sub(r"\s+-\s+remaster(?:ed)?\b.*$", "", t, flags=re.IGNORECASE)
    t = t.strip(" -–—|*\"'")
    return " ".join(t.split())


def clean_for_search(title: str, artist: str) -> tuple[str, str]:
    """Return (title, artist) cleaned for searching only."""
    t = clean_title(title)
    a = clean_artist(artist)
    for sep in _SEPARATORS:
        if sep in t:
            left, right = t.split(sep, 1)
            left, right = left.strip(), right.strip()
            if not left or not right:
                continue
            nl, na = normalize(left), normalize(a)
            if not a or (nl and na and (nl == na or similarity(nl, na) >= 0.8
                                        or nl.startswith(na) or na.startswith(nl))):
                # "Artist - Song": drop the artist prefix.
                t = right
                if not a:
                    a = clean_artist(left)
                break
            nr = normalize(right)
            if nr and na and (nr == na or similarity(nr, na) >= 0.8):
                # "Song - Artist"
                t = left
                break
    return t.strip(), a.strip()


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold()
    text = _BRACKETED.sub(" ", text)
    text = _FEAT.sub("", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b or a.replace(" ", "") == b.replace(" ", ""):
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def artist_score(want: str, got: str) -> float:
    score = similarity(want, got)
    if want and got:
        if (" " + want + " ") in (" " + got + " ") or (" " + got + " ") in (" " + want + " "):
            score = max(score, 0.9)
    return score


def matches(title: str, artist: str, cand_title: str, cand_artist: str) -> bool:
    t = similarity(normalize(clean_title(title)), normalize(clean_title(cand_title)))
    a = artist_score(normalize(artist), normalize(cand_artist))
    return t >= TITLE_THRESHOLD and a >= ARTIST_THRESHOLD


def title_only_search(title: str, artist: str) -> bool:
    nt, na = normalize(clean_title(title)), normalize(artist)
    return (not na) or na == nt


def title_matches(title: str, cand_title: str) -> bool:
    return similarity(normalize(clean_title(title)), normalize(clean_title(cand_title))) >= TITLE_THRESHOLD


def _http_get(url: str, max_bytes: int) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        return resp.read(max_bytes + 1)[:max_bytes]


def bigger_artwork_url(url: str, size: int = 600) -> str:
    return re.sub(r"/\d+x\d+bb(\.[a-z]+)?$", lambda m: f"/{size}x{size}bb{m.group(1) or ''}", url)


def itunes_match(title: str, artist: str, fetch=None) -> Optional[dict]:
    """Return the first confident iTunes song result, or None."""
    fetch = fetch or _http_get
    title_only = title_only_search(title, artist)
    term = title.strip() if title_only else f"{artist} {title}".strip()
    query = urllib.parse.urlencode({"term": term, "media": "music", "entity": "song", "limit": 10})
    payload = json.loads(fetch(f"{ITUNES_URL}?{query}", 2 * 1024 * 1024).decode("utf-8"))
    results = payload.get("results", []) or []
    if title_only:
        top = results[0] if results else None
        if top and title_matches(title, top.get("trackName", "")):
            log.info("iTunes title-only match: %r -> %r - %r", title, top.get("artistName"), top.get("trackName"))
            return top
        log.info("iTunes title-only: no match for %r", title)
        return None
    for r in results:
        if matches(title, artist, r.get("trackName", ""), r.get("artistName", "")):
            return r
    log.info("iTunes: no confident match for %r - %r", artist, title)
    return None


def lookup_itunes_duration(title: str, artist: str, fetch=None) -> Optional[int]:
    """Track length in seconds from a confident iTunes match, or None."""
    s_title, s_artist = clean_for_search(title, artist)
    if not normalize(s_title):
        return None
    try:
        hit = itunes_match(s_title, s_artist, fetch)
    except Exception as exc:
        log.info("iTunes duration lookup failed: %s", exc)
        return None
    if not hit:
        return None
    try:
        ms = int(hit.get("trackTimeMillis") or 0)
    except (TypeError, ValueError):
        return None
    return ms // 1000 if ms > 0 else None


def lookup_itunes(title: str, artist: str, fetch=None) -> Optional[bytes]:
    fetch = fetch or _http_get
    hit = itunes_match(title, artist, fetch)
    if not hit:
        return None
    url = hit.get("artworkUrl100") or hit.get("artworkUrl60")
    if not url:
        return None
    data = fetch(bigger_artwork_url(url), MAX_IMAGE_BYTES)
    if data:
        log.info("Online cover (iTunes): %r - %r -> %r - %r",
                 artist, title, hit.get("artistName"), hit.get("trackName"))
        return data
    return None


class _RateLimiter:
    def __init__(self, interval: float):
        self.interval = interval
        self.last = 0.0
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            delta = time.monotonic() - self.last
            if delta < self.interval:
                time.sleep(self.interval - delta)
            self.last = time.monotonic()


_mb_limiter = _RateLimiter(MUSICBRAINZ_MIN_INTERVAL)


def _mb_quote(s: str) -> str:
    return '"' + re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', r"\\\1", s) + '"'


def _credit_name(credit) -> str:
    parts = []
    for c in credit or []:
        if isinstance(c, str):
            parts.append(c)
        elif isinstance(c, dict):
            parts.append(c.get("name") or (c.get("artist") or {}).get("name", ""))
            parts.append(c.get("joinphrase", ""))
    return "".join(parts).strip()


def _musicbrainz_get(fetch, url: str) -> bytes:
    """Fetch MusicBrainz JSON, retrying once after a 503."""
    def once():
        if fetch is _http_get or fetch is None:
            req = urllib.request.Request(url, headers={"User-Agent": MB_USER_AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return resp.read(2 * 1024 * 1024)
        return fetch(url, 2 * 1024 * 1024)

    try:
        return once()
    except urllib.error.HTTPError as exc:
        if exc.code != 503:
            raise
        log.info("MusicBrainz 503; retrying once")
        time.sleep(1.5)
        return once()


def lookup_musicbrainz(title: str, artist: str, fetch=None, limiter: Optional[_RateLimiter] = None) -> Optional[bytes]:
    fetch = fetch or _http_get
    limiter = limiter or _mb_limiter
    if title_only_search(title, artist):
        query = f"recording:{_mb_quote(title)}"
    else:
        query = f"recording:{_mb_quote(title)} AND artist:{_mb_quote(artist)}"
    url = MUSICBRAINZ_URL + "?" + urllib.parse.urlencode({"query": query, "fmt": "json", "limit": 8})
    limiter.wait()
    payload = json.loads(_musicbrainz_get(fetch, url).decode("utf-8"))
    for rec in payload.get("recordings", []) or []:
        cand_artist = _credit_name(rec.get("artist-credit"))
        if title_only_search(title, artist):
            if not title_matches(title, rec.get("title", "")):
                continue
        elif not matches(title, artist, rec.get("title", ""), cand_artist):
            continue
        candidates = []
        for rel in rec.get("releases", []) or []:
            if rel.get("id"):
                candidates.append(CAA_RELEASE_URL.format(mbid=rel["id"]))
            rg = rel.get("release-group") or {}
            if rg.get("id"):
                candidates.append(CAA_GROUP_URL.format(mbid=rg["id"]))
        for cover_url in candidates[:4]:
            try:
                data = fetch(cover_url, MAX_IMAGE_BYTES)
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    continue
                raise
            except Exception:
                continue
            if data:
                log.info("Online cover (MusicBrainz/CAA): %r - %r -> %r", artist, title, rec.get("title"))
                return data
    return None


def lookup_cover(title: str, artist: str, album: str = "", fetch=None) -> Optional[bytes]:
    """Return raw image bytes of a confidently matched cover, or None.

    title/artist are the original values; cleaning is applied only for the search.
    """
    s_title, s_artist = clean_for_search(title, artist)
    if not normalize(s_title):
        return None
    network_error = None
    try:
        data = lookup_itunes(s_title, s_artist, fetch)
        if data:
            log.info("Online cover matched via iTunes for %r - %r", artist, title)
            return data
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            network_error = exc
        log.info("iTunes cover lookup failed: %s", exc)
    except Exception as exc:
        network_error = exc
        log.info("iTunes cover lookup failed: %s", exc)
    if normalize(s_artist) or title_only_search(s_title, s_artist):
        try:
            data = lookup_musicbrainz(s_title, s_artist or s_title, fetch)
            if data:
                log.info("Online cover matched via MusicBrainz for %r - %r", artist, title)
                return data
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                network_error = exc
            log.info("MusicBrainz cover lookup failed: %s", exc)
        except Exception as exc:
            network_error = exc
            log.info("MusicBrainz cover lookup failed: %s", exc)
    if network_error is not None:
        log.info("Online cover lookup incomplete for %r - %r: %s", artist, title, network_error)
        raise network_error
    log.info("Online cover: no confident match for %r - %r", artist, title)
    return None


class CoverLookupService:
    """Background lookups with caching, keyed by the (original) artwork key."""

    def __init__(self, lookup: Callable[..., Optional[bytes]] = lookup_cover, enabled: bool = True):
        self.lookup = lookup
        self.enabled = enabled
        self._cache: dict[str, Optional[bytes]] = {}
        self._pending: set[str] = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="coverlookup")

    def request(self, key: str, title: str, artist: str, album: str = "") -> None:
        if not self.enabled or not (title or "").strip():
            return
        with self._lock:
            if key in self._cache or key in self._pending:
                return
            self._pending.add(key)
        self._pool.submit(self._run, key, title, artist, album)

    def _run(self, key: str, title: str, artist: str, album: str) -> None:
        result: Optional[bytes] = None
        failed = False
        try:
            result = self.lookup(title, artist, album)
        except Exception as exc:
            failed = True
            log.warning("Online cover lookup failed for %r - %r: %s", artist, title, exc)
        with self._lock:
            self._pending.discard(key)
            if not failed:
                self._cache[key] = result
            if len(self._cache) > 100:
                self._cache.pop(next(iter(self._cache)))

    def result(self, key: str) -> tuple[bool, Optional[bytes]]:
        """(done, raw image bytes or None)."""
        with self._lock:
            if key in self._cache:
                return True, self._cache[key]
        return False, None

    def close(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
