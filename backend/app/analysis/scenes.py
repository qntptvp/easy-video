"""Shot-change detection with FFmpeg's `scene` score (no OpenCV / PySceneDetect).

Runs on the small preview proxy (timestamps are identical to the source).
"""

import asyncio
import re
from pathlib import Path

from app.media.ffmpeg import FFmpegError
from app.schemas.analysis import SceneAnalysis, SceneParams

_PTS = re.compile(r"pts_time:([0-9.]+)")


def scene_args(src: Path, video_stream: int, params: SceneParams) -> list[str]:
    vf = f"scale=320:-2,select='gt(scene\\,{params.threshold})',metadata=print:file=-"
    return ["-i", str(src), "-map", f"0:{video_stream}", "-an", "-sn", "-vf", vf, "-f", "null", "-"]


def parse_scene_output(text: str, min_gap_ms: int = 200) -> list[int]:
    """`metadata=print` output → sorted cut times (ms), dropping near-duplicates."""
    cuts: list[int] = []
    for m in _PTS.finditer(text):
        t = round(float(m.group(1)) * 1000)
        if t > 0 and (not cuts or t - cuts[-1] >= min_gap_ms):
            cuts.append(t)
    return cuts


async def detect_scenes(
    ffmpeg_bin: str, src: Path, video_stream: int, params: SceneParams
) -> SceneAnalysis:
    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin, "-hide_banner", "-nostdin", "-loglevel", "error",
        *scene_args(src, video_stream, params),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise FFmpegError("scene detection failed", err.decode(errors="replace")[-2000:])
    return SceneAnalysis(cuts_ms=parse_scene_output(out.decode(errors="replace")))
