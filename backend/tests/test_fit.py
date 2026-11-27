"""Schema v4: output.fit (contain / cover / blur) and clip.frame_x — operations and render."""

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.analysis.probe import probe_file
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import InsertClip, SetClipFrame, SetOutput
from app.schemas.timeline import (
    SCHEMA_VERSION,
    AssetRef,
    OutputSettings,
    Rational,
    Timeline,
    empty_timeline,
)
from app.services.migrations import load_timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, pixel

TALK = "ast_TALK"
ASSETS = {TALK: AssetRef(duration_ms=60_000, has_video=True, has_audio=True)}
RED, BLUE, BLACK = (255, 0, 0), (0, 0, 255), (0, 0, 0)


def ctx() -> OpContext:
    return OpContext(assets=ASSETS)


def base() -> Timeline:
    return apply_operations(empty_timeline(), [InsertClip(asset_id=TALK, out_ms=5000)], ctx())


# ------------------------------------------------------------------ schema + operations


def test_defaults_and_migration_from_v3() -> None:
    tl = base()
    assert tl.schema_version == SCHEMA_VERSION and tl.output.fit == "contain"
    assert tl.main.clips[0].frame_x == 0.5
    v3 = {
        "schema_version": 3,
        "output": {"width": 1920, "height": 1080, "fps": {"num": 30, "den": 1}},
        "assets": {TALK: {"duration_ms": 20_000, "has_video": True, "has_audio": True}},
        "main": {"clips": [{"id": "clp_old1", "asset_id": TALK, "in_ms": 0, "out_ms": 5000}]},
        "tracks": [],
        "captions": {"items": []},
    }
    t = load_timeline(v3)
    assert (
        t.schema_version == SCHEMA_VERSION
        and t.output.fit == "contain"
        and t.main.clips[0].frame_x == 0.5
    )


def test_set_output_fit_and_clip_frame() -> None:
    tl = base()
    t = apply_operation(tl, SetOutput(width=1080, height=1920, fit="blur"), ctx())
    assert (t.output.width, t.output.height, t.output.fit) == (1080, 1920, "blur")
    t = apply_operation(t, SetOutput(fit="cover"), ctx())
    assert t.output.fit == "cover" and t.output.width == 1080
    cid = t.main.clips[0].id
    t2 = apply_operation(t, SetClipFrame(clip_id=cid, frame_x=0.2), ctx())
    assert t2.main.clips[0].frame_x == 0.2
    for op, code in [
        (SetClipFrame(clip_id=cid, frame_x=0.5), "no_op"),
        (SetClipFrame(clip_id="clp_nope1", frame_x=0.1), "clip_not_found"),
        (SetOutput(fit="cover"), "no_op"),
    ]:
        with pytest.raises(OperationError) as e:
            apply_operation(t, op, ctx())  # type: ignore[arg-type]
        assert e.value.code == code


def test_bad_parameters() -> None:
    with pytest.raises(ValidationError):
        SetClipFrame(clip_id="clp_aaaa1", frame_x=1.5)
    with pytest.raises(ValidationError):
        SetOutput(fit="stretch")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SetOutput()


def test_frame_survives_split_and_cut() -> None:
    from app.schemas.operations import CutRange, SplitClip

    tl = base()
    t = apply_operation(tl, SetClipFrame(clip_id=tl.main.clips[0].id, frame_x=0.1), ctx())
    t = apply_operations(t, [SplitClip(at_ms=2000), CutRange(start_ms=500, end_ms=1000)], ctx())
    assert all(c.frame_x == 0.1 for c in t.main.clips)


# ------------------------------------------------------------------ render

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
VERTICAL = OutputSettings(width=180, height=320, fps=Rational(num=30, den=1))


def red_blue(path: Path) -> Path:
    """2 s landscape 320x180: left half red, right half blue."""
    subprocess.run(
        [FFMPEG or "ffmpeg", "-v", "error", "-y",
         "-f", "lavfi", "-i", "color=red:s=160x180:r=30:d=2",
         "-f", "lavfi", "-i", "color=blue:s=160x180:r=30:d=2",
         "-filter_complex", "[0][1]hstack", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )  # fmt: skip
    return path


async def render_fit(tmp: Path, fit: str, frame_x: float = 0.5) -> Path:
    src = red_blue(tmp / "rb.mp4")
    p = await probe_file(FFPROBE or "ffprobe", src)
    c = OpContext(assets={TALK: p.ref})
    tl = apply_operations(Timeline(output=VERTICAL), [InsertClip(asset_id=TALK)], c)
    if fit != "contain":
        tl = apply_operation(tl, SetOutput(fit=fit), c)  # type: ignore[arg-type]
    if frame_x != 0.5:
        tl = apply_operation(tl, SetClipFrame(clip_id=tl.main.clips[0].id, frame_x=frame_x), c)
    out = tmp / f"{fit}-{frame_x}.mp4"
    sources = {TALK: RenderSource(src, p.video_stream, p.audio_stream)}
    await render_timeline(
        tl, sources, out, tmp / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    return out


@needs_ffmpeg
async def test_contain_letterboxes(tmp_path: Path) -> None:
    out = await render_fit(tmp_path, "contain")
    assert close(pixel(out, 1.0, 0.5, 0.05), BLACK)  # bar above the picture
    assert close(pixel(out, 1.0, 0.25, 0.5), RED) and close(pixel(out, 1.0, 0.75, 0.5), BLUE)


@needs_ffmpeg
@pytest.mark.parametrize(("frame_x", "colour"), [(0.0, RED), (1.0, BLUE)])
async def test_cover_crops_where_frame_x_says(
    tmp_path: Path, frame_x: float, colour: tuple[int, int, int]
) -> None:
    out = await render_fit(tmp_path, "cover", frame_x)
    for y in (0.05, 0.5, 0.95):  # fills the whole frame, no bars
        assert close(pixel(out, 1.0, 0.5, y), colour)


@needs_ffmpeg
async def test_blur_fills_bars_with_the_picture(tmp_path: Path) -> None:
    out = await render_fit(tmp_path, "blur")
    top = pixel(out, 1.0, 0.25, 0.05)
    assert not close(top, BLACK) and top[0] > top[2]  # blurred red where contain has a bar
    assert close(pixel(out, 1.0, 0.25, 0.5), RED) and close(pixel(out, 1.0, 0.75, 0.5), BLUE)
