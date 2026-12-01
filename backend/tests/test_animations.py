"""v7 (E5d): animations in and out for texts and for pictures on a video track."""

from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.operations import OperationError
from app.operations.context import OpContext, sequential_ids
from app.operations.timeline_ops import apply_operation
from app.render.captions import title_events, to_ass
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import SetAnimation
from app.schemas.timeline import (
    Anchor,
    Animation,
    AssetRef,
    CaptionStyle,
    Clip,
    MainTrack,
    OutputSettings,
    Rational,
    Timeline,
    Title,
    Track,
    TrackItem,
)
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

REF = AssetRef(duration_ms=10_000, has_video=True, has_audio=True, width=320, height=240)
CTX = OpContext(new_id=sequential_ids())
A = Anchor(clip_id="clp_0001", offset_ms=500)


def _tl(track_kind: str = "video") -> Timeline:
    return Timeline(
        output=OutputSettings(width=1920, height=1080, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": REF},
        main=MainTrack(clips=(Clip(id="clp_0001", asset_id="ast_AAAA", in_ms=0, out_ms=4000),)),
        tracks=(
            Track(
                id="trk_0001",
                kind=track_kind,  # type: ignore[arg-type]
                items=(
                    TrackItem(id="itm_0001", asset_id="ast_AAAA", in_ms=0, out_ms=1000, anchor=A),
                ),
            ),
        ),
        titles=(Title(id="ttl_0001", anchor=A, duration_ms=2000, text="Cá mặt quỷ"),),
    )


def test_set_animation_on_a_text_and_a_picture() -> None:
    slide, pop = Animation(kind="slide_up", duration_ms=400), Animation(kind="pop")
    tl = apply_operation(
        _tl(), SetAnimation(target_id="ttl_0001", animation_in=pop, animation_out=slide), CTX
    )
    assert (tl.titles[0].animation_in, tl.titles[0].animation_out) == (pop, slide)
    assert tl.titles[0].placed  # an animated text moves around its template's place
    tl = apply_operation(tl, SetAnimation(target_id="itm_0001", animation_in=slide), CTX)
    assert tl.tracks[0].items[0].animation_in == slide
    with pytest.raises(OperationError) as e:  # a picture cannot pop (size change while moving)
        apply_operation(tl, SetAnimation(target_id="itm_0001", animation_in=pop), CTX)
    assert e.value.code == "animation_not_supported"
    with pytest.raises(OperationError) as e:  # sounds have no picture to animate
        apply_operation(_tl("audio"), SetAnimation(target_id="itm_0001", animation_in=slide), CTX)
    assert e.value.code == "animation_not_supported"
    with pytest.raises(OperationError) as e:
        apply_operation(tl, SetAnimation(target_id="ttl_9999", animation_in=slide), CTX)
    assert e.value.code == "title_not_found"


def test_text_animations_in_ass() -> None:
    both = _tl().titles[0].model_copy(update={
        "animation_in": Animation(kind="slide_up", duration_ms=400),
        "animation_out": Animation(kind="slide_left", duration_ms=300),
    })  # fmt: skip
    tl = _tl().model_copy(update={"titles": (both,)})
    ass = to_ass([], CaptionStyle(), 1920, 1080, titles=title_events(tl))
    lines = [ln for ln in ass.splitlines() if ln.startswith("Dialogue")]
    # two slides → two lines: in (0.5–1.5 s) and out (1.5–2.5 s), one \move each
    assert len(lines) == 2
    assert (
        "0:00:00.50,0:00:01.50" in lines[0] and "\\move(960.0,626.4,960.0,540.0,0,400)" in lines[0]
    )
    assert "\\fad(400,0)" in lines[0]
    assert "\\move(960.0,540.0,1190.4,540.0,700,1000)" in lines[1] and "\\fad(0,300)" in lines[1]
    pop = both.model_copy(update={"animation_in": Animation(kind="pop", duration_ms=300),
                                  "animation_out": None})  # fmt: skip
    ass = to_ass([], CaptionStyle(), 1920, 1080, titles=title_events(tl.model_copy(
        update={"titles": (pop,)})))  # fmt: skip
    line = next(ln for ln in ass.splitlines() if ln.startswith("Dialogue"))
    assert "\\fscx70\\fscy70\\t(0,300,\\fscx100\\fscy100)" in line and "\\fad(300," in line


needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


@pytest.mark.ffmpeg
@needs_ffmpeg
async def test_render_cutaway_that_fades_and_slides_in(tmp_path: Path) -> None:
    """Red main clip; a green cutaway from 0.5 s to 1.5 s fades and slides in from the right
    over 0.4 s: at 0.55 s mostly red, at the left edge still red at 0.6 s, green at 1.2 s."""
    src = make_color_video(tmp_path / "rgb.mp4", ["red", "green", "blue"])
    p = await probe_file(FFPROBE or "ffprobe", src)
    item = TrackItem(id="itm_0001", asset_id="ast_AAAA", in_ms=1000, out_ms=2000,
                     anchor=Anchor(clip_id="clp_0001", offset_ms=500),
                     animation_in=Animation(kind="slide_left", duration_ms=400))  # fmt: skip
    tl = Timeline(
        output=OutputSettings(width=320, height=180, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": p.ref},
        main=MainTrack(clips=(Clip(id="clp_0001", asset_id="ast_AAAA", in_ms=0, out_ms=1000),
                              Clip(id="clp_0002", asset_id="ast_AAAA", in_ms=0, out_ms=1000))),
        tracks=(Track(id="trk_0001", kind="video", items=(item,)),),
    )  # fmt: skip
    out = tmp_path / "out.mp4"
    res = await render_timeline(
        tl, {"ast_AAAA": RenderSource(src, p.video_stream, p.audio_stream)}, out,
        tmp_path / "work", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264",
    )  # fmt: skip
    assert res.frames == 60
    assert pixel(out, 0.55)[0] > 150  # just started: mostly the red below
    assert close(pixel(out, 0.65, x_frac=0.25), (255, 0, 0))  # still coming in from the right
    assert close(pixel(out, 1.2), (0, 128, 0))  # fully in
    assert close(pixel(out, 1.8), (255, 0, 0))  # after the cutaway
