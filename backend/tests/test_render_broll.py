"""Render b-roll cutaways: picture is replaced frame-exactly, main audio keeps playing."""

from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.operations import OpContext, apply_operations
from app.render.plan import RenderSource, collect_overlays
from app.render.runner import render_timeline
from app.schemas.operations import AddItem, AddTrack, CutRange, InsertClip, SetTrack, SplitClip
from app.schemas.timeline import OutputSettings, Rational, Timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel, probe
from tests.test_render_audio import level

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
OUT = OutputSettings(width=320, height=180, fps=Rational(num=30, den=1))
RED, GREEN, BLUE = (255, 0, 0), (0, 128, 0), (0, 0, 255)


@pytest.fixture(scope="module")
def media(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if not (FFMPEG and FFPROBE):
        pytest.skip("ffmpeg not on PATH")
    d = tmp_path_factory.mktemp("b")
    return {
        "main": make_color_video(d / "main.mp4", ["red"] * 6, audio=False),  # silent red, 6 s
        "broll": make_color_video(d / "broll.mp4", ["green", "blue"]),  # 2 s, 440 Hz tone
    }


async def build(media: dict[str, Path], extra: list[object]):  # type: ignore[no-untyped-def]
    refs, sources = {}, {}
    for name, aid in (("main", "ast_MAIN"), ("broll", "ast_BROL")):
        p = await probe_file(FFPROBE or "ffprobe", media[name])
        refs[aid] = p.ref
        sources[aid] = RenderSource(media[name], p.video_stream, p.audio_stream)
    ids = iter(["clp_main1", "trk_broll", "itm_broll", *[f"clp_x{i:04d}" for i in range(50)]])
    ctx = OpContext(assets=refs, new_id=lambda _p: next(ids))
    ops = [
        InsertClip(asset_id="ast_MAIN"),
        AddTrack(name="b", kind="video"),
        AddItem(track_id="trk_broll", asset_id="ast_BROL", at_ms=2000),  # covers 2 s .. 4 s
        *extra,
    ]
    return apply_operations(Timeline(output=OUT), ops, ctx), sources  # type: ignore[arg-type]


async def render(tl: Timeline, sources, out: Path, **kw):  # type: ignore[no-untyped-def]
    return await render_timeline(
        tl, sources, out, out.parent / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264", **kw
    )


def frames_of(path: Path) -> int:
    v = next(s for s in probe(path)["streams"] if s["codec_type"] == "video")
    return int(v["nb_read_frames"])


@needs_ffmpeg
async def test_cutaway_covers_exactly_its_range(media: dict[str, Path], tmp_path: Path) -> None:
    tl, sources = await build(media, [])
    (ov,) = collect_overlays(tl, sources)
    assert (ov.start_frame, ov.end_frame) == (60, 120)
    out = tmp_path / "o.mp4"
    res = await render(tl, sources, out)
    assert res.frames == 180 and frames_of(out) == 180
    assert close(pixel(out, 1.0), RED)
    assert close(pixel(out, 1.9), RED)  # last frames before the cutaway
    assert close(pixel(out, 2.1), GREEN)  # b-roll starts with its first second
    assert close(pixel(out, 3.5), BLUE)
    assert close(pixel(out, 4.1), RED)  # main picture is back
    assert level(out, 2.3, 1.2) < -70  # video tracks are muted by default


@needs_ffmpeg
async def test_unmuted_broll_audio_is_mixed(media: dict[str, Path], tmp_path: Path) -> None:
    tl, sources = await build(media, [SetTrack(track_id="trk_broll", muted=False)])
    out = tmp_path / "a.mp4"
    await render(tl, sources, out)
    assert level(out, 2.3, 1.2) > -30
    assert level(out, 0.3, 1.2) < -70 and level(out, 4.4, 1.2) < -70


@needs_ffmpeg
async def test_broll_follows_cut_and_chunked_render_matches(
    media: dict[str, Path], tmp_path: Path
) -> None:
    # cut the first second: b-roll moves to 1 s .. 3 s; then split so it spans chunk borders
    tl, sources = await build(
        media, [CutRange(start_ms=0, end_ms=1000), SplitClip(at_ms=2000), SplitClip(at_ms=4000)]
    )
    one, many = tmp_path / "one.mp4", tmp_path / "many.mp4"
    r1 = await render(tl, sources, one)
    r2 = await render(tl, sources, many, max_clips_per_pass=1)
    assert (r1.chunks, r2.chunks) == (1, 3) and r1.frames == r2.frames == 150
    for out in (one, many):
        assert frames_of(out) == 150
        assert close(pixel(out, 0.5), RED)
        assert close(pixel(out, 1.2), GREEN)
        assert close(pixel(out, 1.9), GREEN)  # just before the chunk border at 2 s
        assert close(pixel(out, 2.1), BLUE)  # b-roll continues seamlessly across it
        assert close(pixel(out, 3.2), RED)
