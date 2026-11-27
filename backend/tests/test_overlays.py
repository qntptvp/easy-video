"""Overlays (picture-in-picture): Transform on video-track items — operations and render."""

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.analysis.probe import probe_file
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import AddItem, AddTrack, CutRange, InsertClip, SetItemTransform
from app.schemas.timeline import (
    STILL_DURATION_MS,
    AssetRef,
    OutputSettings,
    Rational,
    Timeline,
    Transform,
)
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

VID = AssetRef(duration_ms=10_000, has_video=True, has_audio=True)
IMG = AssetRef(duration_ms=STILL_DURATION_MS, has_video=True, has_audio=False, still=True)
CORNER = Transform(x=0.85, y=0.2, scale=0.25)


def ctx() -> OpContext:
    return OpContext(assets={"ast_MAIN1": VID, "ast_LOGO1": IMG})


def base() -> Timeline:
    return apply_operations(Timeline(), [InsertClip(asset_id="ast_MAIN1"), AddTrack(kind="video"),
                                         AddTrack(kind="audio")], ctx())  # fmt: skip


def test_add_and_move_an_overlay() -> None:
    tl = base()
    vt, at = tl.tracks[0].id, tl.tracks[1].id
    t = apply_operation(tl, AddItem(track_id=vt, asset_id="ast_LOGO1", at_ms=1000,
                                    transform=CORNER), ctx())  # fmt: skip
    item = t.tracks[0].items[0]
    assert item.transform == CORNER
    moved = Transform(x=0.1, y=0.9, scale=0.5, opacity=0.6)
    t2 = apply_operation(t, SetItemTransform(item_id=item.id, transform=moved), ctx())
    assert t2.tracks[0].items[0].transform == moved
    full = apply_operation(t2, SetItemTransform(item_id=item.id, transform=None), ctx())
    assert full.tracks[0].items[0].transform is None  # back to a full-frame cutaway
    # it follows its clip like any anchored item
    t3 = apply_operation(t, CutRange(start_ms=0, end_ms=500), ctx())
    assert t3.item_start_ms(t3.tracks[0].items[0]) == 500 and t3.tracks[0].items[0].transform
    for op, code in [
        (SetItemTransform(item_id=item.id, transform=CORNER), "no_op"),
        (SetItemTransform(item_id="itm_nope1", transform=CORNER), "item_not_found"),
        (AddItem(track_id=at, asset_id="ast_MAIN1", transform=CORNER), "not_a_video_track"),
    ]:
        with pytest.raises(OperationError) as e:
            apply_operation(t, op, ctx())  # type: ignore[arg-type]
        assert e.value.code == code


def test_transform_bounds() -> None:
    # may sit partly outside the frame, but not anywhere
    bads = (
        {"x": 1.6},
        {"y": -0.6},
        {"scale": 0},
        {"scale": 3.5},
        {"opacity": 0},
        {"rotation": 200},
    )
    for bad in bads:
        with pytest.raises(ValidationError):
            Transform(**bad)  # type: ignore[arg-type]


# ------------------------------------------------------------------ render

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
RED, GREEN = (255, 0, 0), (0, 128, 0)
OUT = OutputSettings(width=320, height=180, fps=Rational(num=30, den=1))


def image(path: Path, colour: str) -> Path:
    # format=rgba must be in the source graph: after it, the colour has already lost its alpha
    src = f"color=c={colour}:s=160x90,format=rgba"
    subprocess.run([FFMPEG or "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", src,
                    "-frames:v", "1", str(path)], check=True)  # fmt: skip
    return path


async def render_with(tmp: Path, img: Path, tf: Transform | None) -> Path:
    main = make_color_video(tmp / "red.mp4", ["red", "red"])
    pm = await probe_file(FFPROBE or "ffprobe", main)
    pi = await probe_file(FFPROBE or "ffprobe", img)
    c = OpContext(assets={"ast_MAIN1": pm.ref, "ast_LOGO1": pi.ref})
    tl = apply_operations(Timeline(output=OUT), [InsertClip(asset_id="ast_MAIN1"),
                                                 AddTrack(kind="video")], c)  # fmt: skip
    tl = apply_operation(tl, AddItem(track_id=tl.tracks[0].id, asset_id="ast_LOGO1", at_ms=0,
                                     out_ms=2000, transform=tf), c)  # fmt: skip
    out = tmp / f"o-{img.stem}.mp4"
    srcs = {"ast_MAIN1": RenderSource(main, pm.video_stream, pm.audio_stream),
            "ast_LOGO1": RenderSource(img, pi.video_stream, pi.audio_stream)}  # fmt: skip
    await render_timeline(tl, srcs, out, tmp / "w", ffmpeg_bin=FFMPEG or "ffmpeg",
                          encoder_pref="x264")  # fmt: skip
    return out


@needs_ffmpeg
async def test_overlay_sits_where_the_transform_says(tmp_path: Path) -> None:
    out = await render_with(tmp_path, image(tmp_path / "g.png", "green"), CORNER)
    assert close(pixel(out, 1.0, 0.85, 0.2), GREEN)  # the logo, top right
    assert close(pixel(out, 1.0, 0.5, 0.5), RED)  # main picture elsewhere
    assert close(pixel(out, 1.0, 0.85, 0.6), RED)  # logo is 25% wide: not that far down


@needs_ffmpeg
async def test_opacity_blends(tmp_path: Path) -> None:
    tf = Transform(x=0.5, y=0.5, scale=0.5, opacity=0.5)
    r, g, _ = pixel(await render_with(tmp_path, image(tmp_path / "g.png", "green"), tf), 1.0)
    assert 90 < r < 170 and 30 < g < 100  # half red, half green


@needs_ffmpeg
async def test_transparent_png_keeps_the_picture(tmp_path: Path) -> None:
    clear = image(tmp_path / "clear.png", "green@0.0")
    out = await render_with(tmp_path, clear, Transform(x=0.5, y=0.5, scale=1.0))
    assert close(pixel(out, 1.0, 0.5, 0.5), RED)


@needs_ffmpeg
async def test_no_transform_is_still_a_full_frame_cutaway(tmp_path: Path) -> None:
    out = await render_with(tmp_path, image(tmp_path / "g.png", "green"), None)
    assert close(pixel(out, 1.0, 0.1, 0.1), GREEN) and close(pixel(out, 1.0, 0.9, 0.9), GREEN)


def bar(path: Path, size: str, filt: str) -> Path:
    subprocess.run([FFMPEG or "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=green:s={size},format=rgba{filt}", "-frames:v", "1", str(path)],
                   check=True)  # fmt: skip
    return path


@needs_ffmpeg
async def test_rotation_turns_the_overlay(tmp_path: Path) -> None:
    # a wide 160x40 bar at half the frame width (320x180): turned 90 degrees it stands upright
    img = bar(tmp_path / "bar.png", "160x40", "")
    flat = await render_with(tmp_path, img, Transform(x=0.5, y=0.5, scale=0.5))
    assert close(pixel(flat, 1.0, 0.3, 0.5), GREEN) and close(pixel(flat, 1.0, 0.5, 0.15), RED)
    up = await render_with(tmp_path, img, Transform(x=0.5, y=0.5, scale=0.5, rotation=90))
    assert close(pixel(up, 1.0, 0.5, 0.15), GREEN)  # now reaches up
    assert close(pixel(up, 1.0, 0.3, 0.5), RED)  # and no longer sideways
    assert close(pixel(up, 1.0, 0.62, 0.15), RED)  # the uncovered corners stay transparent


@needs_ffmpeg
async def test_flip_mirrors_the_overlay(tmp_path: Path) -> None:
    # left half green, right half white (the white half drawn with drawbox)
    img = bar(tmp_path / "half.png", "160x90", ",drawbox=x=80:y=0:w=80:h=90:color=white:t=fill")
    plain = await render_with(tmp_path, img, Transform(x=0.5, y=0.5, scale=0.5))
    assert close(pixel(plain, 1.0, 0.35, 0.5), GREEN)
    flipped = await render_with(tmp_path, img, Transform(x=0.5, y=0.5, scale=0.5, flip_h=True))
    assert close(pixel(flipped, 1.0, 0.35, 0.5), (255, 255, 255))
    assert close(pixel(flipped, 1.0, 0.65, 0.5), GREEN)
