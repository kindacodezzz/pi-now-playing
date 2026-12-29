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
from renderer import render  # noqa: E402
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
        "full_refresh_every": "10",
        "library_path": "/opt/pi-now-playing/vendor",
        "placeholder_when_no_artwork": "yes",
        "sleep_when_idle": "yes",
        "sim_dir": "/tmp/pi-now-playing-sim",
        "sim_size": "250x122",
    },
    "timing": {
        "disconnect_seconds": str(int(DISCONNECT_TIMEOUT)),
        "artwork_wait_seconds": "1.5",
    },
}


def load_config(path: Optional[str]) -> configparser.ConfigParser:
    cfg = configparser.ConfigParser()
    cfg.read_dict(DEFAULTS)
    if path and os.path.exists(path):
        cfg.read(path)
    elif path and path != DEFAULT_CONFIG:
        raise SystemExit("config file not found: %s" % path)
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

    def handle_bytes(self, data: bytes, now: float, port: Optional[SerialPort]) -> None:
        for line in self.lines.feed(data):
            reply = self.session.on_line(line, now)
            if self.session.last_ignored:
                log.debug("ignored line: %s", self.session.last_ignored)
                self.session.last_ignored = None
            if reply and port is not None:
                if port.write(reply):
                    log.info("handshake: replied to hello")
                else:
                    log.warning("failed to send hello reply")

    def update_display(self, now: float) -> None:
        self.session.tick(now)
        state = self.session.screen_state()
        pending = self.session.artwork_pending()

        if pending:
            if self.pending_since is None or self.pending_key != state.key:
                self.pending_since = now
                self.pending_key = state.key
            if now - self.pending_since < self.artwork_wait:
                # Give the artwork message (sent right after now_playing) a
                # moment to arrive so the track change needs only one refresh.
                return
        else:
            self.pending_since = None
            self.pending_key = None

        w, h = self.panel.size
        img = render(state, w, h, palette=self.panel.palette, placeholder=self.placeholder)
        data = img.tobytes()
        idle = state.mode in ("waiting", "idle")
        if data != self.last_image_bytes:
            kind = self.panel.show(img)
            self.last_image_bytes = data
            self.refresh_count += 1
            log.info("display refreshed (%s): mode=%s title=%r artist=%r artwork=%s",
                     kind, state.mode, state.title, state.artist, state.artwork is not None)
        if idle and self.sleep_when_idle and not self.panel.asleep:
            # Static screen: put the panel into deep sleep to protect it.
            self.panel.sleep()
        elif not idle and self.panel.asleep:
            pass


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
        full_every=cfg.getint("display", "full_refresh_every"),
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
