"""Main loop of the Windows companion: media session -> Pi over USB serial."""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import logging
import logging.handlers
import os
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import __version__
from .artwork import ArtworkTracker, artwork_key, encode_artwork, make_artwork_png
from .config import load_config
from .coverlookup import CoverLookupService
from .media import build_state, choose_session
from .protocol import SendScheduler, encode_lyric, encode_now_playing, encode_settings, encode_time
from .estimate import EstimateClock, apply_estimate, needs_estimate
from .lyrics import LyricsCache, line_at
from .coverlookup import lookup_itunes_duration
from .settings import config_mtime, load_display_settings
from .serial_link import PiLink, is_bluetooth, is_gadget, list_ports, rank_ports
from .sources import SourceDetector, is_browser_aumid
from . import toggle

log = logging.getLogger("pinowplaying")

POLL_SECONDS = 1.0
ONLINE_LOOKUP_DELAY = 3.0  # seconds after a track change before an online lookup
APP_DIR_NAME = "PiNowPlaying"


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(base) / APP_DIR_NAME


def setup_logging(verbose: bool = False, console: bool = False) -> Path:
    log_dir = data_dir() / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        log_dir = Path.cwd()
    log_file = log_dir / "companion.log"
    root = logging.getLogger()
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        fh = logging.handlers.RotatingFileHandler(
            log_file, maxBytes=512 * 1024, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        pass
    if console and sys.stderr is not None:
        ch = logging.StreamHandler()
        ch.setFormatter(fmt)
        root.addHandler(ch)
    return log_file


class SingleInstance:
    """Named mutex so only one copy runs per user session.

    The mutex is owned by the thread that acquired it, so that thread keeps it
    until the process exits. A Windows venv starts two processes (the venv
    launcher and the real interpreter); only the interpreter that runs this
    code owns the mutex.
    """

    def __init__(self, name: str = toggle.MUTEX_NAME):
        self.name = name
        self.handle = None
        self._release = None
        self._thread = None

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        import threading

        result: dict = {}
        ready = threading.Event()
        self._release = threading.Event()

        def hold():
            k = toggle.k32()
            h = k.CreateMutexW(None, True, self.name)
            err = ctypes.get_last_error()
            if h and err == toggle.ERROR_ALREADY_EXISTS:
                # Someone else owns it, unless it was abandoned by a crashed owner.
                r = k.WaitForSingleObject(h, 0)
                if r in (toggle.WAIT_OBJECT_0, toggle.WAIT_ABANDONED):
                    result["ok"] = True
                else:
                    result["ok"] = False
                    k.CloseHandle(h)
                    h = None
            else:
                result["ok"] = True  # created (owned), or could not create: carry on
            self.handle = h
            ready.set()
            if h and result["ok"]:
                self._release.wait()
                k.ReleaseMutex(h)
                k.CloseHandle(h)

        self._thread = threading.Thread(target=hold, name="single-instance", daemon=True)
        self._thread.start()
        ready.wait(10)
        return result.get("ok", True)


class Companion:
    def __init__(self, reader, window_lister, link: PiLink, poll: float = POLL_SECONDS,
                 lookup: Optional[CoverLookupService] = None):
        self.reader = reader
        self.window_lister = window_lister
        self.link = link
        self.poll = poll
        self.detector = SourceDetector()
        self.scheduler = SendScheduler()
        self.state = None
        self._last_logged = None
        self.artwork = ArtworkTracker()
        self.lookup = lookup
        self._lookup_requested: Optional[str] = None
        self.config_path = data_dir() / "config.ini"
        self.display_settings = load_display_settings(self.config_path)
        self._settings_mtime = config_mtime(self.config_path)
        self._settings_sent = None
        self._need_hello_extras = False
        self.estimate = EstimateClock()
        self._duration_pending: set[str] = set()
        self._duration_cache: dict[str, Optional[int]] = {}
        self.lyrics = LyricsCache()
        self._last_lyric: Optional[tuple] = None

    async def read_state(self):
        sessions = await self.reader.read_sessions()
        windows = []
        if any(is_browser_aumid(s.app_id) for s in sessions):
            try:
                windows = self.window_lister()
            except Exception as exc:
                log.debug("window listing failed: %s", exc)
        state = build_state(
            sessions,
            self.detector,
            windows,
            now=datetime.now(timezone.utc),
            mono_now=time.monotonic(),
        )
        snap = choose_session(sessions)
        thumb = snap.thumbnail if snap is not None else None
        return state, thumb

    def _update_online_cover(self, now: float) -> None:
        """Ask for / apply an online cover when Windows has none for this track."""
        if self.lookup is None or not self.lookup.enabled:
            return
        art = self.artwork
        if art.key is None or art.has_windows_cover():
            return
        state = self.state
        if state is None or state.status == "stopped" or not state.title.strip():
            return
        done, raw = self.lookup.result(art.key)
        if done:
            if raw and art.source != "online":
                png = make_artwork_png(raw)
                if png:
                    art.set_online(art.key, png)
            return
        # Give Windows a moment to deliver a late thumbnail before going online.
        if now - art.key_changed_at >= ONLINE_LOOKUP_DELAY:
            n = state.normalized()
            self.lookup.request(art.key, n.title, n.artist, n.album)

    async def step(self) -> None:
        thumb = None
        read_ok = True
        try:
            self.state, thumb = await self.read_state()
        except Exception as exc:
            read_ok = False
            log.warning("Could not read media state: %s", exc)
            if self.state is None:
                from .protocol import STOPPED

                self.state = STOPPED

        now = time.monotonic()
        if read_ok:
            self.artwork.observe(artwork_key(self.state), thumb, now)
        self._update_online_cover(now)
        self._update_estimate(now)
        self.state = apply_estimate(self.state, self.estimate, now) if self.state else self.state

        key = self.state.content_key()
        if key != self._last_logged:
            log.info(
                "Media: %s - %s [%s] %s",
                self.state.artist, self.state.title, self.state.source, self.state.status,
            )
            self._last_logged = key

        if self.link.ensure_connected():
            self.scheduler.reset()
            self.artwork.on_connected()
            self._need_hello_extras = True
            self._settings_sent = None
        for msg in self.link.poll() or []:
            self._apply_pi_settings(msg)

        if self.link.connected:
            now = time.monotonic()
            self._reload_settings_if_changed()
            sent_now_playing = False
            if self.scheduler.should_send(self.state, now):
                if self.link.send(encode_now_playing(self.state)):
                    self.scheduler.mark_sent(self.state, now)
                    sent_now_playing = True
                    log.debug("Sent %s", encode_now_playing(self.state).decode("utf-8").strip())
            # Artwork goes right after the matching now_playing message, and only
            # when the artwork or track key changed (or after a new handshake).
            if self.link.connected and self.artwork.needs_send():
                if not sent_now_playing:
                    if not self.link.send(encode_now_playing(self.state)):
                        return
                    self.scheduler.mark_sent(self.state, now)
                    sent_now_playing = True
                if self.link.send(self.artwork.message()):
                    self.artwork.mark_sent()
                    log.info(
                        "Sent artwork for %r (%s)",
                        self.artwork.key,
                        f"{len(self.artwork.png)} byte PNG" if self.artwork.png else "none",
                    )
            if sent_now_playing or self._need_hello_extras:
                self._send_time()
            if self._need_hello_extras or self._settings_sent != self.display_settings:
                if self.link.send(encode_settings(self.display_settings.to_message())):
                    self._settings_sent = self.display_settings
                    log.debug("Sent display settings")
                self._need_hello_extras = False
            self._send_lyric(now)

    def _apply_pi_settings(self, msg: dict) -> None:
        if not isinstance(msg, dict) or msg.get("type") != "settings":
            return
        try:
            theirs = int(msg.get("updated_at") or 0)
        except (TypeError, ValueError):
            theirs = 0
        if theirs <= self.display_settings.updated_at:
            return
        from .settings import DisplaySettings, save_display_settings
        current = self.display_settings
        layout = msg.get("layout", current.layout)
        after = msg.get("clock_after", current.clock_after)
        try:
            after = int(after)
        except (TypeError, ValueError):
            after = current.clock_after
        if str(msg.get("clock", "on")).lower() in ("off", "0", "false", "no"):
            after = 0
        lead = msg.get("lyrics_lead_ms", current.lyrics_lead_ms)
        try:
            lead = int(lead)
        except (TypeError, ValueError):
            lead = current.lyrics_lead_ms
        updated = DisplaySettings(
            layout=layout,
            clock_after=after,
            clock_style=msg.get("clock_style", current.clock_style),
            clock_format=msg.get("clock_format", current.clock_format),
            paused_idle=bool(msg.get("paused_idle", current.paused_idle)),
            send_time=current.send_time,
            update_seconds=msg.get("update_seconds", current.update_seconds),
            lyrics=bool(msg.get("lyrics", current.lyrics)),
            lyrics_lead_ms=lead,
            updated_at=theirs,
        ).normalized()
        try:
            save_display_settings(self.config_path, updated, stamp=False)
        except OSError as exc:
            log.warning("Could not save settings from the Pi: %s", exc)
            return
        self.display_settings = updated
        self._settings_mtime = config_mtime(self.config_path)
        self._settings_sent = updated
        log.info("Applied display settings from the Pi")

    def _reload_settings_if_changed(self) -> None:
        mtime = config_mtime(self.config_path)
        if mtime != self._settings_mtime:
            self.display_settings = load_display_settings(self.config_path)
            self._settings_mtime = mtime

    def _update_estimate(self, now: float) -> None:
        state = self.state
        if state is None:
            return
        key = artwork_key(state)
        self.estimate.observe(key, state.status, now)
        if not needs_estimate(state):
            return
        if key in self._duration_cache:
            self.estimate.set_duration(key, self._duration_cache[key])
            return
        if key in self._duration_pending:
            return
        self._duration_pending.add(key)
        title, artist = state.title, state.artist

        def run():
            try:
                dur = lookup_itunes_duration(title, artist)
            except Exception:
                dur = None
            self._duration_cache[key] = dur
            self._duration_pending.discard(key)
            self.estimate.set_duration(key, dur)

        threading.Thread(target=run, name="duration", daemon=True).start()

    def _send_lyric(self, now: float) -> None:
        if not self.display_settings.lyrics or not self.link.connected or self.state is None:
            return
        state = self.state.normalized()
        if state.status == "stopped" or not state.title:
            return
        key = artwork_key(state)
        self.lyrics.request(key, state.title, state.artist, state.album, state.duration)
        lines = self.lyrics.lines(key)
        if not lines:
            return
        pos = state.position if state.position is not None else 0
        if state.status == "playing" and self.scheduler.last_sent_at is not None and not state.estimated:
            pos = pos  # Pi interpolates; PC position is already advanced by media.compute_times
        lead = self.display_settings.lyrics_lead_ms / 1000.0
        line = line_at(lines, float(pos) + lead)
        payload = (key, line)
        if payload == self._last_lyric:
            return
        if self.link.send(encode_lyric(key, line)):
            self._last_lyric = payload

    def _send_time(self) -> None:
        if not self.display_settings.send_time or not self.link.connected:
            return
        now = datetime.now().astimezone()
        offset = now.utcoffset()
        minutes = int(offset.total_seconds() // 60) if offset is not None else 0
        unix = int(datetime.now(timezone.utc).timestamp())
        tz = now.tzname() or ""
        self.link.send(encode_time(unix, minutes, tz))

    async def run(self, stop: Optional["threading.Event"] = None) -> None:
        log.info("Companion %s started (pid %s)", __version__, os.getpid())
        while stop is None or not stop.is_set():
            started = time.monotonic()
            try:
                await self.step()
            except Exception:
                log.exception("Unexpected error in main loop")
            delay = self.poll - (time.monotonic() - started)
            # While disconnected, wake often enough to notice a replug quickly,
            # but the link itself rate-limits connection attempts.
            delay = max(0.1, delay)
            if stop is None:
                await asyncio.sleep(delay)
            else:
                # Wake promptly when the On-Off shortcut asks the app to quit.
                end = time.monotonic() + delay
                while not stop.is_set():
                    left = end - time.monotonic()
                    if left <= 0:
                        break
                    await asyncio.sleep(min(0.2, left))
        if stop is not None and stop.is_set():
            log.info("Stop requested; shutting down.")


async def check(reader, window_lister, link: PiLink) -> int:
    print("Serial ports:")
    try:
        ports = list_ports()
    except Exception as exc:
        ports = []
        print(f"  could not list ports: {exc}")
    order = [p.device for p in rank_ports(ports)]
    for p in ports:
        vid = f"{p.vid:04x}" if p.vid is not None else "----"
        tag = "bluetooth (skipped)" if is_bluetooth(p) else (
            "likely Pi gadget" if is_gadget(p) else "candidate")
        print(f"  {p.device}: VID {vid}  {p.description}  [{tag}]")
    if not ports:
        print("  (none)")
    print("Probe order:", ", ".join(order) or "(none)")

    comp = Companion(reader, window_lister, link)
    state, thumb = await comp.read_state()
    print("Current media:", encode_now_playing(state).decode("utf-8").strip())
    png = make_artwork_png(thumb)
    print("Artwork:", f"{len(thumb)} bytes from app -> {len(png)} byte 122x122 PNG" if png
          else "none")

    if link.ensure_connected():
        print(f"Pi found on {link.port}; sending current state.")
        link.send(encode_now_playing(state))
        link.send(encode_artwork(artwork_key(state), png))
        await asyncio.sleep(0.5)
        link.disconnect("check finished")
        return 0
    print("Pi not found. If the background app is running it may already hold the port;"
          " check the log instead.")
    return 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Pi now-playing display companion")
    parser.add_argument("--check", action="store_true", help="show ports and current media, try the Pi once")
    parser.add_argument("--console", action="store_true", help="also log to the console")
    parser.add_argument("--verbose", action="store_true", help="debug logging")
    parser.add_argument("--port", help="preferred COM port, e.g. COM5 (still verified by handshake)")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--toggle", action="store_true",
                       help="switch the background app off if it is running, or on if it is not")
    group.add_argument("--on", action="store_true", help="switch the background app on")
    group.add_argument("--off", action="store_true", help="switch the background app off")
    group.add_argument("--status", action="store_true", help="print whether the app is ON or OFF")
    parser.add_argument("--quiet", action="store_true",
                        help="with --toggle/--on/--off: no message box, print the result instead")
    parser.add_argument("--ui", action="store_true", help="open the control window")
    args = parser.parse_args(argv)

    open_ui = args.ui or (args.toggle and not args.quiet)
    control = args.toggle or args.on or args.off or args.status or args.ui

    if sys.platform != "win32":
        if sys.stderr is not None:
            print("This companion only runs on Windows.", file=sys.stderr)
        return 2

    if not control and not args.check and toggle.is_switched_off(data_dir()):
        # Switched off with the On-Off shortcut: stay off, also at login.
        setup_logging(args.verbose, args.console)
        log.info("Companion is switched off (marker file %s exists); not starting.",
                 toggle.marker_path(data_dir()))
        return 0

    log_file = setup_logging(args.verbose, args.console or args.check or (control and args.quiet))

    if open_ui:
        from .control import run as run_control
        try:
            return run_control(data_dir())
        except Exception:
            log.exception("Control window failed")
            if args.toggle:
                log.info("Falling back to the plain on/off toggle")
                return toggle.run_cli(data_dir(), "toggle", quiet=False)
            toggle.show_message(
                "Pi Now-Playing could not open the control window.\n\nSee the log in %LOCALAPPDATA%\\PiNowPlaying\\logs.",
                error=True,
            )
            return 1

    if control:
        action = "status" if args.status else "on" if args.on else "off" if args.off else "toggle"
        return toggle.run_cli(data_dir(), action, quiet=args.quiet or args.status)

    from .winmedia import WindowsMediaReader, list_window_titles

    link = PiLink(preferred_port=args.port)
    reader = WindowsMediaReader()
    cfg = load_config(data_dir() / "config.ini")
    lookup = CoverLookupService(enabled=cfg.online_lookup)
    log.info("Online cover lookup: %s", "on" if cfg.online_lookup else "off")

    if args.check:
        print(f"Log file: {log_file}")
        return asyncio.run(check(reader, list_window_titles, link))

    guard = SingleInstance()
    if not guard.acquire():
        log.info("Another instance is already running; exiting.")
        return 0

    import threading

    stop = threading.Event()
    listener = toggle.StopListener(stop.set)
    listener.start()

    comp = Companion(reader, list_window_titles, link, lookup=lookup)
    try:
        asyncio.run(comp.run(stop))
    except KeyboardInterrupt:
        pass
    finally:
        link.disconnect("shutting down")
    log.info("Companion stopped.")
    return 0
