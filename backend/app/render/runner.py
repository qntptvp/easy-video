"""Execute a render: pick encoder (NVENC if it really works, else x264), run ffmpeg atomically."""

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.media.ffmpeg import (
    CancelFn,
    FFmpegCancelled,
    FFmpegError,
    ProgressFn,
    ffmpeg_works,
    run_ffmpeg,
)
from app.render.plan import Encoder, RenderSource, build_render_plan
from app.schemas.timeline import Timeline

logger = logging.getLogger(__name__)

_nvenc_ok: bool | None = None


async def nvenc_available(ffmpeg_bin: str) -> bool:
    """NVENC listed in `-encoders` is not enough (no GPU / old driver); try a tiny encode."""
    global _nvenc_ok
    if _nvenc_ok is None:
        _nvenc_ok = await ffmpeg_works(
            ffmpeg_bin,
            [
                "-f",
                "lavfi",
                "-i",
                "color=c=black:s=256x256:d=0.2",
                "-c:v",
                "h264_nvenc",
                "-f",
                "null",
                "-",
            ],
        )
        logger.info("NVENC available: %s", _nvenc_ok)
    return _nvenc_ok


@dataclass(frozen=True)
class RenderOutcome:
    encoder: Encoder
    fallback_reason: str | None
    duration_ms: int
    frames: int


async def render_timeline(
    tl: Timeline,
    sources: dict[str, RenderSource],
    output_path: Path,
    work_dir: Path,
    *,
    ffmpeg_bin: str,
    encoder_pref: Literal["auto", "nvenc", "x264"],
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
) -> RenderOutcome:
    """Render to `output_path`. Writes `<name>.part` first, renames on success (safe to re-run)."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    part = output_path.with_name(output_path.stem + ".part.mp4")
    script_path = work_dir / f"{output_path.stem}.filtergraph.txt"

    order: list[Encoder]
    if encoder_pref == "x264":
        order = ["x264"]
    elif encoder_pref == "nvenc":
        order = ["nvenc"]
    else:
        order = ["nvenc", "x264"] if await nvenc_available(ffmpeg_bin) else ["x264"]

    fallback_reason: str | None = None
    try:
        for i, encoder in enumerate(order):
            plan = build_render_plan(tl, sources, part, script_path, encoder)
            script_path.write_text(plan.filter_script, encoding="utf-8")
            try:
                await run_ffmpeg(
                    ffmpeg_bin,
                    plan.args,
                    total_ms=plan.total_ms,
                    on_progress=on_progress,
                    should_cancel=should_cancel,
                )
            except FFmpegError as e:
                if i + 1 < len(order):
                    fallback_reason = f"{encoder} failed: {str(e)[-500:]}"
                    logger.warning("render with %s failed, falling back: %s", encoder, e)
                    continue
                raise
            os.replace(part, output_path)
            return RenderOutcome(encoder, fallback_reason, plan.total_ms, plan.total_frames)
        raise AssertionError("unreachable")  # pragma: no cover
    except (FFmpegError, FFmpegCancelled):
        part.unlink(missing_ok=True)
        raise
    finally:
        script_path.unlink(missing_ok=True)
