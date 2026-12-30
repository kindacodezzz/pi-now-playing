"""Small optional config file: %LOCALAPPDATA%\\PiNowPlaying\\config.ini"""
from __future__ import annotations

import configparser
import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("pinowplaying.config")

DEFAULT_CONFIG = """# Pi Now-Playing companion settings

[artwork]
# If Windows provides no cover art for the current song, look it up online by
# title and artist using the iTunes Search API (Apple). The song title and
# artist are sent to that service only in that case. Set to no to disable.
online_lookup = yes

[time]
send_time = yes

[display]
layout = side
clock = yes
clock_after = 120
clock_style = split
clock_format = 12
paused_idle = yes
update_seconds = 1
"""


@dataclass
class Config:
    online_lookup: bool = True


def load_config(path: Path) -> Config:
    cfg = Config()
    parser = configparser.ConfigParser()
    try:
        if not path.exists():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(DEFAULT_CONFIG, encoding="utf-8")
            except OSError:
                pass
            return cfg
        parser.read(path, encoding="utf-8-sig")
        if parser.has_option("artwork", "online_lookup"):
            cfg.online_lookup = parser.getboolean("artwork", "online_lookup")
    except (OSError, ValueError, configparser.Error) as exc:
        log.warning("Could not read config %s: %s (using defaults)", path, exc)
    return cfg
