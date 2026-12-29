"""Protocol helpers for the PC <-> Pi link (see INTERFACE.md).

Pure Python, no Windows or serial dependencies, so it is unit-testable anywhere.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Optional

PROTOCOL_VERSION = 1
DEVICE_NAME = "pi-now-playing"
BAUD_RATE = 115200
HEARTBEAT_SECONDS = 15.0

VALID_STATUSES = ("playing", "paused", "stopped")

# Exact field order from INTERFACE.md.
NOW_PLAYING_FIELDS = (
    "type", "v", "title", "artist", "album", "source", "status", "position", "duration",
)


def _clean_text(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    # Drop control characters that could confuse a line-based reader.
    return "".join(ch for ch in value if ch >= " " or ch == "\t").replace("\t", " ").strip()


def _clean_seconds(value) -> Optional[int]:
    if value is None:
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return max(0, value)


@dataclass(frozen=True)
class NowPlaying:
    title: str = ""
    artist: str = ""
    album: str = ""
    source: str = ""
    status: str = "stopped"
    position: Optional[int] = None
    duration: Optional[int] = None

    def normalized(self) -> "NowPlaying":
        status = self.status if self.status in VALID_STATUSES else "stopped"
        return replace(
            self,
            title=_clean_text(self.title),
            artist=_clean_text(self.artist),
            album=_clean_text(self.album),
            source=_clean_text(self.source),
            status=status,
            position=_clean_seconds(self.position),
            duration=_clean_seconds(self.duration),
        )

    def content_key(self) -> tuple:
        """Fields whose change triggers an immediate send."""
        n = self.normalized()
        return (n.title, n.artist, n.album, n.source, n.status)

    def to_dict(self) -> dict:
        n = self.normalized()
        return {
            "type": "now_playing",
            "v": PROTOCOL_VERSION,
            "title": n.title,
            "artist": n.artist,
            "album": n.album,
            "source": n.source,
            "status": n.status,
            "position": n.position,
            "duration": n.duration,
        }


STOPPED = NowPlaying()


def encode_line(obj: dict) -> bytes:
    """One compact JSON object, UTF-8, newline-terminated."""
    return (json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def encode_now_playing(state: NowPlaying) -> bytes:
    return encode_line(state.to_dict())


def encode_hello() -> bytes:
    return encode_line({"type": "hello"})


def parse_line(line) -> Optional[dict]:
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode("utf-8", errors="replace")
    if not isinstance(line, str):
        return None
    line = line.strip()
    if not line:
        return None
    try:
        obj = json.loads(line)
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def is_hello_reply(obj: Optional[dict]) -> bool:
    if not isinstance(obj, dict):
        return False
    if obj.get("type") != "hello" or obj.get("device") != DEVICE_NAME:
        return False
    return obj.get("v", PROTOCOL_VERSION) == PROTOCOL_VERSION


class SendScheduler:
    """Decides when to send: on content change, on (re)connect, or heartbeat."""

    def __init__(self, heartbeat: float = HEARTBEAT_SECONDS):
        self.heartbeat = heartbeat
        self.last_key: Optional[tuple] = None
        self.last_sent_at: Optional[float] = None

    def reset(self) -> None:
        """Call when a connection is (re)established so state is sent at once."""
        self.last_key = None
        self.last_sent_at = None

    def should_send(self, state: NowPlaying, now: float) -> bool:
        key = state.content_key()
        if self.last_sent_at is None or key != self.last_key:
            return True
        return (now - self.last_sent_at) >= self.heartbeat

    def mark_sent(self, state: NowPlaying, now: float) -> None:
        self.last_key = state.content_key()
        self.last_sent_at = now
