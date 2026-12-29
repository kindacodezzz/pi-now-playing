"""Turn raw media-session snapshots into protocol NowPlaying states.

Pure logic (no WinRT), unit-testable on any OS.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Optional

from .protocol import NowPlaying, STOPPED
from .sources import SourceDetector, WindowInfo

# Playback status values of GlobalSystemMediaTransportControlsSessionPlaybackStatus.
PB_CLOSED = 0
PB_OPENED = 1
PB_CHANGING = 2
PB_STOPPED = 3
PB_PLAYING = 4
PB_PAUSED = 5


def map_status(playback_status: Optional[int]) -> str:
    if playback_status == PB_PLAYING:
        return "playing"
    if playback_status == PB_PAUSED:
        return "paused"
    return "stopped"


@dataclass
class SessionSnapshot:
    app_id: str = ""
    title: str = ""
    artist: str = ""
    album: str = ""
    playback_status: Optional[int] = None
    position: Optional[float] = None      # seconds, as reported
    start: Optional[float] = None         # seconds
    end: Optional[float] = None           # seconds
    last_updated: Optional[datetime] = None
    playback_rate: Optional[float] = None
    is_current: bool = False
    thumbnail: Optional[bytes] = None   # raw encoded image bytes, if fetched
    thumbnail_fetched: bool = False

    @property
    def status(self) -> str:
        return map_status(self.playback_status)


def choose_session(sessions: Iterable[SessionSnapshot]) -> Optional[SessionSnapshot]:
    """Prefer a currently playing session; fall back to the current session."""
    sessions = list(sessions)
    playing = [s for s in sessions if s.status == "playing"]
    for s in playing:
        if s.is_current:
            return s
    if playing:
        # Prefer one that has a title over an empty one.
        titled = [s for s in playing if (s.title or "").strip()]
        return (titled or playing)[0]
    for s in sessions:
        if s.is_current:
            return s
    # No current session reported: use a paused one if present.
    paused = [s for s in sessions if s.status == "paused"]
    return paused[0] if paused else None


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def compute_times(
    snap: SessionSnapshot, now: Optional[datetime] = None
) -> tuple[Optional[int], Optional[int]]:
    """Return (position, duration) in integer seconds or None."""
    start = snap.start or 0.0
    end = snap.end
    duration: Optional[float] = None
    if end is not None and end > start:
        duration = end - start

    pos: Optional[float] = None
    if snap.position is not None:
        pos = snap.position - start if snap.position >= start else snap.position
        if pos < 0:
            pos = 0.0
        if snap.status == "playing" and snap.last_updated is not None:
            now = now or datetime.now(timezone.utc)
            try:
                elapsed = (_as_utc(now) - _as_utc(snap.last_updated)).total_seconds()
            except (TypeError, ValueError, OverflowError):
                elapsed = 0.0
            # Ignore bogus timestamps (unset values, clock jumps).
            if 0 < elapsed < 24 * 3600:
                rate = snap.playback_rate if snap.playback_rate and snap.playback_rate > 0 else 1.0
                pos += elapsed * rate
        if duration is not None and pos > duration:
            pos = duration

    position_i = int(pos) if pos is not None else None
    duration_i = int(round(duration)) if duration is not None else None
    if duration_i == 0:
        duration_i = None
    return position_i, duration_i


def build_state(
    sessions: Iterable[SessionSnapshot],
    detector: SourceDetector,
    windows: Iterable[WindowInfo] = (),
    now: Optional[datetime] = None,
    mono_now: float = 0.0,
) -> NowPlaying:
    snap = choose_session(sessions)
    if snap is None:
        return STOPPED
    status = snap.status
    title = (snap.title or "").strip()
    artist = (snap.artist or "").strip()
    if status == "stopped" and not title and not artist:
        return STOPPED
    source = detector.detect(snap.app_id, title, windows, mono_now)
    if status == "stopped":
        position, duration = None, None
    else:
        position, duration = compute_times(snap, now)
    return NowPlaying(
        title=title,
        artist=artist,
        album=(snap.album or "").strip(),
        source=source,
        status=status,
        position=position,
        duration=duration,
    )
