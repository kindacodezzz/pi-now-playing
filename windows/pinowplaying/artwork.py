"""Artwork handling: resize session thumbnails to 122x122 PNG and decide when to send.

Pure logic apart from Pillow, unit-testable on any OS.
"""
from __future__ import annotations

import base64
import hashlib
import io
import logging
from typing import Optional

from .protocol import PROTOCOL_VERSION, NowPlaying, encode_line

log = logging.getLogger("pinowplaying.artwork")

ARTWORK_SIZE = 122
# Browsers often deliver the thumbnail a moment after the title changes.
LATE_ARTWORK_WINDOW = 10.0


def artwork_key(state: NowPlaying) -> str:
    """key = title + "|" + artist, using the values as sent in now_playing."""
    n = state.normalized()
    return f"{n.title}|{n.artist}"


def make_artwork_png(raw: Optional[bytes], size: int = ARTWORK_SIZE) -> Optional[bytes]:
    """Decode an image, center-crop to a square, resize to size x size, encode PNG."""
    if not raw:
        return None
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(raw)) as im:
            im.load()
            try:
                im = ImageOps.exif_transpose(im) or im
            except Exception:
                pass
            if im.mode in ("P", "LA", "PA"):
                im = im.convert("RGBA")
            elif im.mode not in ("RGB", "RGBA", "L"):
                im = im.convert("RGB")
            out = ImageOps.fit(
                im, (size, size), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5)
            )
            buf = io.BytesIO()
            out.save(buf, format="PNG", optimize=True)
            return buf.getvalue()
    except Exception as exc:
        log.debug("Could not decode artwork: %s", exc)
        return None


def encode_artwork(key: str, png: Optional[bytes]) -> bytes:
    data = base64.b64encode(png).decode("ascii") if png else None
    return encode_line(
        {"type": "artwork", "v": PROTOCOL_VERSION, "key": key, "format": "png", "data": data}
    )


def raw_digest(raw: Optional[bytes]) -> Optional[str]:
    if not raw:
        return None
    return hashlib.sha1(raw).hexdigest()


class ArtworkTracker:
    """Tracks the current track's artwork and decides when an artwork message is due.

    Rules (INTERFACE.md):
    * send once when the artwork or the track key changes, right after the
      matching now_playing message;
    * heartbeats never resend artwork;
    * resend the current artwork after each new hello handshake;
    * re-check for a short window after a track change so late thumbnails
      (common in browsers) still get sent.
    """

    def __init__(self, late_window: float = LATE_ARTWORK_WINDOW):
        self.late_window = late_window
        self.key: Optional[str] = None
        self.png: Optional[bytes] = None
        self.digest: Optional[str] = None
        self.source: Optional[str] = None  # "windows" | "online" | None
        self.windows_seen = False
        self.key_changed_at: float = 0.0
        self.sent_key: Optional[str] = None
        self.sent_png: Optional[bytes] = None
        self.ever_sent = False
        self.force = True  # send after a new connection

    def on_connected(self) -> None:
        self.force = True

    def in_late_window(self, now: float) -> bool:
        return self.key is not None and (now - self.key_changed_at) <= self.late_window

    def wants_thumbnail(self, key: str, now: float) -> bool:
        """Whether the reader should fetch the thumbnail this poll."""
        if key != self.key:
            return True
        if self.png is None:
            return True
        return self.in_late_window(now)

    def observe(self, key: str, raw: Optional[bytes], now: float, fetched: bool = True) -> None:
        """Record the Windows thumbnail seen for the current track.

        fetched=False means the thumbnail was not read this poll (cached value kept).
        An already received cover is kept for the same track if a later read fails
        or comes back empty.
        """
        if key != self.key:
            self.key = key
            self.key_changed_at = now
            self.png = None
            self.digest = None
            self.source = None
            self.windows_seen = False
            fetched = True
        if not fetched:
            return
        digest = raw_digest(raw)
        if digest is None:
            return  # keep whatever cover this track already has
        if digest == self.digest and self.source == "windows":
            return
        png = make_artwork_png(raw)
        if png is None:
            return  # undecodable thumbnail: keep the existing cover
        self.digest = digest
        self.png = png
        self.source = "windows"
        self.windows_seen = True

    def set_online(self, key: str, png: Optional[bytes]) -> bool:
        """Use an online cover for the current track if Windows has not supplied one."""
        if key != self.key or not png or self.source == "windows":
            return False
        if self.png == png:
            return False
        self.png = png
        self.source = "online"
        return True

    def has_windows_cover(self) -> bool:
        return self.source == "windows" and self.png is not None

    def needs_send(self) -> bool:
        if self.key is None:
            return False
        if self.force or not self.ever_sent:
            return True
        return self.sent_key != self.key or self.sent_png != self.png

    def message(self) -> bytes:
        return encode_artwork(self.key or "|", self.png)

    def mark_sent(self) -> None:
        self.sent_key = self.key
        self.sent_png = self.png
        self.ever_sent = True
        self.force = False
