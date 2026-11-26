"""Timeline → FFmpeg command (pure; no I/O except what the caller does with the result).

Algorithm adapted from tkr_backend/app/worker/tasks/render_hls.py::_bake_flat
(see docs/legacy-notes.md §5), rewritten for the magnetic main track:

- one input per clip with fast input seeking (`-ss`/`-t`), so reordered clips
  never force ffmpeg to buffer a whole file;
- clip boundaries are rounded to output frames on the *cumulative* timeline
  position, so rounding never drifts;
- audio is cut to an exact sample count per clip, matching the video frames.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.schemas.timeline import Timeline

AUDIO_RATE = 48_000
Encoder = Literal["nvenc", "x264"]

ENCODER_ARGS: dict[Encoder, list[str]] = {
    "nvenc": [
        "-c:v",
        "h264_nvenc",
        "-preset",
        "p5",
        "-tune",
        "hq",
        "-rc",
        "vbr",
        "-cq",
        "21",
        "-b:v",
        "0",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
    ],
    "x264": [
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
    ],
}


class RenderPlanError(Exception):
    pass


@dataclass(frozen=True)
class RenderSource:
    path: Path
    video_stream: int | None
    audio_stream: int | None


@dataclass(frozen=True)
class RenderPlan:
    args: list[str]  # ffmpeg args (without the binary); filter graph is in `filter_script`
    filter_script: str
    total_frames: int
    total_ms: int


def _round_div(a: int, b: int) -> int:
    """round(a / b) for non-negative ints, half up."""
    return (2 * a + b) // (2 * b)


def frame_boundaries(tl: Timeline) -> list[int]:
    """Cumulative clip boundaries in output frames: [0, f1, f2, ..., f_n]."""
    num, den = tl.output.fps.num, tl.output.fps.den
    out = [0]
    cum_ms = 0
    for c in tl.main.clips:
        cum_ms += c.duration_ms
        out.append(_round_div(cum_ms * num, 1000 * den))
    return out


def sample_boundaries(frames: list[int], num: int, den: int) -> list[int]:
    return [_round_div(f * den * AUDIO_RATE, num) for f in frames]


def build_render_plan(
    tl: Timeline,
    sources: dict[str, RenderSource],
    output_path: Path,
    filter_script_path: Path,
    encoder: Encoder,
) -> RenderPlan:
    if not tl.main.clips:
        raise RenderPlanError("timeline is empty")
    w, h = tl.output.width, tl.output.height
    num, den = tl.output.fps.num, tl.output.fps.den
    rate = f"{num}/{den}"
    frames = frame_boundaries(tl)
    samples = sample_boundaries(frames, num, den)

    inputs: list[str] = []
    graph: list[str] = []
    pairs: list[str] = []
    for i, clip in enumerate(tl.main.clips):
        src = sources.get(clip.asset_id)
        if src is None:
            raise RenderPlanError(f"no source file for asset {clip.asset_id}")
        n_frames = frames[i + 1] - frames[i]
        n_samples = samples[i + 1] - samples[i]
        if n_frames <= 0:  # guaranteed by Timeline.min_clip_ms, kept as a safety net
            raise RenderPlanError(f"clip {clip.id} rounds to zero frames")
        # read a little past the end; trim/atrim below decide the exact length
        dur_s = n_frames * den / num + 0.5
        inputs += ["-ss", f"{clip.in_ms / 1000:.3f}", "-t", f"{dur_s:.3f}", "-i", str(src.path)]

        if src.video_stream is not None:
            graph.append(
                f"[{i}:{src.video_stream}]setpts=PTS-STARTPTS,"
                f"scale={w}:{h}:force_original_aspect_ratio=decrease,"
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,"
                f"fps={rate},tpad=stop=-1:stop_mode=clone,trim=end_frame={n_frames},"
                f"setpts=PTS-STARTPTS,format=yuv420p[v{i}]"
            )
        else:
            graph.append(
                f"color=c=black:s={w}x{h}:r={rate},trim=end_frame={n_frames},"
                f"setsar=1,format=yuv420p[v{i}]"
            )
        afmt = f"aformat=sample_fmts=fltp:sample_rates={AUDIO_RATE}:channel_layouts=stereo"
        if src.audio_stream is not None:
            graph.append(
                f"[{i}:{src.audio_stream}]asetpts=PTS-STARTPTS,aresample={AUDIO_RATE},{afmt},"
                f"apad,atrim=end_sample={n_samples},asetpts=PTS-STARTPTS[a{i}]"
            )
        else:
            graph.append(
                f"anullsrc=r={AUDIO_RATE}:cl=stereo,{afmt},atrim=end_sample={n_samples}[a{i}]"
            )
        pairs.append(f"[v{i}][a{i}]")

    graph.append(f"{''.join(pairs)}concat=n={len(pairs)}:v=1:a=1[outv][outa]")
    script = ";\n".join(graph)

    args = [
        *inputs,
        "-/filter_complex",
        str(filter_script_path),
        "-map",
        "[outv]",
        "-map",
        "[outa]",
        *ENCODER_ARGS[encoder],
        "-r",
        rate,
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        str(AUDIO_RATE),
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output_path),
    ]
    total_ms = _round_div(frames[-1] * den * 1000, num)
    return RenderPlan(args=args, filter_script=script, total_frames=frames[-1], total_ms=total_ms)
