"""Poster + thumbnail sprite sheet."""

import json
import subprocess
from pathlib import Path

import pytest

from app.analysis.thumbnails import make_thumbnails, plan_sheet
from app.schemas.analysis import ThumbnailParams
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


def test_plan_short_and_long() -> None:
    p = ThumbnailParams()
    short = plan_sheet(3000, 1920, 1080, p)
    assert (short.interval_ms, short.count, short.cols, short.rows) == (1000, 3, 3, 1)
    assert (short.tile_width, short.tile_height) == (128, 72)
    long = plan_sheet(3_600_000, 1080, 1920, p)  # 1 h vertical video
    assert long.count <= p.max_frames and long.interval_ms == 15_000
    assert long.tile_width == 40 and long.rows == 24
    assert long.poster_ms == 3000


def _size(path: Path) -> tuple[int, int]:
    assert FFPROBE
    out = subprocess.run(
        [FFPROBE, "-v", "error", "-show_entries", "stream=width,height", "-of", "json", str(path)],
        check=True,
        capture_output=True,
    ).stdout
    s = json.loads(out)["streams"][0]  # fmt: skip
    return s["width"], s["height"]


@needs_ffmpeg
async def test_sheet_frames_are_in_time_order(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "rgb.mp4", ["red", "green", "blue"], size="320x180")
    sheet = await make_thumbnails(FFMPEG or "ffmpeg", src, tmp_path / "out", 3000, 320, 180,
                                  ThumbnailParams())  # fmt: skip
    thumbs, poster = tmp_path / "out" / "thumbs.jpg", tmp_path / "out" / "poster.jpg"
    assert poster.exists() and thumbs.exists()
    assert not list((tmp_path / "out").glob("*.part.jpg"))
    assert _size(thumbs) == (sheet.cols * sheet.tile_width, sheet.rows * sheet.tile_height)
    # tile k shows the frame at k * interval: red, green, blue
    w = sheet.cols * sheet.tile_width
    for k, rgb in enumerate([(255, 0, 0), (0, 128, 0), (0, 0, 255)]):
        x = (k * sheet.tile_width + sheet.tile_width / 2) / w
        assert close(pixel(thumbs, 0, x_frac=x), rgb), k
