"""Protocol handling for the Pi now-playing display.

Implements INTERFACE.md:

* One JSON object per line, UTF-8, newline-terminated (PC -> Pi).
* Handshake: PC sends {"type":"hello"}; Pi replies
  {"type":"hello","device":"pi-now-playing","v":1} followed by a newline.
* now_playing messages carry title, artist, album, source, status
  (playing | paused | stopped), position and duration (int seconds or null).
* If no message arrives for 45 seconds, the display shows the
  disconnected/waiting screen.
* artwork messages: {"type":"artwork","v":1,"key":"title|artist","format":"png",
  "data":"<base64 PNG>" | null}. key is title + "|" + artist of the matching
  now_playing message. The Pi keeps the last artwork whose key matches the
  current track. Artwork is resent by the PC after each hello handshake.
* Optional time messages: {"type":"time","v":1,"unix":...,"utc_offset":-360,"tz":"..."}.
  Older software ignores unknown types.
* Optional settings messages change the progress layout and idle clock.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import math
from dataclasses import dataclass, replace
from typing import List, Optional, Union

PROTOCOL_VERSION = 1
DEVICE_NAME = "pi-now-playing"
HELLO_REPLY = json.dumps(
    {"type": "hello", "device": DEVICE_NAME, "v": PROTOCOL_VERSION},
    separators=(",", ":"),
).encode("utf-8") + b"\n"

DISCONNECT_TIMEOUT = 45.0
MAX_LINE_BYTES = 2 * 1024 * 1024  # artwork is a base64 PNG on one line
MAX_ARTWORK_PIXELS = 4_000_000
VALID_STATUSES = ("playing", "paused", "stopped")


def _clean_str(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    # Collapse whitespace/newlines so text lays out predictably.
    return " ".join(value.split())


def _clean_seconds(value) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        v = int(value)
        return v if v >= 0 else None
    return None


@dataclass(frozen=True)
class NowPlaying:
    title: str = ""
    artist: str = ""
    album: str = ""
    source: str = ""
    status: str = "stopped"
    position: Optional[int] = None
    duration: Optional[int] = None
    # Key exactly as the PC builds it: title + "|" + artist (raw strings).
    key: str = "|"

    @staticmethod
    def from_message(msg: dict) -> "NowPlaying":
        status = msg.get("status")
        status = status.lower().strip() if isinstance(status, str) else ""
        if status not in VALID_STATUSES:
            status = "playing" if _clean_str(msg.get("title")) else "stopped"
        pos = _clean_seconds(msg.get("position"))
        dur = _clean_seconds(msg.get("duration"))
        if dur == 0:
            dur = None
        if pos is not None and dur is not None and pos > dur:
            pos = dur
        def raw(v):
            if isinstance(v, str):
                return v
            return "" if v is None else str(v)
        return NowPlaying(
            key=raw(msg.get("title")) + "|" + raw(msg.get("artist")),
            title=_clean_str(msg.get("title")),
            artist=_clean_str(msg.get("artist")),
            album=_clean_str(msg.get("album")),
            source=_clean_str(msg.get("source")),
            status=status,
            position=pos,
            duration=dur,
        )


class LineAssembler:
    """Splits a byte stream into newline-terminated lines.

    Tolerates CR LF line ends, empty lines, and over-long garbage (dropped
    until the next newline)."""

    def __init__(self, max_line: int = MAX_LINE_BYTES):
        self.buf = bytearray()
        self.max_line = max_line
        self.dropping = False

    def feed(self, data: bytes) -> List[bytes]:
        lines: List[bytes] = []
        for b in data:
            if b == 0x0A:
                if not self.dropping:
                    line = bytes(self.buf).rstrip(b"\r").strip()
                    if line:
                        lines.append(line)
                self.buf.clear()
                self.dropping = False
                continue
            if self.dropping:
                continue
            self.buf.append(b)
            if len(self.buf) > self.max_line:
                self.buf.clear()
                self.dropping = True
        return lines


@dataclass
class Artwork:
    """Decoded artwork message. image is None when the PC sent data: null
    (no artwork) or when the image could not be decoded."""
    key: str
    image: Optional[object] = None  # PIL.Image (RGB) or None
    has_artwork: bool = False
    error: str = ""


def decode_artwork(msg: dict) -> Artwork:
    key = msg.get("key")
    if not isinstance(key, str):
        return Artwork(key="", error="artwork without key")
    data = msg.get("data")
    if data is None:
        return Artwork(key=key, image=None, has_artwork=False)
    if not isinstance(data, str):
        return Artwork(key=key, error="artwork data is not a string")
    try:
        raw = base64.b64decode(data, validate=False)
    except (binascii.Error, ValueError) as exc:
        return Artwork(key=key, error="bad base64: %s" % exc)
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        if im.size[0] * im.size[1] > MAX_ARTWORK_PIXELS:
            return Artwork(key=key, error="artwork too large")
        im.load()
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            bg.alpha_composite(im)
            im = bg
        im = im.convert("RGB")
    except Exception as exc:  # corrupt or unsupported image
        return Artwork(key=key, error="bad image: %s" % exc)
    return Artwork(key=key, image=im, has_artwork=True)


@dataclass
class Hello:
    pass


@dataclass
class TimeSync:
    unix: Optional[int] = None
    utc_offset: Optional[int] = None
    tz: str = ""

    @staticmethod
    def from_message(msg: dict) -> "TimeSync":
        unix = msg.get("unix")
        offset = msg.get("utc_offset")
        try:
            unix_i = int(unix) if unix is not None and not isinstance(unix, bool) else None
        except (TypeError, ValueError):
            unix_i = None
        try:
            offset_i = int(offset) if offset is not None and not isinstance(offset, bool) else None
        except (TypeError, ValueError):
            offset_i = None
        tz = msg.get("tz")
        tz = tz.strip() if isinstance(tz, str) else ""
        return TimeSync(unix=unix_i, utc_offset=offset_i, tz=tz)


@dataclass
class SettingsMsg:
    data: dict


@dataclass
class LyricMsg:
    key: str = ""
    line: str = ""


@dataclass
class Ignored:
    reason: str


Event = Union[Hello, NowPlaying, Artwork, TimeSync, SettingsMsg, LyricMsg, Ignored]


def parse_line(line: bytes) -> Event:
    try:
        msg = json.loads(line.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return Ignored("invalid JSON: %s" % exc)
    if not isinstance(msg, dict):
        return Ignored("JSON value is not an object")
    mtype = msg.get("type")
    if mtype == "hello":
        return Hello()
    if mtype == "now_playing":
        return NowPlaying.from_message(msg)
    if mtype == "artwork":
        art = decode_artwork(msg)
        if art.error and not art.key:
            return Ignored(art.error)
        return art
    if mtype == "time":
        return TimeSync.from_message(msg)
    if mtype == "settings":
        return SettingsMsg(data=msg)
    if mtype == "lyric":
        return LyricMsg(
            key=msg.get("key") if isinstance(msg.get("key"), str) else "",
            line=msg.get("line") if isinstance(msg.get("line"), str) else "",
        )
    return Ignored("unknown type %r" % (mtype,))


class Session:
    """Tracks connection state and the latest now-playing data.

    The link counts as connected once any valid protocol message (hello or
    now_playing) has arrived, and disconnected when nothing valid has
    arrived for timeout seconds.  Media info is only shown once a
    now_playing message has been received in the current connection.
    """

    def __init__(self, timeout: float = DISCONNECT_TIMEOUT):
        self.timeout = timeout
        self.last_rx: Optional[float] = None
        self.connected = False
        self.now_playing: Optional[NowPlaying] = None
        # Artwork for the current track. artwork_known is False until an
        # artwork message for the current key has been received.
        self.artwork_key: Optional[str] = None
        self.artwork_image: Optional[object] = None
        self.artwork_known = False
        self.last_ignored: Optional[str] = None
        self.now_playing_rx: Optional[float] = None
        self.last_time: Optional[TimeSync] = None
        self.last_settings: Optional[dict] = None
        self.lyric_key = ""
        self.lyric_line = ""
        self.seeked = False

    def on_line(self, line: bytes, now: float) -> Optional[bytes]:
        """Process one line. Returns bytes to send back, if any."""
        ev = parse_line(line)
        if isinstance(ev, Ignored):
            self.last_ignored = ev.reason
            return None
        self.last_rx = now
        if not self.connected:
            # New connection: forget anything from the previous one.
            self.now_playing = None
            self.now_playing_rx = None
            self._forget_artwork()
        self.connected = True
        if isinstance(ev, Hello):
            return HELLO_REPLY
        if isinstance(ev, Artwork):
            self._on_artwork(ev)
            return None
        if isinstance(ev, TimeSync):
            self.last_time = ev
            return None
        if isinstance(ev, SettingsMsg):
            self.last_settings = ev.data
            return None
        if isinstance(ev, LyricMsg):
            self.lyric_key = ev.key
            if ev.line.strip():
                self.lyric_line = ev.line.strip()
            return None
        assert isinstance(ev, NowPlaying)
        self.now_playing = ev
        self.now_playing_rx = now
        # Artwork is only displayed when its key matches the current track,
        # so artwork belonging to another track is never shown.
        return None

    def _forget_artwork(self) -> None:
        self.artwork_key = None
        self.artwork_image = None
        self.artwork_known = False

    def _on_artwork(self, art: Artwork) -> None:
        if art.error:
            self.last_ignored = art.error
            # Treat undecodable artwork for the current track as "no artwork"
            # so the screen does not wait forever.
        # Remember the most recent artwork even if its now_playing has not
        # arrived yet; it is only ever displayed while its key matches the
        # current track (see current_artwork).
        self.artwork_key = art.key
        self.artwork_image = art.image if art.has_artwork else None
        self.artwork_known = True

    def current_artwork(self) -> Optional[object]:
        np = self.now_playing
        if np is None or not self.artwork_known or self.artwork_key != np.key:
            return None
        return self.artwork_image

    def artwork_pending(self) -> bool:
        """True if a track is showing but its artwork message has not arrived."""
        np = self.now_playing
        if not self.connected or np is None:
            return False
        if np.status == "stopped" or (not np.title and not np.artist):
            return False
        return not (self.artwork_known and self.artwork_key == np.key)

    def tick(self, now: float) -> bool:
        """Update timeout state. Returns True if the connection was just lost."""
        if self.connected and self.last_rx is not None and now - self.last_rx >= self.timeout:
            self.connected = False
            self.now_playing = None
            self.now_playing_rx = None
            self._forget_artwork()
            return True
        return False

    def screen_state(self) -> "ScreenState":
        if not self.connected:
            return ScreenState(mode="waiting")
        np = self.now_playing
        if np is None:
            return ScreenState(mode="waiting", linked=True)
        if np.status == "stopped" or (not np.title and not np.artist):
            return ScreenState(mode="idle", source=np.source)
        return ScreenState(
            mode=np.status,  # playing | paused
            title=np.title,
            artist=np.artist,
            album=np.album,
            source=np.source,
            artwork=self.current_artwork(),
            key=np.key,
            position=np.position,
            duration=np.duration,
            status=np.status,
            lyric=self.lyric_line if self.lyric_key == np.key else "",
        )


@dataclass(frozen=True)
class ScreenState:
    mode: str = "waiting"  # waiting | idle | playing | paused
    title: str = ""
    artist: str = ""
    album: str = ""
    source: str = ""
    linked: bool = False  # waiting, but the PC has said hello
    artwork: Optional[object] = None  # PIL image matching this track, or None
    key: str = ""
    position: Optional[int] = None
    duration: Optional[int] = None
    status: str = ""
    layout: str = "side"
    show_progress: bool = False
    show_time_left: bool = True
    clock_hhmm: str = ""
    clock_ampm: str = ""
    clock_day: str = ""
    clock_date: str = ""
    clock_long_date: str = ""
    clock_style: str = "split"
    clock_show_date: bool = True
    lyric: str = ""
    lyric_mode: bool = False

    def with_position(self, position: Optional[int]) -> "ScreenState":
        return replace(self, position=position)
