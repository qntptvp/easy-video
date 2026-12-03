"""Does each text element stay inside the frame? A pure estimate, no font files needed.

Widths are estimated from average glyph widths of a bold sans-serif (the default look); a text
box width (v8) makes the horizontal check exact for wrapped lines. Used to warn the user in the
editor and the assistant after each edit, so a text never leaves the frame unnoticed.
"""

import math
from dataclasses import dataclass

from app.render.captions import REFERENCE_HEIGHT
from app.schemas.timeline import TEMPLATE_PLACE, Timeline, Title

LINE_HEIGHT = 1.2
# libass sizes a font by its line height, (winAscent + winDescent) / unitsPerEm em for Arial:
# glyphs are this much smaller than the font size (the preview applies the same factor)
ARIAL_LINE = 2288 / 2048
SUB_SCALE = 0.7  # lower_third subtitle size, as in the render
TOLERANCE_PX = 2


@dataclass(frozen=True)
class FitWarning:
    target_id: str
    message: str


def _char_em(c: str) -> float:
    """Average advance of Arial Bold glyphs, in em (rounded up a little: warn rather than miss)."""
    if c.isspace():
        return 0.28
    if c.isupper() or c.isdigit():
        return 0.74
    if c in ".,;:!'|il":
        return 0.3
    return 0.6


def text_width_px(text: str, font_px: float) -> float:
    return sum(_char_em(c) for c in text) * font_px


def wrap_lines(text: str, font_px: float, box_px: float) -> list[float]:
    """Widths of the lines `text` wraps into in a box `box_px` wide (greedy, like the render)."""
    out: list[float] = []
    space = _char_em(" ") * font_px
    for para in text.split("\n"):
        line = 0.0
        for word in para.split():
            w = text_width_px(word, font_px)
            if line and line + space + w > box_px:
                out.append(line)
                line = w
            else:
                line = line + space + w if line else w
        out.append(line)
    return out


def _sides(t: Title, width: int, height: int) -> list[str]:
    dx, dy, dsize = TEMPLATE_PLACE[t.template]
    x = dx if t.x is None else t.x
    y = dy if t.y is None else t.y
    font = (dsize if t.size is None else t.size) * height / REFERENCE_HEIGHT / ARIAL_LINE
    box = width if t.width is None else t.width * width
    lines = wrap_lines(t.text, font, box)
    heights = [font * LINE_HEIGHT] * len(lines)
    if t.template == "lower_third" and t.subtitle:
        sub = wrap_lines(t.subtitle, font * SUB_SCALE, box)
        lines += sub
        heights += [font * SUB_SCALE * LINE_HEIGHT] * len(sub)
    hx, hy = max(lines) / 2, sum(heights) / 2
    a = math.radians(t.rotation)
    ex = abs(hx * math.cos(a)) + abs(hy * math.sin(a))
    ey = abs(hx * math.sin(a)) + abs(hy * math.cos(a))
    cx, cy = x * width, y * height
    sides = []
    if cx - ex < -TOLERANCE_PX:
        sides.append("trái")
    if cx + ex > width + TOLERANCE_PX:
        sides.append("phải")
    if cy - ey < -TOLERANCE_PX:
        sides.append("trên")
    if cy + ey > height + TOLERANCE_PX:
        sides.append("dưới")
    return sides


def title_fit_warnings(tl: Timeline) -> list[FitWarning]:
    """One warning per freely placed text that (by estimate) crosses an edge of the frame.
    Texts in a template's fixed layout are left out: the template keeps them inside."""
    out = []
    w, h = tl.output.width, tl.output.height
    for t in tl.titles:
        if not t.placed:
            continue
        sides = _sides(t, w, h)
        if sides:
            short = t.text.replace("\n", " ")
            short = short if len(short) <= 40 else short[:39] + "…"
            hint = "thu hẹp chiều rộng, giảm cỡ chữ hoặc dời vào trong"
            out.append(FitWarning(t.id, f'Chữ "{short}" tràn ra ngoài mép {", ".join(sides)} '
                                        f"của khung hình: {hint}."))  # fmt: skip
    return out
