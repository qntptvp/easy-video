"""Frame extraction for display: a poster image and a thumbnail sprite sheet per asset.

Made from the preview proxy (small, fast, same timestamps as the source). The sprite
holds frames at a fixed interval in a grid, so the UI can show a filmstrip on clips:
frame k is the picture at source time k * interval_ms.
"""

import math
import os
from pathlib import Path

from app.media.ffmpeg import CancelFn, run_ffmpeg
from app.schemas.analysis import ThumbnailParams, ThumbnailSheet


def plan_sheet(
    duration_ms: int, width: int | None, height: int | None, params: ThumbnailParams
) -> ThumbnailSheet:
    interval = max(params.min_interval_ms, math.ceil(duration_ms / params.max_frames))
    count = max(1, math.ceil(duration_ms / interval))
    cols = min(params.cols, count)
    aspect = (width / height) if width and height else 16 / 9
    tile_w = max(2, round(params.tile_height * aspect / 2) * 2)
    return ThumbnailSheet(
        interval_ms=interval,
        count=count,
        cols=cols,
        rows=math.ceil(count / cols),
        tile_width=tile_w,
        tile_height=params.tile_height,
        poster_ms=min(duration_ms // 10, 3000),  # skip a possibly black first frame
    )


def sheet_args(src: Path, dst: Path, sheet: ThumbnailSheet) -> list[str]:
    vf = (
        f"fps=1000/{sheet.interval_ms},scale={sheet.tile_width}:{sheet.tile_height},"
        f"tile={sheet.cols}x{sheet.rows}"
    )
    return ["-i", str(src), "-map", "0:v:0", "-an", "-vf", vf, "-frames:v", "1", "-q:v", "5",
            "-f", "image2", str(dst)]  # fmt: skip


def poster_args(src: Path, dst: Path, at_ms: int, height: int) -> list[str]:
    return ["-ss", f"{at_ms / 1000:.3f}", "-i", str(src), "-map", "0:v:0", "-an",
            "-vf", f"scale=-2:'min({height},ih)'", "-frames:v", "1", "-q:v", "4",
            "-f", "image2", str(dst)]  # fmt: skip


async def make_thumbnails(
    ffmpeg_bin: str,
    src: Path,
    out_dir: Path,
    duration_ms: int,
    width: int | None,
    height: int | None,
    params: ThumbnailParams,
    *,
    should_cancel: CancelFn | None = None,
) -> ThumbnailSheet:
    """Write out_dir/poster.jpg and out_dir/thumbs.jpg (atomically)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    sheet = plan_sheet(duration_ms, width, height, params)
    for name, args in (
        ("poster.jpg", poster_args(src, out_dir / "poster.part.jpg", sheet.poster_ms,
                                   params.poster_height)),
        ("thumbs.jpg", sheet_args(src, out_dir / "thumbs.part.jpg", sheet)),
    ):  # fmt: skip
        await run_ffmpeg(ffmpeg_bin, args, should_cancel=should_cancel)
        os.replace(out_dir / name.replace(".jpg", ".part.jpg"), out_dir / name)
    return sheet
