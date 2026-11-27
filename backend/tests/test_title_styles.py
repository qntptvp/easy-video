"""Text element looks (schema v5): TitleStyle, presets, ASS styles, burnt-in colours."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.analysis.probe import probe_file
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.render.captions import title_events, to_ass
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import AddTitle, InsertClip, SetTitle
from app.schemas.timeline import (
    SCHEMA_VERSION,
    AssetRef,
    CaptionStyle,
    OutputSettings,
    Rational,
    Timeline,
    TitleStyle,
)
from app.schemas.title_presets import TITLE_PRESETS
from app.services.migrations import migrate
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

A = "ast_AAAA"
REF = AssetRef(duration_ms=60_000, has_video=True, has_audio=True)


def seq() -> OpContext:
    return OpContext(assets={A: REF}, new_id=sequential_ids())


def one_title(**kw: object) -> Timeline:
    fields: dict[str, object] = {"at_ms": 1000, "text": "Chào", **kw}
    return apply_operations(
        Timeline(),
        [InsertClip(asset_id=A, in_ms=0, out_ms=10_000), AddTitle.model_validate(fields)],
        seq(),
    )


def test_style_validation() -> None:
    TitleStyle(color="#ffcc00", box=True, box_opacity=0.5)
    for bad in (
        {"color": "yellow"},
        {"outline": -1},
        {"outline": 30},
        {"box_opacity": 1.5},
        {"font": "Comic Sans MS"},  # not in the Windows list
        {"fade_ms": 5000},
        {"glow": 1},  # unknown field
    ):
        with pytest.raises(ValidationError):
            TitleStyle.model_validate(bad)


def test_migration_v4_to_v5_keeps_old_titles() -> None:
    v4 = {
        "schema_version": 4,
        "main": {"clips": [{"id": "clp_00001", "asset_id": A, "in_ms": 0, "out_ms": 5000}]},
        "assets": {A: {"duration_ms": 60_000, "has_video": True, "has_audio": True}},
        "titles": [
            {
                "id": "ttl_00002",
                "anchor": {"clip_id": "clp_00001", "offset_ms": 0},
                "duration_ms": 2000,
                "text": "x",
            }
        ],
    }
    out = migrate(v4)
    assert out["schema_version"] == SCHEMA_VERSION == 5
    tl = Timeline.model_validate(out)
    assert tl.titles[0].style is None and not tl.titles[0].placed  # renders as it did in v4


def test_add_with_style_set_and_reset() -> None:
    st = TitleStyle(color="#FFE600", outline=6)
    tl = one_title(style=st)
    t = tl.titles[0]
    assert t.style == st and t.placed
    tl2 = apply_operation(
        tl, SetTitle(title_id=t.id, style=TitleStyle(color="#00FF00", box=True)), seq()
    )
    assert tl2.titles[0].style is not None and tl2.titles[0].style.box
    tl3 = apply_operation(tl2, SetTitle(title_id=t.id, style_reset=True), seq())
    assert tl3.titles[0].style is None
    with pytest.raises(OperationError):  # already the template's look
        apply_operation(tl3, SetTitle(title_id=t.id, style_reset=True), seq())
    with pytest.raises(ValidationError):
        SetTitle(title_id=t.id, style=st, style_reset=True)
    with pytest.raises(ValidationError):
        SetTitle(title_id=t.id)


def test_presets_are_valid_new_titles() -> None:
    assert len(TITLE_PRESETS) == 9 and len({p.id for p in TITLE_PRESETS}) == 9
    for pr in TITLE_PRESETS:
        tl = one_title(template=pr.template, text=pr.text, subtitle=pr.subtitle, x=pr.x, y=pr.y,
                       size=pr.size, style=pr.style)  # fmt: skip
        assert tl.titles[0].style == pr.style


def ass_for(tl: Timeline) -> str:
    return to_ass([], CaptionStyle(), 1920, 1080, titles=title_events(tl))


def test_ass_own_style_colours_and_layers() -> None:
    plain = ass_for(
        one_title(style=TitleStyle(color="#FFE600", outline=6, outline_color="#000000", shadow=4))
    )
    style = next(ln for ln in plain.splitlines() if ln.startswith("Style: T0,"))
    f = style.split(",")
    # name, font, size, primary, secondary, outline, back, ..., border style, outline, shadow
    assert f[1] == "Arial" and f[3] == "&H0000E6FF" and f[5] == "&H00000000"
    assert f[15] == "1" and f[16] == "6.0" and f[17] == "4.0"
    assert plain.count(",T0,,") == 1

    # a box without an outline: one layer, BorderStyle 3, box colour + alpha in OutlineColour
    boxed = ass_for(
        one_title(style=TitleStyle(outline=0, box=True, box_color="#1E5EFF", box_opacity=0.5))
    )
    f = next(ln for ln in boxed.splitlines() if ln.startswith("Style: T0,")).split(",")
    assert f[15] == "3" and f[5] == "&H80FF5E1E"

    # box and outline: a box layer under an outlined text layer
    both = ass_for(
        one_title(style=TitleStyle(outline=3, box=True, box_color="#FFD400", box_opacity=1))
    )
    names = [ln.split(",")[0] for ln in both.splitlines() if ln.startswith("Style: T0")]
    assert names == ["Style: T0b", "Style: T0"]
    dialogue = [ln for ln in both.splitlines() if ln.startswith("Dialogue:") and ",T0" in ln]
    assert [d.split(",")[0] for d in dialogue] == ["Dialogue: 1", "Dialogue: 2"]
    box_line = next(ln for ln in both.splitlines() if ln.startswith("Style: T0b,")).split(",")
    assert box_line[3].startswith("&HFF")  # the text in the box layer is invisible


def test_ass_opacity_goes_into_colours_and_fade_follows_style() -> None:
    tl = one_title(style=TitleStyle(fade_ms=0, box=True, outline=0, box_opacity=1))
    tl = apply_operation(tl, SetTitle(title_id=tl.titles[0].id, opacity=0.5), seq())
    ass = ass_for(tl)
    body = next(ln for ln in ass.splitlines() if ln.startswith("Dialogue:") and ",T0," in ln)
    assert "\\alpha" not in body and "\\fad" not in body
    f = next(ln for ln in ass.splitlines() if ln.startswith("Style: T0,")).split(",")
    assert f[3][:4] in ("&H7F", "&H80") and f[5][:4] in (
        "&H7F",
        "&H80",
    )  # half visible text and box


def test_titles_without_style_render_as_before() -> None:
    tl = one_title()
    ass = ass_for(tl)
    assert "Style: T0" not in ass and ",Title,," in ass


needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


@needs_ffmpeg
async def test_coloured_text_on_a_box_is_burnt_in(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "r.mp4", ["red", "red"], size="640x360")
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={A: p.ref})
    out_set = OutputSettings(width=640, height=360, fps=Rational(num=30, den=1))
    # blue text on a blue box: with the box, the gaps between the letters are blue too
    style = TitleStyle(color="#0000FF", outline=0, box=True, box_color="#0000FF", box_opacity=1,
                       box_padding=30, fade_ms=0)  # fmt: skip
    tl = apply_operations(Timeline(output=out_set), [
        InsertClip(asset_id=A),
        AddTitle(at_ms=0, duration_ms=2000, text="W W W W", x=0.5, y=0.5, size=100, style=style),
    ], c)  # fmt: skip
    out = tmp_path / "o.mp4"
    sources = {A: RenderSource(src, p.video_stream, p.audio_stream)}
    await render_timeline(
        tl, sources, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    assert close(pixel(out, 1.0, 0.5, 0.5), (0, 0, 255), tol=60)  # text and box: all blue
    assert close(pixel(out, 1.0, 0.1, 0.1), (255, 0, 0))  # the rest stays red
