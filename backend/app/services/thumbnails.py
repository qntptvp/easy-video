"""YouTube thumbnails from a frame and big text (E5e, docs/editor-next-proposal.md B1).

The picture is a frame of the main track taken from the ORIGINAL file (sharper than the
proxy, and without the captions burnt into the render), filled into 1280×720 (720×1280 for a
vertical video). The text is drawn with libass, like the render's texts. No LLM, no AI image.
"""

import subprocess
import tempfile
import uuid
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.jobs.handlers import from_data
from app.models import Asset
from app.render.captions import ass_filter
from app.schemas.api import ThumbnailText
from app.schemas.timeline import Timeline
from app.services import frames
from app.services import timeline_service as ts


class ThumbnailError(Exception):
    pass


FONT = "Arial"
# (primary colour, outline colour, box: BorderStyle 3 draws a box in the outline colour)
LOOKS: dict[str, tuple[str, str, bool, float]] = {
    # name: (text, outline/box, box?, outline width as a fraction of the font size)
    "yellow": ("#FFE14D", "#000000", False, 0.08),
    "outline": ("#FFFFFF", "#000000", False, 0.1),
    "white_box": ("#111111", "#FFFFFF", True, 0.18),
    "red_banner": ("#FFFFFF", "#D7263D", True, 0.18),
}
# ASS alignment and margins (fractions of width, width, height) per position
PLACES: dict[str, tuple[int, float, float, float]] = {
    "left": (4, 0.06, 0.45, 0.0),
    "right": (6, 0.45, 0.06, 0.0),
    "center": (5, 0.08, 0.08, 0.0),
    "bottom": (2, 0.06, 0.06, 0.08),
}


def size_for(tl: Timeline) -> tuple[int, int]:
    """1280×720, or 720×1280 for a vertical video (YouTube: 16:9, under 2 MB)."""
    return (720, 1280) if tl.output.height > tl.output.width else (1280, 720)


def _ass_color(hex_rgb: str) -> str:
    r, g, b = hex_rgb[1:3], hex_rgb[3:5], hex_rgb[5:7]
    return f"&H00{b}{g}{r}".upper()


def _escape(t: str) -> str:
    return t.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def to_ass(tt: ThumbnailText, w: int, h: int) -> str:
    """ASS script with the thumbnail's text for a w×h picture."""
    fg, edge, box, ow = LOOKS[tt.look]
    align, ml, mr, mv = PLACES[tt.position]
    size = round(min(w, h) * (0.15 if w > h else 0.11))
    outline = max(2, round(size * ow))
    style = (
        f"Style: T,{FONT},{size},{_ass_color(fg)},&H000000FF,{_ass_color(edge)},&H80000000,"
        f"-1,0,0,0,100,100,0,0,{3 if box else 1},{outline},{0 if box else max(1, size // 25)},"
        f"{align},{round(ml * w)},{round(mr * w)},{round(mv * h)},1"
    )
    body = _escape(tt.text)
    if tt.subtitle:
        body += f"\\N{{\\fs{round(size * 0.55)}}}{_escape(tt.subtitle)}"
    return (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"{style}\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 0,0:00:00.00,0:00:10.00,T,,0,0,0,,{body}\n"
    )


def compose(ffmpeg: str, src: Path, at_ms: int | None, still: bool, w: int, h: int,
            text: ThumbnailText | None) -> bytes:  # fmt: skip
    """JPEG of `src` (a frame at at_ms, or a still image) filling w×h, with the text."""
    with tempfile.TemporaryDirectory() as d:
        vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},setsar=1"
        if text is not None:
            ass = Path(d) / "t.ass"
            ass.write_text(to_ass(text, w, h), encoding="utf-8")
            vf += "," + ass_filter(ass)
        seek = [] if still or at_ms is None else ["-ss", f"{at_ms / 1000:.3f}"]
        r = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", *seek, "-i", str(src),
             "-frames:v", "1", "-vf", vf, "-q:v", "3", "-f", "image2", "-c:v", "mjpeg", "-"],
            capture_output=True, timeout=60, check=False,
        )  # fmt: skip
    if r.returncode != 0 or not r.stdout:
        raise ThumbnailError(r.stderr.decode(errors="replace")[-300:] or "ffmpeg failed")
    return r.stdout


async def thumbnail_jpeg(
    session: AsyncSession, s: Settings, project_id: uuid.UUID, version: int, at_ms: int,
    text: ThumbnailText | None,
) -> bytes:  # fmt: skip
    """The thumbnail of a project version: the main track at at_ms, plus the text."""
    import asyncio

    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        raise ThumbnailError(f"version {version} not found")
    try:
        asset_id, src_ms, still = frames.source_time(tl, min(at_ms, max(0, tl.duration_ms - 1)))
    except frames.FrameError as e:
        raise ThumbnailError(str(e)) from e
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise ThumbnailError("the file of that clip is gone")
    src = from_data(s, asset.original_path)
    if not src.is_file():
        raise ThumbnailError("the original file of that clip is missing")
    w, h = size_for(tl)
    return await asyncio.to_thread(compose, s.ffmpeg_bin, src, src_ms, still, w, h, text)
