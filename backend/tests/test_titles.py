"""Text elements (titles, lower thirds, labels): operations, anchoring, ASS, render."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.analysis.probe import probe_file
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.render.captions import TitleEvent, title_events, to_ass
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import (
    AddTitle,
    CutRange,
    DeleteClip,
    DeleteTitle,
    InsertClip,
    MoveClip,
    MoveTitle,
    SetTitle,
    SplitClip,
)
from app.schemas.timeline import AssetRef, CaptionStyle, OutputSettings, Rational, Timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

A, B = "ast_AAAA", "ast_BBBB"
REF = AssetRef(duration_ms=60_000, has_video=True, has_audio=True)


def seq() -> OpContext:
    return OpContext(assets={A: REF, B: REF}, new_id=sequential_ids())


def ctx() -> OpContext:
    return OpContext(assets={A: REF, B: REF})


def base() -> Timeline:
    """clp_00001 = A[0..10 s], clp_00002 = B[0..10 s]; title ttl_00003 at 2 s, lower third
    ttl_00004 at 12 s (on clip 2)."""
    return apply_operations(Timeline(), [
        InsertClip(asset_id=A, in_ms=0, out_ms=10_000),
        InsertClip(asset_id=B, in_ms=0, out_ms=10_000),
        AddTitle(at_ms=2000, text="Cá Kinmedai"),
        AddTitle(at_ms=12_000, template="lower_third", text="Kinmedai",
                 subtitle="cá hồng mắt vàng"),
    ], seq())  # fmt: skip


def spans(tl: Timeline) -> list[tuple[int, str]]:
    return [(tl.anchor_ms(t.anchor), t.text) for t in tl.titles]


def test_add_set_move_delete() -> None:
    tl = base()
    assert spans(tl) == [(2000, "Cá Kinmedai"), (12_000, "Kinmedai")]
    assert tl.titles[0].duration_ms == 3000 and tl.titles[1].subtitle == "cá hồng mắt vàng"
    t = apply_operation(tl, SetTitle(title_id="ttl_00003", text="Mở bài", template="label"), ctx())
    assert (t.titles[0].text, t.titles[0].template) == ("Mở bài", "label")
    t = apply_operation(tl, SetTitle(title_id="ttl_00004", subtitle=""), ctx())
    assert t.titles[1].subtitle is None  # "" removes the second line
    t = apply_operation(tl, MoveTitle(title_id="ttl_00004", at_ms=500), ctx())
    assert spans(t)[0] == (500, "Kinmedai")  # re-sorted
    t = apply_operation(tl, DeleteTitle(title_id="ttl_00003"), ctx())
    assert [x.id for x in t.titles] == ["ttl_00004"]
    for op, code in [
        (SetTitle(title_id="ttl_nope1", text="x"), "title_not_found"),
        (SetTitle(title_id="ttl_00003", text="Cá Kinmedai"), "no_op"),
        (MoveTitle(title_id="ttl_00003", at_ms=2000), "no_op"),
        (AddTitle(at_ms=20_000, text="x"), "range_out_of_bounds"),
    ]:
        with pytest.raises(OperationError) as e:
            apply_operation(tl, op, ctx())  # type: ignore[arg-type]
        assert e.value.code == code


def test_bad_parameters() -> None:
    with pytest.raises(ValidationError):
        AddTitle(at_ms=0, text="")
    with pytest.raises(ValidationError):
        AddTitle(at_ms=0, text="x", template="banner")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SetTitle(title_id="ttl_aaaa1")


def test_titles_follow_their_clip() -> None:
    tl = base()
    t = apply_operation(tl, CutRange(start_ms=0, end_ms=1000), ctx())
    assert spans(t) == [(1000, "Cá Kinmedai"), (11_000, "Kinmedai")]
    t = apply_operation(tl, MoveClip(clip_id="clp_00002", to_index=0), ctx())
    assert spans(t) == [(2000, "Kinmedai"), (12_000, "Cá Kinmedai")]
    t = apply_operation(tl, SplitClip(at_ms=1000), ctx())
    assert spans(t) == spans(tl)
    t = apply_operation(tl, DeleteClip(clip_id="clp_00002"), ctx())
    assert spans(t) == [(2000, "Cá Kinmedai")]  # goes with its clip, like b-roll


def test_ass_template_layout_for_titles_saved_before_free_placement() -> None:
    ev = [TitleEvent(2000, 5000, "title", "Cá Kinmedai", None),
          TitleEvent(12_000, 15_000, "lower_third", "Kinmedai", "cá hồng mắt vàng")]  # fmt: skip
    ass = to_ass([], CaptionStyle(), 1920, 1080, titles=ev)
    assert "Style: Title," in ass and "Style: Lower," in ass and "Style: Label," in ass
    assert r"Dialogue: 1,0:00:02.00,0:00:05.00,Title,,0,0,0,,{\fad(250,250)}Cá Kinmedai" in ass
    assert r"Lower,,0,0,0,,Kinmedai\N{\fs38\b0}cá hồng mắt vàng" in ass
    # a title stored without x/y (older timeline) keeps that layout
    legacy = base().titles[0].model_copy(update={"x": None, "y": None, "size": None, "width": None})
    assert not legacy.placed


def test_new_titles_are_free_elements() -> None:
    tl = base()
    t0 = tl.titles[0]
    assert (t0.x, t0.y, t0.size, t0.rotation) == (0.5, 0.5, 100, 0)  # where the template puts it
    t = apply_operation(tl, SetTitle(title_id=t0.id, x=0.8, y=0.1, rotation=30, size=60,
                                     opacity=0.5), ctx())  # fmt: skip
    ev = title_events(t)[0]
    assert (ev.x, ev.y, ev.rotation, ev.size, ev.opacity) == (0.8, 0.1, 30, 60, 0.5)
    ass = to_ass([], CaptionStyle(), 1920, 1080, titles=[ev])
    # centred on (x, y); ASS rotates counter-clockwise, so clockwise 30 = frz -30; half see-through
    # v8: wrapped greedily inside its box (90% wide: 96 px margins)
    tags = r"Title,,96,96,0,,{\an5\q1\pos(1536.0,108.0)\frz-30.00\fs60\alpha&H80&\fad(250,250)}"
    assert tags + "Cá Kinmedai" in ass
    with pytest.raises(ValidationError):
        SetTitle(title_id=t0.id, rotation=181)
    with pytest.raises(ValidationError):
        SetTitle(title_id=t0.id, x=2)


needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
RED = (255, 0, 0)


@needs_ffmpeg
async def test_lower_third_is_burnt_in(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "r.mp4", ["red", "red", "red"], size="640x360")
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={A: p.ref})
    out_set = OutputSettings(width=640, height=360, fps=Rational(num=30, den=1))
    tl = apply_operations(Timeline(output=out_set), [
        InsertClip(asset_id=A),
        AddTitle(at_ms=0, duration_ms=2000, template="lower_third", text="WWWWWWWWWW",
                 subtitle="WWWWWWWWWW"),
    ], c)  # fmt: skip
    out = tmp_path / "o.mp4"
    sources = {A: RenderSource(src, p.video_stream, p.audio_stream)}
    await render_timeline(
        tl, sources, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    assert not close(pixel(out, 1.0, 0.15, 0.80), RED)  # text / box at the bottom left
    assert close(pixel(out, 1.0, 0.8, 0.3), RED)  # rest of the frame
    assert close(pixel(out, 2.5, 0.15, 0.80), RED)  # gone after 2 s


@needs_ffmpeg
async def test_a_moved_title_is_drawn_where_it_was_put(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "r.mp4", ["red", "red"], size="640x360")
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={A: p.ref})
    out_set = OutputSettings(width=640, height=360, fps=Rational(num=30, den=1))
    tl = apply_operations(Timeline(output=out_set), [
        InsertClip(asset_id=A),
        AddTitle(at_ms=0, duration_ms=2000, template="label", text="WWWW", x=0.85, y=0.85,
                 size=60, rotation=-20),
    ], c)  # fmt: skip
    out = tmp_path / "o.mp4"
    sources = {A: RenderSource(src, p.video_stream, p.audio_stream)}
    await render_timeline(
        tl, sources, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    assert not close(pixel(out, 1.0, 0.85, 0.85), RED)  # bottom right, where it was put
    assert close(pixel(out, 1.0, 0.12, 0.07), RED)  # not at the template's corner
