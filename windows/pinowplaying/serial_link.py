"""Find the Pi's COM port via the hello handshake and keep the link alive.

The serial module (pyserial) is imported lazily so the logic can be tested with
fake ports on any OS.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from .protocol import BAUD_RATE, encode_hello, is_hello_reply, parse_line

log = logging.getLogger("pinowplaying.serial")

# USB vendor IDs commonly used by Linux USB serial gadgets / Raspberry Pi.
GADGET_VIDS = {
    0x0525: "Linux USB gadget (NetChip)",
    0x1D6B: "Linux USB gadget (Linux Foundation)",
    0x2E8A: "Raspberry Pi",
}

HANDSHAKE_TIMEOUT = 2.5   # seconds to wait for the Pi's hello reply
MAX_LINE = 4096


@dataclass(frozen=True)
class PortInfo:
    device: str
    vid: Optional[int] = None
    pid: Optional[int] = None
    description: str = ""
    hwid: str = ""
    manufacturer: str = ""

    @classmethod
    def from_pyserial(cls, p) -> "PortInfo":
        return cls(
            device=p.device,
            vid=getattr(p, "vid", None),
            pid=getattr(p, "pid", None),
            description=getattr(p, "description", "") or "",
            hwid=getattr(p, "hwid", "") or "",
            manufacturer=getattr(p, "manufacturer", "") or "",
        )


def is_bluetooth(p: PortInfo) -> bool:
    text = " ".join([p.device, p.description, p.hwid, p.manufacturer]).lower()
    return "bthenum" in text or "bluetooth" in text or text.startswith("bth")


def is_gadget(p: PortInfo) -> bool:
    return p.vid in GADGET_VIDS


def rank_ports(ports: Iterable[PortInfo]) -> list[PortInfo]:
    """Candidate ports in probe order: gadget VIDs first, then other USB serial
    ports, then the rest. Bluetooth serial ports are never probed."""
    gadgets, usb, other = [], [], []
    for p in ports:
        if is_bluetooth(p):
            continue
        if is_gadget(p):
            gadgets.append(p)
        elif p.vid is not None or "usb" in (p.hwid or "").lower():
            usb.append(p)
        else:
            other.append(p)
    return gadgets + usb + other


def list_ports() -> list[PortInfo]:
    from serial.tools import list_ports as lp  # pyserial

    return [PortInfo.from_pyserial(p) for p in lp.comports()]


def open_serial(device: str):
    import serial  # pyserial

    ser = serial.Serial()
    ser.port = device
    ser.baudrate = BAUD_RATE
    ser.timeout = 0.2
    ser.write_timeout = 2.0
    ser.dsrdtr = False
    ser.rtscts = False
    ser.dtr = True  # asserted when the port is opened
    ser.open()
    try:
        ser.dtr = True  # make sure the gadget sees the host connection
    except Exception:  # pragma: no cover - driver specific
        pass
    return ser


def _read_line(ser, deadline: float, clock: Callable[[], float]) -> Optional[bytes]:
    """Read one newline-terminated line before deadline, else None."""
    buf = bytearray()
    while clock() < deadline:
        chunk = ser.read(1)
        if not chunk:
            time.sleep(0.01)
            continue
        if chunk == b"\n":
            return bytes(buf)
        buf += chunk
        if len(buf) > MAX_LINE:
            buf.clear()
    return None


def handshake(ser, timeout: float = HANDSHAKE_TIMEOUT, clock=time.monotonic) -> bool:
    """Send hello and wait for the Pi's hello reply."""
    try:
        try:
            ser.reset_input_buffer()
        except Exception:
            pass
        ser.write(encode_hello())
        try:
            ser.flush()
        except Exception:
            pass
        deadline = clock() + timeout
        while clock() < deadline:
            line = _read_line(ser, deadline, clock)
            if line is None:
                break
            if is_hello_reply(parse_line(line)):
                return True
    except Exception as exc:
        log.debug("Handshake error: %s", exc)
        return False
    return False


class PiLink:
    """A connection to the Pi with automatic detection and reconnection."""

    def __init__(
        self,
        port_lister: Callable[[], list[PortInfo]] = list_ports,
        opener: Callable[[str], object] = open_serial,
        handshake_timeout: float = HANDSHAKE_TIMEOUT,
        retry_interval: float = 3.0,
        clock: Callable[[], float] = time.monotonic,
        preferred_port: Optional[str] = None,
    ):
        self.port_lister = port_lister
        self.opener = opener
        self.handshake_timeout = handshake_timeout
        self.retry_interval = retry_interval
        self.clock = clock
        self.preferred_port = preferred_port
        self.ser = None
        self.port: Optional[str] = None
        self.last_port: Optional[str] = None
        self._next_attempt = 0.0
        self._rx = bytearray()
        self.just_connected = False

    @property
    def connected(self) -> bool:
        return self.ser is not None

    def _ordered_candidates(self) -> list[PortInfo]:
        ports = rank_ports(self.port_lister())
        if self.preferred_port:
            pref = [p for p in ports if p.device.lower() == self.preferred_port.lower()]
            ports = pref + [p for p in ports if p not in pref]
        elif self.last_port:
            ports.sort(key=lambda p: 0 if p.device == self.last_port and is_gadget(p) else 1)
        return ports

    def ensure_connected(self) -> bool:
        """Try to connect if not connected. Returns True if newly connected."""
        self.just_connected = False
        if self.connected:
            return False
        now = self.clock()
        if now < self._next_attempt:
            return False
        self._next_attempt = now + self.retry_interval
        try:
            candidates = self._ordered_candidates()
        except Exception as exc:
            log.warning("Could not list serial ports: %s", exc)
            return False
        for p in candidates:
            ser = None
            try:
                ser = self.opener(p.device)
            except Exception as exc:
                log.debug("Cannot open %s: %s", p.device, exc)
                continue
            ok = handshake(ser, self.handshake_timeout, self.clock)
            if ok:
                self.ser = ser
                self.port = p.device
                self.last_port = p.device
                self._rx.clear()
                self.just_connected = True
                log.info("Connected to Pi on %s (%s)", p.device, p.description)
                return True
            try:
                ser.close()
            except Exception:
                pass
        return False

    def disconnect(self, reason: str = "") -> None:
        if self.ser is not None:
            log.info("Disconnected from Pi on %s%s", self.port, f" ({reason})" if reason else "")
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.port = None
        self._rx.clear()

    def send(self, data: bytes) -> bool:
        if not self.connected:
            return False
        try:
            self.ser.write(data)
            return True
        except Exception as exc:
            self.disconnect(f"write failed: {exc}")
            self._next_attempt = 0.0
            return False

    def poll(self) -> list:
        """Detect unplug and return any complete JSON lines from the Pi."""
        messages = []
        if not self.connected:
            return messages
        try:
            waiting = getattr(self.ser, "in_waiting", 0) or 0
            if waiting:
                self._rx.extend(self.ser.read(min(waiting, MAX_LINE)))
            while b"\n" in self._rx:
                line, _, rest = self._rx.partition(b"\n")
                self._rx = bytearray(rest)
                obj = parse_line(line)
                if obj:
                    messages.append(obj)
            if len(self._rx) > MAX_LINE:
                self._rx.clear()
            # On Windows a removed USB CDC device makes reads fail; some drivers
            # only report it on the next write, which the heartbeat covers.
        except Exception as exc:
            self.disconnect(f"read failed: {exc}")
            self._next_attempt = 0.0
        return messages
