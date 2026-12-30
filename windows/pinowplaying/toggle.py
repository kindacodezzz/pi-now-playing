"""On/off switch for the Windows companion.

The shortcut "Pi Now-Playing On-Off" runs `pythonw -m pinowplaying --toggle`.
If the companion is running it is switched OFF; otherwise it is switched ON.

The OFF state is a marker file (`disabled`) in the install folder. While it
exists, a normal start (the Startup shortcut at login, or a manual start)
exits right away, so OFF survives reboots and logins. Switching ON deletes
the marker and starts the companion.

Switching OFF asks the running companion to quit through a named event
(`Local\\PiNowPlayingStop`). The companion closes the COM port and exits
normally. If it does not quit in time (for example an older version that does
not listen for the event), only the companion's own processes are ended: the
process holding the single-instance mutex and its `-m pinowplaying` parent or
child. Unrelated Python processes are never touched.

Extra options for checking without a message box:
  --status          print ON/OFF and whether it is running
  --on / --off      switch explicitly instead of toggling
  --quiet           do not show the message box
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Optional

log = logging.getLogger("pinowplaying.toggle")

MARKER_NAME = "disabled"
STAMP_NAME = "toggle.stamp"
MUTEX_NAME = "Local\\PiNowPlayingCompanion"
STOP_EVENT_NAME = "Local\\PiNowPlayingStop"
TOGGLE_LOCK_NAME = "Local\\PiNowPlayingToggleLock"
DEBOUNCE_SECONDS = 2.0
GRACEFUL_WAIT_SECONDS = 8.0
FORCE_WAIT_SECONDS = 5.0
START_WAIT_SECONDS = 15.0

SYNCHRONIZE = 0x00100000
EVENT_MODIFY_STATE = 0x0002
ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0
WAIT_ABANDONED = 0x00000080
WAIT_TIMEOUT = 0x00000102


def marker_path(base: Path) -> Path:
    return Path(base) / MARKER_NAME


def is_switched_off(base: Path) -> bool:
    return marker_path(base).exists()


def set_switched_off(base: Path, off: bool) -> None:
    p = marker_path(base)
    if off:
        Path(base).mkdir(parents=True, exist_ok=True)
        p.write_text("The Pi Now-Playing companion is switched off.\n"
                     "Delete this file, or use the On-Off shortcut, to switch it on.\n",
                     encoding="utf-8")
    else:
        try:
            p.unlink()
        except FileNotFoundError:
            pass


# --------------------------------------------------------------------------
# Windows kernel objects
# --------------------------------------------------------------------------

_k32 = None


def k32():
    global _k32
    if _k32 is None:
        import ctypes
        from ctypes import wintypes

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = wintypes.HANDLE
        k.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        k.OpenMutexW.restype = wintypes.HANDLE
        k.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k.CreateEventW.restype = wintypes.HANDLE
        k.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        k.OpenEventW.restype = wintypes.HANDLE
        k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k.SetEvent.argtypes = [wintypes.HANDLE]
        k.ResetEvent.argtypes = [wintypes.HANDLE]
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.ReleaseMutex.argtypes = [wintypes.HANDLE]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        _k32 = k
    return _k32


def instance_running() -> bool:
    """True if a companion holds the single-instance mutex."""
    import ctypes

    k = k32()
    h = k.OpenMutexW(SYNCHRONIZE, False, MUTEX_NAME)
    if h:
        k.CloseHandle(h)
        return True
    # Access denied still means the object exists.
    return ctypes.get_last_error() == 5


class StopListener:
    """Owned by the running companion. Calls `callback` when a stop is requested."""

    def __init__(self, callback: Callable[[], None], name: str = STOP_EVENT_NAME):
        self.callback = callback
        self.name = name
        self.handle = None
        self._thread = None

    def start(self) -> bool:
        if sys.platform != "win32":
            return False
        import threading

        k = k32()
        # Manual-reset event, initially not signaled. Reset in case an earlier
        # request left it signaled while someone still held a handle.
        self.handle = k.CreateEventW(None, True, False, self.name)
        if not self.handle:
            log.warning("Could not create the stop event; the On-Off shortcut will use a fallback.")
            return False
        k.ResetEvent(self.handle)
        self._thread = threading.Thread(target=self._wait, name="stop-listener", daemon=True)
        self._thread.start()
        return True

    def _wait(self) -> None:
        k = k32()
        while True:
            r = k.WaitForSingleObject(self.handle, 0xFFFFFFFF)
            if r == WAIT_OBJECT_0:
                try:
                    self.callback()
                except Exception:
                    log.exception("Stop callback failed")
                return
            if r != WAIT_TIMEOUT:
                return


def request_stop() -> bool:
    """Signal the running companion to quit. False if it has no stop event."""
    k = k32()
    h = k.OpenEventW(EVENT_MODIFY_STATE, False, STOP_EVENT_NAME)
    if not h:
        return False
    try:
        return bool(k.SetEvent(h))
    finally:
        k.CloseHandle(h)


class ToggleLock:
    """Serializes toggle clicks; a second click waits for the first to finish."""

    def __init__(self, name: str = TOGGLE_LOCK_NAME, timeout: float = 60.0):
        self.name = name
        self.timeout = timeout
        self.handle = None
        self.owned = False
        self.waited = False  # True if another click was still being handled

    def __enter__(self):
        if sys.platform != "win32":
            return self
        k = k32()
        self.handle = k.CreateMutexW(None, False, self.name)
        if self.handle:
            r = k.WaitForSingleObject(self.handle, 0)
            if r == WAIT_TIMEOUT:
                self.waited = True
                r = k.WaitForSingleObject(self.handle, int(self.timeout * 1000))
            self.owned = r in (WAIT_OBJECT_0, WAIT_ABANDONED)
        return self

    def __exit__(self, *exc):
        if self.handle:
            k = k32()
            if self.owned:
                k.ReleaseMutex(self.handle)
            k.CloseHandle(self.handle)
        return False


# --------------------------------------------------------------------------
# Finding and ending the companion's processes (fallback)
# --------------------------------------------------------------------------

def _list_processes() -> list[dict]:
    """All processes: pid, parent pid, exe path, command line (Windows API, no PowerShell)."""
    import ctypes
    from ctypes import wintypes

    k = k32()
    ntdll = ctypes.WinDLL("ntdll")
    TH32CS_SNAPPROCESS = 0x00000002
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    PROCESS_VM_READ = 0x0010
    ProcessBasicInformation = 0
    ProcessCommandLineInformation = 60

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
        ]

    class UNICODE_STRING(ctypes.Structure):
        _fields_ = [("Length", wintypes.USHORT), ("MaximumLength", wintypes.USHORT),
                    ("Buffer", ctypes.c_void_p)]

    class PBI(ctypes.Structure):
        _fields_ = [("Reserved1", ctypes.c_void_p), ("PebBaseAddress", ctypes.c_void_p),
                    ("Reserved2", ctypes.c_void_p * 2), ("UniqueProcessId", ctypes.c_void_p),
                    ("InheritedFromUniqueProcessId", ctypes.c_void_p)]

    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    ntdll.NtQueryInformationProcess.restype = ctypes.c_long
    ntdll.NtQueryInformationProcess.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                wintypes.ULONG, ctypes.POINTER(wintypes.ULONG)]

    def read_mem(h, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not addr or not k.ReadProcessMemory(h, ctypes.c_void_p(addr), buf, size, ctypes.byref(got)):
            return None
        return buf.raw[: got.value]

    def command_line(h):
        # Windows 8.1+: ProcessCommandLineInformation.
        size = wintypes.ULONG(0)
        ntdll.NtQueryInformationProcess(h, ProcessCommandLineInformation, None, 0, ctypes.byref(size))
        if size.value:
            buf = ctypes.create_string_buffer(size.value)
            st = ntdll.NtQueryInformationProcess(h, ProcessCommandLineInformation, buf, size.value,
                                                 ctypes.byref(size))
            if st == 0:
                us = UNICODE_STRING.from_buffer(buf)
                if us.Buffer and us.Length:
                    off = us.Buffer - ctypes.addressof(buf)
                    if 0 <= off and off + us.Length <= len(buf):
                        return buf.raw[off: off + us.Length].decode("utf-16-le", "replace")
        # Fallback: read the PEB (64-bit Windows layout).
        if ctypes.sizeof(ctypes.c_void_p) != 8:
            return ""
        pbi = PBI()
        if ntdll.NtQueryInformationProcess(h, ProcessBasicInformation, ctypes.byref(pbi),
                                           ctypes.sizeof(pbi), None) != 0:
            return ""
        raw = read_mem(h, (pbi.PebBaseAddress or 0) + 0x20, 8)  # PEB.ProcessParameters
        if not raw:
            return ""
        params = int.from_bytes(raw, "little")
        us = read_mem(h, params + 0x70, 16)  # RTL_USER_PROCESS_PARAMETERS.CommandLine
        if not us:
            return ""
        length = int.from_bytes(us[0:2], "little")
        ptr = int.from_bytes(us[8:16], "little")
        data = read_mem(h, ptr, length) if length else b""
        return data.decode("utf-16-le", "replace") if data else ""

    procs: list[dict] = []
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return procs
    try:
        e = PROCESSENTRY32W()
        e.dwSize = ctypes.sizeof(e)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            pid = int(e.th32ProcessID)
            info = {"ProcessId": pid, "ParentProcessId": int(e.th32ParentProcessID),
                    "ExecutablePath": "", "CommandLine": ""}
            h = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ, False, pid)
            if h:
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    n = wintypes.DWORD(1024)
                    if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                        info["ExecutablePath"] = buf.value
                    try:
                        info["CommandLine"] = command_line(h)
                    except Exception:
                        pass
                finally:
                    k.CloseHandle(h)
            procs.append(info)
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return procs


def companion_pids(procs: list[dict], install_dir: Path, exclude: set[int]) -> list[int]:
    """PIDs that belong to the companion: `-m pinowplaying` processes (not
    --toggle/--status/--check/--on/--off runs) whose own executable, or whose
    parent's executable, is inside the install folder, plus such processes'
    `-m pinowplaying` children (the base-Python child of a venv launcher)."""
    root = str(install_dir).replace("/", "\\").lower().rstrip("\\") + "\\"
    by_pid = {int(p.get("ProcessId") or 0): p for p in procs}
    control = ("--toggle", "--status", "--check", "--on", "--off", "--ui")

    def cmdline(p) -> str:
        return (p.get("CommandLine") or "").lower()

    def is_app(p) -> bool:
        c = cmdline(p)
        return "-m pinowplaying" in c and not any(f in c for f in control)

    def in_install(p) -> bool:
        exe = p.get("ExecutablePath") or ""
        return bool(exe) and exe.replace("/", "\\").lower().startswith(root)

    chosen: set[int] = set()
    for pid, p in by_pid.items():
        if not is_app(p):
            continue
        parent = by_pid.get(int(p.get("ParentProcessId") or 0))
        if in_install(p) or (parent is not None and in_install(parent)):
            chosen.add(pid)
    # Children of chosen processes that are themselves the app.
    changed = True
    while changed:
        changed = False
        for pid, p in by_pid.items():
            if pid not in chosen and is_app(p) and int(p.get("ParentProcessId") or 0) in chosen:
                chosen.add(pid)
                changed = True
    return sorted(chosen - set(exclude))


def force_stop(install_dir: Path) -> list[int]:
    import signal

    me = os.getpid()
    exclude = {me}
    try:
        exclude.add(os.getppid())
    except Exception:
        pass
    pids = companion_pids(_list_processes(), install_dir, exclude)
    for pid in pids:
        try:
            os.kill(pid, signal.SIGTERM)
            log.info("Ended companion process %s", pid)
        except OSError as exc:
            log.warning("Could not end process %s: %s", pid, exc)
    return pids


# --------------------------------------------------------------------------
# Starting
# --------------------------------------------------------------------------

def pythonw_path() -> str:
    exe = Path(sys.executable)
    cand = exe.with_name("pythonw.exe")
    return str(cand) if cand.exists() else str(exe)


def start_companion(base: Path) -> None:
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    subprocess.Popen(
        [pythonw_path(), "-m", "pinowplaying"],
        cwd=str(base),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )


def wait_until(pred: Callable[[], bool], timeout: float, interval: float = 0.2) -> bool:
    deadline = time.monotonic() + timeout
    while True:
        if pred():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)


# --------------------------------------------------------------------------
# The switch
# --------------------------------------------------------------------------

def _recent_toggle(base: Path, now: float) -> bool:
    try:
        last = float((Path(base) / STAMP_NAME).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return 0 <= now - last < DEBOUNCE_SECONDS


def _stamp(base: Path, now: float) -> None:
    try:
        (Path(base) / STAMP_NAME).write_text(f"{now:.3f}", encoding="utf-8")
    except OSError:
        pass


def switch_off(base: Path) -> tuple[bool, str]:
    """Returns (success, detail)."""
    set_switched_off(base, True)
    if not instance_running():
        return True, "was not running"
    if request_stop():
        if wait_until(lambda: not instance_running(), GRACEFUL_WAIT_SECONDS):
            return True, "stopped"
        log.warning("Companion did not quit after the stop request; ending it.")
    else:
        log.info("Running companion has no stop event (older version?); ending it.")
    try:
        force_stop(base)
    except Exception as exc:
        log.warning("Fallback stop failed: %s", exc)
    if wait_until(lambda: not instance_running(), FORCE_WAIT_SECONDS):
        return True, "stopped"
    return False, "still running"


def switch_on(base: Path) -> tuple[bool, str]:
    set_switched_off(base, False)
    if instance_running():
        return True, "already running"
    start_companion(base)
    if wait_until(instance_running, START_WAIT_SECONDS):
        return True, "started"
    return False, "did not start"


def apply(base: Path, action: str = "toggle", clock: Callable[[], float] = time.time) -> dict:
    """action: 'toggle', 'on' or 'off'. Returns a result dict."""
    with ToggleLock() as lock:
        running = instance_running()
        now = clock()
        overlapped = bool(getattr(lock, "waited", False))
        if action == "toggle" and (overlapped or _recent_toggle(base, now)):
            on = running and not is_switched_off(base)
            log.info("Ignored a repeated click within %.0f s; still %s", DEBOUNCE_SECONDS, "ON" if on else "OFF")
            return {"on": on, "ok": True, "ignored": True, "running": running}
        if action == "toggle":
            action = "off" if running else "on"
        if action == "off":
            ok, detail = switch_off(base)
            on = False if ok else True
        else:
            ok, detail = switch_on(base)
            on = True if ok else False
        _stamp(base, clock())
        log.info("Switched %s (%s)%s", "ON" if on else "OFF", detail, "" if ok else " - FAILED")
        return {"on": on, "ok": ok, "ignored": False, "detail": detail,
                "running": instance_running()}


def message_for(result: dict) -> str:
    if not result["ok"]:
        if result["on"]:
            return ("Pi Now-Playing could not be switched OFF.\n\n"
                    "It still seems to be running. Please try again in a few seconds.")
        return ("Pi Now-Playing could not be switched ON.\n\n"
                "It did not start. See the log in %LOCALAPPDATA%\\PiNowPlaying\\logs.")
    if result["on"]:
        text = "Pi Now-Playing is now ON."
    else:
        text = "Pi Now-Playing is now OFF.\n\nIt stays off, even after a restart, until you turn it on again."
    if result.get("ignored"):
        text = "Pi Now-Playing is " + ("ON." if result["on"] else "OFF.")
    return text


def show_message(text: str, error: bool = False) -> None:
    if sys.platform != "win32":
        print(text)
        return
    import ctypes

    MB_ICONINFORMATION = 0x40
    MB_ICONWARNING = 0x30
    MB_SETFOREGROUND = 0x10000
    MB_TOPMOST = 0x40000
    icon = MB_ICONWARNING if error else MB_ICONINFORMATION
    ctypes.windll.user32.MessageBoxW(None, text, "Pi Now-Playing", icon | MB_SETFOREGROUND | MB_TOPMOST)


def status(base: Path) -> str:
    running = instance_running()
    off = is_switched_off(base)
    state = "OFF" if off or not running else "ON"
    return f"State: {state}\nRunning: {'yes' if running else 'no'}\nSwitched off: {'yes' if off else 'no'}"


def run_cli(base: Path, action: str, quiet: bool) -> int:
    if action == "status":
        print(status(base))
        return 0
    try:
        result = apply(base, action)
    except Exception as exc:
        log.exception("Toggle failed")
        if not quiet:
            show_message(f"Pi Now-Playing could not change its state.\n\n{exc}", error=True)
        return 1
    if not quiet:
        show_message(message_for(result), error=not result["ok"])
    else:
        print(message_for(result).replace("\n\n", " "))
    return 0 if result["ok"] else 1
