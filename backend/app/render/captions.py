"""Captions → timed events, SRT (export) and ASS (burn-in with FFmpeg's `ass` filter). Pure."""

from dataclasses import dataclass
from pathlib import Path

from app.schemas.timeline import CaptionStyle, Timeline

REFERENCE_HEIGHT = 1080  # CaptionStyle sizes are given for a 1080-pixel-high frame


@dataclass(frozen=True)
class CaptionEvent:
    start_ms: int
    end_ms: int
    text: str


def caption_events(tl: Timeline) -> list[CaptionEvent]:
    """Captions in timeline time, cut at the end of the timeline, in order."""
    total = tl.duration_ms
    out: list[CaptionEvent] = []
    for cap in tl.captions.items:
        s = tl.caption_start_ms(cap)
        e = min(s + cap.duration_ms, total)
        if e > s:
            out.append(CaptionEvent(s, e, cap.text))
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


ALIGN = {"bottom": 2, "middle": 5, "top": 8}  # ASS numpad alignment, horizontally centred


def to_ass(
    events: list[CaptionEvent], style: CaptionStyle, width: int, height: int, offset_ms: int = 0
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
        f"{ALIGN[style.position]},{margin_h},{margin_h},{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = []
    for ev in events:
        s, e = ev.start_ms - offset_ms, ev.end_ms - offset_ms
        if e <= 0:
            continue
        when = f"{_ass_time(max(0, s))},{_ass_time(e)}"
        lines.append(f"Dialogue: 0,{when},Default,,0,0,0,,{_ass_text(ev.text)}")
    return header + "\n".join(lines) + ("\n" if lines else "")


def ass_filter(path: Path) -> str:
    """`ass` filter for a filtergraph script; escapes the path (Windows drive colons too)."""
    p = path.resolve().as_posix().replace("\\", "\\\\").replace("'", "\\'").replace(":", "\\:")
    return f"ass=filename='{p}'"
