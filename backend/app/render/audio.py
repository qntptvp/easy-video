"""Audio-track mixing for render (schema v2): item volume and fades, track volume,
ducking under speech, summed with the main track's audio.

Everything is deterministic: ducking uses the speech intervals found by local
analysis (VAD), mapped onto the timeline — no sidechain compressor.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.schemas.timeline import Timeline

AUDIO_RATE = 48_000
DUCK_MERGE_GAP_MS = 400  # pauses shorter than this do not bring the music back up

Interval = tuple[int, int]


def db_to_gain(db: float) -> float:
    return float(10 ** (db / 20))


def timeline_speech(
    tl: Timeline, speech_by_asset: Mapping[str, Sequence[Interval]]
) -> list[Interval]:
    """Speech intervals in TIMELINE ms (main track), from per-asset source-time speech."""
    out: list[Interval] = []
    for p in tl.placed():
        c = p.clip
        for s, e in speech_by_asset.get(c.asset_id, ()):
            s, e = max(s, c.in_ms), min(e, c.out_ms)
            if e > s:
                out.append((p.start_ms + s - c.in_ms, p.start_ms + e - c.in_ms))
    return out


def merge_intervals(intervals: Sequence[Interval], gap_ms: int) -> list[Interval]:
    out: list[Interval] = []
    for s, e in sorted(intervals):
        if out and s - out[-1][1] <= gap_ms:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def duck_intervals(speech: Sequence[Interval], fade_ms: int) -> list[Interval]:
    """Intervals during which the music is held down (ramps of fade_ms sit outside them)."""
    return merge_intervals(speech, max(DUCK_MERGE_GAP_MS, 2 * fade_ms))


def duck_gain(t_ms: float, held: Sequence[Interval], under_db: float, fade_ms: int) -> float:
    """Linear gain of a ducked track at timeline time t (reference for tests and preview)."""
    f = max(fade_ms, 1)
    w = 0.0
    for a, b in held:
        up = min(max((t_ms - (a - f)) / f, 0.0), 1.0)
        down = min(max(((b + f) - t_ms) / f, 0.0), 1.0)
        w += up * down
    return 1 - (1 - db_to_gain(under_db)) * min(w, 1.0)


def duck_expr(held: Sequence[Interval], under_db: float, fade_ms: int) -> str:
    """The same envelope as an ffmpeg `volume` expression in t (seconds)."""
    f = max(fade_ms, 1) / 1000
    depth = 1 - db_to_gain(under_db)
    terms = [
        f"clip((t-{(a / 1000) - f:.3f})/{f:.3f},0,1)*clip(({(b / 1000) + f:.3f}-t)/{f:.3f},0,1)"
        for a, b in held
    ]
    return f"1-{depth:.5f}*min(1,{'+'.join(terms)})" if terms else "1"


@dataclass(frozen=True)
class MixItem:
    path: Path
    audio_stream: int
    in_ms: int
    dur_ms: int  # already cut at the end of the timeline
    start_ms: int
    gain_db: float
    fade_in_ms: int
    fade_out_ms: int


@dataclass(frozen=True)
class MixTrack:
    items: list[MixItem]
    gain_db: float
    duck: tuple[list[Interval], float, int] | None  # (held intervals, under_db, fade_ms)


@dataclass(frozen=True)
class SourceAudio:
    path: Path
    audio_stream: int | None


def collect_mix(
    tl: Timeline,
    sources: Mapping[str, SourceAudio],
    speech_tl: Sequence[Interval],
    total_ms: int,
) -> list[MixTrack]:
    """Tracks that will actually be heard: not muted, with items inside the timeline."""
    out: list[MixTrack] = []
    for track in tl.tracks:
        if track.muted:
            continue
        items: list[MixItem] = []
        for it in track.items:
            src = sources.get(it.asset_id)
            start = tl.item_start_ms(it)
            dur = min(it.duration_ms, total_ms - start)
            if src is None or src.audio_stream is None or dur <= 0:
                continue
            items.append(MixItem(src.path, src.audio_stream, it.in_ms, dur, start,
                                 it.volume_db, it.fade_in_ms, it.fade_out_ms))  # fmt: skip
        if not items:
            continue
        duck = None
        if track.ducking is not None:
            held = duck_intervals(speech_tl, track.ducking.fade_ms)
            if held:
                duck = (held, track.ducking.under_speech_db, track.ducking.fade_ms)
        out.append(MixTrack(items, track.volume_db, duck))
    return out


def _samples(ms: int) -> int:
    return ms * AUDIO_RATE // 1000


def mix_graph(
    tracks: Sequence[MixTrack], first_input: int, main_label: str, total_samples: int, out: str
) -> tuple[list[str], list[str]]:
    """ffmpeg inputs and filter chains that mix `tracks` under `[main_label]` into `[out]`."""
    inputs: list[str] = []
    graph: list[str] = []
    fmt = f"aformat=sample_fmts=fltp:sample_rates={AUDIO_RATE}:channel_layouts=stereo"
    k = first_input
    track_labels: list[str] = []
    for ti, track in enumerate(tracks):
        item_labels: list[str] = []
        for ii, it in enumerate(track.items):
            inputs += ["-ss", f"{it.in_ms / 1000:.3f}", "-t", f"{it.dur_ms / 1000 + 0.5:.3f}",
                       "-i", str(it.path)]  # fmt: skip
            chain = [
                f"[{k}:{it.audio_stream}]asetpts=PTS-STARTPTS", f"aresample={AUDIO_RATE}", fmt,
                "apad", f"atrim=end_sample={_samples(it.dur_ms)}", "asetpts=PTS-STARTPTS",
            ]  # fmt: skip
            if it.fade_in_ms:
                chain.append(f"afade=t=in:st=0:d={it.fade_in_ms / 1000:.3f}")
            if it.fade_out_ms:
                st = max(0, it.dur_ms - it.fade_out_ms) / 1000
                chain.append(f"afade=t=out:st={st:.3f}:d={it.fade_out_ms / 1000:.3f}")
            if it.gain_db:
                chain.append(f"volume={it.gain_db:.2f}dB")
            if it.start_ms:
                chain.append(f"adelay=delays={_samples(it.start_ms)}S:all=1")
            label = f"t{ti}i{ii}"
            graph.append(",".join(chain) + f"[{label}]")
            item_labels.append(f"[{label}]")
            k += 1
        chain = []
        if len(item_labels) > 1:
            chain.append(f"amix=inputs={len(item_labels)}:normalize=0:duration=longest")
        if track.duck is not None:
            held, under_db, fade_ms = track.duck
            chain.append(f"volume=eval=frame:volume='{duck_expr(held, under_db, fade_ms)}'")
        if track.gain_db:
            chain.append(f"volume={track.gain_db:.2f}dB")
        chain.append("anull")
        graph.append("".join(item_labels) + ",".join(chain) + f"[trk{ti}]")
        track_labels.append(f"[trk{ti}]")
    n = len(track_labels) + 1
    graph.append(
        f"[{main_label}]{''.join(track_labels)}amix=inputs={n}:normalize=0:duration=first,"
        f"alimiter=limit=0.98:level=disabled,atrim=end_sample={total_samples},{fmt}[{out}]"
    )
    return inputs, graph
