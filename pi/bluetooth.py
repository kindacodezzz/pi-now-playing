"""Bluetooth A2DP sink and AVRCP metadata via BlueZ, bluez-alsa, and busctl."""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Optional

log = logging.getLogger("now_playing.bluetooth")

DEVICE_NAME = "Pi Now-Playing"
_MAC = re.compile(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", re.IGNORECASE)
_AUDIO_UUIDS = ("110d", "111e", "110e", "110b", "110a", "110c")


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


def _unblock_rfkill() -> None:
    rfkill = "/usr/sbin/rfkill" if os.path.exists("/usr/sbin/rfkill") else shutil.which("rfkill")
    if rfkill:
        _run([rfkill, "unblock", "bluetooth"])
    root = "/sys/class/rfkill"
    try:
        names = os.listdir(root)
    except OSError:
        return
    for name in names:
        base = os.path.join(root, name)
        try:
            kind = open(os.path.join(base, "type"), encoding="utf-8").read().strip()
        except OSError:
            continue
        if kind != "bluetooth":
            continue
        try:
            with open(os.path.join(base, "soft"), "w", encoding="utf-8") as fh:
                fh.write("0\n")
        except OSError as exc:
            log.info("could not clear Bluetooth rfkill: %s", exc)


def find_adapter() -> Optional[str]:
    tree = _run(["busctl", "--system", "tree", "org.bluez"])
    for line in tree.splitlines():
        text = line.strip().split()[-1] if line.strip() else ""
        if text.startswith("/org/bluez/hci") and text.count("/") == 3:
            return text
    return None


def _set_adapter(path: str, name: str, signature: str, value: str) -> None:
    _run(["busctl", "--system", "set-property", "org.bluez", path,
          "org.bluez.Adapter1", name, signature, value])


def _adapter_ready(path: str) -> bool:
    powered = _json_prop(path, "org.bluez.Adapter1", "Powered")
    discoverable = _json_prop(path, "org.bluez.Adapter1", "Discoverable")
    pairable = _json_prop(path, "org.bluez.Adapter1", "Pairable")
    timeout = _json_prop(path, "org.bluez.Adapter1", "DiscoverableTimeout")
    ok = powered is True and discoverable is True and pairable is True and int(timeout or 0) == 0
    if not ok:
        log.error("Bluetooth adapter not ready: Powered=%s Discoverable=%s Pairable=%s DiscoverableTimeout=%s",
                  powered, discoverable, pairable, timeout)
    return ok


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
        if not self._configure_adapter():
            log.error("Bluetooth receiver did not become discoverable")
        self._start_agent()
        self._spawn(["bluealsa", "-p", "a2dp-sink"])
        pcm = "default"
        self._spawn(["bluealsa-aplay", "--pcm", pcm, "00:00:00:00:00:00"])
        self.enabled = True
        self._last_reconnect = 0.0
        self._reconnect()
        log.info("Bluetooth receiver on as %s", DEVICE_NAME)

    def stop(self, power_off: bool = True) -> None:
        for proc in self.procs:
            proc.terminate()
        if self.agent is not None:
            try:
                self.agent.stdin.close()
            except Exception:
                pass
            self.agent.terminate()
        if power_off:
            adapter = find_adapter()
            if adapter:
                _set_adapter(adapter, "Discoverable", "b", "false")
                _set_adapter(adapter, "Powered", "b", "false")
        self.procs = []
        self.agent = None
        self.enabled = False
        log.info("Bluetooth receiver off")

    def poll(self) -> Optional[dict]:
        if not self.enabled:
            return None
        self._reconnect()
        return read_now_playing()

    def _configure_adapter(self) -> bool:
        _unblock_rfkill()
        adapter = None
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            adapter = find_adapter()
            if adapter:
                break
            time.sleep(0.5)
        if not adapter:
            log.error("Bluetooth adapter did not appear")
            return False
        # Leave a live adapter alone so a service restart does not drop the phone.
        if _json_prop(adapter, "org.bluez.Adapter1", "Powered") is not True:
            _set_adapter(adapter, "Powered", "b", "true")
        _set_adapter(adapter, "DiscoverableTimeout", "u", "0")
        _set_adapter(adapter, "PairableTimeout", "u", "0")
        _set_adapter(adapter, "Discoverable", "b", "true")
        _set_adapter(adapter, "Pairable", "b", "true")
        _set_adapter(adapter, "Alias", "s", DEVICE_NAME)
        return _adapter_ready(adapter)

    def _start_agent(self) -> None:
        if self.agent is not None:
            return
        try:
            self.agent = subprocess.Popen(
                ["bluetoothctl"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, bufsize=1)
            for cmd in ("agent NoInputNoOutput", "default-agent", "pairable on", "discoverable on"):
                self.agent.stdin.write(cmd + "\n")
            self.agent.stdin.flush()
            threading.Thread(target=self._agent_loop, name="bt-agent", daemon=True).start()
        except OSError as exc:
            log.warning("Bluetooth agent failed: %s", exc)

    def _agent_loop(self) -> None:
        proc = self.agent
        if proc is None or proc.stdout is None or proc.stdin is None:
            return
        pending_mac = ""
        try:
            for line in proc.stdout:
                text = line.strip()
                low = text.lower()
                found = _MAC.search(text)
                if found:
                    pending_mac = found.group(0)
                authorize = "authorize service" in low or "authorize" in low and "yes/no" in low
                confirm = "confirm passkey" in low or "accept pairing" in low
                if authorize or confirm or low.endswith("(yes/no):") or "[agent]" in low and "yes/no" in low:
                    proc.stdin.write("yes\n")
                    proc.stdin.flush()
                    log.info("Bluetooth agent answered yes: %s", text)
                if pending_mac and ("paired: yes" in low or "pairing successful" in low
                                    or "authorize service" in low):
                    _run(["bluetoothctl", "trust", pending_mac])
                    self._remember(pending_mac)
        except Exception as exc:
            log.info("Bluetooth agent stopped: %s", exc)

    def _remember(self, mac: str) -> None:
        try:
            with open(os.path.join(self.state_dir, "bt-last.txt"), "w", encoding="utf-8") as fh:
                fh.write(mac + "\n")
        except OSError:
            pass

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
                _run(["bluetoothctl", "trust", parts[1]])
                self._remember(parts[1])
                return
        try:
            mac = open(path, encoding="utf-8").read().strip()
        except OSError:
            return
        if mac:
            _run(["bluetoothctl", "connect", mac], timeout=12)
