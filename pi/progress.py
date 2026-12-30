"""Playback position estimate and progress-bar helpers.

The PC sends integer seconds. Between messages the Pi advances the position
with monotonic time so a later clock set cannot make the bar jump.
"""
from __future__ import annotations

from typing import Optional

# Songs longer than this are treated as unknown duration (odd player data).
MAX_DURATION_SECONDS = 24 * 3600
SEEK_SECONDS = 3


def usable_duration(duration: Optional[int]) -> Optional[int]:
    if duration is None:
        return None
    try:
        value = int(duration)
    except (TypeError, ValueError):
        return None
    if value <= 0 or value > MAX_DURATION_SECONDS:
        return None
    return value


def clamp_position(position: Optional[int], duration: Optional[int]) -> Optional[int]:
    if position is None:
        return None
    try:
        value = int(position)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    dur = usable_duration(duration)
    if dur is not None and value > dur:
        return dur
    return value


def estimate_position(
    position: Optional[int],
    duration: Optional[int],
    status: str,
    rx_mono: Optional[float],
    now_mono: float,
) -> Optional[int]:
    """Advance position while playing; freeze while paused."""
    pos = clamp_position(position, duration)
    if pos is None:
        return None
    if status != "playing" or rx_mono is None:
        return pos
    elapsed = max(0.0, now_mono - rx_mono)
    est = int(pos + elapsed)
    dur = usable_duration(duration)
    if dur is not None and est > dur:
        return dur
    return est


def is_seek(estimated: Optional[int], reported: Optional[int], threshold: int = SEEK_SECONDS) -> bool:
    if estimated is None or reported is None:
        return False
    return abs(int(reported) - int(estimated)) > threshold


def format_elapsed(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds >= 3600:
        return "%d:%02d:%02d" % (seconds // 3600, (seconds % 3600) // 60, seconds % 60)
    return "%d:%02d" % (seconds // 60, seconds % 60)


def format_left(seconds: int) -> str:
    return "-" + format_elapsed(seconds)


def show_progress(duration: Optional[int], layout: str) -> bool:
    """A bar is drawn only when the layout wants one and duration is usable.

    Missing duration is common for some browser players, so the bar is hidden
    rather than labelled LIVE.
    """
    if layout not in ("side", "bottom"):
        return False
    return usable_duration(duration) is not None
