"""Small control window for the Windows companion.

Opened by the existing On-Off shortcut (`pythonw -m pinowplaying --toggle`).
Uses only Win32 via ctypes, so it does not need tkinter.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

from . import toggle
from .settings import (
    BAR_LABELS, DELAY_LABELS, FORMAT_LABELS, LAYOUT_LABELS, LEAD_LABELS, STYLE_LABELS,
    DisplaySettings, load_display_settings, save_display_settings,
)

log = logging.getLogger("pinowplaying.control")

WINDOW_CLASS = "PiNowPlayingControl"
WINDOW_TITLE = "Pi Now-Playing"
MUTEX_NAME = "Local\\PiNowPlayingControl"

IDC_STATUS = 101
IDC_POWER = 102
IDC_LAYOUT = 201
IDC_DELAY = 202
IDC_STYLE = 203
IDC_FORMAT = 204
IDC_PAUSED = 205
IDC_HINT = 206
IDC_BAR = 207
IDC_LYRICS = 208
IDC_LEAD = 209

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_TIMER = 0x0113
WM_SETFONT = 0x0030
CBN_SELCHANGE = 1
BN_CLICKED = 0
BM_GETCHECK = 0x00F0
BM_SETCHECK = 0x00F1
BST_CHECKED = 1
BST_UNCHECKED = 0
CB_ADDSTRING = 0x0143
CB_SETCURSEL = 0x014E
CB_GETCURSEL = 0x0147
CB_ERR = -1
CBS_DROPDOWNLIST = 0x0003
WS_OVERLAPPED = 0x00000000
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_MINIMIZEBOX = 0x00020000
WS_VISIBLE = 0x10000000
WS_CHILD = 0x40000000
WS_TABSTOP = 0x00010000
WS_BORDER = 0x00800000
BS_AUTOCHECKBOX = 0x00000003
BS_PUSHBUTTON = 0x00000000
SS_LEFT = 0x00000000
SW_SHOW = 5
SW_RESTORE = 9
# CW_USEDEFAULT is ((int)0x80000000); pass the signed 32-bit value.
CW_USEDEFAULT = -2147483648
COLOR_WINDOW = 5
DEFAULT_GUI_FONT = 17
TIMER_ID = 1
ERROR_ALREADY_EXISTS = 183
IDC_ARROW = 32512
CLASS_ALREADY_EXISTS = 1410

# Filled by bind_win32(); kept alive for the process so callbacks are not GC'd.
_WNDPROC = None
_APIS = None


def _index_of(pairs, value) -> int:
    for i, (key, _label) in enumerate(pairs):
        if key == value:
            return i
    return 0


def bind_win32():
    """Load user32/gdi32/kernel32 and set 64-bit-safe ctypes signatures."""
    global _WNDPROC, _APIS
    if _APIS is not None:
        return _APIS

    import ctypes
    from ctypes import wintypes

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(
        LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )
    _WNDPROC = WNDPROC

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.DefWindowProcW.restype = LRESULT
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.SendMessageW.restype = LRESULT
    user32.SendMessageW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]
    user32.GetDlgItem.restype = wintypes.HWND
    user32.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowTextW.restype = wintypes.BOOL
    user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.UpdateWindow.restype = wintypes.BOOL
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.PostQuitMessage.restype = None
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.LoadCursorW.restype = wintypes.HANDLE
    user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
    user32.SetTimer.restype = ctypes.c_size_t  # UINT_PTR
    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, wintypes.LPVOID]
    user32.GetMessageW.restype = ctypes.c_int
    user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
    ]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]

    gdi32.GetStockObject.restype = wintypes.HANDLE
    gdi32.GetStockObject.argtypes = [ctypes.c_int]

    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    _APIS = {
        "ctypes": ctypes,
        "wintypes": wintypes,
        "user32": user32,
        "gdi32": gdi32,
        "kernel32": kernel32,
        "WNDCLASSW": WNDCLASSW,
        "WNDPROC": WNDPROC,
        "LRESULT": LRESULT,
    }
    return _APIS


def _as_lparam(value):
    """Convert an int or str into an LPARAM-sized value.

    String buffers are returned too so the caller can keep them alive.
    """
    import ctypes
    from ctypes import wintypes

    if isinstance(value, str):
        buf = ctypes.c_wchar_p(value)
        ptr = ctypes.cast(buf, ctypes.c_void_p).value or 0
        return ptr, buf
    if value is None:
        return 0, None
    return int(value), None


def send_message(user32, hwnd, msg, wparam=0, lparam=0):
    wp, wp_keep = _as_lparam(wparam)
    lp, lp_keep = _as_lparam(lparam)
    result = user32.SendMessageW(hwnd, msg, wp, lp)
    # Keep the wchar buffers alive until SendMessageW returns.
    _ = (wp_keep, lp_keep)
    return result


def make_int_resource(value: int):
    """MAKEINTRESOURCE for APIs whose LPCWSTR argument is really an atom."""
    from ctypes import wintypes
    return wintypes.LPCWSTR(value)


def run(base: Path) -> int:
    """Open the control window. Returns 0 on success.

    Raises on failure so the caller can log and fall back to the plain toggle.
    """
    if sys.platform != "win32":
        raise RuntimeError("The control window only runs on Windows.")
    return _run_win32(Path(base))


def _run_win32(base: Path) -> int:
    apis = bind_win32()
    ctypes = apis["ctypes"]
    wintypes = apis["wintypes"]
    user32 = apis["user32"]
    gdi32 = apis["gdi32"]
    kernel32 = apis["kernel32"]
    WNDCLASSW = apis["WNDCLASSW"]
    WNDPROC = apis["WNDPROC"]

    mutex = kernel32.CreateMutexW(None, True, MUTEX_NAME)
    already = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    if mutex and already:
        hwnd = user32.FindWindowW(WINDOW_CLASS, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
        kernel32.CloseHandle(mutex)
        return 0
    if not mutex:
        raise OSError("Could not create the control-window mutex")

    hinst = kernel32.GetModuleHandleW(None)
    state = {
        "base": base,
        "hwnd": None,
        "hinst": hinst,
        "font": gdi32.GetStockObject(DEFAULT_GUI_FONT),
        "busy": False,
        "wndproc": None,
    }

    def set_text(ctrl_id: int, text: str) -> None:
        hwnd = user32.GetDlgItem(state["hwnd"], ctrl_id)
        if hwnd:
            user32.SetWindowTextW(hwnd, text)

    def combo_sel(ctrl_id: int) -> int:
        hwnd = user32.GetDlgItem(state["hwnd"], ctrl_id)
        if not hwnd:
            return 0
        sel = int(send_message(user32, hwnd, CB_GETCURSEL, 0, 0))
        return 0 if sel == CB_ERR else sel

    def reload_if_changed() -> None:
        from .settings import config_mtime
        path = base / "config.ini"
        mtime = config_mtime(path)
        if mtime == state.get("settings_mtime"):
            return
        state["settings_mtime"] = mtime
        settings = load_display_settings(path)
        for ctrl, pairs, value in (
            (IDC_LAYOUT, LAYOUT_LABELS, settings.layout),
            (IDC_BAR, BAR_LABELS, settings.update_seconds),
            (IDC_DELAY, DELAY_LABELS, settings.clock_after),
            (IDC_STYLE, STYLE_LABELS, settings.clock_style),
            (IDC_FORMAT, FORMAT_LABELS, settings.clock_format),
            (IDC_LEAD, LEAD_LABELS, min(LEAD_LABELS, key=lambda item: abs(item[0] - settings.lyrics_lead_ms))[0]),
        ):
            hwnd = user32.GetDlgItem(state["hwnd"], ctrl)
            if hwnd:
                send_message(user32, hwnd, CB_SETCURSEL, _index_of(pairs, value), 0)
        paused = user32.GetDlgItem(state["hwnd"], IDC_PAUSED)
        if paused:
            send_message(user32, paused, BM_SETCHECK,
                         BST_CHECKED if settings.paused_idle else BST_UNCHECKED, 0)
        lyrics = user32.GetDlgItem(state["hwnd"], IDC_LYRICS)
        if lyrics:
            send_message(user32, lyrics, BM_SETCHECK,
                         BST_CHECKED if settings.lyrics else BST_UNCHECKED, 0)

    def refresh_status() -> None:
        running = toggle.instance_running()
        off = toggle.is_switched_off(base)
        on = running and not off
        set_text(IDC_STATUS, "The companion is ON." if on else "The companion is OFF.")
        set_text(IDC_POWER, "Turn off" if on else "Turn on")

    def current_settings() -> DisplaySettings:
        layout = LAYOUT_LABELS[max(0, combo_sel(IDC_LAYOUT))][0]
        delay = DELAY_LABELS[max(0, combo_sel(IDC_DELAY))][0]
        style = STYLE_LABELS[max(0, combo_sel(IDC_STYLE))][0]
        fmt = FORMAT_LABELS[max(0, combo_sel(IDC_FORMAT))][0]
        bar = BAR_LABELS[max(0, combo_sel(IDC_BAR))][0]
        paused_hwnd = user32.GetDlgItem(state["hwnd"], IDC_PAUSED)
        paused = False
        if paused_hwnd:
            paused = int(send_message(user32, paused_hwnd, BM_GETCHECK, 0, 0)) == BST_CHECKED
        lyrics_hwnd = user32.GetDlgItem(state["hwnd"], IDC_LYRICS)
        lyrics = False
        if lyrics_hwnd:
            lyrics = int(send_message(user32, lyrics_hwnd, BM_GETCHECK, 0, 0)) == BST_CHECKED
        lead = LEAD_LABELS[max(0, combo_sel(IDC_LEAD))][0]
        prev = load_display_settings(base / "config.ini")
        return DisplaySettings(
            layout=layout, clock_after=delay, clock_style=style, clock_format=fmt,
            paused_idle=paused, send_time=prev.send_time, update_seconds=bar, lyrics=lyrics,
            lyrics_lead_ms=lead,
        ).normalized()

    def apply_settings() -> None:
        try:
            save_display_settings(base / "config.ini", current_settings())
            set_text(IDC_HINT, "Saved. The Pi updates within a few seconds if the companion is on.")
        except OSError as exc:
            log.warning("Could not save display settings: %s", exc)
            set_text(IDC_HINT, "Could not save settings. See the log.")

    def on_power() -> None:
        if state["busy"]:
            return
        state["busy"] = True
        try:
            running = toggle.instance_running() and not toggle.is_switched_off(base)
            result = toggle.apply(base, "off" if running else "on")
            refresh_status()
            if not result["ok"]:
                toggle.show_message(toggle.message_for(result), error=True)
        except Exception:
            log.exception("On/off button failed")
            toggle.show_message("Pi Now-Playing could not change its state. See the log.", error=True)
        finally:
            state["busy"] = False

    def fill_combo(hwnd, pairs, selected) -> None:
        if not hwnd:
            return
        for _key, label in pairs:
            send_message(user32, hwnd, CB_ADDSTRING, 0, label)
        send_message(user32, hwnd, CB_SETCURSEL, _index_of(pairs, selected), 0)

    def add_control(cls, text, style, x, y, w, h, ctrl_id):
        # Child windows use hMenu for the control ID and a null instance.
        hwnd = user32.CreateWindowExW(
            0, cls, text, WS_CHILD | WS_VISIBLE | style,
            int(x), int(y), int(w), int(h),
            state["hwnd"], ctrl_id, state["hinst"], None,
        )
        if not hwnd:
            log.warning("Could not create %s control %s: %s", cls, ctrl_id, ctypes.get_last_error())
        elif state["font"]:
            send_message(user32, hwnd, WM_SETFONT, state["font"], 1)
        return hwnd

    def build_ui() -> None:
        settings = load_display_settings(base / "config.ini")
        add_control("STATIC", "The companion is OFF.", SS_LEFT, 16, 16, 340, 20, IDC_STATUS)
        add_control("BUTTON", "Turn on", BS_PUSHBUTTON | WS_TABSTOP, 16, 42, 340, 36, IDC_POWER)
        add_control("STATIC", "Now-playing layout", SS_LEFT, 16, 96, 340, 18, 0)
        layout = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER,
                             16, 116, 340, 160, IDC_LAYOUT)
        add_control("STATIC", "Bar update interval", SS_LEFT, 16, 150, 340, 18, 0)
        bar = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER,
                          16, 170, 340, 120, IDC_BAR)
        add_control("STATIC", "Clock after", SS_LEFT, 16, 204, 340, 18, 0)
        delay = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER,
                            16, 224, 340, 180, IDC_DELAY)
        add_control("STATIC", "Clock style", SS_LEFT, 16, 258, 340, 18, 0)
        style = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER,
                            16, 278, 340, 120, IDC_STYLE)
        add_control("STATIC", "Clock format", SS_LEFT, 16, 312, 340, 18, 0)
        fmt = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER,
                          16, 332, 340, 100, IDC_FORMAT)
        paused = add_control("BUTTON", "A paused song counts toward the clock",
                             BS_AUTOCHECKBOX | WS_TABSTOP, 16, 370, 340, 22, IDC_PAUSED)
        lyrics = add_control("BUTTON", "Lyrics",
                             BS_AUTOCHECKBOX | WS_TABSTOP, 16, 396, 340, 22, IDC_LYRICS)
        add_control("STATIC", "Lyrics timing", SS_LEFT, 16, 424, 340, 18, 0)
        lead = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER,
                           16, 444, 340, 160, IDC_LEAD)
        add_control("STATIC", "Changes apply live. No SSH or reinstall needed.",
                    SS_LEFT, 16, 478, 340, 36, IDC_HINT)
        fill_combo(layout, LAYOUT_LABELS, settings.layout)
        fill_combo(bar, BAR_LABELS, settings.update_seconds)
        fill_combo(delay, DELAY_LABELS, settings.clock_after)
        fill_combo(style, STYLE_LABELS, settings.clock_style)
        fill_combo(fmt, FORMAT_LABELS, settings.clock_format)
        lead_ms = min(LEAD_LABELS, key=lambda item: abs(item[0] - settings.lyrics_lead_ms))[0]
        fill_combo(lead, LEAD_LABELS, lead_ms)
        if paused:
            send_message(user32, paused, BM_SETCHECK,
                         BST_CHECKED if settings.paused_idle else BST_UNCHECKED, 0)
        if lyrics:
            send_message(user32, lyrics, BM_SETCHECK,
                         BST_CHECKED if settings.lyrics else BST_UNCHECKED, 0)
        refresh_status()
        state["settings_mtime"] = None

    @WNDPROC
    def wndproc(hwnd, msg, wparam, lparam):
        try:
            if msg == WM_COMMAND:
                ctrl = wparam & 0xFFFF
                note = (wparam >> 16) & 0xFFFF
                if ctrl == IDC_POWER and note == BN_CLICKED:
                    on_power()
                    return 0
                if ctrl in (IDC_LAYOUT, IDC_BAR, IDC_DELAY, IDC_STYLE, IDC_FORMAT, IDC_LEAD) and note == CBN_SELCHANGE:
                    apply_settings()
                    return 0
                if ctrl in (IDC_PAUSED, IDC_LYRICS) and note == BN_CLICKED:
                    apply_settings()
                    return 0
            elif msg == WM_TIMER:
                refresh_status()
                reload_if_changed()
                return 0
            elif msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception:
            log.exception("Control window message handler failed")
            return 0

    state["wndproc"] = wndproc
    wc = WNDCLASSW()
    wc.lpfnWndProc = wndproc
    wc.hInstance = hinst
    wc.hbrBackground = ctypes.c_void_p(COLOR_WINDOW + 1)
    wc.lpszClassName = WINDOW_CLASS
    wc.hCursor = user32.LoadCursorW(None, make_int_resource(IDC_ARROW))
    if not user32.RegisterClassW(ctypes.byref(wc)):
        err = ctypes.get_last_error()
        if err not in (0, CLASS_ALREADY_EXISTS):
            kernel32.ReleaseMutex(mutex)
            kernel32.CloseHandle(mutex)
            raise OSError("RegisterClassW failed: %s" % err)

    hwnd = user32.CreateWindowExW(
        0, WINDOW_CLASS, WINDOW_TITLE,
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE,
        CW_USEDEFAULT, CW_USEDEFAULT, 390, 580,
        None, None, hinst, None,
    )
    if not hwnd:
        err = ctypes.get_last_error()
        kernel32.ReleaseMutex(mutex)
        kernel32.CloseHandle(mutex)
        raise OSError("Could not create the control window: %s" % err)

    state["hwnd"] = hwnd
    build_ui()
    user32.SetTimer(hwnd, TIMER_ID, 1000, None)
    user32.ShowWindow(hwnd, SW_SHOW)
    user32.UpdateWindow(hwnd)

    msg = wintypes.MSG()
    while True:
        got = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if got == 0:
            break
        if got == -1:
            log.warning("GetMessageW failed: %s", ctypes.get_last_error())
            break
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))

    kernel32.ReleaseMutex(mutex)
    kernel32.CloseHandle(mutex)
    return 0
