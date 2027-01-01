"""Bluetooth A2DP sink and AVRCP metadata via BlueZ, bluez-alsa, and busctl."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from typing import Optional

log = logging.getLogger("now_playing.bluetooth")

DEVICE_NAME = "Pi Now-Playing"


def _run(args, timeout=8) -> str:
    try:
        proc = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=timeout, text=True)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return proc.stdout or ""


def parse_avrcp(track: dict, status: str, position_ms) -> Optional[dict]:
    if not isinstance(track, dict):
        return None
    title = str(track.get("Title") or "").strip()
    artist = str(track.get("Artist") or "").strip()
    if not title and not artist:
        return None
    album = str(track.get("Album") or "").strip()
    duration = track.get("Duration")
    try:
        duration_s = int(duration) // 1000 if duration not in (None, "") else None
    except (TypeError, ValueError):
        duration_s = None
    try:
        position_s = int(position_ms) // 1000 if position_ms not in (None, "") else None
    except (TypeError, ValueError):
        position_s = None
    state = (status or "").strip().lower()
    if state not in ("playing", "paused", "stopped"):
        state = "playing" if title else "stopped"
    return {
        "type": "now_playing",
        "v": 1,
        "title": title,
        "artist": artist,
        "album": album,
        "source": "Bluetooth",
        "status": state,
        "position": position_s,
        "duration": duration_s if duration_s and duration_s > 0 else None,
    }


def _unwrap(value):
    if isinstance(value, dict) and "data" in value and "type" in value:
        return _unwrap(value["data"])
    if isinstance(value, dict):
        return {k: _unwrap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_unwrap(v) for v in value]
    return value


def _json_prop(path: str, iface: str, name: str):
    raw = _run(["busctl", "--system", "--json=short", "get-property", "org.bluez", path, iface, name])
    if not raw:
        return None
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return _unwrap(payload)


def find_player() -> Optional[str]:
    tree = _run(["busctl", "--system", "tree", "org.bluez"])
    for line in tree.splitlines():
        text = line.strip().split()[-1] if line.strip() else ""
        if "/player" in text:
            return text
    return None


def read_now_playing() -> Optional[dict]:
    path = find_player()
    if not path:
        return None
    track = _json_prop(path, "org.bluez.MediaPlayer1", "Track") or {}
    status = _json_prop(path, "org.bluez.MediaPlayer1", "Status") or ""
    position = _json_prop(path, "org.bluez.MediaPlayer1", "Position")
    if isinstance(status, dict):
        status = status.get("data") or ""
    return parse_avrcp(track if isinstance(track, dict) else {}, str(status), position)


class BluetoothSink:
    def __init__(self, state_dir: str):
        self.state_dir = state_dir
        self.procs: list[subprocess.Popen] = []
        self.agent: Optional[subprocess.Popen] = None
        self.enabled = False
        self._last_reconnect = 0.0

    def set_enabled(self, enabled: bool) -> None:
        if enabled and not self.enabled:
            self.start()
        elif not enabled and self.enabled:
            self.stop()

    def start(self) -> None:
        if not shutil.which("bluetoothctl") or not shutil.which("bluealsa"):
            log.warning("Bluetooth receiver needs bluez and bluez-alsa-utils")
            return
        self._configure_adapter()
        self._start_agent()
        self._spawn(["bluealsa", "-p", "a2dp-sink"])
        pcm = "default"
        self._spawn(["bluealsa-aplay", "--pcm", pcm, "00:00:00:00:00:00"])
        self.enabled = True
        log.info("Bluetooth receiver on as %s", DEVICE_NAME)

    def stop(self) -> None:
        for proc in self.procs:
            proc.terminate()
        if self.agent is not None:
            try:
                self.agent.stdin.close()
            except Exception:
                pass
            self.agent.terminate()
        self.procs = []
        self.agent = None
        self.enabled = False
        log.info("Bluetooth receiver off")

    def poll(self) -> Optional[dict]:
        if not self.enabled:
            return None
        self._reconnect()
        return read_now_playing()

    def _configure_adapter(self) -> None:
        conf = "/etc/bluetooth/main.conf"
        try:
            text = open(conf, encoding="utf-8").read() if os.path.exists(conf) else ""
            if "Name = Pi Now-Playing" not in text:
                if "[General]" not in text:
                    text += "\n[General]\n"
                text += "Name = Pi Now-Playing\nDiscoverableTimeout = 0\nPairableTimeout = 0\n"
                with open(conf, "w", encoding="utf-8") as fh:
                    fh.write(text)
                _run(["systemctl", "restart", "bluetooth"])
        except OSError as exc:
            log.info("could not set Bluetooth name: %s", exc)
        _run(["bluetoothctl", "power", "on"])
        _run(["bluetoothctl", "system-alias", DEVICE_NAME])
        _run(["bluetoothctl", "discoverable", "on"])
        _run(["bluetoothctl", "pairable", "on"])

    def _start_agent(self) -> None:
        if self.agent is not None:
            return
        try:
            self.agent = subprocess.Popen(
                ["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, text=True)
            for cmd in ("agent NoInputNoOutput", "default-agent", "pairable on", "discoverable on"):
                self.agent.stdin.write(cmd + "\n")
            self.agent.stdin.flush()
        except OSError as exc:
            log.warning("Bluetooth agent failed: %s", exc)

    def _spawn(self, args) -> None:
        try:
            self.procs.append(subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        except OSError as exc:
            log.warning("could not start %s: %s", args[0], exc)

    def _reconnect(self) -> None:
        now = time.monotonic()
        if now - self._last_reconnect < 15:
            return
        self._last_reconnect = now
        path = os.path.join(self.state_dir, "bt-last.txt")
        devices = _run(["bluetoothctl", "devices", "Connected"])
        for line in devices.splitlines():
            parts = line.split()
            if len(parts) >= 2 and parts[0] == "Device":
                try:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(parts[1] + "\n")
                except OSError:
                    pass
                return
        try:
            mac = open(path, encoding="utf-8").read().strip()
        except OSError:
            return
        if mac:
            _run(["bluetoothctl", "connect", mac], timeout=12)
