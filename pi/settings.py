"""Display settings that the Windows control window can change live.

Defaults live in code so an old config.ini still gets the new features.
Settings received from the PC are saved under the state directory so the
Pi keeps them when the PC is disconnected or after a reboot.
"""
from __future__ import annotations

import configparser
import json
import logging
import os
from dataclasses import asdict, dataclass, replace
from typing import Optional

log = logging.getLogger("now_playing.settings")

LAYOUTS = ("side", "bottom", "off")
CLOCK_STYLES = ("split", "big")
CLOCK_DELAYS = (30, 60, 120, 300, 600, 0)  # 0 = clock off
BAR_INTERVALS = (1, 5, 15)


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


def _choice(value, allowed, default):
    if value is None:
        return default
    text = str(value).strip().lower()
    return text if text in allowed else default


def _config_bar_interval(value) -> int:
    """Previous release defaulted to 5 s. Treat that old default as the new 1 s.

    A later Windows settings message can still choose 5 or 15, and that choice
    is saved in settings.json.
    """
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 1
    if n == 5:
        return 1
    return n if n in BAR_INTERVALS else 1


def _bar_interval(value, default: int = 1) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default if default in BAR_INTERVALS else 1
    return n if n in BAR_INTERVALS else (default if default in BAR_INTERVALS else 1)


def _int(value, default: int, lo: Optional[int] = None, hi: Optional[int] = None) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    if lo is not None and n < lo:
        return default
    if hi is not None and n > hi:
        return default
    return n


@dataclass(frozen=True)
class DisplaySettings:
    layout: str = "side"  # side | bottom | off
    progress_enabled: bool = True
    update_seconds: int = 1
    show_time_left: bool = True
    clock_enabled: bool = True
    clock_after_seconds: int = 120
    paused_counts_as_idle: bool = True
    clock_style: str = "split"  # split | big
    clock_format: int = 12
    clock_show_date: bool = True
    clock_full_every: int = 30
    return_full: bool = True
    when_unsynced: str = "dashes"  # dashes | hide
    lyrics: bool = False
    lyrics_lead_ms: int = 500
    display_enabled: bool = True
    bluetooth: bool = False
    updated_at: int = 0

    def normalized(self) -> "DisplaySettings":
        layout = _choice(self.layout, LAYOUTS, "side")
        progress_enabled = bool(self.progress_enabled) and layout != "off"
        if layout == "off":
            progress_enabled = False
        after = _int(self.clock_after_seconds, 120, 0, 24 * 3600)
        clock_enabled = bool(self.clock_enabled) and after > 0
        fmt = 24 if int(self.clock_format) == 24 else 12
        unsynced = _choice(self.when_unsynced, ("dashes", "hide"), "dashes")
        return replace(
            self,
            layout=layout if progress_enabled else ("off" if layout == "off" else layout),
            progress_enabled=progress_enabled,
            update_seconds=_bar_interval(self.update_seconds),
            show_time_left=bool(self.show_time_left),
            clock_enabled=clock_enabled,
            clock_after_seconds=after if clock_enabled else 0,
            paused_counts_as_idle=bool(self.paused_counts_as_idle),
            clock_style=_choice(self.clock_style, CLOCK_STYLES, "split"),
            clock_format=fmt,
            clock_show_date=bool(self.clock_show_date),
            clock_full_every=_int(self.clock_full_every, 30, 1, 1000),
            return_full=bool(self.return_full),
            when_unsynced=unsynced,
            lyrics=bool(self.lyrics),
            lyrics_lead_ms=min(2000, max(0, _int(self.lyrics_lead_ms, 500, 0, 2000))),
            display_enabled=bool(self.display_enabled),
            bluetooth=bool(self.bluetooth),
            updated_at=max(0, _int(self.updated_at, 0)),
        )

    def to_dict(self) -> dict:
        n = self.normalized()
        return asdict(n)

    @staticmethod
    def from_mapping(data: dict, base: Optional["DisplaySettings"] = None) -> "DisplaySettings":
        cur = (base or DisplaySettings()).normalized()
        if not isinstance(data, dict):
            return cur
        layout = data.get("layout", data.get("progress_layout", cur.layout))
        clock_flag = data.get("clock", data.get("clock_enabled", cur.clock_enabled))
        after = data.get("clock_after", data.get("clock_after_seconds", data.get("after_seconds",
                                                                                cur.clock_after_seconds)))
        style = data.get("clock_style", cur.clock_style)
        fmt = data.get("clock_format", data.get("format", cur.clock_format))
        paused = data.get("paused_idle", data.get("paused_counts_as_idle", cur.paused_counts_as_idle))
        enabled_progress = data.get("progress_enabled", cur.progress_enabled)
        if str(layout).strip().lower() == "off":
            enabled_progress = False
        clock_enabled = _yes(clock_flag, cur.clock_enabled)
        after_i = _int(after, cur.clock_after_seconds, 0, 24 * 3600)
        if after_i == 0:
            clock_enabled = False
        return DisplaySettings(
            layout=_choice(layout, LAYOUTS, cur.layout),
            progress_enabled=_yes(enabled_progress, cur.progress_enabled),
            update_seconds=_bar_interval(data.get("update_seconds", cur.update_seconds), cur.update_seconds),
            show_time_left=_yes(data.get("show_time_left", cur.show_time_left), cur.show_time_left),
            clock_enabled=clock_enabled,
            clock_after_seconds=after_i,
            paused_counts_as_idle=_yes(paused, cur.paused_counts_as_idle),
            clock_style=_choice(style, CLOCK_STYLES, cur.clock_style),
            clock_format=24 if str(fmt).strip() in ("24", "24h") else 12,
            clock_show_date=_yes(data.get("clock_show_date", data.get("show_date", cur.clock_show_date)),
                                 cur.clock_show_date),
            clock_full_every=_int(data.get("clock_full_every", data.get("full_every", cur.clock_full_every)),
                                  cur.clock_full_every, 1, 1000),
            return_full=_yes(data.get("return_full", cur.return_full), cur.return_full),
            when_unsynced=_choice(data.get("when_unsynced", cur.when_unsynced), ("dashes", "hide"),
                                  cur.when_unsynced),
            lyrics=_yes(data.get("lyrics", cur.lyrics), cur.lyrics),
            lyrics_lead_ms=_int(data.get("lyrics_lead_ms", cur.lyrics_lead_ms), cur.lyrics_lead_ms, 0, 2000),
            display_enabled=_yes(data.get("display", data.get("display_enabled", cur.display_enabled)),
                                 cur.display_enabled),
            bluetooth=_yes(data.get("bluetooth", cur.bluetooth), cur.bluetooth),
            updated_at=_int(data.get("updated_at", cur.updated_at), cur.updated_at),
        ).normalized()


def from_config(cfg) -> DisplaySettings:
    def get(section, key, fallback=""):
        try:
            return cfg.get(section, key)
        except Exception:
            return fallback

    layout = get("progress", "layout", "side") or "side"
    progress_on = _yes(get("progress", "enabled", "yes"), True)
    if not progress_on:
        layout = "off"
    clock_on = _yes(get("clock", "enabled", "yes"), True)
    after = _int(get("clock", "after_seconds", "120"), 120, 0, 24 * 3600)
    if not clock_on:
        after = 0
    fmt_raw = str(get("clock", "format", "12")).strip()
    return DisplaySettings(
        layout=layout,
        progress_enabled=progress_on,
        update_seconds=_config_bar_interval(get("progress", "update_seconds", "1")),
        show_time_left=_yes(get("progress", "show_time_left", "yes"), True),
        clock_enabled=clock_on and after > 0,
        clock_after_seconds=after,
        paused_counts_as_idle=_yes(get("clock", "paused_counts_as_idle", "yes"), True),
        clock_style=get("clock", "style", "split") or "split",
        clock_format=24 if fmt_raw in ("24", "24h") else 12,
        clock_show_date=_yes(get("clock", "show_date", "yes"), True),
        clock_full_every=_int(get("clock", "full_every", "30"), 30, 1, 1000),
        return_full=_yes(get("clock", "return_full", "yes"), True),
        when_unsynced=get("clock", "when_unsynced", "dashes") or "dashes",
        lyrics=_yes(get("lyrics", "enabled", "no"), False),
        lyrics_lead_ms=_int(get("lyrics", "lead_ms", "500"), 500, 0, 2000),
        display_enabled=_yes(get("display", "enabled", "yes"), True),
        bluetooth=_yes(get("bluetooth", "enabled", "no"), False),
        updated_at=_int(get("settings", "updated_at", "0"), 0),
    ).normalized()


_CONFIG_KEYS = (
    ("display", "enabled", lambda s: "yes" if s.display_enabled else "no"),
    ("progress", "enabled", lambda s: "yes" if s.progress_enabled else "no"),
    ("progress", "layout", lambda s: s.layout),
    ("progress", "update_seconds", lambda s: str(s.update_seconds)),
    ("clock", "enabled", lambda s: "yes" if s.clock_enabled else "no"),
    ("clock", "after_seconds", lambda s: str(s.clock_after_seconds)),
    ("clock", "paused_counts_as_idle", lambda s: "yes" if s.paused_counts_as_idle else "no"),
    ("clock", "style", lambda s: s.clock_style),
    ("clock", "format", lambda s: str(s.clock_format)),
    ("lyrics", "enabled", lambda s: "yes" if s.lyrics else "no"),
    ("lyrics", "lead_ms", lambda s: str(s.lyrics_lead_ms)),
    ("bluetooth", "enabled", lambda s: "yes" if s.bluetooth else "no"),
    ("settings", "updated_at", lambda s: str(s.updated_at)),
)


def _section_name(line: str) -> str:
    stripped = line.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        return stripped[1:-1].strip()
    return ""


def _option_key(line: str) -> str:
    stripped = line.strip()
    if not stripped or stripped.startswith("#") or "=" not in line:
        return ""
    return line.split("=", 1)[0].strip()


def _rewrite_config(path: str, updates: dict) -> None:
    """Rewrite config.ini, inserting missing keys into existing sections.

    Duplicate sections are merged. Later values win unless updates replace them.
    """
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except OSError:
        lines = []

    # Collect the last value of each key, and the first copy of each section.
    sections = []
    body = {"": []}
    values = {}
    seen_sections = set()
    current = ""
    for line in lines:
        name = _section_name(line)
        if name:
            current = name
            if name not in seen_sections:
                seen_sections.add(name)
                sections.append(name)
                body[name] = []
            continue
        key = _option_key(line)
        if key:
            value = line.split("=", 1)[1].strip()
            values[(current, key)] = value
            replaced = False
            new_lines = []
            for prev in body[current]:
                if _option_key(prev) == key:
                    new_lines.append("%s = %s" % (key, value))
                    replaced = True
                else:
                    new_lines.append(prev)
            if not replaced:
                new_lines.append(line)
            body[current] = new_lines
            continue
        body.setdefault(current, []).append(line)

    for (sec, key), value in updates.items():
        values[(sec, key)] = value
        if sec not in seen_sections:
            seen_sections.add(sec)
            sections.append(sec)
            body[sec] = []
        replaced = False
        new_body = []
        for line in body[sec]:
            if _option_key(line) == key:
                new_body.append("%s = %s" % (key, value))
                replaced = True
            else:
                new_body.append(line)
        if not replaced:
            new_body.append("%s = %s" % (key, value))
        body[sec] = new_body

    out = list(body.get("", []))
    for name in sections:
        if out and out[-1] != "":
            out.append("")
        out.append("[%s]" % name)
        out.extend(body.get(name, []))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out).rstrip() + "\n")
    os.replace(tmp, path)


def write_config(path: str, settings: DisplaySettings) -> None:
    """Update known keys in config.ini and keep the surrounding comments."""
    if not path:
        return
    updates = {(sec, key): fn(settings) for sec, key, fn in _CONFIG_KEYS}
    _rewrite_config(path, updates)


def merge_config(template_path: str, dest_path: str) -> None:
    """Add keys from the shipped config that the existing file does not have."""
    template = configparser.ConfigParser(strict=False)
    template.read(template_path)
    existing = configparser.ConfigParser(strict=False)
    if os.path.exists(dest_path):
        existing.read(dest_path)
    updates = {}
    for section in template.sections():
        for key, value in template.items(section):
            if not existing.has_option(section, key):
                updates[(section, key)] = value
    duplicate = False
    if os.path.exists(dest_path):
        seen = set()
        with open(dest_path, encoding="utf-8") as fh:
            for line in fh:
                name = _section_name(line)
                if name:
                    if name in seen:
                        duplicate = True
                        break
                    seen.add(name)
    if updates or duplicate or not os.path.exists(dest_path):
        if not os.path.exists(dest_path):
            updates = {(section, key): value
                       for section in template.sections()
                       for key, value in template.items(section)}
        _rewrite_config(dest_path, updates)


class SettingsStore:
    def __init__(self, state_dir: str, defaults: DisplaySettings, config_path: str = ""):
        self.state_dir = state_dir
        self.path = os.path.join(state_dir, "settings.json")
        self.config_path = config_path
        self.settings = defaults.normalized()
        self._load()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return
        self.settings = DisplaySettings.from_mapping(data, self.settings)
        if data.get("bar_interval_v") != 2 and self.settings.update_seconds == 5:
            # Previous release stored the old 5 s default. Move it to 1 s once.
            self.settings = replace(self.settings, update_seconds=1)
        log.info("loaded saved display settings from %s", self.path)

    def save(self) -> None:
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            tmp = self.path + ".tmp"
            payload = self.settings.to_dict()
            payload["bar_interval_v"] = 2
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
                fh.write("\n")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("could not save display settings: %s", exc)
        if self.config_path:
            try:
                write_config(self.config_path, self.settings)
            except OSError as exc:
                log.warning("could not save %s: %s", self.config_path, exc)

    def apply_message(self, data: dict, stamp: bool = False) -> DisplaySettings:
        incoming = dict(data)
        if "update_seconds" not in incoming and "bar_interval" not in incoming:
            incoming["update_seconds"] = self.settings.update_seconds
        elif "bar_interval" in incoming and "update_seconds" not in incoming:
            incoming["update_seconds"] = incoming.get("bar_interval")
        if stamp and "updated_at" not in incoming:
            import time
            incoming["updated_at"] = int(time.time())
        self.settings = DisplaySettings.from_mapping(incoming, self.settings)
        self.save()
        log.info("display settings updated: layout=%s clock=%s after=%s style=%s format=%s",
                 self.settings.layout, self.settings.clock_enabled, self.settings.clock_after_seconds,
                 self.settings.clock_style, self.settings.clock_format)
        return self.settings

    def to_message(self) -> dict:
        s = self.settings
        return {
            "type": "settings",
            "v": 1,
            "layout": s.layout,
            "clock": "on" if s.clock_enabled else "off",
            "clock_after": s.clock_after_seconds if s.clock_enabled else 0,
            "clock_style": s.clock_style,
            "clock_format": s.clock_format,
            "paused_idle": s.paused_counts_as_idle,
            "update_seconds": s.update_seconds,
            "lyrics": s.lyrics,
            "lyrics_lead_ms": s.lyrics_lead_ms,
            "display": s.display_enabled,
            "bluetooth": s.bluetooth,
            "updated_at": s.updated_at,
        }
