"""Windows-only: read media sessions via GlobalSystemMediaTransportControlsSessionManager
and enumerate top-level window titles for browser source detection.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Optional

from .media import SessionSnapshot
from .sources import WindowInfo

log = logging.getLogger("pinowplaying.winmedia")


def _seconds(value) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, timedelta):
        return value.total_seconds()
    try:
        return float(value) / 10_000_000  # raw 100 ns ticks
    except (TypeError, ValueError):
        return None


MAX_THUMBNAIL_BYTES = 25 * 1024 * 1024
CHUNK = 64 * 1024
READ_TIMEOUT = 3.0


def buffer_to_bytes(buf) -> bytes:
    """Convert a WinRT IBuffer (supports the buffer protocol) to bytes, trimmed to Length."""
    if buf is None:
        return b""
    data = bytes(buf)
    length = getattr(buf, "length", None)
    if isinstance(length, int) and 0 <= length < len(data):
        data = data[:length]
    return data


def looks_like_image(data: Optional[bytes]) -> bool:
    """Cheap sanity check that bytes are a decodable image."""
    if not data or len(data) < 8:
        return False
    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        return True
    except Exception:
        return False


async def _read_via_stream(stream) -> Optional[bytes]:
    """Primary path: IRandomAccessStream.ReadAsync into a bytearray."""
    from winrt.windows.storage.streams import InputStreamOptions

    size = 0
    try:
        size = int(stream.size)
    except Exception:
        size = 0
    if size > MAX_THUMBNAIL_BYTES:
        return None
    try:
        stream.seek(0)
    except Exception:
        pass
    chunks = []
    total = 0
    # Some streams report size 0; keep reading until an empty read.
    while total < MAX_THUMBNAIL_BYTES:
        want = min(CHUNK, size - total) if size > 0 else CHUNK
        if want <= 0:
            break
        buf = await asyncio.wait_for(
            stream.read_async(bytearray(want), want, InputStreamOptions.PARTIAL), READ_TIMEOUT
        )
        part = buffer_to_bytes(buf)
        if not part:
            break
        chunks.append(part)
        total += len(part)
        if size <= 0 and len(part) < want:
            break
    return b"".join(chunks) or None


async def _read_via_datareader(ref) -> Optional[bytes]:
    """Fallback path: reopen the stream and read it with DataReader."""
    from winrt.windows.storage.streams import DataReader

    stream = await asyncio.wait_for(ref.open_read_async(), READ_TIMEOUT)
    reader = None
    try:
        size = 0
        try:
            size = int(stream.size)
        except Exception:
            size = 0
        if size > MAX_THUMBNAIL_BYTES:
            return None
        reader = DataReader(stream)
        chunks = []
        total = 0
        while total < MAX_THUMBNAIL_BYTES:
            want = min(CHUNK, size - total) if size > 0 else CHUNK
            if want <= 0:
                break
            loaded = int(await asyncio.wait_for(reader.load_async(want), READ_TIMEOUT))
            if loaded <= 0:
                break
            out = bytearray(loaded)
            reader.read_bytes(out)
            chunks.append(bytes(out))
            total += loaded
            if loaded < want:
                break
        return b"".join(chunks) or None
    finally:
        for obj in (reader, stream):
            try:
                if obj is not None:
                    obj.close()
            except Exception:
                pass


async def read_thumbnail(props) -> Optional[bytes]:
    """Read the media properties thumbnail stream into bytes (or None).

    Tries ReadAsync first, then DataReader. Raises only if both paths fail.
    """
    ref = props.thumbnail
    if ref is None:
        return None
    primary_error = None
    data = None
    stream = None
    try:
        stream = await asyncio.wait_for(ref.open_read_async(), READ_TIMEOUT)
        data = await _read_via_stream(stream)
    except Exception as exc:
        primary_error = exc
    finally:
        try:
            if stream is not None:
                stream.close()
        except Exception:
            pass
    if data and looks_like_image(data):
        return data
    try:
        alt = await _read_via_datareader(ref)
    except Exception as exc:
        if primary_error is not None:
            raise RuntimeError(f"thumbnail read failed: {primary_error!r}; DataReader fallback failed: {exc!r}")
        raise
    if alt:
        if primary_error is not None or data:
            log.debug("Thumbnail read via DataReader fallback (%d bytes)", len(alt))
        return alt
    if primary_error is not None:
        raise primary_error
    return data or None


class WindowsMediaReader:
    def __init__(self):
        self._manager = None
        self.fetch_thumbnails = True
        self._warned_tracks: set[tuple] = set()

    async def _get_manager(self):
        if self._manager is None:
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as SessionManager,
            )

            self._manager = await SessionManager.request_async()
        return self._manager

    async def read_sessions(self) -> list[SessionSnapshot]:
        try:
            manager = await self._get_manager()
            sessions = list(manager.get_sessions())
            current = manager.get_current_session()
        except Exception as exc:
            log.warning("Media session manager unavailable: %s", exc)
            self._manager = None
            return []

        current_id = None
        if current is not None:
            try:
                current_id = current.source_app_user_model_id
            except Exception:
                current_id = None

        out: list[SessionSnapshot] = []
        current_marked = False
        for session in sessions:
            snap = SessionSnapshot()
            try:
                snap.app_id = session.source_app_user_model_id or ""
            except Exception:
                pass
            # Mark only the first session matching the current session's app id.
            if not current_marked and current_id is not None and snap.app_id == current_id:
                snap.is_current = True
                current_marked = True
            try:
                info = session.get_playback_info()
                if info is not None:
                    snap.playback_status = int(info.playback_status)
                    rate = info.playback_rate
                    snap.playback_rate = float(rate) if rate is not None else None
            except Exception as exc:
                log.debug("playback info failed: %s", exc)
            try:
                props = await asyncio.wait_for(session.try_get_media_properties_async(), 3.0)
                if props is not None:
                    snap.title = props.title or ""
                    snap.artist = props.artist or ""
                    snap.album = props.album_title or ""
                    if not snap.artist:
                        snap.artist = props.album_artist or ""
                    if self.fetch_thumbnails:
                        try:
                            snap.thumbnail = await read_thumbnail(props)
                            snap.thumbnail_fetched = True
                        except Exception as exc:
                            snap.thumbnail_fetched = False
                            track = (snap.app_id, snap.title, snap.artist)
                            if track not in self._warned_tracks:
                                if len(self._warned_tracks) > 200:
                                    self._warned_tracks.clear()
                                self._warned_tracks.add(track)
                                log.warning(
                                    "Could not read cover art from %s for %r - %r: %s",
                                    snap.app_id, snap.artist, snap.title, exc,
                                )
            except Exception as exc:
                log.debug("media properties failed: %s", exc)
            try:
                tl = session.get_timeline_properties()
                if tl is not None:
                    snap.position = _seconds(tl.position)
                    snap.start = _seconds(tl.start_time)
                    snap.end = _seconds(tl.end_time)
                    snap.last_updated = tl.last_updated_time
            except Exception as exc:
                log.debug("timeline failed: %s", exc)
            out.append(snap)
        return out


def list_window_titles() -> list[WindowInfo]:
    """Visible top-level windows with titles, plus their executable names."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    results: list[WindowInfo] = []
    exe_cache: dict[int, str] = {}

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    def exe_for_pid(pid: int) -> str:
        if pid in exe_cache:
            return exe_cache[pid]
        name = ""
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if handle:
            try:
                size = wintypes.DWORD(1024)
                buf = ctypes.create_unicode_buffer(size.value)
                if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                    name = buf.value.replace("/", "\\").rsplit("\\", 1)[-1]
            finally:
                kernel32.CloseHandle(handle)
        exe_cache[pid] = name
        return name

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if not title.strip():
                return True
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            results.append(WindowInfo(title=title, exe=exe_for_pid(pid.value)))
        except Exception:
            pass
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(callback), 0)
    except Exception as exc:
        log.debug("EnumWindows failed: %s", exc)
    return results
