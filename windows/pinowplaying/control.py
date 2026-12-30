"""Small control window for the Windows companion.

Opened by the existing On-Off shortcut (`pythonw -m pinowplaying --toggle`).
Uses only Win32 via ctypes, so it does not need tkinter.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Optional

from . import toggle
from .settings import (
    DELAY_LABELS, FORMAT_LABELS, LAYOUT_LABELS, STYLE_LABELS,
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
CW_USEDEFAULT = 0x80000000
COLOR_WINDOW = 5
DEFAULT_GUI_FONT = 17
TIMER_ID = 1
ERROR_ALREADY_EXISTS = 183


def _index_of(pairs, value) -> int:
    for i, (key, _label) in enumerate(pairs):
        if key == value:
            return i
    return 0


def run(base: Path) -> int:
    if sys.platform != "win32":
        print("The control window only runs on Windows.")
        return 2
    return _run_win32(Path(base))


def _run_win32(base: Path) -> int:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    k32 = toggle.k32()

    mutex = k32.CreateMutexW(None, True, MUTEX_NAME)
    if mutex and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        hwnd = user32.FindWindowW(WINDOW_CLASS, WINDOW_TITLE)
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
        if mutex:
            k32.CloseHandle(mutex)
        return 0

    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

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

    user32.DefWindowProcW.restype = LRESULT
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.FindWindowW.restype = wintypes.HWND
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.SendMessageW.restype = LRESULT
    user32.GetDlgItem.restype = wintypes.HWND

    state = {
        "base": base,
        "hwnd": None,
        "font": gdi32.GetStockObject(DEFAULT_GUI_FONT),
        "busy": False,
    }

    def set_text(ctrl_id: int, text: str) -> None:
        hwnd = user32.GetDlgItem(state["hwnd"], ctrl_id)
        if hwnd:
            user32.SetWindowTextW(hwnd, text)

    def combo_sel(ctrl_id: int) -> int:
        hwnd = user32.GetDlgItem(state["hwnd"], ctrl_id)
        return int(user32.SendMessageW(hwnd, CB_GETCURSEL, 0, 0))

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
        paused_hwnd = user32.GetDlgItem(state["hwnd"], IDC_PAUSED)
        paused = int(user32.SendMessageW(paused_hwnd, BM_GETCHECK, 0, 0)) == BST_CHECKED
        prev = load_display_settings(base / "config.ini")
        return DisplaySettings(
            layout=layout, clock_after=delay, clock_style=style, clock_format=fmt,
            paused_idle=paused, send_time=prev.send_time,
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
        finally:
            state["busy"] = False

    def fill_combo(hwnd, pairs, selected) -> None:
        for _key, label in pairs:
            user32.SendMessageW(hwnd, CB_ADDSTRING, 0, label)
        user32.SendMessageW(hwnd, CB_SETCURSEL, _index_of(pairs, selected), 0)

    def add_control(cls, text, style, x, y, w, h, ctrl_id):
        hwnd = user32.CreateWindowExW(
            0, cls, text, WS_CHILD | WS_VISIBLE | style,
            x, y, w, h, state["hwnd"], ctrl_id, None, None,
        )
        if hwnd and state["font"]:
            user32.SendMessageW(hwnd, WM_SETFONT, state["font"], 1)
        return hwnd

    def build_ui() -> None:
        settings = load_display_settings(base / "config.ini")
        add_control("STATIC", "The companion is OFF.", SS_LEFT, 16, 16, 340, 20, IDC_STATUS)
        add_control("BUTTON", "Turn on", BS_PUSHBUTTON | WS_TABSTOP, 16, 42, 340, 36, IDC_POWER)
        add_control("STATIC", "Now-playing layout", SS_LEFT, 16, 96, 340, 18, 0)
        layout = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER, 16, 116, 340, 160, IDC_LAYOUT)
        add_control("STATIC", "Clock after", SS_LEFT, 16, 150, 340, 18, 0)
        delay = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER, 16, 170, 340, 180, IDC_DELAY)
        add_control("STATIC", "Clock style", SS_LEFT, 16, 204, 340, 18, 0)
        style = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER, 16, 224, 340, 120, IDC_STYLE)
        add_control("STATIC", "Clock format", SS_LEFT, 16, 258, 340, 18, 0)
        fmt = add_control("COMBOBOX", "", CBS_DROPDOWNLIST | WS_TABSTOP | WS_BORDER, 16, 278, 340, 100, IDC_FORMAT)
        paused = add_control("BUTTON", "A paused song counts toward the clock",
                             BS_AUTOCHECKBOX | WS_TABSTOP, 16, 316, 340, 22, IDC_PAUSED)
        add_control("STATIC", "Changes apply live. No SSH or reinstall needed.",
                    SS_LEFT, 16, 348, 340, 36, IDC_HINT)
        fill_combo(layout, LAYOUT_LABELS, settings.layout)
        fill_combo(delay, DELAY_LABELS, settings.clock_after)
        fill_combo(style, STYLE_LABELS, settings.clock_style)
        fill_combo(fmt, FORMAT_LABELS, settings.clock_format)
        user32.SendMessageW(paused, BM_SETCHECK, BST_CHECKED if settings.paused_idle else BST_UNCHECKED, 0)
        refresh_status()

    @WNDPROC
    def wndproc(hwnd, msg, wparam, lparam):
        if msg == WM_COMMAND:
            ctrl = wparam & 0xFFFF
            note = (wparam >> 16) & 0xFFFF
            if ctrl == IDC_POWER and note == BN_CLICKED:
                on_power()
                return 0
            if ctrl in (IDC_LAYOUT, IDC_DELAY, IDC_STYLE, IDC_FORMAT) and note == CBN_SELCHANGE:
                apply_settings()
                return 0
            if ctrl == IDC_PAUSED and note == BN_CLICKED:
                apply_settings()
                return 0
        elif msg == WM_TIMER:
            refresh_status()
            return 0
        elif msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    k32.GetModuleHandleW.restype = wintypes.HINSTANCE
    k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    hinst = k32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.lpfnWndProc = wndproc
    wc.hInstance = hinst
    wc.hbrBackground = ctypes.c_void_p(COLOR_WINDOW + 1)
    wc.lpszClassName = WINDOW_CLASS
    wc.hCursor = user32.LoadCursorW(None, 32512)  # IDC_ARROW
    if not user32.RegisterClassW(ctypes.byref(wc)):
        # Already registered in this process is fine; otherwise fail.
        if ctypes.get_last_error() not in (0, 1410):
            log.warning("RegisterClass failed: %s", ctypes.get_last_error())

    hwnd = user32.CreateWindowExW(
        0, WINDOW_CLASS, WINDOW_TITLE,
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE,
        CW_USEDEFAULT, CW_USEDEFAULT, 390, 440,
        None, None, hinst, None,
    )
    if not hwnd:
        log.error("Could not create the control window")
        if mutex:
            k32.ReleaseMutex(mutex)
            k32.CloseHandle(mutex)
        return 1
    state["hwnd"] = hwnd
    build_ui()
    user32.SetTimer(hwnd, TIMER_ID, 1000, None)
    user32.ShowWindow(hwnd, SW_SHOW)
    user32.UpdateWindow(hwnd)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))

    if mutex:
        k32.ReleaseMutex(mutex)
        k32.CloseHandle(mutex)
    return 0
