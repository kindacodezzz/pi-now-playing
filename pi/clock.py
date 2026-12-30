"""Clock time for the idle screen.

The Pi Zero has no battery-backed clock. Time comes from the PC when
available, then from a synced system clock (NTP). A wrong time is never
shown: if the clock is not trusted, the face uses --:--.
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional

log = logging.getLogger("now_playing.clock")

MIN_VALID_UNIX = 1735689600  # 2025-01-01 UTC
MAX_SKEW_SET_SECONDS = 2
OFFSET_MIN = -14 * 60
OFFSET_MAX = 14 * 60


def valid_unix(unix) -> Optional[int]:
    try:
        value = int(unix)
    except (TypeError, ValueError):
        return None
    if value < MIN_VALID_UNIX:
        return None
    return value


def valid_offset(minutes) -> Optional[int]:
    try:
        value = int(minutes)
    except (TypeError, ValueError):
        return None
    if value < OFFSET_MIN or value > OFFSET_MAX:
        return None
    return value


def ntp_synchronized() -> bool:
    if os.path.exists("/run/systemd/timesync/synchronized"):
        return True
    try:
        import subprocess
        out = subprocess.check_output(
            ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
            timeout=2, stderr=subprocess.DEVNULL,
        )
        return out.strip().lower() in (b"yes", b"1", b"true")
    except Exception:
        return False


def system_unix_valid(now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    return now >= MIN_VALID_UNIX


def system_timezone_name() -> str:
    for path in ("/etc/timezone",):
        try:
            name = open(path, encoding="utf-8").read().strip()
            if name:
                return name
        except OSError:
            pass
    try:
        link = os.readlink("/etc/localtime")
        marker = "zoneinfo/"
        if marker in link:
            return link.split(marker, 1)[1]
    except OSError:
        pass
    return ""


def timezone_is_utc(name: Optional[str] = None) -> bool:
    name = (name if name is not None else system_timezone_name()).strip()
    if not name:
        return True
    upper = name.upper()
    return upper in ("UTC", "GMT", "ETC/UTC", "ETC/GMT", "UCT", "UNIVERSAL", "ZULU")


def set_system_clock(unix: int) -> bool:
    try:
        time.clock_settime(time.CLOCK_REALTIME, float(unix))
        return True
    except (AttributeError, OSError, PermissionError) as exc:
        log.debug("could not set system clock: %s", exc)
        return False


class Clock:
    """Tracks PC time, saved offset, and whether the displayed time is trusted."""

    def __init__(self, state_dir: str, config_offset: Optional[int] = None,
                 set_clock: bool = True):
        self.state_dir = state_dir
        self.path = os.path.join(state_dir, "clock.json")
        self.config_offset = valid_offset(config_offset) if config_offset is not None else None
        self.set_clock = set_clock
        self.pc_unix: Optional[int] = None
        self.pc_mono: Optional[float] = None
        self.pc_offset: Optional[int] = None
        self.saved_offset: Optional[int] = None
        self._load()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        self.saved_offset = valid_offset(data.get("utc_offset"))

    def _save(self) -> None:
        if self.saved_offset is None:
            return
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump({"utc_offset": self.saved_offset}, fh)
            os.replace(tmp, self.path)
        except OSError as exc:
            log.debug("could not save clock offset: %s", exc)

    def apply_pc_time(self, unix, utc_offset, now_mono: Optional[float] = None) -> bool:
        unix_i = valid_unix(unix)
        offset = valid_offset(utc_offset)
        if unix_i is None:
            return False
        now_mono = time.monotonic() if now_mono is None else now_mono
        self.pc_unix = unix_i
        self.pc_mono = now_mono
        if offset is not None:
            self.pc_offset = offset
            self.saved_offset = offset
            self._save()
        if self.set_clock and abs(time.time() - unix_i) > MAX_SKEW_SET_SECONDS:
            if set_system_clock(unix_i):
                log.info("system clock set from the PC")
        return True

    def utc_now(self, now_mono: Optional[float] = None) -> Optional[float]:
        now_mono = time.monotonic() if now_mono is None else now_mono
        if self.pc_unix is not None and self.pc_mono is not None:
            return self.pc_unix + max(0.0, now_mono - self.pc_mono)
        if system_unix_valid() and ntp_synchronized():
            return time.time()
        return None

    def offset_minutes(self) -> Optional[int]:
        if self.pc_offset is not None:
            return self.pc_offset
        if not timezone_is_utc():
            # System local time already includes DST.
            return None  # signal: use localtime
        if self.saved_offset is not None:
            return self.saved_offset
        if self.config_offset is not None:
            return self.config_offset
        return None

    def local_datetime(self, now_mono: Optional[float] = None) -> Optional[datetime]:
        utc = self.utc_now(now_mono)
        if utc is None:
            return None
        if self.pc_offset is not None:
            return datetime.fromtimestamp(utc + self.pc_offset * 60, tz=timezone.utc)
        if not timezone_is_utc():
            return datetime.fromtimestamp(utc).astimezone()
        offset = self.saved_offset if self.saved_offset is not None else self.config_offset
        if offset is None:
            return None
        return datetime.fromtimestamp(utc + offset * 60, tz=timezone.utc)

    def trusted(self, now_mono: Optional[float] = None) -> bool:
        return self.local_datetime(now_mono) is not None


def format_clock(dt: Optional[datetime], hour_format: int = 12, style: str = "split") -> dict:
    """Return display strings. dt None means the time is not trusted."""
    if dt is None:
        return {
            "hhmm": "--:--",
            "ampm": "",
            "day": "----",
            "date": "-- --",
            "long_date": "----",
            "trusted": False,
        }
    hour_format = 24 if int(hour_format) == 24 else 12
    if hour_format == 24:
        hhmm = "%02d:%02d" % (dt.hour, dt.minute)
        ampm = ""
    else:
        hour = dt.hour % 12 or 12
        hhmm = "%d:%02d" % (hour, dt.minute)
        ampm = "AM" if dt.hour < 12 else "PM"
    day = dt.strftime("%A")
    if style == "big":
        date = dt.strftime("%B ") + str(dt.day)
        long_date = "%s, %s" % (day, date)
    else:
        date = dt.strftime("%b ") + str(dt.day)
        long_date = "%s, %s" % (day, date)
    return {
        "hhmm": hhmm,
        "ampm": ampm,
        "day": day,
        "date": date,
        "long_date": long_date,
        "trusted": True,
    }


def seconds_until_next_minute(dt: Optional[datetime], now_mono: float) -> float:
    if dt is None:
        return 30.0
    remain = 60 - dt.second - dt.microsecond / 1_000_000.0
    if remain < 0.2:
        remain += 60
    return remain
