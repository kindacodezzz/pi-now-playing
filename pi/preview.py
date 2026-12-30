"""Preview image generation, using the same renderer as the panel."""
from __future__ import annotations

import base64
import io
import os
from typing import List

from PIL import Image, ImageDraw

from protocol import ScreenState
from renderer import render


def sample_cover(size: int = 122) -> Image.Image:
    """A synthetic album cover used only for previews."""
    img = Image.new("RGB", (size, size), (36, 58, 140))
    d = ImageDraw.Draw(img)
    for i in range(-size, size * 2, 9):
        d.line([(i, size), (i + size, 0)], fill=(238, 196, 64), width=3)
    d.ellipse([size * 0.22, size * 0.18, size * 0.80, size * 0.76], fill=(214, 62, 54))
    d.ellipse([size * 0.40, size * 0.36, size * 0.62, size * 0.58], fill=(24, 24, 28))
    d.rectangle([0, int(size * 0.84), size, size], fill=(242, 238, 226))
    d.rectangle([int(size * 0.08), int(size * 0.89), int(size * 0.62), int(size * 0.93)], fill=(40, 40, 48))
    return img


def cover_png_b64(img: Image.Image) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def make_previews(out: str, scale: int = 3) -> List[str]:
    """Write preview PNGs. out is the path of the combined preview."""
    base, ext = os.path.splitext(out)
    ext = ext or ".png"
    cover = sample_cover()
    song = dict(mode="playing", title="Midnight City", artist="M83", artwork=cover,
                position=42, duration=215, layout="side", show_progress=True)
    with_art = render(ScreenState(**song))
    no_art = render(ScreenState("playing", "Midnight City", "M83", position=42, duration=215,
                                layout="side", show_progress=True))
    long_art = render(ScreenState(
        "playing",
        "The Extremely Long Title of a Song That Keeps Going On and On Forever (Official Video)",
        "Some Artist With A Very Long Name Indeed", artwork=cover,
        position=42, duration=215, layout="side", show_progress=True))
    unicode_art = render(ScreenState("playing", "\u591c\u306b\u99c6\u3051\u308b \u2013 Caf\u00e9 del Mar",
                                     "YOASOBI / Beyonc\u00e9", artwork=cover,
                                     position=42, duration=215, layout="side", show_progress=True))
    bottom = render(ScreenState("playing", "Midnight City", "M83", artwork=cover,
                                position=42, duration=215, layout="bottom", show_progress=True))
    no_bar = render(ScreenState("playing", "Midnight City", "M83", artwork=cover,
                                position=42, duration=215, layout="off", show_progress=False))
    unknown = render(ScreenState("playing", "Midnight City", "M83", artwork=cover,
                                 position=42, duration=None, layout="side", show_progress=False))
    clock_split = render(ScreenState(mode="clock", clock_hhmm="9:41", clock_ampm="PM",
                                     clock_day="Tuesday", clock_date="Dec 29",
                                     clock_style="split", clock_show_date=True))
    clock_big = render(ScreenState(mode="clock", clock_hhmm="9:41", clock_ampm="PM",
                                   clock_day="Tuesday", clock_date="December 29",
                                   clock_long_date="Tuesday, December 29",
                                   clock_style="big", clock_show_date=True))
    clock_24 = render(ScreenState(mode="clock", clock_hhmm="21:41", clock_ampm="",
                                  clock_day="Tuesday", clock_date="Dec 29",
                                  clock_style="split", clock_show_date=True))
    clock_unsynced = render(ScreenState(mode="clock", clock_hhmm="--:--", clock_ampm="",
                                        clock_day="----", clock_date="-- --",
                                        clock_style="split", clock_show_date=True))
    waiting = render(ScreenState("waiting"))
    idle = render(ScreenState("idle"))
    bwr = render(ScreenState("playing", "Midnight City", "M83", artwork=cover,
                             position=42, duration=215, layout="side", show_progress=True), palette="bwr")

    paths = []
    p_with = base + "_with_artwork" + ext
    p_without = base + "_no_artwork" + ext
    with_art.resize((250 * scale, 122 * scale), Image.NEAREST).save(p_with)
    no_art.resize((250 * scale, 122 * scale), Image.NEAREST).save(p_without)
    paths += [p_with, p_without]

    tiles = [
        ("With album cover", with_art),
        ("No artwork (placeholder)", no_art),
        ("Long title and artist", long_art),
        ("Unicode title and artist", unicode_art),
        ("Waiting for the PC", waiting),
        ("Stopped / nothing playing", idle),
        ("Full-width bottom bar", bottom),
        ("Original layout, no bar", no_bar),
        ("Unknown duration, bar hidden", unknown),
        ("Clock: time and date", clock_split),
        ("Clock: big centered time", clock_big),
        ("Clock: 24-hour", clock_24),
        ("Clock: time not trusted", clock_unsynced),
    ]
    tw, th = 250 * scale, 122 * scale
    pad, label_h = 12, 18
    cols = 2
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw + (cols + 1) * pad, rows * (th + label_h) + (rows + 1) * pad), (70, 70, 70))
    for i, (label, im) in enumerate(tiles):
        x = pad + (i % cols) * (tw + pad)
        y = pad + (i // cols) * (th + label_h + pad)
        sheet.paste(im.resize((tw, th), Image.NEAREST), (x, y))
        ImageDraw.Draw(sheet).text((x, y + th + 3), label, fill=(255, 255, 255))
    sheet.save(base + ext)
    paths.append(base + ext)
    bwr.resize((250 * scale, 122 * scale), Image.NEAREST).save(base + "_tricolor" + ext)
    paths.append(base + "_tricolor" + ext)
    return paths
