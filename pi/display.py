"""E-paper backends for the now-playing display.

Wraps the official Waveshare drivers (waveshare_epd) behind one small
interface and adds a simulated panel that writes PNG files, used for
previews and tests on a PC.
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Dict, Optional

from PIL import Image

log = logging.getLogger("now_playing.display")

# driver name -> (palette, supports partial refresh)
DRIVERS: Dict[str, Dict[str, object]] = {
    "epd2in13":     {"palette": "mono", "partial": "lut"},
    "epd2in13_V2":  {"palette": "mono", "partial": "v2"},
    "epd2in13_V3":  {"palette": "mono", "partial": "base"},
    "epd2in13_V4":  {"palette": "mono", "partial": "base"},
    "epd2in13b_V3": {"palette": "bwr", "partial": None},
    "epd2in13b_V4": {"palette": "bwr", "partial": None},
    "epd2in13bc":   {"palette": "bwr", "partial": None},
    "epd2in13d":    {"palette": "mono", "partial": None},
    "epd2in13g":    {"palette": "bwry", "partial": None},
    # Simulation (no hardware): writes the image to a PNG file.
    "sim":          {"palette": "mono", "partial": "base"},
}

ALIASES = {
    "v1": "epd2in13", "1": "epd2in13", "epd2in13_v1": "epd2in13",
    "v2": "epd2in13_V2", "2": "epd2in13_V2", "epd2in13_v2": "epd2in13_V2",
    "v3": "epd2in13_V3", "3": "epd2in13_V3", "epd2in13_v3": "epd2in13_V3",
    "v4": "epd2in13_V4", "4": "epd2in13_V4", "epd2in13_v4": "epd2in13_V4",
    "b": "epd2in13bc", "c": "epd2in13bc", "bc": "epd2in13bc", "epd2in13b": "epd2in13bc",
    "b_v3": "epd2in13b_V3", "bv3": "epd2in13b_V3", "epd2in13b_v3": "epd2in13b_V3",
    "b_v4": "epd2in13b_V4", "bv4": "epd2in13b_V4", "epd2in13b_v4": "epd2in13b_V4",
    "d": "epd2in13d",
    "g": "epd2in13g",
}

DEFAULT_DRIVER = "epd2in13_V4"


def resolve_driver(name: Optional[str]) -> str:
    if not name:
        return DEFAULT_DRIVER
    n = name.strip()
    if n in DRIVERS:
        return n
    key = n.lower().replace("-", "_").replace(" ", "_")
    if key in ALIASES:
        return ALIASES[key]
    for d in DRIVERS:
        if d.lower() == key:
            return d
    raise ValueError("unknown display driver %r; choose one of: %s" % (name, ", ".join(DRIVERS)))


def palette_for(driver: str) -> str:
    return str(DRIVERS[resolve_driver(driver)]["palette"])


class SimulatedEPD:
    """Pretends to be a panel; saves every refresh as a PNG."""

    def __init__(self, width=122, height=250, out_dir="/tmp/pi-now-playing-sim", palette="mono"):
        self.width = width
        self.height = height
        self.out_dir = out_dir
        self.palette = palette
        self.count = 0
        self.refreshes = []  # list of "full" / "partial"
        os.makedirs(out_dir, exist_ok=True)
        self.last_image: Optional[Image.Image] = None

    def _save(self, image: Image.Image, kind: str) -> None:
        self.count += 1
        self.refreshes.append(kind)
        self.last_image = image.copy()
        image.save(os.path.join(self.out_dir, "latest.png"))
        image.save(os.path.join(self.out_dir, "refresh_%04d_%s.png" % (self.count, kind)))

    def show(self, image: Image.Image, full: bool) -> None:
        self._save(image, "full" if full else "partial")

    def sleep(self) -> None:
        pass


class WavesharePanel:
    """A real Waveshare 2.13 inch panel."""

    def __init__(self, driver: str, lib_path: Optional[str] = None):
        self.driver = resolve_driver(driver)
        if lib_path and lib_path not in sys.path:
            sys.path.insert(0, lib_path)
        import importlib
        self.mod = importlib.import_module("waveshare_epd." + self.driver)
        self.epd = self.mod.EPD()
        self.palette = str(DRIVERS[self.driver]["palette"])
        self.partial_kind = DRIVERS[self.driver]["partial"]
        self.awake = False
        self.base_set = False
        self.partials_since_full = 0

    @property
    def size(self):
        # landscape
        return (self.epd.height, self.epd.width)

    def _wake_full(self) -> None:
        if self.driver == "epd2in13_V2":
            self.epd.init(self.epd.FULL_UPDATE)
        elif self.driver == "epd2in13":
            self.epd.init(self.epd.lut_full_update)
        else:
            self.epd.init()
        self.awake = True
        self.base_set = False

    def _split_bwr(self, image: Image.Image):
        rgb = image.convert("RGB")
        w, h = rgb.size
        black = Image.new("1", (w, h), 255)
        red = Image.new("1", (w, h), 255)
        bp = black.load()
        rp = red.load()
        px = rgb.load()
        for y in range(h):
            for x in range(w):
                c = px[x, y]
                if c[0] < 128 and c[1] < 128:
                    bp[x, y] = 0
                elif c[0] > 128 and c[1] < 128:
                    # red pixel: 0 in the red plane, white in the black plane
                    rp[x, y] = 0
        return black, red

    def show(self, image: Image.Image, full: bool) -> str:
        """Show a landscape RGB image. Returns the refresh kind actually used."""
        if self.driver == "epd2in13g":
            if not self.awake:
                self.epd.init()
                self.awake = True
            self.epd.display(self.epd.getbuffer(image.convert("RGB")))
            return "full"

        if self.palette == "bwr":
            if not self.awake:
                self.epd.init()
                self.awake = True
            black, red = self._split_bwr(image)
            self.epd.display(self.epd.getbuffer(black), self.epd.getbuffer(red))
            return "full"

        mono = image.convert("1")
        use_partial = (not full) and self.partial_kind is not None and self.base_set and self.awake
        if not use_partial:
            self._wake_full()
            buf = self.epd.getbuffer(mono)
            if self.partial_kind in ("v2", "base"):
                # Full refresh that also stores the base image for later partial updates.
                self.epd.displayPartBaseImage(buf)
                self.base_set = True
            else:
                self.epd.display(buf)
                if self.partial_kind == "lut":
                    self.base_set = True
            self.partials_since_full = 0
            return "full"

        buf = self.epd.getbuffer(mono)
        if self.partial_kind == "v2":
            self.epd.init(self.epd.PART_UPDATE)
            self.epd.displayPartial(buf)
        elif self.partial_kind == "base":
            self.epd.displayPartial(buf)
        elif self.partial_kind == "lut":
            self.epd.init(self.epd.lut_partial_update)
            self.epd.display(buf)
        self.partials_since_full += 1
        return "partial"

    def sleep(self) -> None:
        if self.awake:
            try:
                self.epd.sleep()
            except Exception as exc:
                log.warning("panel sleep failed: %s", exc)
            self.awake = False
            self.base_set = False


class Panel:
    """Common wrapper used by the app."""

    def __init__(self, driver: str, lib_path: Optional[str] = None, sim_dir: Optional[str] = None,
                 sim_size=(250, 122), rotate: int = 0, full_every: int = 10):
        self.name = resolve_driver(driver)
        self.rotate = 180 if int(rotate) == 180 else 0
        self.full_every = max(1, int(full_every))
        self.partials = 0
        self.partial_weight = 0.0
        self.asleep = True
        if self.name == "sim":
            self.impl = SimulatedEPD(out_dir=sim_dir or "/tmp/pi-now-playing-sim")
            self.size = tuple(sim_size)
            self.palette = "mono"
            self.supports_partial = True
        else:
            self.impl = WavesharePanel(self.name, lib_path)
            self.size = self.impl.size
            self.palette = self.impl.palette
            self.supports_partial = DRIVERS[self.name]["partial"] is not None

    def show(self, image: Image.Image, force_full: bool = False, bar_only: bool = False,
             allow_count_full: bool = True) -> str:
        if self.rotate:
            image = image.rotate(180)
        # During a song, count-based full refreshes are disabled. Bar ticks
        # must not flash the panel. Other screens still use the count limit.
        weight = 0.1 if bar_only else 1.0
        full = (force_full or self.asleep or not self.supports_partial
                or (allow_count_full and self.partial_weight >= self.full_every))
        if self.name == "sim":
            kind = "full" if full else "partial"
            self.impl.show(image, full)
        else:
            # V4 displayPartial stays in partial mode; it does not call init().
            kind = self.impl.show(image, full)
        if kind == "full":
            self.partials = 0
            self.partial_weight = 0.0
        else:
            self.partials += 1
            self.partial_weight += weight
        self.asleep = False
        return kind

    def sleep(self) -> None:
        if not self.asleep:
            self.impl.sleep()
            self.asleep = True
