"""v8: a text box width (the text wraps inside it) and the frame-edge check (text_fit)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from app.analysis.probe import probe_file
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.render.captions import title_events, to_ass
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.render.text_fit import title_fit_warnings, wrap_lines
from app.schemas.operations import AddTitle, InsertClip, SetTitle
from app.schemas.timeline import (
    SCHEMA_VERSION,
    AssetRef,
    CaptionStyle,
    OutputSettings,
    Rational,
    Timeline,
    TitleStyle,
    default_title_width,
)
from app.services.migrations import load_timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

A = "ast_AAAA"
REF = AssetRef(duration_ms=60_000, has_video=True, has_audio=True)
SHORT = OutputSettings(width=1080, height=1920, fps=Rational(num=30, den=1), fit="blur")


def seq() -> OpContext:
    return OpContext(assets={A: REF}, new_id=sequential_ids())


def with_title(output: OutputSettings | None = None, **title: object) -> Timeline:
    tl = Timeline() if output is None else Timeline(output=output)
    return apply_operations(tl, [InsertClip(asset_id=A, in_ms=0, out_ms=10_000),
                                 AddTitle(at_ms=0, **title)], seq())  # type: ignore[arg-type]  # fmt: skip


def test_v7_titles_load_unchanged() -> None:
    old = with_title(text="Cũ").model_dump(mode="json")
    old["schema_version"] = 7
    del old["titles"][0]["width"]
    old["titles"].append({**old["titles"][0], "id": "ttl_LEGACY", "x": None, "y": None,
                          "size": None})  # fmt: skip
    tl = load_timeline(old)
    assert tl.schema_version == SCHEMA_VERSION == 8
    assert [t.width for t in tl.titles] == [None, None]
    assert not tl.titles[1].placed  # a template-layout text stays in its template's place


def test_new_text_gets_a_width_that_fits_its_place() -> None:
    assert with_title(text="Giữa").titles[0].width == 0.9
    lower = with_title(template="lower_third", text="Tên")  # centred at x = 0.25
    assert lower.titles[0].width == 0.5
    assert with_title(text="Mép", x=0.05).titles[0].width == 0.9  # off to the side: plain 0.9
    assert default_title_width(0.7) == 0.6
    assert with_title(text="Hẹp", width=0.4).titles[0].width == 0.4


def test_set_width_and_bad_values() -> None:
    tl = with_title(text="Chữ")
    tid = tl.titles[0].id
    tl = apply_operation(tl, SetTitle(title_id=tid, width=0.5), seq())
    assert tl.titles[0].width == 0.5
    with pytest.raises(OperationError):
        apply_operation(tl, SetTitle(title_id=tid, width=0.5), seq())  # unchanged: no_op
    for bad in (0, 0.01, 1.2):
        with pytest.raises(ValidationError):
            SetTitle(title_id=tid, width=bad)
        with pytest.raises(ValidationError):
            AddTitle(at_ms=0, text="x", width=bad)


def test_ass_wraps_inside_the_box() -> None:
    tl = with_title(text="Hai dòng", width=0.5)
    ass = to_ass([], CaptionStyle(), 1920, 1080, titles=title_events(tl))
    body = next(ln for ln in ass.splitlines() if ln.startswith("Dialogue: 1"))
    assert ",480,480,0,," in body  # (1920 - 0.5 × 1920) / 2 on each side
    assert r"\an5\q1\pos(" in body  # greedy wrap, like the preview


def test_ass_without_width_is_as_before() -> None:
    tl = with_title(text="Cũ")
    data = tl.model_dump(mode="json")
    data["titles"][0]["width"] = None
    ass = to_ass([], CaptionStyle(), 1920, 1080, titles=title_events(load_timeline(data)))
    body = next(ln for ln in ass.splitlines() if ln.startswith("Dialogue: 1"))
    assert ",0,0,0,," in body and r"\q1" not in body


def test_wrap_lines_is_greedy() -> None:
    assert len(wrap_lines("AAAA AAAA AAAA", 100, 10_000)) == 1
    assert len(wrap_lines("AAAA AAAA AAAA", 100, 500)) == 3
    assert len(wrap_lines("Một\nHai", 100, 10_000)) == 2  # typed line breaks stay


def test_fit_warns_about_the_edges_it_crosses() -> None:
    # the long video's price line: a lower third at x 0.25 without a box width
    lower = with_title(template="lower_third", text="Ở Việt Nam: có nơi bán gần 2 triệu đồng/kg",
                       subtitle="Ở Nhật, lúc mình mua: 753 yên cả con")  # fmt: skip
    data = lower.model_dump(mode="json")
    data["titles"][0]["width"] = None  # as saved before v8
    ws = title_fit_warnings(load_timeline(data))
    assert len(ws) == 1 and "mép trái" in ws[0].message and ws[0].target_id.startswith("ttl_")
    assert title_fit_warnings(lower) == []  # the default box (0.5) wraps it inside

    big = with_title(output=SHORT, text="CHỮ RẤT TO " * 12, size=200)
    assert "mép trên" in title_fit_warnings(big)[0].message  # too many lines for the frame
    side = with_title(output=SHORT, text="Ở BÌNH LUẬN", x=0.95, width=0.9)
    assert "mép phải" in title_fit_warnings(side)[0].message
    tilted = with_title(text="Nghiêng", x=0.5, y=0.02, rotation=0)
    tilted = apply_operation(tilted, SetTitle(title_id=tilted.titles[0].id, rotation=30), seq())
    assert "mép trên" in title_fit_warnings(tilted)[0].message
    assert title_fit_warnings(with_title(output=SHORT, text="ĐOÁN XEM HỌ ĐANG XẺ CÁI GÌ?",
                                         y=0.24, size=64)) == []  # fmt: skip


needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


@needs_ffmpeg
async def test_burnt_in_text_stays_inside_its_box(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "r.mp4", ["red", "red"], size="640x360")
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={A: p.ref})
    out_set = OutputSettings(width=640, height=360, fps=Rational(num=30, den=1))
    style = TitleStyle(color="#0000FF", outline=0, box=True, box_color="#0000FF", box_opacity=1,
                       box_padding=4, fade_ms=0)  # fmt: skip
    tl = apply_operations(Timeline(output=out_set), [
        InsertClip(asset_id=A),
        AddTitle(at_ms=0, duration_ms=2000, text="WWW WWW WWW WWW WWW WWW", x=0.5, y=0.5,
                 size=120, width=0.3, style=style),
    ], c)  # fmt: skip
    out = tmp_path / "o.mp4"
    sources = {A: RenderSource(src, p.video_stream, p.audio_stream)}
    await render_timeline(
        tl, sources, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    assert close(pixel(out, 1.0, 0.5, 0.5), (0, 0, 255), tol=80)  # wrapped text in the middle
    for x in (0.1, 0.9):  # one line would reach these; wrapped at 0.35-0.65 it does not
        assert close(pixel(out, 1.0, x, 0.5), (255, 0, 0)), x
