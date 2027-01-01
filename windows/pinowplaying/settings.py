"""Display options shared by the control window and the companion."""
from __future__ import annotations

import configparser
import logging
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Optional

log = logging.getLogger("pinowplaying.settings")

LAYOUTS = ("side", "bottom", "off")
CLOCK_STYLES = ("split", "big")
CLOCK_DELAYS = (30, 60, 120, 300, 600, 0)
BAR_INTERVALS = (1, 5, 15)

LAYOUT_LABELS = (
    ("side", "Bar under the artist"),
    ("bottom", "Full-width bottom bar"),
    ("off", "No progress bar"),
)
STYLE_LABELS = (
    ("split", "Time and date side by side"),
    ("big", "Big centered time"),
)
DELAY_LABELS = (
    (30, "30 seconds"),
    (60, "1 minute"),
    (120, "2 minutes"),
    (300, "5 minutes"),
    (600, "10 minutes"),
    (0, "Off"),
)
FORMAT_LABELS = (
    (12, "12-hour"),
    (24, "24-hour"),
)
BAR_LABELS = (
    (1, "Every 1 second"),
    (5, "Every 5 seconds"),
    (15, "Every 15 seconds"),
)
LEAD_LABELS = (
    (0, "0 s early"),
    (250, "0.25 s early"),
    (500, "0.5 s early"),
    (750, "0.75 s early"),
    (1000, "1 s early"),
    (1500, "1.5 s early"),
    (2000, "2 s early"),
)


def _yes(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("1", "yes", "true", "on"):
        return True
    if text in ("0", "no", "false", "off"):
        return False
    return default


@dataclass(frozen=True)
class DisplaySettings:
    layout: str = "side"
    clock_after: int = 120
    clock_style: str = "split"
    clock_format: int = 12
    paused_idle: bool = True
    send_time: bool = True
    update_seconds: int = 1
    lyrics: bool = False
    lyrics_lead_ms: int = 500
    updated_at: int = 0

    def normalized(self) -> "DisplaySettings":
        layout = self.layout if self.layout in LAYOUTS else "side"
        after = self.clock_after if self.clock_after in CLOCK_DELAYS else 120
        style = self.clock_style if self.clock_style in CLOCK_STYLES else "split"
        fmt = 24 if int(self.clock_format) == 24 else 12
        interval = self.update_seconds if self.update_seconds in BAR_INTERVALS else 1
        return replace(self, layout=layout, clock_after=after, clock_style=style,
                       clock_format=fmt, paused_idle=bool(self.paused_idle),
                       send_time=bool(self.send_time), update_seconds=interval,
                       lyrics=bool(self.lyrics),
                       lyrics_lead_ms=min(2000, max(0, int(self.lyrics_lead_ms))),
                       updated_at=max(0, int(self.updated_at or 0)))

    def to_message(self) -> dict:
        n = self.normalized()
        return {
            "type": "settings",
            "v": 1,
            "layout": n.layout,
            "clock": "on" if n.clock_after else "off",
            "clock_after": n.clock_after,
            "clock_style": n.clock_style,
            "clock_format": n.clock_format,
            "paused_idle": n.paused_idle,
            "update_seconds": n.update_seconds,
            "lyrics": n.lyrics,
            "lyrics_lead_ms": n.lyrics_lead_ms,
            "updated_at": n.updated_at,
        }


DEFAULTS = DisplaySettings()


def load_display_settings(path: Path) -> DisplaySettings:
    cfg = DEFAULTS
    parser = configparser.ConfigParser()
    try:
        if not path.exists():
            return cfg
        parser.read(path, encoding="utf-8-sig")
        layout = parser.get("display", "layout", fallback=cfg.layout)
        after_raw = parser.get("display", "clock_after", fallback=str(cfg.clock_after))
        try:
            after = int(after_raw)
        except ValueError:
            after = cfg.clock_after
        if parser.has_option("display", "clock") and not parser.getboolean("display", "clock"):
            after = 0
        style = parser.get("display", "clock_style", fallback=cfg.clock_style)
        fmt_raw = parser.get("display", "clock_format", fallback=str(cfg.clock_format))
        try:
            fmt = int(fmt_raw)
        except ValueError:
            fmt = cfg.clock_format
        paused = cfg.paused_idle
        if parser.has_option("display", "paused_idle"):
            paused = parser.getboolean("display", "paused_idle")
        send_time = cfg.send_time
        if parser.has_option("time", "send_time"):
            send_time = parser.getboolean("time", "send_time")
        interval = cfg.update_seconds
        if parser.has_option("display", "update_seconds"):
            try:
                interval = int(parser.get("display", "update_seconds"))
            except ValueError:
                interval = cfg.update_seconds
        lyrics = cfg.lyrics
        if parser.has_option("display", "lyrics"):
            lyrics = parser.getboolean("display", "lyrics")
        lead = cfg.lyrics_lead_ms
        if parser.has_option("display", "lyrics_lead_ms"):
            try:
                lead = int(parser.get("display", "lyrics_lead_ms"))
            except ValueError:
                lead = cfg.lyrics_lead_ms
        updated = cfg.updated_at
        if parser.has_option("display", "updated_at"):
            try:
                updated = int(parser.get("display", "updated_at"))
            except ValueError:
                updated = cfg.updated_at
        cfg = DisplaySettings(layout=layout, clock_after=after, clock_style=style,
                              clock_format=fmt, paused_idle=paused, send_time=send_time,
                              update_seconds=interval, lyrics=lyrics, lyrics_lead_ms=lead,
                              updated_at=updated)
    except (OSError, ValueError, configparser.Error) as exc:
        log.warning("Could not read display settings from %s: %s (using defaults)", path, exc)
        return DEFAULTS
    return cfg.normalized()


def save_display_settings(path: Path, settings: DisplaySettings, stamp: bool = True) -> None:
    n = settings.normalized()
    if stamp:
        n = replace(n, updated_at=int(__import__("time").time()))
    parser = configparser.ConfigParser()
    if path.exists():
        parser.read(path, encoding="utf-8-sig")
    if not parser.has_section("artwork"):
        parser.add_section("artwork")
        if not parser.has_option("artwork", "online_lookup"):
            parser.set("artwork", "online_lookup", "yes")
    if not parser.has_section("time"):
        parser.add_section("time")
    parser.set("time", "send_time", "yes" if n.send_time else "no")
    if not parser.has_section("display"):
        parser.add_section("display")
    parser.set("display", "layout", n.layout)
    parser.set("display", "clock", "yes" if n.clock_after else "no")
    parser.set("display", "clock_after", str(n.clock_after))
    parser.set("display", "clock_style", n.clock_style)
    parser.set("display", "clock_format", str(n.clock_format))
    parser.set("display", "paused_idle", "yes" if n.paused_idle else "no")
    parser.set("display", "update_seconds", str(n.update_seconds))
    parser.set("display", "lyrics", "yes" if n.lyrics else "no")
    parser.set("display", "lyrics_lead_ms", str(n.lyrics_lead_ms))
    parser.set("display", "updated_at", str(n.updated_at))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        parser.write(fh)


def config_mtime(path: Path) -> Optional[float]:
    try:
        return path.stat().st_mtime
    except OSError:
        return None
