"""v7: transitions between main clips (docs/editor-next-proposal.md A1)."""

from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.operations import OperationError
from app.operations.context import OpContext, sequential_ids
from app.operations.timeline_ops import apply_operation
from app.render.plan import RenderSource, chunk_ranges, clip_frames, frame_boundaries
from app.render.runner import render_timeline
from app.schemas.operations import CutRange, SetTransition, SplitClip, TrimClip
from app.schemas.timeline import (
    SCHEMA_VERSION,
    AssetRef,
    Clip,
    MainTrack,
    OutputSettings,
    Rational,
    Timeline,
    Transition,
)
from app.services.migrations import load_timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel, probe

REF = AssetRef(duration_ms=10_000, has_video=True, has_audio=True, width=320, height=240)


def _tl(*clips: Clip) -> Timeline:
    return Timeline(
        output=OutputSettings(width=320, height=180, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": REF},
        main=MainTrack(clips=clips),
    )


def _clip(n: int, a: int, b: int, t: Transition | None = None) -> Clip:
    return Clip(id=f"clp_{n:04d}", asset_id="ast_AAAA", in_ms=a, out_ms=b, transition_in=t)


CTX = OpContext(new_id=sequential_ids())


def test_clips_overlap_by_the_transition() -> None:
    tl = _tl(_clip(1, 0, 2000), _clip(2, 3000, 5000, Transition(kind="dissolve", duration_ms=500)))
    spans = [(p.start_ms, p.end_ms) for p in tl.placed()]
    assert spans == [(0, 2000), (1500, 3500)]
    assert tl.duration_ms == 3500
    assert frame_boundaries(tl) == [0, 45, 105] and clip_frames(tl) == [(0, 60), (45, 105)]


def test_invalid_transitions_are_rejected() -> None:
    with pytest.raises(ValueError, match="first clip"):
        _tl(_clip(1, 0, 2000, Transition(kind="dissolve", duration_ms=500)))
    with pytest.raises(ValueError, match="longer than half"):
        _tl(_clip(1, 0, 600), _clip(2, 1000, 3000, Transition(kind="zoom", duration_ms=400)))


def test_set_transition_operation() -> None:
    tl = _tl(_clip(1, 0, 2000), _clip(2, 3000, 5000))
    op = SetTransition(clip_id="clp_0002", kind="dip_black", duration_ms=600)
    out = apply_operation(tl, op, CTX)
    assert out.main.clips[1].transition_in == Transition(kind="dip_black", duration_ms=600)
    assert out.duration_ms == 3400
    with pytest.raises(OperationError) as e:
        apply_operation(tl, SetTransition(clip_id="clp_0001", kind="wipe"), CTX)
    assert e.value.code == "first_clip"
    with pytest.raises(OperationError) as e:
        apply_operation(tl, SetTransition(clip_id="clp_0002", kind="wipe", duration_ms=1500), CTX)
    assert e.value.code == "transition_too_long" and e.value.details["max_ms"] == 1000
    off = apply_operation(out, SetTransition(clip_id="clp_0002", kind=None), CTX)
    assert off.main.clips[1].transition_in is None and off.duration_ms == 4000


def test_edits_keep_transitions_valid() -> None:
    t = Transition(kind="dissolve", duration_ms=800)
    tl = _tl(_clip(1, 0, 2000), _clip(2, 3000, 5000, t))
    # the clip before gets short: the transition shrinks to half of it
    short = apply_operation(tl, TrimClip(clip_id="clp_0001", out_ms=1000), CTX)
    assert short.main.clips[1].transition_in == Transition(kind="dissolve", duration_ms=500)
    # split: the right part is a straight cut, the left part keeps the transition
    split = apply_operation(tl, SplitClip(at_ms=3000), CTX)
    assert [c.transition_in for c in split.main.clips] == [None, t, None]
    # cutting away the start of the clip removes its transition
    cut = apply_operation(tl, CutRange(start_ms=1500, end_ms=2500), CTX)
    assert all(c.transition_in is None for c in cut.main.clips)


def test_chunks_never_split_a_transition() -> None:
    assert chunk_ranges(5, 2, frozenset({2})) == [range(0, 3), range(3, 5)]
    assert chunk_ranges(5, 2) == [range(0, 2), range(2, 4), range(4, 5)]


def test_v6_timeline_loads_as_current() -> None:
    data = _tl(_clip(1, 0, 2000)).model_dump(mode="json")
    data["schema_version"] = 6
    assert load_timeline(data).schema_version == SCHEMA_VERSION


needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


@pytest.mark.ffmpeg
@needs_ffmpeg
@pytest.mark.parametrize("chunk", [40, 1])
async def test_render_with_transitions(tmp_path: Path, chunk: int) -> None:
    """red 0–1 s, green over a 0.4 s dissolve, blue after a 0.4 s dip to black: the video is
    0.8 s shorter, exact in frames and audio, also when rendered clip by clip in chunks."""
    src = make_color_video(tmp_path / "rgb.mp4", ["red", "green", "blue"])
    p = await probe_file(FFPROBE or "ffprobe", src)
    tl = Timeline(
        output=OutputSettings(width=320, height=180, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": p.ref},
        main=MainTrack(
            clips=(
                Clip(id="clp_0001", asset_id="ast_AAAA", in_ms=0, out_ms=1000),
                Clip(id="clp_0002", asset_id="ast_AAAA", in_ms=1000, out_ms=2000,
                     transition_in=Transition(kind="dissolve", duration_ms=400)),
                Clip(id="clp_0003", asset_id="ast_AAAA", in_ms=2000, out_ms=3000,
                     transition_in=Transition(kind="dip_black", duration_ms=400)),
            )
        ),
    )  # fmt: skip
    out = tmp_path / "out.mp4"
    res = await render_timeline(
        tl, {"ast_AAAA": RenderSource(src, p.video_stream, p.audio_stream)}, out,
        tmp_path / "work", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264",
        max_clips_per_pass=chunk,
    )  # fmt: skip
    assert res.frames == 66 and res.chunks == 1  # 3 s − 2 × 0.4 s; transitions stay in one pass
    info = probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert int(v["nb_read_frames"]) == 66 and abs(float(a["duration"]) - 2.2) < 0.05
    assert close(pixel(out, 0.3), (255, 0, 0))  # red, before the dissolve (0.6–1.0 s)
    mid = pixel(out, 0.8)  # halfway through the dissolve: red and green mixed
    assert mid[0] > 60 and mid[1] > 30
    assert close(pixel(out, 1.1), (0, 128, 0))  # green alone (1.0–1.2 s)
    assert sum(pixel(out, 1.4)) < 120  # the middle of the dip to black (1.2–1.6 s)
    assert close(pixel(out, 1.95), (0, 0, 255))  # blue
