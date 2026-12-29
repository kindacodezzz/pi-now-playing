"""Fake serial ports and a fake Pi for handshake/link tests."""
import json

HELLO_REPLY = b'{"type":"hello","device":"pi-now-playing","v":1}\n'


class FakeClock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class FakeSerial:
    """Behaves like a pyserial port. reply_fn(written_bytes) -> bytes to queue."""

    def __init__(self, device, reply_fn=None, clock=None, fail_writes=False):
        self.device = device
        self.reply_fn = reply_fn
        self.clock = clock
        self.rx = bytearray()
        self.written = bytearray()
        self.dtr = None
        self.is_open = True
        self.closed = False
        self.fail_writes = fail_writes
        self.unplugged = False

    def reset_input_buffer(self):
        self.rx.clear()

    def write(self, data):
        if self.unplugged or self.fail_writes:
            raise OSError("device disconnected")
        self.written += data
        if self.reply_fn:
            self.rx += self.reply_fn(bytes(data)) or b""
        return len(data)

    def flush(self):
        pass

    def read(self, n=1):
        if self.unplugged:
            raise OSError("device disconnected")
        if self.rx:
            out = bytes(self.rx[:n])
            del self.rx[:n]
            return out
        if self.clock is not None:
            self.clock.t += 0.1  # simulate waiting for the read timeout
        return b""

    @property
    def in_waiting(self):
        if self.unplugged:
            raise OSError("device disconnected")
        return len(self.rx)

    def close(self):
        self.closed = True
        self.is_open = False

    def lines(self):
        return [json.loads(l) for l in bytes(self.written).split(b"\n") if l.strip()]


def pi_reply(data):
    if b'{"type":"hello"}' in data:
        return HELLO_REPLY
    return b""


def not_pi_reply(data):
    return b"OK\r\n"
