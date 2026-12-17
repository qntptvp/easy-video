"""Captions (schema v3): operations, cut behaviour, planner, SRT/ASS, render burn-in, API."""

import itertools
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.analysis.probe import probe_file
from app.db import get_sessionmaker
from app.main import app
from app.models import Asset, AssetAnalysis
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.operations.planners import plan_captions_from_transcript
from app.render.captions import CaptionEvent, ass_filter, caption_events, to_ass, to_srt
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.analysis import CaptionRule, TranscriptAnalysis
from app.schemas.operations import (
    AddCaption,
    ClearCaptions,
    CutRange,
    DeleteCaption,
    DeleteClip,
    InsertClip,
    MergeCaptions,
    MoveCaption,
    MoveClip,
    SetCaption,
    SetCaptionTrack,
    SplitCaption,
    SplitClip,
    TrimClip,
)
from app.schemas.timeline import (
    SCHEMA_VERSION,
    AssetRef,
    CaptionStyle,
    CaptionWord,
    OutputSettings,
    Rational,
    Timeline,
    empty_timeline,
)
from app.services.migrations import load_timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

TALK, B = "ast_TALK", "ast_BBBB"
ASSETS = {
    TALK: AssetRef(duration_ms=60_000, has_video=True, has_audio=True),
    B: AssetRef(duration_ms=60_000, has_video=True, has_audio=True),
}


def seq() -> OpContext:
    """Deterministic ids (for building fixtures with known ids)."""
    return OpContext(assets=ASSETS, new_id=sequential_ids())


def ctx() -> OpContext:
    """Random ids (for edits on top of a fixture: never collide with its ids)."""
    return OpContext(assets=ASSETS)


def W(off: int, dur: int, text: str) -> CaptionWord:
    return CaptionWord(offset_ms=off, duration_ms=dur, text=text)


# "Xin chào các bạn" at 2000..4000 (words of 400 ms with 100 ms gaps), "hôm nay" at 5000..6000
HELLO = (W(0, 400, "Xin"), W(500, 400, "chào"), W(1000, 400, "các"), W(1500, 500, "bạn"))


def base(c: OpContext | None = None) -> Timeline:
    """Main clp_00001 = TALK[0..10 s]; captions cap_00002 (2..4 s, words), cap_00003 (5..6 s)."""
    return apply_operations(
        empty_timeline(),
        [
            InsertClip(asset_id=TALK, in_ms=0, out_ms=10_000),
            AddCaption(at_ms=2000, duration_ms=2000, text="Xin chào các bạn", words=HELLO),
            AddCaption(at_ms=5000, duration_ms=1000, text="hôm nay"),
        ],
        c or seq(),
    )


def caps(tl: Timeline) -> list[tuple[int, int, str]]:
    return [(tl.caption_start_ms(c), c.duration_ms, c.text) for c in tl.captions.items]


# ------------------------------------------------------------------ schema


def test_defaults_and_migration_from_v2() -> None:
    tl = empty_timeline()
    assert tl.schema_version == SCHEMA_VERSION and tl.captions.items == () and not tl.captions.muted
    assert tl.captions.style == CaptionStyle()
    v2 = {
        "schema_version": 2,
        "output": {"width": 1920, "height": 1080, "fps": {"num": 30, "den": 1}},
        "assets": {TALK: {"duration_ms": 20_000, "has_video": True, "has_audio": True}},
        "main": {"clips": [{"id": "clp_old1", "asset_id": TALK, "in_ms": 0, "out_ms": 5000}]},
        "tracks": [],
    }
    t = load_timeline(v2)
    assert t.schema_version == SCHEMA_VERSION and t.captions.items == ()
    assert Timeline.model_validate_json(t.model_dump_json()) == t


def test_schema_rejects_bad_captions() -> None:
    tl = base()
    data = tl.model_dump()
    data["captions"]["items"][0]["anchor"]["clip_id"] = "clp_gone"
    with pytest.raises(ValidationError):
        Timeline.model_validate(data)
    with pytest.raises(ValidationError):  # word outside the caption
        AddCaption(at_ms=0, duration_ms=500, text="x", words=(W(400, 200, "x"),))
        Timeline.model_validate(
            {**tl.model_dump(), "captions": {"items": [{
                "id": "cap_bad1", "anchor": {"clip_id": "clp_00001", "offset_ms": 0},
                "duration_ms": 500, "text": "x",
                "words": [{"offset_ms": 400, "duration_ms": 200, "text": "x"}]}]}}
        )  # fmt: skip
    with pytest.raises(ValidationError):
        CaptionStyle(color="white")
    with pytest.raises(ValidationError):
        CaptionStyle(font="Arial; drop")
    with pytest.raises(ValidationError):
        AddCaption(at_ms=0, duration_ms=0, text="x")
    with pytest.raises(ValidationError):
        AddCaption(at_ms=0, duration_ms=100, text="")


# ------------------------------------------------------------------ caption operations


def test_add_caption_is_anchored_and_overlap_refused() -> None:
    tl = base()
    assert caps(tl) == [(2000, 2000, "Xin chào các bạn"), (5000, 1000, "hôm nay")]
    assert tl.captions.items[0].anchor.offset_ms == 2000
    with pytest.raises(OperationError) as e:
        apply_operation(tl, AddCaption(at_ms=3500, duration_ms=1000, text="x"), ctx())
    assert e.value.code == "caption_overlap"
    with pytest.raises(OperationError) as e:
        apply_operation(tl, AddCaption(at_ms=10_000, duration_ms=100, text="x"), ctx())
    assert e.value.code == "range_out_of_bounds"  # must be over a clip


def test_set_move_delete_caption() -> None:
    tl = base()
    t = apply_operation(tl, SetCaption(caption_id="cap_00002", text="Xin chào cả nhà"), ctx())
    # same word count: timings kept, word texts follow the fix
    assert t.captions.items[0].text == "Xin chào cả nhà"
    assert [w.text for w in t.captions.items[0].words] == ["Xin", "chào", "cả", "nhà"]
    assert [w.offset_ms for w in t.captions.items[0].words] == [w.offset_ms for w in HELLO]
    t = apply_operation(tl, SetCaption(caption_id="cap_00002", text="Chào cả nhà"), ctx())
    assert t.captions.items[0].words == ()  # other word count: timings dropped
    t = apply_operation(tl, SetCaption(caption_id="cap_00002", duration_ms=1400), ctx())
    assert [w.text for w in t.captions.items[0].words] == ["Xin", "chào", "các"]  # "bạn" no fit
    t = apply_operation(tl, MoveCaption(caption_id="cap_00003", at_ms=7000), ctx())
    assert caps(t)[1] == (7000, 1000, "hôm nay")
    t = apply_operation(tl, DeleteCaption(caption_id="cap_00002"), ctx())
    assert caps(t) == [(5000, 1000, "hôm nay")]
    for op, code in [
        (SetCaption(caption_id="cap_nope1", text="x"), "caption_not_found"),
        (MoveCaption(caption_id="cap_00003", at_ms=5000), "no_op"),
        (MoveCaption(caption_id="cap_00003", at_ms=3000), "caption_overlap"),
        (SetCaption(caption_id="cap_00003", text="hôm nay"), "no_op"),
    ]:
        with pytest.raises(OperationError) as e:
            apply_operation(tl, op, ctx())  # type: ignore[arg-type]
        assert e.value.code == code


def test_split_and_merge_captions() -> None:
    c = seq()
    tl = base(c)
    t = apply_operation(tl, SplitCaption(caption_id="cap_00002", at_ms=3000), c)
    assert caps(t)[:2] == [(2000, 1000, "Xin chào"), (3000, 1000, "các bạn")]
    assert [w.offset_ms for w in t.captions.items[1].words] == [0, 500]
    back = apply_operation(t, MergeCaptions(caption_id="cap_00002"), c)
    assert caps(back)[0] == (2000, 2000, "Xin chào các bạn")
    assert back.captions.items[0].words == HELLO
    with pytest.raises(OperationError) as e:  # no word timings
        apply_operation(tl, SplitCaption(caption_id="cap_00003", at_ms=5500), c)
    assert e.value.code == "no_word_timings"
    with pytest.raises(OperationError) as e:
        apply_operation(tl, SplitCaption(caption_id="cap_00002", at_ms=2100), c)
    assert e.value.code == "not_between_words"
    with pytest.raises(OperationError) as e:
        apply_operation(tl, MergeCaptions(caption_id="cap_00003"), c)
    assert e.value.code == "no_next_caption"


def test_track_style_mute_and_clear() -> None:
    tl = base()
    t = apply_operation(
        tl, SetCaptionTrack(style=CaptionStyle(box=True, size=60), muted=True), ctx()
    )
    assert t.captions.muted and t.captions.style.box and t.captions.items == tl.captions.items
    t = apply_operation(tl, ClearCaptions(), ctx())
    assert t.captions.items == ()
    with pytest.raises(OperationError) as e:
        apply_operation(t, ClearCaptions(), ctx())
    assert e.value.code == "no_op"


# ------------------------------------------------------------------ main-track edits


def test_cut_before_moves_captions() -> None:
    t = apply_operation(base(), CutRange(start_ms=0, end_ms=1000), ctx())
    assert caps(t) == [(1000, 2000, "Xin chào các bạn"), (4000, 1000, "hôm nay")]


def test_cut_inside_a_caption_drops_its_words() -> None:
    # cut 2400..3000: "chào" (2500-2900) goes, the caption is 600 ms shorter
    t = apply_operation(base(), CutRange(start_ms=2400, end_ms=3000), ctx())
    cap = t.captions.items[0]
    assert caps(t)[0] == (2000, 1400, "Xin các bạn")
    assert [(w.offset_ms, w.duration_ms, w.text) for w in cap.words] == [
        (0, 400, "Xin"), (400, 400, "các"), (900, 500, "bạn"),
    ]  # fmt: skip
    assert caps(t)[1] == (4400, 1000, "hôm nay")


def test_cut_over_caption_start_snaps_to_cut_point() -> None:
    # cut 1500..2600 removes "Xin" and the start of the caption
    t = apply_operation(base(), CutRange(start_ms=1500, end_ms=2600), ctx())
    assert caps(t)[0] == (1500, 1400, "chào các bạn")
    assert t.captions.items[0].words[0].offset_ms == 0


def test_cut_whole_caption_or_all_its_words_deletes_it() -> None:
    t = apply_operation(base(), CutRange(start_ms=4500, end_ms=6500), ctx())
    assert [x[2] for x in caps(t)] == ["Xin chào các bạn"]
    # a cut that removes every word of a caption deletes it, even if a sliver of time is left
    t = apply_operation(base(), CutRange(start_ms=1900, end_ms=3950), ctx())
    assert [x[2] for x in caps(t)] == ["hôm nay"]


def test_cut_without_words_only_shortens() -> None:
    t = apply_operation(base(), CutRange(start_ms=5200, end_ms=5500), ctx())
    assert caps(t)[1] == (5000, 700, "hôm nay")


def test_delete_clip_and_neighbours() -> None:
    c = seq()
    tl = apply_operations(
        base(c),
        [SplitClip(at_ms=4500), InsertClip(asset_id=B, in_ms=0, out_ms=5000)],
        c,
    )  # clp_00001 = 0..4.5 s (caption 2..4 s), clp_00004 = 4.5..10 s ("hôm nay" at 5 s), B after
    t = apply_operation(tl, DeleteClip(clip_id="clp_00004"), c)
    assert caps(t) == [(2000, 2000, "Xin chào các bạn")]  # "hôm nay" lived on that clip
    # deleting the clip under a caption that continues into the next clip keeps the rest
    tl2 = apply_operations(base(), [SplitClip(at_ms=3000)], c)
    t = apply_operation(tl2, DeleteClip(clip_id="clp_00001"), c)
    assert caps(t)[0] == (0, 1000, "các bạn")


def test_trim_clip_shortens_captions_over_removed_part() -> None:
    t = apply_operation(base(), TrimClip(clip_id="clp_00001", out_ms=5500), ctx())
    assert caps(t) == [(2000, 2000, "Xin chào các bạn"), (5000, 500, "hôm nay")]
    t = apply_operation(base(), TrimClip(clip_id="clp_00001", in_ms=3000), ctx())
    assert caps(t)[0] == (0, 1000, "các bạn")


def test_trim_clip_to_a_far_range_keeps_the_neighbours_captions() -> None:
    c = seq()
    tl = apply_operations(empty_timeline(), [
        InsertClip(asset_id=B, in_ms=0, out_ms=3000),               # clp_00001: 0..3 s
        InsertClip(asset_id=TALK, in_ms=20_000, out_ms=23_000),     # clp_00002: 3..6 s
        InsertClip(asset_id=B, in_ms=10_000, out_ms=13_000),        # clp_00003: 6..9 s
        AddCaption(at_ms=1000, duration_ms=1000, text="trước"),
        AddCaption(at_ms=4000, duration_ms=1000, text="giữa"),
        AddCaption(at_ms=7000, duration_ms=1000, text="sau"),
    ], c)  # fmt: skip
    # the middle clip's range moved 6 s later (more than its 3 s length): its own words go
    later = apply_operation(tl, TrimClip(clip_id="clp_00002", in_ms=26_000, out_ms=29_000), c)
    assert caps(later) == [(1000, 1000, "trước"), (7000, 1000, "sau")]
    # ...and 6 s earlier
    earlier = apply_operation(tl, TrimClip(clip_id="clp_00002", in_ms=14_000, out_ms=17_000), c)
    assert caps(earlier) == [(1000, 1000, "trước"), (7000, 1000, "sau")]


def test_split_and_move_clip_carry_captions() -> None:
    c = seq()
    tl = apply_operations(base(c), [SplitClip(at_ms=4500), InsertClip(asset_id=B, in_ms=0,
                          out_ms=1000, at_ms=0)], c)  # fmt: skip
    assert caps(tl) == [(3000, 2000, "Xin chào các bạn"), (6000, 1000, "hôm nay")]
    t = apply_operation(tl, MoveClip(clip_id="clp_00004", to_index=0), c)  # "hôm nay" clip first
    assert caps(t)[0] == (500, 1000, "hôm nay")


# ------------------------------------------------------------------ planner


def _tr(words: list[tuple[int, int, str]]) -> TranscriptAnalysis:
    return TranscriptAnalysis.model_validate({
        "duration_ms": 60_000, "language": "vi",
        "segments": [{"start_ms": words[0][0], "end_ms": words[-1][1], "text": "x",
                      "words": [{"start_ms": s, "end_ms": e, "text": f" {t}", "prob": 0.9}
                                for s, e, t in words]}],
    })  # fmt: skip


WORDS = [(1000, 1300, "Xin"), (1300, 1600, "chào."), (1700, 2000, "Hôm"), (2000, 2300, "nay"),
         (3500, 3800, "ăn"), (3800, 4000, "cá")]  # fmt: skip


def test_plan_captions_groups_words() -> None:
    tl = apply_operations(empty_timeline(), [InsertClip(asset_id=TALK, in_ms=0, out_ms=10_000)],
                          ctx())  # fmt: skip
    ops = plan_captions_from_transcript(tl, {TALK: _tr(WORDS)}, CaptionRule())
    adds = [o for o in ops if isinstance(o, AddCaption)]
    # sentence end after "chào."; pause 1.2 s before "ăn"; min 800 ms hold where there is room
    assert [(o.at_ms, o.duration_ms, o.text) for o in adds] == [
        (1000, 700, "Xin chào."),  # held up to the next caption (1700)
        (1700, 800, "Hôm nay"),
        (3500, 800, "ăn cá"),
    ]
    assert [(w.offset_ms, w.duration_ms) for w in adds[0].words] == [(0, 300), (300, 300)]
    out = apply_operations(tl, ops, ctx())
    assert len(out.captions.items) == 3
    again = plan_captions_from_transcript(out, {TALK: _tr(WORDS)}, CaptionRule())
    assert isinstance(again[0], ClearCaptions)  # regenerating replaces


def test_plan_captions_limits_and_cuts() -> None:
    long = [(i * 300, i * 300 + 280, "chữ") for i in range(40)]  # 12 s of words, no pauses
    tl = apply_operations(empty_timeline(), [InsertClip(asset_id=TALK, in_ms=0, out_ms=20_000)],
                          ctx())  # fmt: skip
    rule = CaptionRule(max_chars=20, max_ms=3000)
    adds = [o for o in plan_captions_from_transcript(tl, {TALK: _tr(long)}, rule)
            if isinstance(o, AddCaption)]  # fmt: skip
    assert all(len(o.text) <= 20 and o.duration_ms <= 3000 for o in adds)
    assert sum(len(o.words) for o in adds) == 40
    # a cut between "Hôm" and "nay" ends the caption at the jump; words cut away are gone
    tl = apply_operations(tl, [CutRange(start_ms=1950, end_ms=3600)], ctx())
    adds = [o for o in plan_captions_from_transcript(tl, {TALK: _tr(WORDS)}, CaptionRule())
            if isinstance(o, AddCaption)]  # fmt: skip
    assert [o.text for o in adds] == ["Xin chào.", "Hôm", "ăn cá"]  # "nay" cut; jump ends "Hôm"


def test_plan_captions_with_overlapping_words_never_overlaps() -> None:
    """Real Whisper output (2026-11-27, 17-min video): duplicated zero-length words at the
    start of the next word made two captions overlap by 1 ms and the whole batch failed."""
    words = [
        (832_420, 832_560, "cái"), (832_560, 832_820, "mắt."), (832_820, 833_600, "là"),
        (833_600, 834_660, "đầu"), (834_660, 834_820, "đầu."), (834_820, 834_821, "cái"),
        (834_820, 834_821, "đầu"), (834_820, 835_020, "này"), (835_020, 836_460, "em."),
    ]  # fmt: skip
    tl = apply_operations(empty_timeline(), [InsertClip(asset_id=TALK, in_ms=30_000,
                          out_ms=40_000)], ctx())  # fmt: skip
    tr = _tr([(s - 800_000, e - 800_000, t) for s, e, t in words])
    for rule in (CaptionRule(), CaptionRule(max_chars=10), CaptionRule(min_ms=5000)):
        ops = plan_captions_from_transcript(tl, {TALK: tr}, rule)
        out = apply_operations(tl, ops, ctx())  # must not raise caption_overlap
        spans = [(out.caption_start_ms(c), out.caption_start_ms(c) + c.duration_ms)
                 for c in out.captions.items]  # fmt: skip
        assert all(a[1] <= b[0] for a, b in itertools.pairwise(spans))
        assert sum(len(c.words) for c in out.captions.items) == len(words)
    # same start time: merged into one caption instead of two
    tr2 = _tr([(31_000, 31_001, "a."), (31_000, 31_500, "b")])
    adds = [o for o in plan_captions_from_transcript(tl, {TALK: tr2}, CaptionRule())
            if isinstance(o, AddCaption)]  # fmt: skip
    assert len(adds) == 1 and adds[0].text in ("a. b", "b a.")


# ------------------------------------------------------------------ SRT / ASS


def test_srt_and_ass() -> None:
    tl = base()
    ev = caption_events(tl)
    assert ev == [CaptionEvent(2000, 4000, "Xin chào các bạn"), CaptionEvent(5000, 6000, "hôm nay")]
    srt = to_srt(ev)
    assert srt.startswith("1\n00:00:02,000 --> 00:00:04,000\nXin chào các bạn\n\n2\n")
    ass = to_ass([CaptionEvent(1230, 61_000, "a {b} \\c")], CaptionStyle(size=60), 1280, 720,
                 offset_ms=1000)  # fmt: skip
    assert "PlayResY: 720" in ass and ",Arial,40," in ass  # 60 at 1080p → 40 at 720p
    assert "Dialogue: 0,0:00:00.23,0:01:00.00,Default,,0,0,0,,a (b) /c" in ass
    assert "Dialogue" not in to_ass(ev, CaptionStyle(), 1920, 1080, offset_ms=7000)
    assert ass_filter(Path("C:/x/y.ass")).startswith("ass=filename='")
    assert "\\:" in ass_filter(Path("C:/x/y.ass")) or ":" not in str(Path("C:/x/y.ass").resolve())


def test_word_highlight_in_ass() -> None:
    tl = base()
    ev = caption_events(tl)
    assert [len(e.words) for e in ev] == [4, 0]  # the second caption has no word timings
    style = CaptionStyle(color="#FFFFFF", highlight="#FFE14D")
    ass = to_ass(ev, style, 1920, 1080)
    line = next(ln for ln in ass.splitlines() if ln.startswith("Dialogue: 0,0:00:02.00"))
    hl = "\\1c&H004DE1FF"  # #FFE14D as &HAABBGGRR
    assert "\\t(500,501," + hl + ")\\t(900,901,\\1c&H00FFFFFF)}chào" in line
    assert line.count("\\t(") == 8  # on and off for each of the 4 words
    assert "Dialogue: 0,0:00:05.00,0:00:06.00,Default,,0,0,0,,hôm nay" in ass  # plain
    # a chunk that starts inside the caption: times are relative to the chunk's start
    chunk = to_ass(ev, style, 1920, 1080, offset_ms=2600)
    assert "\\t(400,401," + hl + ")\\t(800,801," in chunk  # "các" at 1000 - 600
    # off by default, and when the text was edited by hand (words cleared)
    assert "\\t(" not in to_ass(ev, CaptionStyle(), 1920, 1080)
    edited = apply_operation(tl, SetCaption(caption_id="cap_00002", text="Chào cả nhà"), seq())
    assert caption_events(edited)[0].words == ()


# ------------------------------------------------------------------ render

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
OUT = OutputSettings(width=640, height=360, fps=Rational(num=30, den=1))
RED, GREEN, BLUE = (255, 0, 0), (0, 128, 0), (0, 0, 255)


async def _render_with_captions(tmp: Path, muted: bool, max_per_pass: int = 40) -> Path:
    src = make_color_video(tmp / "rgb.mp4", ["red", "green", "blue"], audio=False)
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={TALK: p.ref}, new_id=sequential_ids())
    style = CaptionStyle(box=True, size=150, outline_color="#000000", margin_v=30)
    tl = apply_operations(Timeline(output=OUT), [
        InsertClip(asset_id=TALK, in_ms=0, out_ms=1000),
        InsertClip(asset_id=TALK, in_ms=1000, out_ms=2000),
        InsertClip(asset_id=TALK, in_ms=2000, out_ms=3000),
        AddCaption(at_ms=200, duration_ms=1300, text="WWWWWW"),  # red + first half of green
        SetCaptionTrack(style=style, muted=muted),
    ], c)  # fmt: skip
    out = tmp / f"out-{muted}-{max_per_pass}.mp4"
    await render_timeline(tl, {TALK: RenderSource(src, p.video_stream, p.audio_stream)}, out,
                          tmp / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264",
                          max_clips_per_pass=max_per_pass)  # fmt: skip
    return out


@needs_ffmpeg
@pytest.mark.parametrize("per_pass", [40, 1])  # single pass and chunked (caption spans chunks)
async def test_captions_are_burnt_in(tmp_path: Path, per_pass: int) -> None:
    out = await _render_with_captions(tmp_path, muted=False, max_per_pass=per_pass)
    y = 0.85  # inside the caption box near the bottom
    assert not close(pixel(out, 0.5, 0.5, y), RED)  # caption over red
    assert not close(pixel(out, 1.25, 0.5, y), GREEN)  # still on, after the chunk join
    assert close(pixel(out, 2.5, 0.5, y), BLUE)  # gone
    assert close(pixel(out, 0.5, 0.5, 0.2), RED)  # rest of the frame untouched


@needs_ffmpeg
async def test_spoken_word_is_highlighted(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "r.mp4", ["red", "red"], audio=False)
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={TALK: p.ref}, new_id=sequential_ids())
    style = CaptionStyle(size=150, color="#0000FF", highlight="#00FF00", outline=0, margin_v=30)
    words = (W(0, 1000, "WWW"), W(1000, 1000, "WWW"))
    tl = apply_operations(Timeline(output=OUT), [
        InsertClip(asset_id=TALK, in_ms=0, out_ms=2000),
        AddCaption(at_ms=0, duration_ms=2000, text="WWW WWW", words=words),
        SetCaptionTrack(style=style),
    ], c)  # fmt: skip
    out = tmp_path / "o.mp4"
    sources = {TALK: RenderSource(src, p.video_stream, p.audio_stream)}
    await render_timeline(
        tl, sources, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    y = 0.88
    first, second = (0.4, 0.6)  # roughly the middle of each word
    g = lambda t, x: pixel(out, t, x, y)[1]  # noqa: E731 - green channel of a patch
    assert g(0.5, first) > g(1.5, first) + 30  # first word green while spoken...
    assert g(1.5, second) > g(0.5, second) + 30  # ...then the second


@needs_ffmpeg
async def test_muted_captions_are_not_burnt(tmp_path: Path) -> None:
    out = await _render_with_captions(tmp_path, muted=True)
    assert close(pixel(out, 0.5, 0.5, 0.85), RED)


# ------------------------------------------------------------------ API (db)


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
async def test_captions_api(client: httpx.AsyncClient) -> None:
    ref = {"duration_ms": 10_000, "has_video": True, "has_audio": True}
    tr = _tr(WORDS).model_dump(mode="json")
    tr["duration_ms"] = 10_000
    async with get_sessionmaker()() as session:
        session.add(Asset(id="ast_CAPT1", original_name="x.mp4", original_path="originals/x.mp4",
                          size_bytes=1, status="ready",
                          probe={"ref": ref, "video_stream": 0, "audio_stream": 1}))  # fmt: skip
        session.add(AssetAnalysis(asset_id="ast_CAPT1", kind="transcript", params={}, data=tr))
        await session.commit()
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    ops = [{"op": "insert_clip", "asset_id": "ast_CAPT1"}]
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 1, "ops": ops})
    assert r.status_code == 200, r.text
    url = f"/api/projects/{pid}/timeline/captions-from-transcript"
    r = await client.post(url, json={"base_version": 2, "dry_run": True})
    assert r.json() == {"captions": 3, "replaced": 0, "state": None}
    r = await client.post(url, json={"base_version": 2})
    assert r.status_code == 200, r.text
    st = r.json()["state"]
    assert st["version"] == 3 and len(st["timeline"]["captions"]["items"]) == 3
    r = await client.post(url, json={"base_version": 3})  # regenerate: replaces
    assert r.json()["replaced"] == 3 and r.json()["captions"] == 3

    first = st["timeline"]["captions"]["items"][0]["id"]
    ops = [{"op": "set_caption", "caption_id": first, "text": "Xin chào cả nhà"}]
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 4, "ops": ops})
    assert r.status_code == 422  # ids changed when the captions were regenerated in v4
    v4 = (await client.get(f"/api/projects/{pid}/timeline")).json()
    first = v4["timeline"]["captions"]["items"][0]["id"]
    ops = [{"op": "set_caption", "caption_id": first, "text": "Xin chào cả nhà"}]
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 4, "ops": ops})
    assert r.status_code == 200, r.text

    r = await client.get(f"/api/projects/{pid}/captions.srt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/x-subrip")
    assert "captions-v5.srt" in r.headers["content-disposition"]
    assert r.text.startswith("1\n00:00:01,000 --> 00:00:01,700\nXin chào cả nhà\n")
    r = await client.get(f"/api/projects/{pid}/captions.srt", params={"version": 2})
    assert r.text == ""
    assert (await client.get(f"/api/projects/{pid}/captions.srt?version=99")).status_code == 404
