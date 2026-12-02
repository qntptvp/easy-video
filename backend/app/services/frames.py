"""A single picture of the timeline at a given time, for the agent to look at.

Cut from the asset's preview proxy (small, same timestamps as the source) with one ffmpeg call
(~0.1 s), so it runs inside the request; results are cached under data/derived/<asset>/frames.
Only the MAIN track is shown: no b-roll, overlays, captions or titles on top.
"""

import asyncio
import os
import subprocess
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.jobs.handlers import from_data
from app.models import Asset
from app.schemas.timeline import Timeline

MIN_WIDTH, MAX_WIDTH = 160, 1280


class FrameError(Exception):
    """No picture at that time (no clip, audio-only clip, proxy not made yet)."""


def source_time(tl: Timeline, t_ms: int) -> tuple[str, int, bool]:
    """(asset id, source ms, is a still image) of the main track at timeline time t_ms."""
    last = None
    for p in tl.placed():
        last = p
        if p.start_ms <= t_ms < p.end_ms:
            break
    else:
        if last is None or t_ms != last.end_ms:  # the very end shows the last frame
            raise FrameError(f"no clip at {t_ms} ms (timeline is {last.end_ms if last else 0} ms)")
    assert last is not None
    c = last.clip
    ref = tl.assets[c.asset_id]
    if not ref.has_video:
        raise FrameError(f"the clip at {t_ms} ms has no picture (audio only)")
    src = min(c.in_ms + t_ms - last.start_ms, c.out_ms - 1)
    return c.asset_id, src, ref.still


def _extract(ffmpeg: str, src: Path, dst: Path, at_ms: int | None, width: int) -> None:
    seek = ["-ss", f"{at_ms / 1000:.3f}"] if at_ms is not None else []
    tmp = dst.with_suffix(".part.jpg")
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *seek, "-i", str(src),
           "-map", "0:v:0", "-an", "-vf", f"scale={width}:-2", "-frames:v", "1", "-q:v", "4",
           "-f", "image2", str(tmp)]  # fmt: skip
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
    if r.returncode != 0 or not tmp.is_file():
        raise FrameError(f"ffmpeg failed: {r.stderr.strip()[-300:]}")
    os.replace(tmp, dst)


async def timeline_frame(session: AsyncSession, tl: Timeline, t_ms: int, width: int) -> Path:
    """Path of a JPEG `width` px wide showing the main track at timeline time t_ms."""
    width = max(MIN_WIDTH, min(MAX_WIDTH, width)) // 2 * 2
    asset_id, src_ms, still = source_time(tl, t_ms)
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.proxy_path is None:
        raise FrameError("the clip's preview proxy is not made yet (analysis still running?)")
    s = get_settings()
    proxy = from_data(s, asset.proxy_path)
    if not proxy.is_file():
        raise FrameError("the clip's preview proxy file is missing")
    out_dir = s.derived_dir / asset_id / "frames"
    dst = out_dir / (f"still_{width}.jpg" if still else f"{src_ms}_{width}.jpg")
    if not dst.is_file():
        out_dir.mkdir(parents=True, exist_ok=True)
        # a thread, not asyncio subprocesses: those need the Proactor loop on Windows
        await asyncio.to_thread(_extract, s.ffmpeg_bin, proxy, dst, None if still else src_ms,
                                width)  # fmt: skip
    return dst


def _extract_bytes(ffmpeg: str, src: Path, at_ms: int, width: int) -> bytes:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{at_ms / 1000:.3f}",
           "-i", str(src), "-map", "0:v:0", "-an", "-vf", f"scale={width}:-2",
           "-frames:v", "1", "-q:v", "4", "-f", "image2pipe", "-vcodec", "mjpeg", "-"]  # fmt: skip
    r = subprocess.run(cmd, capture_output=True, timeout=60, check=False)
    if r.returncode != 0 or not r.stdout:
        raise FrameError(f"ffmpeg failed: {r.stderr.decode(errors='replace').strip()[-300:]}")
    return r.stdout


async def render_frame(render: Path, duration_ms: int, t_ms: int, width: int) -> bytes:
    """A JPEG of a finished render at t_ms: what viewers see (fit, effects, b-roll, overlays,
    titles and captions included), unlike timeline_frame."""
    if not render.is_file():
        raise FrameError("the render file is missing (deleted?)")
    if t_ms > duration_ms:
        raise FrameError(f"the render is {duration_ms} ms long")
    width = max(MIN_WIDTH, min(MAX_WIDTH, width)) // 2 * 2
    at = min(t_ms, max(0, duration_ms - 50))  # the very end: the last frame
    return await asyncio.to_thread(_extract_bytes, get_settings().ffmpeg_bin, render, at, width)
