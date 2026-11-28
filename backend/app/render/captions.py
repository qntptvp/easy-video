"""Captions → timed events, SRT (export) and ASS (burn-in with FFmpeg's `ass` filter). Pure."""

from dataclasses import dataclass, field
from pathlib import Path

from app.schemas.timeline import TEMPLATE_PLACE, CaptionStyle, Timeline, TitleStyle

REFERENCE_HEIGHT = 1080  # CaptionStyle sizes are given for a 1080-pixel-high frame


@dataclass(frozen=True)
class CaptionEvent:
    start_ms: int
    end_ms: int
    text: str
    # (offset from start_ms, duration, text) of each word, only when they spell `text` exactly;
    # used by the word highlight (CaptionStyle.highlight). Not part of equality.
    words: tuple[tuple[int, int, str], ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class TitleEvent:
    start_ms: int
    end_ms: int
    template: str
    text: str
    subtitle: str | None = None
    # free placement (None = the template's fixed layout)
    x: float | None = None
    y: float | None = None
    rotation: float = 0
    size: int | None = None
    opacity: float = 1.0
    style: TitleStyle | None = None  # v5: own look (None = the template's)


def title_events(tl: Timeline) -> list[TitleEvent]:
    """Text elements in timeline time, cut at the end of the timeline."""
    total = tl.duration_ms
    out: list[TitleEvent] = []
    for t in tl.titles:
        s = tl.anchor_ms(t.anchor)
        e = min(s + t.duration_ms, total)
        if e > s:
            if t.placed:
                dx, dy, dsize = TEMPLATE_PLACE[t.template]
                out.append(TitleEvent(
                    s, e, t.template, t.text, t.subtitle,
                    x=dx if t.x is None else t.x, y=dy if t.y is None else t.y,
                    rotation=t.rotation, size=dsize if t.size is None else t.size,
                    opacity=t.opacity, style=t.style,
                ))  # fmt: skip
            else:
                out.append(TitleEvent(s, e, t.template, t.text, t.subtitle))
    return out


def caption_events(tl: Timeline) -> list[CaptionEvent]:
    """Captions in timeline time, cut at the end of the timeline, in order."""
    total = tl.duration_ms
    out: list[CaptionEvent] = []
    for cap in tl.captions.items:
        s = tl.caption_start_ms(cap)
        e = min(s + cap.duration_ms, total)
        if e > s:
            words = tuple((w.offset_ms, w.duration_ms, w.text.strip()) for w in cap.words
                          if w.text.strip())  # fmt: skip
            if " ".join(t for _, _, t in words) != cap.text.strip():
                words = ()  # text edited by hand, or cut short: no reliable timing
            out.append(CaptionEvent(s, e, cap.text, words))
    return out


# ------------------------------------------------------------------ SRT


def _srt_time(ms: int) -> str:
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(events: list[CaptionEvent]) -> str:
    blocks = [
        f"{i}\n{_srt_time(ev.start_ms)} --> {_srt_time(ev.end_ms)}\n{ev.text.strip()}\n"
        for i, ev in enumerate(events, start=1)
    ]
    return "\n".join(blocks)


# ------------------------------------------------------------------ ASS


def _ass_time(ms: int) -> str:
    cs = (ms + 5) // 10  # ASS has centisecond precision
    h, cs = divmod(cs, 360_000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ass_color(hex_rgb: str, alpha: int = 0) -> str:
    """#RRGGBB → &HAABBGGRR (alpha 0 = opaque, 255 = invisible)."""
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H{alpha:02X}{b}{g}{r}".upper()


def _ass_text(text: str) -> str:
    # braces start override blocks and backslashes start tags: neutralise both
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", "\\N").strip()


def _highlighted(ev: CaptionEvent, color: str, highlight: str, shift_ms: int) -> str:
    r"""Caption text where each word turns `highlight` while it is spoken (ASS \t transforms).

    Times in \t are relative to the shown start of the line; `shift_ms` is how much of the
    caption was already over when the line starts (a chunk boundary inside the caption).
    """
    normal, hl = rf"\1c{_ass_color(color)}", rf"\1c{_ass_color(highlight)}"
    parts = []
    for off, dur, text in ev.words:
        a, b = max(0, off - shift_ms), max(0, off + dur - shift_ms)
        tags = rf"{normal}\t({a},{a + 1},{hl})\t({b},{b + 1},{normal})"
        parts.append(f"{{{tags}}}{_ass_text(text)}")
    return " ".join(parts)


ALIGN = {"bottom": 2, "middle": 5, "top": 8}  # ASS numpad alignment, horizontally centred


def _title_styles(font: str, k: float) -> list[str]:
    """ASS styles of the text-element templates (sizes for 1080p, scaled by k)."""

    def st(name: str, size: int, bold: bool, border: int, outline: float, align: int,
           ml: int, mv: int, outline_col: str) -> str:  # fmt: skip
        return (
            f"Style: {name},{font},{max(1, round(size * k))},&H00FFFFFF,&H000000FF,{outline_col},"
            f"&H80000000,{-1 if bold else 0},0,0,0,100,100,0,0,{border},{round(outline * k, 1)},0,"
            f"{align},{round(ml * k)},{round(ml * k)},{round(mv * k)},1"
        )

    return [
        st("Title", 100, True, 1, 4, 5, 80, 60, "&H00000000"),  # centre, big, outlined
        st("Lower", 54, True, 3, 14, 1, 80, 200, "&H50000000"),  # bottom left, on a box
        st("Label", 38, True, 3, 10, 7, 50, 50, "&H50000000"),  # top left, small, on a box
    ]


TITLE_STYLE = {"title": "Title", "lower_third": "Lower", "label": "Label"}


def _own_styles(
    name: str, st: TitleStyle, size: int, k: float, opacity: float = 1.0
) -> list[tuple[str, str]]:
    """(style name, ASS Style line) for a text element with its own look, bottom layer first.

    libass draws a background box with BorderStyle 3, in the outline colour and with the outline
    width as padding, so it cannot outline the glyphs at the same time: box + outline = a box
    layer (text drawn invisible) under an outlined text layer. The element's opacity is folded
    into every colour (an alpha tag would override the invisible text and the box alpha).
    """

    def col(hex_rgb: str, alpha: int = 0) -> str:
        return _ass_color(hex_rgb, 255 - round((255 - alpha) * opacity))

    def line(
        n: str, primary: str, outline_col: str, border: int, outline: float, shadow: float
    ) -> str:
        return (
            f"Style: {n},{st.font},{max(1, round(size * k))},{primary},&H000000FF,{outline_col},"
            f"{col(st.shadow_color, 0x80)},{-1 if st.bold else 0},{-1 if st.italic else 0},"
            f"0,0,100,100,0,0,{border},{round(outline * k, 1)},{round(shadow * k, 1)},5,0,0,0,1"
        )

    text = col(st.color)
    stroke = col(st.outline_color)
    if not st.box:
        return [(name, line(name, text, stroke, 1, st.outline, st.shadow))]
    box = col(st.box_color, round(255 * (1 - st.box_opacity)))
    if st.outline <= 0:
        return [(name, line(name, text, box, 3, st.box_padding, st.shadow))]
    return [
        (f"{name}b", line(f"{name}b", col(st.color, 0xFF), box, 3, st.box_padding, st.shadow)),
        (name, line(name, text, stroke, 1, st.outline, 0)),
    ]


def _title_text(ev: TitleEvent, k: float, width: int, height: int) -> str:
    text = _ass_text(ev.text)
    if ev.style is not None:
        f = ev.style.fade_ms
        fade = f"\\fad({f},{f})" if f else ""
    else:
        fade = "\\fad(250,250)" if ev.template == "title" else ""
    sub_size = 38
    if ev.x is not None and ev.y is not None:
        # free element: centred on (x, y), rotated clockwise (ASS \frz is counter-clockwise)
        size = ev.size or 54
        sub_size = max(8, round(size * 0.7))
        alpha = round(255 * (1 - ev.opacity))
        tags = (f"\\an5\\pos({ev.x * width:.1f},{ev.y * height:.1f})"
                f"\\frz{-ev.rotation:.2f}\\fs{max(1, round(size * k))}")  # fmt: skip
        if alpha and ev.style is None:  # own look: the opacity is in its colours
            tags += f"\\alpha&H{alpha:02X}&"
        head = "{" + tags + fade + "}"
    else:
        head = "{" + fade + "}" if fade else ""
    if ev.template == "lower_third" and ev.subtitle:
        return f"{head}{text}\\N{{\\fs{max(1, round(sub_size * k))}\\b0}}{_ass_text(ev.subtitle)}"
    return head + text


def to_ass(
    events: list[CaptionEvent],
    style: CaptionStyle,
    width: int,
    height: int,
    offset_ms: int = 0,
    titles: list[TitleEvent] | None = None,
) -> str:
    """ASS script for a frame of width×height. Events are shifted by -offset_ms (chunked
    renders start at 0) and those ending before the window are left out."""
    k = height / REFERENCE_HEIGHT
    size = max(1, round(style.size * k))
    outline = round(style.outline * k, 1)
    margin_v = round(style.margin_v * k)
    margin_h = round(40 * k)
    if style.box:  # opaque box (BorderStyle 3) drawn in the "outline" colour, half transparent
        border_style, outline_col, back = 3, _ass_color(style.outline_color, 0x60), "&H80000000"
        outline = max(outline, round(8 * k, 1))
    else:
        border_style, outline_col, back = 1, _ass_color(style.outline_color), "&H80000000"
    header = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {width}\nPlayResY: {height}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{style.font},{size},{_ass_color(style.color)},&H000000FF,{outline_col},"
        f"{back},{-1 if style.bold else 0},0,0,0,100,100,0,0,{border_style},{outline},0,"
        f"{ALIGN[style.position]},{margin_h},{margin_h},{margin_v},1\n"
        + "".join(line + "\n" for line in _title_styles(style.font, k))
        + "{own_styles}"
        + "\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    # text elements with their own look: one or two styles each (see _own_styles)
    own: dict[int, list[tuple[str, str]]] = {}
    for n, tev in enumerate(titles or []):
        if tev.style is not None:
            own[n] = _own_styles(f"T{n}", tev.style, tev.size or 54, k, tev.opacity)
    header = header.replace(
        "{own_styles}", "".join(ln + "\n" for styles in own.values() for _, ln in styles)
    )
    lines = []
    for ev in events:
        s, e = ev.start_ms - offset_ms, ev.end_ms - offset_ms
        if e <= 0:
            continue
        when = f"{_ass_time(max(0, s))},{_ass_time(e)}"
        if style.highlight and ev.words:
            text = _highlighted(ev, style.color, style.highlight, max(0, s) - s)
        else:
            text = _ass_text(ev.text)
        lines.append(f"Dialogue: 0,{when},Default,,0,0,0,,{text}")
    for n, tev in enumerate(titles or []):
        s, e = tev.start_ms - offset_ms, tev.end_ms - offset_ms
        if e <= 0:
            continue
        when = f"{_ass_time(max(0, s))},{_ass_time(e)}"
        body = _title_text(tev, k, width, height)
        if n in own:
            for layer, (name, _) in enumerate(own[n], start=1):
                lines.append(f"Dialogue: {layer},{when},{name},,0,0,0,,{body}")
        else:
            lines.append(f"Dialogue: 1,{when},{TITLE_STYLE[tev.template]},,0,0,0,,{body}")
    return header + "\n".join(lines) + ("\n" if lines else "")


def ass_filter(path: Path) -> str:
    """`ass` filter for a filtergraph script; escapes the path (Windows drive colons too)."""
    p = path.resolve().as_posix().replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")
    return f"ass=filename='{p}'"
