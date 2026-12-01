"""Execute a render: pick encoder (NVENC if it really works, else x264), run ffmpeg atomically.

Short timelines render in one ffmpeg pass. Long ones (more than `max_clips_per_pass`
clips, e.g. after automatic silence cutting) render chunk by chunk into intermediate
MOV files (H.264 + PCM), which are then joined with the concat demuxer: video is
copied, audio is encoded to AAC once. Finished chunks survive a crash/retry and are
reused; they are deleted after success or cancellation.
"""

import logging
import os
import shutil
from collections.abc import Mapping, Sequence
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
from app.render.audio import MixTrack, SourceAudio, collect_mix, timeline_speech
from app.render.captions import caption_events, title_events, to_ass
from app.render.plan import (
    Encoder,
    RenderSource,
    build_concat_args,
    build_render_plan,
    chunk_ranges,
    collect_overlays,
    concat_list,
    frame_boundaries,
    pass_offset_ms,
    sample_boundaries,
)
from app.schemas.timeline import Timeline

logger = logging.getLogger(__name__)

MAX_CLIPS_PER_PASS = 40
CONCAT_SHARE = 0.03  # share of the progress bar given to the final join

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
    chunks: int  # 1 = single pass


def _write_subtitles(tl: Timeline, path: Path, clips: range | None = None) -> Path | None:
    """ASS file with the captions (unless muted) and text elements of one render pass, or None
    when nothing is burnt in."""
    events = [] if tl.captions.muted else caption_events(tl)
    titles = title_events(tl)
    if not events and not titles:
        return None
    o = tl.output
    offset = pass_offset_ms(tl, clips)
    path.write_text(
        to_ass(events, tl.captions.style, o.width, o.height, offset, titles), encoding="utf-8"
    )
    return path


def _scaled(on_progress: ProgressFn | None, lo: float, hi: float) -> ProgressFn | None:
    if on_progress is None:
        return None

    async def _p(p: float) -> None:
        await on_progress(lo + (hi - lo) * p)

    return _p


async def _single_pass(
    tl: Timeline,
    sources: dict[str, RenderSource],
    part: Path,
    work_dir: Path,
    encoder: Encoder,
    ffmpeg_bin: str,
    on_progress: ProgressFn | None,
    should_cancel: CancelFn | None,
    mix: Sequence[MixTrack],
) -> int:
    script = work_dir / f"{part.stem}.filtergraph.txt"
    subs = _write_subtitles(tl, work_dir / f"{part.stem}.captions.ass")
    plan = build_render_plan(
        tl, sources, part, script, encoder, mix=mix, overlays=collect_overlays(tl, sources),
        subtitles=subs,
    )  # fmt: skip
    script.write_text(plan.filter_script, encoding="utf-8")
    try:
        await run_ffmpeg(
            ffmpeg_bin,
            plan.args,
            total_ms=plan.total_ms,
            on_progress=on_progress,
            should_cancel=should_cancel,
        )
    finally:
        script.unlink(missing_ok=True)
        if subs is not None:
            subs.unlink(missing_ok=True)
    return 1


async def _chunked(
    tl: Timeline,
    sources: dict[str, RenderSource],
    part: Path,
    chunk_dir: Path,
    encoder: Encoder,
    ffmpeg_bin: str,
    max_clips_per_pass: int,
    on_progress: ProgressFn | None,
    should_cancel: CancelFn | None,
    mix: Sequence[MixTrack],
) -> int:
    chunk_dir.mkdir(parents=True, exist_ok=True)
    frames = frame_boundaries(tl)
    total = frames[-1]
    joined = frozenset(i for i, c in enumerate(tl.main.clips) if c.transition_in)
    ranges = chunk_ranges(len(tl.main.clips), max_clips_per_pass, joined)
    paths: list[Path] = []
    overlays = collect_overlays(tl, sources)
    for k, r in enumerate(ranges):
        chunk = chunk_dir / f"chunk_{k:04d}.mov"
        paths.append(chunk)
        lo = (1 - CONCAT_SHARE) * frames[r.start] / total
        hi = (1 - CONCAT_SHARE) * frames[r.stop] / total
        if chunk.exists():  # finished in an earlier attempt
            logger.info("reusing %s", chunk.name)
            continue
        chunk_part = chunk.with_name(chunk.stem + ".part.mov")
        script = chunk_dir / f"chunk_{k:04d}.filtergraph.txt"
        subs = _write_subtitles(tl, chunk_dir / f"chunk_{k:04d}.captions.ass", r)
        plan = build_render_plan(
            tl, sources, chunk_part, script, encoder, clips=r, kind="chunk", overlays=overlays,
            subtitles=subs,
        )  # fmt: skip
        script.write_text(plan.filter_script, encoding="utf-8")
        try:
            await run_ffmpeg(
                ffmpeg_bin,
                plan.args,
                total_ms=plan.total_ms,
                on_progress=_scaled(on_progress, lo, hi),
                should_cancel=should_cancel,
            )
        except BaseException:
            chunk_part.unlink(missing_ok=True)
            raise
        finally:
            script.unlink(missing_ok=True)
            if subs is not None:
                subs.unlink(missing_ok=True)
        os.replace(chunk_part, chunk)

    list_path = chunk_dir / "concat.txt"
    list_path.write_text(concat_list(paths), encoding="utf-8")
    total_ms = round(total * tl.output.fps.den * 1000 / tl.output.fps.num)
    num, den = tl.output.fps.num, tl.output.fps.den
    mix_script = chunk_dir / "mix.filtergraph.txt"
    concat_args, script_text = build_concat_args(
        list_path,
        part,
        mix=mix,
        total_samples=sample_boundaries(frames, num, den)[-1],
        filter_script_path=mix_script,
    )
    if script_text is not None:
        mix_script.write_text(script_text, encoding="utf-8")
    await run_ffmpeg(
        ffmpeg_bin,
        concat_args,
        total_ms=total_ms,
        on_progress=_scaled(on_progress, 1 - CONCAT_SHARE, 1.0),
        should_cancel=should_cancel,
    )
    return len(ranges)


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
    max_clips_per_pass: int = MAX_CLIPS_PER_PASS,
    speech_by_asset: Mapping[str, Sequence[tuple[int, int]]] | None = None,
) -> RenderOutcome:
    """Render to `output_path`. Writes `<name>.part.mp4` first, renames on success."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)
    part = output_path.with_name(output_path.stem + ".part.mp4")
    chunked = len(tl.main.clips) > max_clips_per_pass
    frames_all = frame_boundaries(tl)
    total_ms_all = round(frames_all[-1] * tl.output.fps.den * 1000 / tl.output.fps.num)
    mix = collect_mix(
        tl,
        {k: SourceAudio(v.path, v.audio_stream) for k, v in sources.items()},
        timeline_speech(tl, speech_by_asset or {}),
        total_ms_all,
    )

    order: list[Encoder]
    if encoder_pref == "x264":
        order = ["x264"]
    elif encoder_pref == "nvenc":
        order = ["nvenc"]
    else:
        order = ["nvenc", "x264"] if await nvenc_available(ffmpeg_bin) else ["x264"]

    fallback_reason: str | None = None
    for i, encoder in enumerate(order):
        # chunks of different encoders must never be mixed in one file
        chunk_dir = work_dir / f"{output_path.stem}.chunks-{encoder}"
        try:
            if chunked:
                n_chunks = await _chunked(
                    tl, sources, part, chunk_dir, encoder, ffmpeg_bin,
                    max_clips_per_pass, on_progress, should_cancel, mix,
                )  # fmt: skip
            else:
                n_chunks = await _single_pass(
                    tl, sources, part, work_dir, encoder, ffmpeg_bin, on_progress,
                    should_cancel, mix,
                )  # fmt: skip
        except FFmpegCancelled:
            part.unlink(missing_ok=True)
            shutil.rmtree(chunk_dir, ignore_errors=True)
            raise
        except FFmpegError as e:
            part.unlink(missing_ok=True)
            if i + 1 < len(order):
                fallback_reason = f"{encoder} failed: {str(e)[-500:]}"
                logger.warning("render with %s failed, falling back: %s", encoder, e)
                shutil.rmtree(chunk_dir, ignore_errors=True)
                continue
            raise  # keep finished chunks: a retry of this job reuses them
        os.replace(part, output_path)
        shutil.rmtree(chunk_dir, ignore_errors=True)
        frames = frame_boundaries(tl)[-1]
        duration_ms = round(frames * tl.output.fps.den * 1000 / tl.output.fps.num)
        return RenderOutcome(encoder, fallback_reason, duration_ms, frames, n_chunks)
    raise AssertionError("unreachable")  # pragma: no cover
