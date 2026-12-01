"""Timeline → FFmpeg command (pure; no I/O except what the caller does with the result).

Algorithm adapted from tkr_backend/app/worker/tasks/render_hls.py::_bake_flat
(see docs/legacy-notes.md §5), rewritten for the magnetic main track:

- one input per clip with fast input seeking (`-ss`/`-t`), so reordered clips
  never force ffmpeg to buffer a whole file;
- clip boundaries are rounded to output frames on the *cumulative* timeline
  position, so rounding never drifts;
- audio is cut to an exact sample count per clip, matching the video frames;
- long timelines are rendered in chunks of consecutive clips and then joined
  (see app/render/runner.py), so ffmpeg never opens hundreds of inputs at once.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from app.render.audio import MixTrack, mix_graph
from app.render.captions import ass_filter
from app.schemas.timeline import Animation, ClipEffects, Timeline, Transform

AUDIO_RATE = 48_000
AAC_BITRATE = "192k"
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


def clip_frames(tl: Timeline) -> list[tuple[int, int]]:
    """[start, end) of each main clip in output frames, rounded on the timeline position (so
    rounding never drifts). With v7 transitions a clip starts before the previous one ends."""
    num, den = tl.output.fps.num, tl.output.fps.den

    def f(ms: int) -> int:
        return _round_div(ms * num, 1000 * den)

    return [(f(p.start_ms), f(p.end_ms)) for p in tl.placed()]


def frame_boundaries(tl: Timeline) -> list[int]:
    """Start frame of each main clip, then the last frame: [s0, s1, ..., total]. Without
    transitions these are the cumulative clip boundaries."""
    spans = clip_frames(tl)
    return [a for a, _ in spans] + ([spans[-1][1]] if spans else [0])


def sample_boundaries(frames: list[int], num: int, den: int) -> list[int]:
    return [_round_div(f * den * AUDIO_RATE, num) for f in frames]


OutputKind = Literal["final", "chunk"]


@dataclass(frozen=True)
class Overlay:
    """A full-frame cutaway (b-roll) covering output frames [start_frame, end_frame)."""

    path: Path
    video_stream: int
    in_ms: int
    start_frame: int
    end_frame: int
    still: bool = False
    transform: Transform | None = None  # None = full frame (cutaway)
    animation_in: Animation | None = None  # v7 (E5d)
    animation_out: Animation | None = None


def collect_overlays(tl: Timeline, sources: dict[str, RenderSource]) -> list[Overlay]:
    """Video-track items as frame ranges, in stacking order (later ones cover earlier ones)."""
    num, den = tl.output.fps.num, tl.output.fps.den
    total = frame_boundaries(tl)[-1]
    out: list[Overlay] = []
    for track in tl.tracks:
        if track.kind != "video":
            continue
        for item in track.items:
            src = sources.get(item.asset_id)
            start = tl.item_start_ms(item)
            sf = _round_div(start * num, 1000 * den)
            ef = min(total, _round_div((start + item.duration_ms) * num, 1000 * den))
            if src is None or src.video_stream is None or ef <= sf:
                continue
            still = tl.assets[item.asset_id].still
            out.append(
                Overlay(
                    src.path,
                    src.video_stream,
                    item.in_ms,
                    sf,
                    ef,
                    still,
                    item.transform,
                    item.animation_in,
                    item.animation_out,
                )
            )
    return out


def pass_offset_ms(tl: Timeline, clips: range | None) -> int:
    """Timeline time (ms) at which a render pass over `clips` starts (exact frame start)."""
    if not clips:
        return 0
    f0 = frame_boundaries(tl)[clips.start]
    return _round_div(f0 * tl.output.fps.den * 1000, tl.output.fps.num)


def fit_chain(src: str, out: str, w: int, h: int, fit: str, frame_x: float, tail: str) -> list[str]:
    """Filter statements putting picture `src` into a w×h frame, then `tail`, as label `out`.

    contain: whole picture, black bars. cover: fill and crop (frame_x picks the horizontal part).
    blur: whole picture over a blurred, cropped copy of itself (blurred at 1/8 size: cheap).
    """
    if fit == "cover":
        return [
            f"{src}scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}:x=(iw-ow)*{frame_x:.4f}:y=(ih-oh)/2,setsar=1,{tail}{out}"
        ]
    if fit == "blur":
        p = out.strip("[]")
        bw, bh = max(2, w // 16 * 2), max(2, h // 16 * 2)
        return [
            f"{src}split[{p}_a][{p}_b]",
            f"[{p}_a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            # radius scaled to the frame: a fixed one is rejected on small frames (chroma planes)
            f"scale={bw}:{bh},boxblur=lr='min(w\\,h)/10':lp=2:cr='min(cw\\,ch)/10':cp=2,"
            f"scale={w}:{h},setsar=1[{p}_bg]",
            f"[{p}_b]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[{p}_fg]",
            f"[{p}_bg][{p}_fg]overlay=(W-w)/2:(H-h)/2,setsar=1,{tail}{out}",
        ]
    return [
        f"{src}scale={w}:{h}:force_original_aspect_ratio=decrease,"
        f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,{tail}{out}"
    ]


def warmth_kelvin(warmth: float) -> int:
    """-1 cold .. 1 warm → colour temperature for FFmpeg (lower = more orange)."""
    return round(6500 - 2500 * warmth) if warmth >= 0 else round(6500 - 3500 * warmth)


def effects_chain(fx: ClipEffects | None, w: int, h: int, n_frames: int, rate: str) -> str:
    """Filters (each ending with ",") for a clip's v7 effects, run on the fitted w×h picture
    after its frames are trimmed: slow zoom first, then colour, blur, vignette."""
    if fx is None:
        return ""
    out = ""
    z = fx.zoom
    if z is not None:
        last = max(1, n_frames - 1)

        def lerp(a: float, b: float) -> str:
            return f"({a:.4f}+({b - a:.4f})*on/{last})"

        zoom = lerp(z.from_scale, z.to_scale)
        cx, cy = lerp(z.from_x, z.to_x), lerp(z.from_y, z.to_y)
        # 2× first: zoompan moves in whole pixels, so it would shake at the output size
        out += (
            f"scale={2 * w}:{2 * h},zoompan=z='{zoom}':"
            f"x='max(0\\,min(iw-iw/zoom\\,{cx}*iw-iw/zoom/2))':"
            f"y='max(0\\,min(ih-ih/zoom\\,{cy}*ih-ih/zoom/2))':"
            f"d=1:s={w}x{h}:fps={rate},setsar=1,setpts=PTS-STARTPTS,"
        )
    c = fx.color
    if c is not None and (c.brightness, c.contrast, c.saturation) != (0, 1, 1):
        out += (
            f"eq=brightness={c.brightness:.3f}:contrast={c.contrast:.3f}:"
            f"saturation={c.saturation:.3f},"
        )
    if c is not None and c.warmth:
        out += f"colortemperature=temperature={warmth_kelvin(c.warmth)},"
    if fx.blur:
        out += f"gblur=sigma={fx.blur * h / 90:.2f},"
    if fx.vignette:
        out += f"vignette=angle={fx.vignette * 0.9:.3f},"
    return out


# where a sliding picture starts / ends, as a fraction of the frame: (dx, dy). A full-frame
# cutaway slides the whole width (it pushes in); a small overlay only a little.
ITEM_SLIDE: dict[str, tuple[float, float]] = {
    "slide_up": (0, 1), "slide_down": (0, -1), "slide_left": (1, 0), "slide_right": (-1, 0),
}  # fmt: skip


def item_motion(
    o: Overlay, f0: int, num: int, den: int, base_x: str, base_y: str
) -> tuple[str, str, str]:
    """v7 (E5d) animations of a video-track item in this pass: (alpha fades to add to its
    stream, x expression, y expression) for the overlay filter. Times are pass seconds."""
    ts = (o.start_frame - f0) * den / num
    te = (o.end_frame - f0) * den / num
    half = (te - ts) / 2
    a = min(o.animation_in.duration_ms / 1000, half) if o.animation_in else 0
    b = min(o.animation_out.duration_ms / 1000, half) if o.animation_out else 0
    fades = ""
    if a:
        fades += f",fade=t=in:st={ts:.4f}:d={a:.4f}:alpha=1"
    if b:
        fades += f",fade=t=out:st={te - b:.4f}:d={b:.4f}:alpha=1"
    x, y = base_x, base_y
    reach = 1.0 if o.transform is None else 0.15
    for an, d, ramp in (
        (o.animation_in, a, f"(1-clip((t-{ts:.4f})/{max(a, 0.001):.4f},0,1))"),
        (o.animation_out, b, f"clip((t-{te - b:.4f})/{max(b, 0.001):.4f},0,1)"),
    ):
        if an is None or not d or an.kind not in ITEM_SLIDE:
            continue
        dx, dy = ITEM_SLIDE[an.kind]
        if dx:
            x += f"+{dx * reach:.3f}*W*{ramp}"
        if dy:
            y += f"+{dy * reach:.3f}*H*{ramp}"
    return fades, x, y


def chunk_ranges(
    n_clips: int, max_per_chunk: int, joined: frozenset[int] = frozenset()
) -> list[range]:
    """Split clip indexes 0..n-1 into consecutive ranges of at most `max_per_chunk`. A clip in
    `joined` (it has a transition in) stays in the same range as the clip before it, so a
    range may grow past the limit rather than cut a transition in two."""
    if max_per_chunk < 1:
        raise ValueError("max_per_chunk must be >= 1")
    out: list[range] = []
    start = 0
    for i in range(1, n_clips + 1):
        if i == n_clips or (i - start >= max_per_chunk and i not in joined):
            out.append(range(start, i))
            start = i
    return out


XFADE: dict[str, str] = {
    "dissolve": "fade", "dip_black": "fadeblack", "dip_white": "fadewhite",
    "slide_left": "slideleft", "slide_right": "slideright", "slide_up": "slideup",
    "wipe": "wipeleft", "zoom": "zoomin",
}  # fmt: skip


def build_render_plan(
    tl: Timeline,
    sources: dict[str, RenderSource],
    output_path: Path,
    filter_script_path: Path,
    encoder: Encoder,
    *,
    clips: range | None = None,
    kind: OutputKind = "final",
    mix: Sequence[MixTrack] = (),
    overlays: Sequence[Overlay] = (),
    subtitles: Path | None = None,
) -> RenderPlan:
    """Plan an ffmpeg run for `clips` (default: all) of the main track.

    Frame/sample boundaries always come from the WHOLE timeline, so rendering a
    timeline in chunks gives exactly the same lengths as a single pass.

    kind="final": H.264 + AAC in MP4 (the deliverable).
    kind="chunk": H.264 + PCM in MOV (intermediate; audio is encoded once at the concat step,
    so chunk joins have no AAC priming gaps).
    `subtitles`: ASS file burnt in last, with times relative to this pass (see pass_offset_ms).
    """
    if not tl.main.clips:
        raise RenderPlanError("timeline is empty")
    idx = clips if clips is not None else range(len(tl.main.clips))
    if len(idx) == 0 or idx.start < 0 or idx.stop > len(tl.main.clips):
        raise RenderPlanError(f"invalid clip range {idx}")
    if mix and (kind != "final" or len(idx) != len(tl.main.clips)):
        raise RenderPlanError("audio tracks are mixed in the final pass only")
    w, h = tl.output.width, tl.output.height
    num, den = tl.output.fps.num, tl.output.fps.den
    rate = f"{num}/{den}"
    spans = clip_frames(tl)
    frames = frame_boundaries(tl)
    samples = sample_boundaries(frames, num, den)

    def smp(frame: int) -> int:  # audio sample at an output frame
        return _round_div(frame * den * AUDIO_RATE, num)

    inputs: list[str] = []
    graph: list[str] = []
    pairs: list[str] = []
    for j, i in enumerate(idx):  # j: ffmpeg input index, i: clip index in the timeline
        clip = tl.main.clips[i]
        src = sources.get(clip.asset_id)
        if src is None:
            raise RenderPlanError(f"no source file for asset {clip.asset_id}")
        n_frames = spans[i][1] - spans[i][0]
        n_samples = smp(spans[i][1]) - smp(spans[i][0])
        if n_frames <= 0:  # guaranteed by Timeline.min_clip_ms, kept as a safety net
            raise RenderPlanError(f"clip {clip.id} rounds to zero frames")
        # read a little past the end; trim/atrim below decide the exact length
        dur_s = n_frames * den / num + 0.5
        inputs += ["-ss", f"{clip.in_ms / 1000:.3f}", "-t", f"{dur_s:.3f}", "-i", str(src.path)]

        if src.video_stream is not None:
            graph.append(f"[{j}:{src.video_stream}]setpts=PTS-STARTPTS[vin{j}]")
            graph += fit_chain(
                f"[vin{j}]", f"[v{j}]", w, h, tl.output.fit, clip.frame_x,
                f"fps={rate},tpad=stop=-1:stop_mode=clone,trim=end_frame={n_frames},"
                f"setpts=PTS-STARTPTS,{effects_chain(clip.effects, w, h, n_frames, rate)}"
                "format=yuv420p",
            )  # fmt: skip
        else:
            graph.append(
                f"color=c=black:s={w}x{h}:r={rate},trim=end_frame={n_frames},"
                f"setsar=1,format=yuv420p[v{j}]"
            )
        afmt = f"aformat=sample_fmts=fltp:sample_rates={AUDIO_RATE}:channel_layouts=stereo"
        vol = f",volume={clip.volume_db:.2f}dB" if clip.volume_db else ""
        if src.audio_stream is not None:
            graph.append(
                f"[{j}:{src.audio_stream}]asetpts=PTS-STARTPTS,aresample={AUDIO_RATE},{afmt},"
                f"apad,atrim=end_sample={n_samples},asetpts=PTS-STARTPTS{vol}[a{j}]"
            )
        else:
            graph.append(
                f"anullsrc=r={AUDIO_RATE}:cl=stereo,{afmt},atrim=end_sample={n_samples}[a{j}]"
            )
        pairs.append(f"[v{j}][a{j}]")

    # b-roll cutaways that fall inside this pass's frame window [f0, f1)
    f0, f1 = frames[idx.start], frames[idx.stop]
    active = [(max(o.start_frame, f0), min(o.end_frame, f1), o) for o in overlays]
    active = [(a, b, o) for a, b, o in active if b > a]

    cat_a = "maina" if mix else "outa"
    vout = "subin" if subtitles is not None else "outv"  # last label before captions
    cat_v = "catv" if active else vout
    fades = [(j, i) for j, i in enumerate(idx) if j and tl.main.clips[i].transition_in]
    if not fades:
        graph.append(f"{''.join(pairs)}concat=n={len(pairs)}:v=1:a=1[{cat_v}][{cat_a}]")
    else:
        # v7: clip by clip; a clip with a transition comes in over the end of what came before
        # (xfade / acrossfade), the others are joined with a plain concat
        acc_v, acc_a = "v0", "a0"
        for j, i in enumerate(idx):
            if j == 0:
                continue
            last = j == len(idx) - 1
            ov, oa = (cat_v, cat_a) if last else (f"xv{j}", f"xa{j}")
            t = tl.main.clips[i].transition_in
            overlap = spans[i - 1][1] - spans[i][0]
            if t is None or overlap <= 0:
                graph.append(f"[{acc_v}][{acc_a}][v{j}][a{j}]concat=n=2:v=1:a=1[{ov}][{oa}]")
            else:
                off = (spans[i][0] - frames[idx.start]) * den / num
                graph.append(
                    f"[{acc_v}][v{j}]xfade=transition={XFADE[t.kind]}:"
                    f"duration={overlap * den / num:.6f}:offset={off:.6f}[{ov}]"
                )
                ns = smp(spans[i - 1][1]) - smp(spans[i][0])
                graph.append(f"[{acc_a}][a{j}]acrossfade=ns={ns}:c1=tri:c2=tri[{oa}]")
            acc_v, acc_a = ov, oa
        if len(idx) == 1:  # nothing to join (cannot happen with a transition, kept for safety)
            graph.append(f"[v0][a0]concat=n=1:v=1:a=1[{cat_v}][{cat_a}]")
    base = cat_v
    for n_ov, (a, b, o) in enumerate(active):
        k = len(idx) + n_ov
        n = b - a
        src_ms = o.in_ms + _round_div((a - o.start_frame) * den * 1000, num)
        if o.still:  # one picture, repeated for the whole item
            inputs += ["-loop", "1", "-framerate", rate, "-t", f"{n * den / num + 0.5:.3f}",
                       "-i", str(o.path)]  # fmt: skip
        else:
            inputs += ["-ss", f"{src_ms / 1000:.3f}", "-t", f"{n * den / num + 0.5:.3f}",
                       "-i", str(o.path)]  # fmt: skip
        graph.append(f"[{k}:{o.video_stream}]setpts=PTS-STARTPTS[ovin{n_ov}]")
        timing = (
            f"fps={rate},tpad=stop=-1:stop_mode=clone,trim=end_frame={n},"
            f"setpts=PTS-STARTPTS+{a - f0}/({rate})/TB"
        )
        tf = o.transform
        animated = o.animation_in is not None or o.animation_out is not None
        if tf is None:  # full-frame cutaway
            afade, mx, my = item_motion(o, f0, num, den, "0", "0")
            fmt = "yuva420p" if animated else "yuv420p"
            graph += fit_chain(f"[ovin{n_ov}]", f"[ov{n_ov}]", w, h, tl.output.fit, 0.5,
                               f"{timing},format={fmt}{afade}")  # fmt: skip
            place = f":x='{mx}':y='{my}'" if (mx, my) != ("0", "0") else ""
        else:  # overlay: scaled to `scale` of the frame width, alpha kept (PNG logos)
            ow = max(2, round(w * tf.scale / 2) * 2)
            flip = (",hflip" if tf.flip_h else "") + (",vflip" if tf.flip_v else "")
            rot = ""
            if tf.rotation:  # rotate around the centre; the corners it uncovers stay transparent
                ang = f"{tf.rotation:.3f}*PI/180"
                rot = f",rotate=a={ang}:c=none:ow=rotw({ang}):oh=roth({ang})"
            alpha = f",colorchannelmixer=aa={tf.opacity:.3f}" if tf.opacity < 1 else ""
            afade, mx, my = item_motion(
                o, f0, num, den, f"{w * tf.x:.1f}-w/2", f"{h * tf.y:.1f}-h/2"
            )
            graph.append(f"[ovin{n_ov}]scale={ow}:-2,setsar=1,format=yuva420p{flip}{rot}{alpha},"
                         f"{timing}{afade}[ov{n_ov}]")  # fmt: skip
            place = f":x='{mx}':y='{my}'" if animated else f":x={mx}:y={my}"
        out_v = vout if n_ov == len(active) - 1 else f"base{n_ov}"
        graph.append(
            f"[{base}][ov{n_ov}]overlay=eof_action=pass{place}:"
            f"enable='between(n,{a - f0},{b - f0 - 1})'[{out_v}]"
        )
        base = out_v
    if subtitles is not None:
        graph.append(f"[{vout}]{ass_filter(subtitles)}[outv]")
    if mix:
        mix_inputs, mix_filters = mix_graph(mix, len(idx) + len(active), cat_a, samples[-1], "outa")
        inputs += mix_inputs
        graph += mix_filters
    script = ";\n".join(graph)

    if kind == "final":
        audio = ["-c:a", "aac", "-b:a", AAC_BITRATE, "-ar", str(AUDIO_RATE)]
        container = ["-movflags", "+faststart", "-f", "mp4"]
    else:
        audio = ["-c:a", "pcm_s16le", "-ar", str(AUDIO_RATE)]
        container = ["-f", "mov"]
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
        *audio,
        *container,
        str(output_path),
    ]
    n_frames_total = frames[idx.stop] - frames[idx.start]
    total_ms = _round_div(n_frames_total * den * 1000, num)
    return RenderPlan(
        args=args, filter_script=script, total_frames=n_frames_total, total_ms=total_ms
    )


def concat_list(chunk_paths: list[Path]) -> str:
    """Content of an ffmpeg concat-demuxer list file."""
    lines = []
    for p in chunk_paths:
        # concat-demuxer quoting: ' inside a quoted path becomes '\''
        path = p.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{path}'")
    return "\n".join(lines) + "\n"


def build_concat_args(
    list_path: Path,
    output_path: Path,
    *,
    mix: Sequence[MixTrack] = (),
    total_samples: int = 0,
    filter_script_path: Path | None = None,
) -> tuple[list[str], str | None]:
    """Join chunk files: copy video, encode the continuous PCM audio to AAC once.

    With `mix`, audio tracks are mixed under the joined main audio in this same pass.
    Returns (args, filter script text or None).
    """
    extra_inputs: list[str] = []
    audio_map = "0:a:0"
    script: str | None = None
    graph_args: list[str] = []
    if mix:
        if filter_script_path is None:
            raise RenderPlanError("filter_script_path is required when mixing")
        extra_inputs, filters = mix_graph(mix, 1, "0:a:0", total_samples, "outa")
        script = ";\n".join(filters)
        graph_args = ["-/filter_complex", str(filter_script_path)]
        audio_map = "[outa]"
    return [
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(list_path),
        *extra_inputs,
        *graph_args,
        "-map",
        "0:v:0",
        "-map",
        audio_map,
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        AAC_BITRATE,
        "-ar",
        str(AUDIO_RATE),
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output_path),
    ], script
