"""Layout renderer for the 2.13 inch e-paper now-playing display.

Draws a landscape image: the album cover on the left, title and artist on
the right.  The same function is used on the Pi and to produce the preview
PNGs, so the previews match what the panel shows.

The returned image is mode "RGB" and only contains colours from the chosen
palette: black/white for monochrome panels, plus red (B/C panels) or red
and yellow (G panels) inside the cover.
"""
from __future__ import annotations

import os
from typing import List, Optional, Sequence, Tuple

from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from protocol import ScreenState
from progress import format_elapsed, format_left, show_progress, usable_duration

BLACK = 0
WHITE = 255

PALETTES = {
    "mono": [(0, 0, 0), (255, 255, 255)],
    "bwr": [(0, 0, 0), (255, 255, 255), (255, 0, 0)],
    "bwry": [(0, 0, 0), (255, 255, 255), (255, 0, 0), (255, 255, 0)],
}

FONT_CANDIDATES_REGULAR = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
]
FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
]
# Fallback fonts for characters the main font lacks (CJK, etc.).
FONT_CANDIDATES_FALLBACK = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
]
FONT_CANDIDATES_FALLBACK_BOLD = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
]


def _first_existing(paths: Sequence[str]) -> Optional[str]:
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


class FontSet:
    """A primary font plus an optional fallback font, drawn per character."""

    def __init__(self, size: int, bold: bool = False, regular_path: Optional[str] = None,
                 bold_path: Optional[str] = None, fallback_path: Optional[str] = None):
        primary = (bold_path or _first_existing(FONT_CANDIDATES_BOLD)) if bold else None
        if primary is None:
            primary = regular_path or _first_existing(FONT_CANDIDATES_REGULAR)
        if primary:
            self.primary = ImageFont.truetype(primary, size)
        else:
            self.primary = ImageFont.load_default()
        fb = fallback_path
        if fb is None:
            fb = _first_existing(FONT_CANDIDATES_FALLBACK_BOLD if bold else FONT_CANDIDATES_FALLBACK)
            if fb is None:
                fb = _first_existing(FONT_CANDIDATES_FALLBACK)
        self.fallback = None
        if fb:
            try:
                self.fallback = ImageFont.truetype(fb, size)
            except OSError:
                self.fallback = None
        self.size = size
        self._missing_primary = self._signature(self.primary, "\uFFFF")
        self._cache = {}

    @staticmethod
    def _signature(font, ch: str):
        try:
            mask = font.getmask(ch)
            return (mask.size, bytes(mask))
        except Exception:
            return None

    def _use_fallback(self, ch: str) -> bool:
        if self.fallback is None or ch.isspace():
            return False
        cached = self._cache.get(ch)
        if cached is None:
            sig = self._signature(self.primary, ch)
            cached = sig is None or sig == self._missing_primary
            if cached:
                # Only fall back if the fallback actually has the glyph.
                fsig = self._signature(self.fallback, ch)
                cached = fsig is not None and fsig != self._signature(self.fallback, "\uFFFF")
            self._cache[ch] = cached
        return cached

    def _runs(self, text: str) -> List[Tuple[object, str]]:
        runs: List[Tuple[object, str]] = []
        for ch in text:
            font = self.fallback if self._use_fallback(ch) else self.primary
            if runs and runs[-1][0] is font:
                runs[-1] = (font, runs[-1][1] + ch)
            else:
                runs.append((font, ch))
        return runs

    def width(self, text: str) -> float:
        return sum(font.getlength(run) for font, run in self._runs(text))

    def draw(self, draw: ImageDraw.ImageDraw, xy: Tuple[float, float], text: str, fill=BLACK) -> None:
        x, y = xy
        for font, run in self._runs(text):
            draw.text((x, y), run, font=font, fill=fill)
            x += font.getlength(run)

    def line_height(self) -> int:
        ascent, descent = self.primary.getmetrics()
        return ascent + descent


def _ellipsize(font: FontSet, text: str, max_w: float) -> str:
    if font.width(text) <= max_w:
        return text
    ell = "\u2026"
    t = text
    while t and font.width(t.rstrip() + ell) > max_w:
        t = t[:-1]
    return t.rstrip() + ell


def wrap_text(font: FontSet, text: str, max_w: float, max_lines: int) -> List[str]:
    """Greedy word wrap; over-long words are broken; overflow ends with an ellipsis."""
    text = text.strip()
    if not text:
        return []
    words = text.split(" ")
    lines: List[str] = []
    cur = ""
    i = 0
    while i < len(words):
        word = words[i]
        cand = word if not cur else cur + " " + word
        if font.width(cand) <= max_w:
            cur = cand
            i += 1
            continue
        if cur:
            lines.append(cur)
            cur = ""
            if len(lines) == max_lines:
                break
            continue
        # Single word longer than the line: break it by character.
        piece = ""
        for ch in word:
            if font.width(piece + ch) <= max_w:
                piece += ch
            else:
                break
        if not piece:
            piece = word[0]
        lines.append(piece)
        words[i] = word[len(piece):]
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
        i = len(words)
    consumed_all = i >= len(words) and not cur or (i >= len(words))
    if len(lines) >= max_lines and not consumed_all:
        # Rebuild the remainder for the ellipsis.
        rest = " ".join([lines[-1]] + words[i:]).strip()
        lines[-1] = _ellipsize(font, rest if font.width(rest) > max_w else rest + "\u2026", max_w) \
            if font.width(rest) > max_w else rest
        if not lines[-1].endswith("\u2026"):
            lines[-1] = _ellipsize(font, lines[-1] + " \u2026", max_w)
    # Make sure every line fits (e.g. after adding ellipsis).
    return [_ellipsize(font, ln, max_w) for ln in lines[:max_lines]]


# ---------------------------------------------------------------- cover

def _square(im: Image.Image) -> Image.Image:
    im = im.convert("RGB")
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    return im.crop((left, top, left + side, top + side))


def dither_cover(im: Image.Image, size: int, palette: str = "mono") -> Image.Image:
    """Resize the cover to size x size and dither it for the panel palette."""
    im = _square(im).resize((size, size), Image.LANCZOS)
    if palette == "mono" or palette not in PALETTES:
        g = ImageOps.grayscale(im)
        g = ImageOps.autocontrast(g, cutoff=1)
        g = ImageEnhance.Contrast(g).enhance(1.1)
        return g.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("RGB")
    colours = PALETTES[palette]
    pal = Image.new("P", (1, 1))
    flat: List[int] = []
    for c in colours:
        flat.extend(c)
    flat.extend(list(colours[-1]) * (256 - len(colours)))
    pal.putpalette(flat)
    im = ImageEnhance.Color(im).enhance(1.25)
    im = ImageOps.autocontrast(im, cutoff=1)
    q = im.quantize(palette=pal, dither=Image.Dither.FLOYDSTEINBERG)
    return q.convert("RGB")


def _placeholder_cover(d: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """Outlined square with a music note, used when there is no artwork."""
    d.rectangle([x, y, x + size - 1, y + size - 1], outline=BLACK, width=1)
    # music note: two heads, stems and a beam
    s = size / 100.0
    cx = x + size / 2
    cy = y + size / 2
    head_w, head_h = 16 * s, 11 * s
    stem_h = 40 * s
    lx = cx - 20 * s
    rx = cx + 16 * s
    base = cy + 18 * s
    d.ellipse([lx - head_w, base - head_h, lx + head_w * 0.4, base + head_h], fill=BLACK)
    d.ellipse([rx - head_w, base - head_h - 4 * s, rx + head_w * 0.4, base + head_h - 4 * s], fill=BLACK)
    sw = max(2, int(round(3 * s)))
    d.rectangle([lx + head_w * 0.4 - sw, base - stem_h, lx + head_w * 0.4, base], fill=BLACK)
    d.rectangle([rx + head_w * 0.4 - sw, base - stem_h - 4 * s, rx + head_w * 0.4, base - 4 * s], fill=BLACK)
    d.polygon([
        (lx + head_w * 0.4 - sw, base - stem_h),
        (rx + head_w * 0.4, base - stem_h - 4 * s),
        (rx + head_w * 0.4, base - stem_h - 4 * s + 7 * s),
        (lx + head_w * 0.4 - sw, base - stem_h + 7 * s),
    ], fill=BLACK)


# ---------------------------------------------------------------- layout

def _fit_text(text: str, max_w: float, max_h: int, sizes: Sequence[int], max_lines: int,
              bold: bool) -> Tuple[FontSet, List[str]]:
    """Pick the largest font size whose wrapped text fits in max_lines and max_h."""
    chosen = None
    for size in sizes:
        font = FontSet(size, bold=bold)
        lines = wrap_text(font, text, max_w, max_lines)
        truncated = bool(lines) and lines[-1].endswith("\u2026") and not text.endswith("\u2026")
        fits_h = len(lines) * font.line_height() <= max_h
        chosen = (font, lines)
        if not truncated and fits_h:
            return chosen
    return chosen  # smallest size, possibly truncated


def _draw_block(img: Image.Image, title: str, artist: str, x: int, y0: int, w: int, h: int,
                title_sizes: Sequence[int], artist_sizes: Sequence[int], center: bool) -> None:
    d = ImageDraw.Draw(img)
    title = title or "Unknown title"
    gap = 4
    artist_font = FontSet(artist_sizes[0])
    artist_h = artist_font.line_height() if artist else 0
    title_max_h = h - (artist_h + gap if artist else 0)
    tfont, tlines = _fit_text(title, w, title_max_h, title_sizes, 3, bold=True)
    # If the title still does not fit vertically, drop lines.
    while len(tlines) > 1 and len(tlines) * tfont.line_height() > title_max_h:
        tlines = wrap_text(tfont, title, w, len(tlines) - 1)
    alines: List[str] = []
    if artist:
        for size in artist_sizes:
            artist_font = FontSet(size)
            alines = wrap_text(artist_font, artist, w, 2)
            if not (alines and alines[-1].endswith("\u2026") and not artist.endswith("\u2026")):
                break
    t_lh = tfont.line_height()
    a_lh = artist_font.line_height()
    block_h = len(tlines) * t_lh + ((gap + len(alines) * a_lh) if alines else 0)
    y = y0 + max(0, (h - block_h) // 2)

    def put(font: FontSet, line: str, yy: float) -> None:
        xx = x + (w - font.width(line)) / 2 if center else x
        font.draw(d, (xx, yy), line)

    for ln in tlines:
        put(tfont, ln, y)
        y += t_lh
    if alines:
        y += gap
        for ln in alines:
            put(artist_font, ln, y)
            y += a_lh


def _usb_icon(d: ImageDraw.ImageDraw, cx: int, cy: int, s: int) -> None:
    top = cy - s // 2
    bot = cy + s // 2
    d.line([(cx, top + 2), (cx, bot)], fill=BLACK, width=2)
    d.polygon([(cx, top - 2), (cx - 4, top + 4), (cx + 4, top + 4)], fill=BLACK)
    d.line([(cx, cy + 4), (cx - s // 3, cy - 1), (cx - s // 3, cy - s // 4)], fill=BLACK, width=2)
    r = 3
    d.ellipse([cx - s // 3 - r, cy - s // 4 - 2 * r, cx - s // 3 + r, cy - s // 4], fill=BLACK)
    d.line([(cx, cy), (cx + s // 3, cy - 5), (cx + s // 3, cy - s // 4)], fill=BLACK, width=2)
    d.rectangle([cx + s // 3 - 3, cy - s // 4 - 6, cx + s // 3 + 3, cy - s // 4], fill=BLACK)
    d.ellipse([cx - 3, bot - 3, cx + 3, bot + 3], fill=BLACK)


def _message(img: Image.Image, title: str, sub: str) -> None:
    d = ImageDraw.Draw(img)
    w, h = img.size
    scale = h / 122.0
    f_big = FontSet(max(12, round(20 * scale)), bold=True)
    f_sub = FontSet(max(9, round(13 * scale)))
    icon_s = max(18, round(h * 0.24))
    gap = max(8, round(w * 0.04))
    title = _ellipsize(f_big, title, w - icon_s - gap - 12)
    sub = _ellipsize(f_sub, sub, w - icon_s - gap - 12)
    text_w = max(f_big.width(title), f_sub.width(sub))
    group_w = icon_s + gap + text_w
    x = max(4, (w - group_w) / 2)
    block_h = f_big.line_height() + 2 + f_sub.line_height()
    y = (h - block_h) / 2
    _usb_icon(d, int(x + icon_s / 2), int(h / 2), icon_s)
    tx = x + icon_s + gap
    f_big.draw(d, (tx, y), title)
    f_sub.draw(d, (tx, y + f_big.line_height() + 2), sub)


def _draw_clock_split(img: Image.Image, state: ScreenState) -> None:
    d = ImageDraw.Draw(img)
    w, h = img.size
    scale = h / 122.0
    big = FontSet(max(28, round(50 * scale)), bold=True)
    small = FontSet(max(10, round(14 * scale)), bold=True)
    dayf = FontSet(max(11, round(15 * scale)), bold=True)
    datef = FontSet(max(10, round(13 * scale)))
    lx = max(8, round(12 * scale))
    hhmm = state.clock_hhmm or "--:--"
    # Keep the divider clear of wide 24-hour times such as 21:41.
    min_right = max(70, round(78 * scale))
    while big.size > 28 and lx + big.width(hhmm) + 16 > w - min_right:
        big = FontSet(big.size - 2, bold=True)
    time_w = big.width(hhmm)
    block_h = big.line_height() + ((small.line_height() + 2) if state.clock_ampm else 0)
    top = max(8, (h - block_h) / 2)
    big.draw(d, (lx, top), hhmm)
    if state.clock_ampm:
        small.draw(d, (lx + 3, top + big.line_height() + 1), state.clock_ampm)
    divx = int(max(w * 0.58, lx + time_w + max(8, round(10 * scale))))
    divx = min(divx, w - min_right)
    d.line([(divx, max(12, round(22 * scale))), (divx, h - max(12, round(22 * scale)))], fill=BLACK)
    rx = divx + max(8, round(12 * scale))
    rw = w - rx - max(4, round(6 * scale))
    day = _ellipsize(dayf, state.clock_day or "", rw)
    date = state.clock_date or ""
    if state.clock_show_date:
        dl = wrap_text(datef, date, rw, 2) if date else []
    else:
        dl = []
    block = dayf.line_height() + (3 + len(dl) * datef.line_height() if dl else 0)
    y = (h - block) / 2
    dayf.draw(d, (rx, y), day)
    y += dayf.line_height() + 3
    for ln in dl:
        datef.draw(d, (rx, y), ln)
        y += datef.line_height()


def _draw_clock_big(img: Image.Image, state: ScreenState) -> None:
    d = ImageDraw.Draw(img)
    w, h = img.size
    scale = h / 122.0
    big = FontSet(max(32, round(58 * scale)), bold=True)
    small = FontSet(max(11, round(16 * scale)), bold=True)
    df = FontSet(max(10, round(13 * scale)))
    hhmm = state.clock_hhmm or "--:--"
    ampm = state.clock_ampm or ""
    bw = big.width(hhmm)
    aw = small.width(ampm) if ampm else 0
    gap = 5 if ampm else 0
    total = bw + gap + aw
    x = (w - total) / 2
    top = max(8, round(14 * scale))
    big.draw(d, (x, top), hhmm)
    if ampm:
        small.draw(d, (x + bw + gap, top + big.line_height() - small.line_height() - 8 * scale), ampm)
    line_y = int(h * 0.75)
    d.line([(w * 0.3, line_y), (w * 0.7, line_y)], fill=BLACK)
    if state.clock_show_date:
        date = state.clock_long_date or state.clock_date or ""
        df.draw(d, ((w - df.width(date)) / 2, line_y + 4), date)


def _progress_metrics(state: ScreenState):
    dur = usable_duration(state.duration)
    pos = state.position if state.position is not None else 0
    if dur is None:
        return None
    pos = max(0, min(int(pos), dur))
    left = max(0, dur - pos)
    frac = pos / dur if dur else 0.0
    return pos, dur, left, frac


def _draw_side_progress(img: Image.Image, state: ScreenState, tx: int, tw: int, margin: int) -> None:
    metrics = _progress_metrics(state)
    if metrics is None:
        return
    _pos, _dur, left, frac = metrics
    d = ImageDraw.Draw(img)
    w, h = img.size
    scale = h / 122.0
    tf = FontSet(max(9, round(12 * scale)))
    label = format_left(left) if state.show_time_left else ""
    lw = tf.width(label) if label else 0
    by0 = h - margin - max(8, round(11 * scale))
    by1 = by0 + max(5, round(6 * scale))
    label_y = by0 - max(3, round(4 * scale))
    bx0 = tx
    bx1 = int(w - margin - (lw + 5 if label else 0))
    if bx1 - bx0 < 12:
        bx1 = w - margin
        label = ""
    d.rectangle([bx0, by0, bx1, by1], outline=BLACK)
    fill_w = int(round((bx1 - bx0 - 2) * frac))
    if fill_w > 0:
        d.rectangle([bx0 + 1, by0 + 1, bx0 + fill_w, by1 - 1], fill=BLACK)
    if label:
        tf.draw(d, (w - margin - lw, label_y), label)


def _draw_bottom_progress(img: Image.Image, state: ScreenState, margin: int) -> None:
    metrics = _progress_metrics(state)
    if metrics is None:
        return
    pos, _dur, left, frac = metrics
    d = ImageDraw.Draw(img)
    w, h = img.size
    scale = h / 122.0
    tf = FontSet(max(8, round(11 * scale)))
    el = format_elapsed(pos)
    left_s = format_left(left) if state.show_time_left else ""
    y_txt = h - margin - tf.line_height() + 1
    tf.draw(d, (margin, y_txt), el)
    if left_s:
        tf.draw(d, (w - margin - tf.width(left_s), y_txt), left_s)
    bx0 = int(margin + tf.width(el) + 5)
    bx1 = int(w - margin - (tf.width(left_s) + 5 if left_s else 0))
    by0 = h - margin - max(8, round(10 * scale))
    by1 = by0 + max(5, round(6 * scale))
    if bx1 - bx0 >= 12:
        d.rectangle([bx0, by0, bx1, by1], outline=BLACK)
        fw = int(round((bx1 - bx0 - 2) * frac))
        if fw > 0:
            d.rectangle([bx0 + 1, by0 + 1, bx0 + fw, by1 - 1], fill=BLACK)


def progress_region(state: ScreenState, width: int = 250, height: int = 122,
                   placeholder: bool = True) -> Optional[Tuple[int, int, int, int]]:
    """Landscape box that can change on a bar tick: the bar and its time text."""
    layout = state.layout if state.layout in ("side", "bottom", "off") else "side"
    if not (state.show_progress and show_progress(state.duration, layout)):
        return None
    scale = height / 122.0
    margin = max(3, round(4 * scale))
    if layout == "bottom":
        top = height - margin - max(18, round(22 * scale))
        return (0, max(0, top), width, height)
    top = height - margin - max(20, round(24 * scale))
    return (0, max(0, top), width, height)


def only_region_changed(old: bytes, new: bytes, width: int, height: int,
                        box: Optional[Tuple[int, int, int, int]]) -> bool:
    """True if the two RGB frames differ only inside box."""
    if box is None or len(old) != len(new) or len(new) != width * height * 3:
        return False
    x0, y0, x1, y1 = box
    stride = width * 3
    for y in range(height):
        row = y * stride
        if y0 <= y < y1:
            if old[row:row + x0 * 3] != new[row:row + x0 * 3]:
                return False
            if old[row + x1 * 3:row + stride] != new[row + x1 * 3:row + stride]:
                return False
        elif old[row:row + stride] != new[row:row + stride]:
            return False
    return old != new


def _draw_lyric(img: Image.Image, text: str) -> None:
    d = ImageDraw.Draw(img)
    w, h = img.size
    text = (text or "").strip()
    if not text:
        _placeholder_cover(d, w // 2 - 28, h // 2 - 28, 56)
        return
    margin = 8
    chosen = None
    for size in range(28, 11, -1):
        font = FontSet(size, bold=True)
        lines = wrap_text(font, text, w - 2 * margin, 3)
        if lines and len(lines) * font.line_height() <= h - 2 * margin and not (
                lines[-1].endswith("\u2026") and not text.endswith("\u2026")):
            chosen = (font, lines)
            break
        chosen = (font, lines)
    font, lines = chosen
    block = len(lines) * font.line_height()
    y = max(margin, (h - block) // 2)
    for ln in lines:
        font.draw(d, ((w - font.width(ln)) / 2, y), ln)
        y += font.line_height()


def render(state: ScreenState, width: int = 250, height: int = 122, palette: str = "mono",
           placeholder: bool = True) -> Image.Image:
    """Render a ScreenState to an RGB image of the given landscape size.

    placeholder: when there is no artwork, draw a music-note placeholder in
    the cover area (True) or give the whole width to the text (False).
    """
    # Mode "1" so text and lines are drawn without anti-aliasing (crisp on e-paper).
    img = Image.new("1", (width, height), 1)

    if state.mode == "lyric":
        _draw_lyric(img, state.lyric)
        return img.convert("RGB")
    if state.mode == "clock":
        if state.clock_style == "big":
            _draw_clock_big(img, state)
        else:
            _draw_clock_split(img, state)
        return img.convert("RGB")
    if state.mode == "ip":
        _message(img, state.title or "No Wi-Fi", "Open pinowplaying.local")
        return img.convert("RGB")
    if state.mode == "off":
        return img.convert("RGB")
    if state.mode == "waiting":
        _message(img, "Waiting for PC",
                 "Connect the PC app over USB" if not state.linked else "Waiting for playback info")
        return img.convert("RGB")
    if state.mode == "idle":
        _message(img, "Nothing playing", "Start something on the PC")
        return img.convert("RGB")

    scale = height / 122.0
    margin = max(3, round(4 * scale))
    cover = state.artwork
    show_cover_area = cover is not None or placeholder
    layout = state.layout if state.layout in ("side", "bottom", "off") else "side"
    bar = bool(state.show_progress) and show_progress(state.duration, layout)

    cover_box = None
    if layout == "bottom" and bar:
        size = max(48, height - 2 * margin - max(16, round(20 * scale)))
        size = min(size, height - 2 * margin)
        cx, cy = margin, max(2, margin - 1)
        if show_cover_area:
            if cover is not None:
                cover_box = (cx, cy, size)
            else:
                _placeholder_cover(ImageDraw.Draw(img), cx, cy, size)
            gap = max(6, round(8 * scale))
            tx = cx + size + gap
            tw = width - tx - margin
            _draw_block(img, state.title, state.artist, tx, cy, tw, size,
                        title_sizes=[max(11, round(s * scale)) for s in (20, 18, 16, 14, 13)],
                        artist_sizes=[max(9, round(s * scale)) for s in (14, 13, 12, 11)],
                        center=False)
        else:
            m = max(6, round(8 * scale))
            _draw_block(img, state.title, state.artist, m, m, width - 2 * m, size,
                        title_sizes=[max(12, round(s * scale)) for s in (26, 23, 20, 18, 16)],
                        artist_sizes=[max(10, round(s * scale)) for s in (17, 15, 13)],
                        center=True)
        _draw_bottom_progress(img, state, margin)
    elif show_cover_area:
        size = height - 2 * margin
        cx, cy = margin, margin
        if cover is not None:
            cover_box = (cx, cy, size)
        else:
            _placeholder_cover(ImageDraw.Draw(img), cx, cy, size)
        gap = max(6, round(8 * scale))
        tx = cx + size + gap
        tw = width - tx - margin
        text_h = height - 2 * margin
        if bar and layout == "side":
            text_h = max(40, height - margin - max(20, round(24 * scale)) - margin)
        _draw_block(img, state.title, state.artist, tx, margin, tw, text_h,
                    title_sizes=[max(11, round(s * scale)) for s in (20, 18, 16, 14, 13)],
                    artist_sizes=[max(9, round(s * scale)) for s in (14, 13, 12, 11)],
                    center=False)
        if bar and layout == "side":
            _draw_side_progress(img, state, tx, tw, margin)
    else:
        m = max(6, round(8 * scale))
        text_h = height - 2 * m
        if bar and layout == "side":
            text_h = max(40, height - m - max(20, round(24 * scale)))
        _draw_block(img, state.title, state.artist, m, m, width - 2 * m, text_h,
                    title_sizes=[max(12, round(s * scale)) for s in (26, 23, 20, 18, 16)],
                    artist_sizes=[max(10, round(s * scale)) for s in (17, 15, 13)],
                    center=True)
        if bar and layout == "side":
            _draw_side_progress(img, state, m, width - 2 * m, m)
        elif bar and layout == "bottom":
            _draw_bottom_progress(img, state, margin)
    out = img.convert("RGB")
    if cover_box is not None:
        cx, cy, size = cover_box
        out.paste(dither_cover(cover, size, palette), (cx, cy))
        ImageDraw.Draw(out).rectangle([cx, cy, cx + size - 1, cy + size - 1], outline=(0, 0, 0))
    return out
