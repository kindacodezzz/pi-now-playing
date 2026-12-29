import asyncio
import io
import os
import sys
import types
import unittest

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def png(color=(1, 2, 3)):
    b = io.BytesIO()
    Image.new("RGB", (50, 50), color).save(b, format="PNG")
    return b.getvalue()


class FakeBuffer:
    """Mimics a WinRT IBuffer: buffer protocol plus length."""
    def __init__(self, data, capacity=None):
        self.data = bytes(data)
        self.length = len(self.data)
        self._cap = capacity or len(self.data)

    def __bytes__(self):
        return self.data + b"\x00" * (self._cap - len(self.data))


class FakeStream:
    def __init__(self, data, size=None, fail=False):
        self.data = data
        self.size = len(data) if size is None else size
        self.pos = 0
        self.fail = fail
        self.closed = False

    def seek(self, p):
        self.pos = p

    def read_async(self, buf, count, options):
        if self.fail:
            raise OSError("read failed")
        part = self.data[self.pos:self.pos + count]
        self.pos += len(part)
        buf[:len(part)] = part

        async def done():
            return FakeBuffer(part, capacity=len(buf))
        return done()

    def close(self):
        self.closed = True


class FakeRef:
    def __init__(self, streams):
        self.streams = list(streams)

    def open_read_async(self):
        s = self.streams.pop(0)

        async def done():
            return s
        return done()


class FakeDataReader:
    def __init__(self, stream):
        self.s = stream
        self.loaded = b""

    def load_async(self, count):
        self.loaded = self.s.data[self.s.pos:self.s.pos + count]
        self.s.pos += len(self.loaded)

        async def done():
            return len(self.loaded)
        return done()

    def read_bytes(self, out):
        out[:] = self.loaded

    def close(self):
        pass


def install_fake_winrt():
    streams = types.ModuleType("winrt.windows.storage.streams")

    class InputStreamOptions:
        NONE = 0
        PARTIAL = 1

    streams.InputStreamOptions = InputStreamOptions
    streams.DataReader = FakeDataReader
    for name in ("winrt", "winrt.windows", "winrt.windows.storage"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["winrt.windows.storage.streams"] = streams


class ThumbnailReadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        install_fake_winrt()
        from pinowplaying import winmedia
        cls.wm = winmedia

    def read(self, ref):
        return asyncio.run(self.wm.read_thumbnail(types.SimpleNamespace(thumbnail=ref)))

    def test_buffer_trim(self):
        self.assertEqual(self.wm.buffer_to_bytes(FakeBuffer(b"abc", capacity=8)), b"abc")

    def test_primary_read(self):
        data = png()
        self.assertEqual(self.read(FakeRef([FakeStream(data)])), data)

    def test_primary_size_zero(self):
        data = png() * 1
        big = data + b"" 
        self.assertEqual(self.read(FakeRef([FakeStream(big, size=0)])), big)

    def test_fallback_to_datareader(self):
        data = png()
        ref = FakeRef([FakeStream(data, fail=True), FakeStream(data)])
        self.assertEqual(self.read(ref), data)

    def test_both_fail_raises(self):
        ref = FakeRef([FakeStream(b"", fail=True), FakeStream(b"", fail=True)])
        with self.assertRaises(Exception):
            self.read(ref)

    def test_no_thumbnail(self):
        self.assertIsNone(asyncio.run(self.wm.read_thumbnail(types.SimpleNamespace(thumbnail=None))))


if __name__ == "__main__":
    unittest.main()
