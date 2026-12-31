"""Local playback timer for players that publish no SMTC timeline."""
from __future__ import annotations

from dataclasses import replace
from typing import Optional

from .protocol import NowPlaying


class EstimateClock:
    def __init__(self):
        self.key = ""
        self.duration: Optional[int] = None
        self.elapsed = 0.0
        self.running_since: Optional[float] = None

    def observe(self, key: str, status: str, now: float) -> None:
        if key != self.key:
            self.key = key
            self.duration = None
            self.elapsed = 0.0
            self.running_since = now if status == "playing" else None
            return
        if status == "playing":
            if self.running_since is None:
                self.running_since = now
        elif self.running_since is not None:
            self.elapsed += max(0.0, now - self.running_since)
            self.running_since = None

    def set_duration(self, key: str, duration: Optional[int]) -> None:
        if key == self.key and duration and duration > 0:
            self.duration = int(duration)

    def position(self, now: float) -> Optional[int]:
        if self.duration is None:
            return None
        extra = (now - self.running_since) if self.running_since is not None else 0.0
        pos = int(self.elapsed + max(0.0, extra))
        return min(pos, self.duration)


def needs_estimate(state: NowPlaying) -> bool:
    n = state.normalized()
    if n.status == "stopped" or not n.title:
        return False
    return n.duration is None or n.position is None


def apply_estimate(state: NowPlaying, clock: EstimateClock, now: float) -> NowPlaying:
    if not needs_estimate(state) or clock.duration is None:
        return state
    n = state.normalized()
    duration = n.duration if n.duration is not None else clock.duration
    position = n.position if n.position is not None else clock.position(now)
    return replace(n, position=position, duration=duration, estimated=True)
