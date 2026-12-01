"""v7 (E5c): colour, blur, vignette and slow zoom on main clips."""

from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.operations.context import OpContext, sequential_ids
from app.operations.timeline_ops import apply_operation
from app.render.plan import RenderSource, effects_chain, warmth_kelvin
from app.render.runner import render_timeline
from app.schemas.operations import SetClipEffects, SplitClip
from app.schemas.timeline import (
    AssetRef,
    Clip,
    ClipEffects,
    ColorFx,
    MainTrack,
    OutputSettings,
    Rational,
    SlowZoom,
    Timeline,
)
from tests.media_helpers import FFMPEG, FFPROBE, make_color_video, pixel, probe

REF = AssetRef(duration_ms=10_000, has_video=True, has_audio=True, width=320, height=240)
CTX = OpContext(new_id=sequential_ids())


def _tl() -> Timeline:
    return Timeline(
        output=OutputSettings(width=320, height=180, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": REF},
        main=MainTrack(clips=(Clip(id="clp_0001", asset_id="ast_AAAA", in_ms=0, out_ms=4000),)),
    )


def test_set_and_clear_effects() -> None:
    fx = ClipEffects(color=ColorFx(saturation=0), vignette=0.5)
    tl = apply_operation(_tl(), SetClipEffects(clip_id="clp_0001", effects=fx), CTX)
    assert tl.main.clips[0].effects == fx
    # neutral values are stored as "no effects"
    off = apply_operation(tl, SetClipEffects(clip_id="clp_0001", effects=ClipEffects()), CTX)
    assert off.main.clips[0].effects is None
    # a split keeps the look on both parts
    split = apply_operation(tl, SplitClip(at_ms=2000), CTX)
    assert [c.effects for c in split.main.clips] == [fx, fx]


def test_filter_chain() -> None:
    assert effects_chain(None, 320, 180, 30, "30/1") == ""
    chain = effects_chain(
        ClipEffects(color=ColorFx(brightness=0.1, warmth=1), blur=0.5, zoom=SlowZoom()),
        320, 180, 31, "30/1",
    )  # fmt: skip
    assert chain.startswith("scale=640:360,zoompan=z='(1.0000+(0.2000)*on/30)'")
    assert "eq=brightness=0.100" in chain and "colortemperature=temperature=4000," in chain
    assert "gblur=sigma=1.00," in chain and chain.endswith(",")
    assert warmth_kelvin(-1) == 10000 and warmth_kelvin(0) == 6500


needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


@pytest.mark.ffmpeg
@needs_ffmpeg
async def test_render_with_effects(tmp_path: Path) -> None:
    """Black and white + vignette on the first clip, slow zoom on the second: same length,
    grey picture with dark corners, then the untouched colour."""
    src = make_color_video(tmp_path / "rgb.mp4", ["red", "green"])
    p = await probe_file(FFPROBE or "ffprobe", src)
    bw = ClipEffects(color=ColorFx(saturation=0), vignette=1)
    zoom = ClipEffects(zoom=SlowZoom(from_scale=1, to_scale=1.5, to_x=0.2))
    tl = Timeline(
        output=OutputSettings(width=320, height=180, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": p.ref},
        main=MainTrack(
            clips=(
                Clip(id="clp_0001", asset_id="ast_AAAA", in_ms=0, out_ms=1000, effects=bw),
                Clip(id="clp_0002", asset_id="ast_AAAA", in_ms=1000, out_ms=2000, effects=zoom),
            )
        ),
    )
    out = tmp_path / "out.mp4"
    res = await render_timeline(
        tl, {"ast_AAAA": RenderSource(src, p.video_stream, p.audio_stream)}, out,
        tmp_path / "work", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264",
    )  # fmt: skip
    assert res.frames == 60
    v = next(s for s in probe(out)["streams"] if s["codec_type"] == "video")
    assert int(v["nb_read_frames"]) == 60
    r, g, b = pixel(out, 0.5)
    assert abs(r - g) < 25 and abs(g - b) < 25 and r > 40  # red turned grey
    corner = pixel(out, 0.5, x_frac=0.3, y_frac=0.05)
    assert sum(corner) < sum((r, g, b))  # darker towards the edge
    assert pixel(out, 1.5)[1] > 90  # the zoomed clip is still green
