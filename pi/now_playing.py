#!/usr/bin/env python3
"""Pi now-playing display: reads JSON-lines from the USB serial gadget and
draws the current song and its album cover on a 2.13 inch e-paper HAT.

Protocol: INTERFACE.md (see README.md).
"""
from __future__ import annotations

import argparse
import configparser
import errno
import logging
import os
import select
import signal
import sys
import termios
import time
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from protocol import DISCONNECT_TIMEOUT, LineAssembler, Session  # noqa: E402
from renderer import only_region_changed, progress_region, render  # noqa: E402
from progress import estimate_position, is_seek, show_progress  # noqa: E402
from clock import Clock, format_clock  # noqa: E402
from settings import SettingsStore, from_config as settings_from_config  # noqa: E402
import display as display_mod  # noqa: E402

log = logging.getLogger("now_playing")

DEFAULT_CONFIG = "/etc/pi-now-playing/config.ini"

DEFAULTS = {
    "serial": {
        "port": "/dev/ttyGS0",
        "baud": "115200",
    },
    "display": {
        "driver": display_mod.DEFAULT_DRIVER,
        "rotate": "0",
        "full_refresh_every": "60",
        "library_path": "/opt/pi-now-playing/vendor",
        "placeholder_when_no_artwork": "yes",
        "sleep_when_idle": "yes",
        "sim_dir": "/tmp/pi-now-playing-sim",
        "sim_size": "250x122",
        "state_dir": "/var/lib/pi-now-playing",
    },
    "timing": {
        "disconnect_seconds": str(int(DISCONNECT_TIMEOUT)),
        "artwork_wait_seconds": "1.5",
    },
    "progress": {
        "enabled": "yes",
        "layout": "side",
        "update_seconds": "1",
        "show_time_left": "yes",
    },
    "refresh": {
        "full_refresh_every": "60",
        "full_refresh_minutes": "15",
    },
    "clock": {
        "enabled": "yes",
        "after_seconds": "120",
        "paused_counts_as_idle": "yes",
        "style": "split",
        "format": "12",
        "show_date": "yes",
        "full_every": "30",
        "return_full": "yes",
        "when_unsynced": "dashes",
        "timezone_offset_minutes": "",
    },
    "lyrics": {
        "enabled": "no",
    },
}


def _state_dir(cfg: configparser.ConfigParser) -> str:
    path = cfg.get("display", "state_dir", fallback="/var/lib/pi-now-playing")
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".write-test")
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write("ok")
        os.remove(probe)
        return path
    except OSError:
        fallback = "/tmp/pi-now-playing-state"
        os.makedirs(fallback, exist_ok=True)
        return fallback


def _full_refresh_every(cfg: configparser.ConfigParser) -> int:
    file_cfg = getattr(cfg, "_file_cfg", None)
    if file_cfg is not None and file_cfg.has_option("refresh", "full_refresh_every"):
        return max(1, file_cfg.getint("refresh", "full_refresh_every"))
    if file_cfg is not None and file_cfg.has_option("display", "full_refresh_every"):
        value = file_cfg.getint("display", "full_refresh_every")
        if value == 10:
            # Old shipped default. With a progress bar, 10 partials is under a minute.
            return 60
        return max(1, value)
    return max(1, cfg.getint("refresh", "full_refresh_every"))


def load_config(path: Optional[str]) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    cfg.read_dict(DEFAULTS)
    file_cfg = configparser.ConfigParser()
    if path and os.path.exists(path):
        cfg.read(path)
        file_cfg.read(path)
    elif path and path != DEFAULT_CONFIG:
        raise SystemExit("config file not found: %s" % path)
    cfg._file_cfg = file_cfg  # type: ignore[attr-defined]
    return cfg


# ------------------------------------------------------------------ serial

_BAUDS = {9600: termios.B9600, 19200: termios.B19200, 38400: termios.B38400,
          57600: termios.B57600, 115200: termios.B115200, 230400: termios.B230400}


class SerialPort:
    """Minimal non-blocking serial port using termios (no pyserial needed)."""

    def __init__(self, path: str, baud: int = 115200):
        self.path = path
        self.baud = baud
        self.fd: Optional[int] = None

    def open(self) -> bool:
        try:
            fd = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            log.debug("cannot open %s: %s", self.path, exc)
            return False
        try:
            attrs = termios.tcgetattr(fd)
            speed = _BAUDS.get(self.baud, termios.B115200)
            # raw 8N1, no flow control, ignore modem lines
            attrs[0] = 0  # iflag
            attrs[1] = 0  # oflag
            attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
            attrs[3] = 0  # lflag
            attrs[4] = speed
            attrs[5] = speed
            attrs[6][termios.VMIN] = 0
            attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, attrs)
            termios.tcflush(fd, termios.TCIOFLUSH)
        except termios.error as exc:
            # PTYs and some devices may not support all settings; keep going.
            log.debug("termios setup on %s: %s", self.path, exc)
        self.fd = fd
        log.info("opened serial port %s", self.path)
        return True

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def read(self) -> Optional[bytes]:
        """Return bytes, b'' if nothing available, or None if the port failed."""
        if self.fd is None:
            return None
        try:
            data = os.read(self.fd, 65536)
            return data
        except BlockingIOError:
            return b""
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return b""
            log.warning("serial read error on %s: %s", self.path, exc)
            return None

    def write(self, data: bytes) -> bool:
        if self.fd is None:
            return False
        view = memoryview(data)
        deadline = time.monotonic() + 2.0
        while view and time.monotonic() < deadline:
            try:
                n = os.write(self.fd, view)
                view = view[n:]
            except BlockingIOError:
                select.select([], [self.fd], [], 0.2)
            except OSError as exc:
                log.warning("serial write error on %s: %s", self.path, exc)
                return False
        return not view


# ------------------------------------------------------------------ app

class App:
    def __init__(self, cfg: configparser.ConfigParser, panel: display_mod.Panel):
        self.cfg = cfg
        self.panel = panel
        self.session = Session(timeout=cfg.getfloat("timing", "disconnect_seconds"))
        self.artwork_wait = cfg.getfloat("timing", "artwork_wait_seconds")
        self.placeholder = cfg.getboolean("display", "placeholder_when_no_artwork")
        self.sleep_when_idle = cfg.getboolean("display", "sleep_when_idle")
        self.lines = LineAssembler()
        self.last_image_bytes: Optional[bytes] = None
        self.pending_since: Optional[float] = None
        self.pending_key: Optional[str] = None
        self.panel_asleep_for_idle = False
        self.refresh_count = 0
        self.state_dir = _state_dir(cfg)
        self.store = SettingsStore(self.state_dir, settings_from_config(cfg))
        offset_raw = cfg.get("clock", "timezone_offset_minutes", fallback="").strip()
        config_offset = int(offset_raw) if offset_raw.lstrip("-").isdigit() else None
        self.clock = Clock(self.state_dir, config_offset=config_offset, set_clock=True)
        self.full_every = _full_refresh_every(cfg)
        self.panel.full_every = self.full_every
        try:
            self.full_minutes = cfg.getfloat("refresh", "full_refresh_minutes")
        except Exception:
            self.full_minutes = 15.0
        self.last_full_mono: Optional[float] = None
        self.last_kind: Optional[str] = None
        self.nonplay_since: Optional[float] = None
        self.shown_position: Optional[int] = None
        self.last_bar_mono: Optional[float] = None
        self.last_clock_key: Optional[tuple] = None
        self.clock_partials = 0
        self.force_redraw = False
        self._seen_np_rx: Optional[float] = None
        self.last_track_key: Optional[str] = None
        self.last_layout: Optional[str] = None
        self.lyric_partials = 0
        self.last_lyric_line = ""

    def handle_bytes(self, data: bytes, now: float, port: Optional[SerialPort]) -> None:
        for line in self.lines.feed(data):
            prev_est = None
            np = self.session.now_playing
            if np is not None:
                prev_est = estimate_position(
                    np.position, np.duration, np.status, self.session.now_playing_rx, now)
            reply = self.session.on_line(line, now)
            if self.session.last_ignored:
                log.debug("ignored line: %s", self.session.last_ignored)
                self.session.last_ignored = None
            if self.session.last_time is not None:
                t = self.session.last_time
                self.clock.apply_pc_time(t.unix, t.utc_offset, now_mono=now)
                self.session.last_time = None
            if self.session.last_settings is not None:
                self.store.apply_message(self.session.last_settings)
                self.session.last_settings = None
                self.force_redraw = True
            np = self.session.now_playing
            if np is not None and self.session.now_playing_rx == now:
                if is_seek(prev_est, np.position):
                    self.force_redraw = True
                    self.shown_position = np.position
                    self.last_bar_mono = now
            if reply and port is not None:
                if port.write(reply):
                    log.info("handshake: replied to hello")
                else:
                    log.warning("failed to send hello reply")

    def _kind_for(self, media_mode: str, now: float) -> str:
        settings = self.store.settings
        playing = media_mode == "playing"
        paused_idle = media_mode == "paused" and settings.paused_counts_as_idle
        idle_like = media_mode in ("waiting", "idle") or paused_idle
        if playing:
            self.nonplay_since = None
            return "song"
        if media_mode == "paused" and not settings.paused_counts_as_idle:
            self.nonplay_since = None
            return "song"
        if idle_like:
            if self.nonplay_since is None:
                if media_mode == "waiting" and self.session.last_rx is not None:
                    self.nonplay_since = self.session.last_rx
                else:
                    self.nonplay_since = now
            if (settings.clock_enabled and settings.clock_after_seconds > 0
                    and now - self.nonplay_since >= settings.clock_after_seconds):
                if self.clock.trusted(now) or settings.when_unsynced == "dashes":
                    return "clock"
            return media_mode if media_mode in ("waiting", "idle") else "song"
        return media_mode

    def _song_state(self, state, now: float):
        settings = self.store.settings
        np = self.session.now_playing
        layout = settings.layout if settings.progress_enabled else "off"
        pos = state.position
        if np is not None:
            est = estimate_position(np.position, np.duration, np.status,
                                    self.session.now_playing_rx, now)
            cadence = settings.update_seconds
            if not self.panel.supports_partial:
                cadence = max(cadence, 60)
            if np.status == "playing" and show_progress(np.duration, layout):
                due = (self.force_redraw or self.last_bar_mono is None
                       or now - self.last_bar_mono >= cadence
                       or self.shown_position is None)
                if due:
                    self.shown_position = est
                    self.last_bar_mono = now
                pos = self.shown_position
            else:
                pos = est
                self.shown_position = est
        bar = settings.progress_enabled and show_progress(state.duration, layout)
        return replace_state(state, position=pos, layout=layout, show_progress=bar,
                             show_time_left=settings.show_time_left)

    def _clock_state(self, now: float):
        from protocol import ScreenState
        settings = self.store.settings
        face = format_clock(self.clock.local_datetime(now), settings.clock_format, settings.clock_style)
        return ScreenState(
            mode="clock",
            clock_hhmm=face["hhmm"],
            clock_ampm=face["ampm"],
            clock_day=face["day"],
            clock_date=face["date"],
            clock_long_date=face["long_date"],
            clock_style=settings.clock_style,
            clock_show_date=settings.clock_show_date,
        )

    def update_display(self, now: float) -> None:
        self.session.tick(now)
        media = self.session.screen_state()
        kind = self._kind_for(media.mode, now)
        pending = self.session.artwork_pending() and kind == "song"

        if pending:
            if self.pending_since is None or self.pending_key != media.key:
                self.pending_since = now
                self.pending_key = media.key
            if now - self.pending_since < self.artwork_wait:
                # Give the artwork message (sent right after now_playing) a
                # moment to arrive so the track change needs only one refresh.
                return
        else:
            self.pending_since = None
            self.pending_key = None

        if kind == "clock":
            state = self._clock_state(now)
            clock_key = (state.clock_hhmm, state.clock_ampm, state.clock_day, state.clock_date,
                         state.clock_style)
            if not self.panel.supports_partial and state.clock_hhmm and state.clock_hhmm != "--:--":
                # Full-refresh panels: update the clock every 5 minutes to avoid
                # flashing once a minute.
                minute = int(state.clock_hhmm.split(":")[-1]) if ":" in state.clock_hhmm else 0
                if self.last_kind == "clock" and minute % 5 != 0 and not self.force_redraw:
                    self._maybe_sleep(kind)
                    return
            minute_changed = clock_key != self.last_clock_key
            if not minute_changed and not self.force_redraw and self.last_kind == "clock":
                self._maybe_sleep(kind)
                return
            self.last_clock_key = clock_key
        elif kind == "song":
            state = self._song_state(media, now)
            if (self.store.settings.lyrics and state.lyric
                    and state.status in ("playing", "paused")):
                from protocol import ScreenState
                state = ScreenState(mode="lyric", lyric=state.lyric, key=state.key,
                                    title=state.title, artist=state.artist, status=state.status)
                kind = "lyric"
        else:
            state = media

        w, h = self.panel.size
        img = render(state, w, h, palette=self.panel.palette, placeholder=self.placeholder)
        data = img.tobytes()
        switched = self.last_kind is not None and kind != self.last_kind
        track_changed = (kind in ("song", "lyric") and self.last_track_key is not None
                         and state.key and state.key != self.last_track_key)
        force_full = False
        if switched:
            if kind == "song" and self.last_kind == "clock" and not self.store.settings.return_full:
                force_full = False
            else:
                force_full = True
        if track_changed:
            # New song: clean the panel and reset ghosting counters. Pause,
            # resume, and seek keep the same track key and stay partial.
            force_full = True
        if self.last_full_mono is not None and self.full_minutes > 0:
            if now - self.last_full_mono >= self.full_minutes * 60:
                # Songs: safety clean refresh after 15 min on the same track.
                # Other screens keep the same time cap.
                force_full = True
        if kind == "clock" and self.clock_partials >= self.store.settings.clock_full_every:
            force_full = True
        if kind == "lyric" and self.lyric_partials >= 20:
            force_full = True

        bar_only = False
        if (kind == "song" and self.last_image_bytes is not None and not force_full
                and self.last_kind == "song"):
            box = progress_region(state, w, h, self.placeholder)
            bar_only = only_region_changed(self.last_image_bytes, data, w, h, box)

        if data != self.last_image_bytes or force_full:
            kind_refresh = self.panel.show(
                img, force_full=force_full, bar_only=bar_only,
                allow_count_full=(kind not in ("song", "lyric")))
            self.last_image_bytes = data
            self.refresh_count += 1
            if kind_refresh == "full":
                self.last_full_mono = now
                self.clock_partials = 0
                self.lyric_partials = 0
            elif kind == "clock":
                self.clock_partials += 1
            elif kind == "lyric":
                self.lyric_partials += 1
            log.log(logging.DEBUG if bar_only else logging.INFO,
                    "display refreshed (%s%s): mode=%s title=%r artist=%r artwork=%s",
                    kind_refresh, ", bar" if bar_only else "",
                    state.mode, state.title, state.artist, state.artwork is not None)
            self.force_redraw = False
            self.last_kind = kind
        else:
            self.force_redraw = False
            self.last_kind = kind
        if kind in ("song", "lyric") and state.key:
            self.last_track_key = state.key
        self._maybe_sleep(kind)

    def _maybe_sleep(self, kind: str) -> None:
        # Sleep on static waiting/stopped screens. Keep the panel awake while a
        # song or the clock is updating so partial refresh can continue.
        # Non-partial panels sleep after the clock is drawn; the next minute
        # wakes with a full refresh, which those panels need anyway.
        idle_static = kind in ("waiting", "idle")
        clock_sleep = kind == "clock" and not self.panel.supports_partial
        if (idle_static or clock_sleep) and self.sleep_when_idle and not self.panel.asleep:
            self.panel.sleep()


def replace_state(state, **kwargs):
    from dataclasses import replace
    return replace(state, **kwargs)


def build_panel(cfg: configparser.ConfigParser, driver_override: Optional[str]) -> display_mod.Panel:
    driver = driver_override or cfg.get("display", "driver")
    size = cfg.get("display", "sim_size")
    try:
        sw, sh = (int(v) for v in size.lower().split("x"))
    except ValueError:
        sw, sh = 250, 122
    return display_mod.Panel(
        driver,
        lib_path=cfg.get("display", "library_path") or None,
        sim_dir=cfg.get("display", "sim_dir"),
        sim_size=(sw, sh),
        rotate=cfg.getint("display", "rotate"),
        full_every=_full_refresh_every(cfg),
    )


_stop = False


def _handle_signal(signum, frame):
    global _stop
    _stop = True


def run(cfg: configparser.ConfigParser, driver_override: Optional[str] = None,
        port_override: Optional[str] = None, max_seconds: Optional[float] = None) -> int:
    panel = build_panel(cfg, driver_override)
    log.info("display driver %s, landscape size %sx%s, palette %s",
             panel.name, panel.size[0], panel.size[1], panel.palette)
    app = App(cfg, panel)
    port_path = port_override or cfg.get("serial", "port")
    baud = cfg.getint("serial", "baud")
    port = SerialPort(port_path, baud)
    next_open_attempt = 0.0
    start = time.monotonic()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    try:
        while not _stop:
            now = time.monotonic()
            if port.fd is None and now >= next_open_attempt:
                if not port.open():
                    next_open_attempt = now + 2.0
            if port.fd is not None:
                try:
                    r, _, _ = select.select([port.fd], [], [], 0.2)
                except OSError:
                    r = []
                if r:
                    data = port.read()
                    if data is None:
                        port.close()
                        app.lines = LineAssembler()
                        next_open_attempt = time.monotonic() + 1.0
                    elif data:
                        app.handle_bytes(data, time.monotonic(), port)
            else:
                time.sleep(0.2)
            app.update_display(time.monotonic())
            # A panel refresh can take a few hundred milliseconds. Drain any
            # serial bytes that arrived meanwhile so the reader does not lag.
            if port.fd is not None:
                extra = port.read()
                if extra:
                    app.handle_bytes(extra, time.monotonic(), port)
                elif extra is None:
                    port.close()
                    app.lines = LineAssembler()
                    next_open_attempt = time.monotonic() + 1.0
            if max_seconds is not None and time.monotonic() - start > max_seconds:
                break
    finally:
        port.close()
        try:
            panel.sleep()
        except Exception:
            pass
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Pi now-playing e-paper display")
    ap.add_argument("--config", default=DEFAULT_CONFIG)
    ap.add_argument("--driver", help="override display driver (e.g. epd2in13_V3, sim)")
    ap.add_argument("--port", help="override serial port (e.g. /dev/ttyGS0)")
    ap.add_argument("--list-drivers", action="store_true")
    ap.add_argument("--preview", metavar="PNG", help="render preview images and exit")
    ap.add_argument("--max-seconds", type=float, default=None, help=argparse.SUPPRESS)
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.list_drivers:
        for name, info in display_mod.DRIVERS.items():
            print("%-14s palette=%-4s partial=%s" % (name, info["palette"], "yes" if info["partial"] else "no"))
        return 0

    if args.preview:
        from preview import make_previews
        for p in make_previews(args.preview):
            print(p)
        return 0

    cfg = load_config(args.config)
    return run(cfg, args.driver, args.port, args.max_seconds)


if __name__ == "__main__":
    sys.exit(main())
