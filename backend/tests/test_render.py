"""Render integration tests with generated sample media (CLAUDE.md §10)."""

from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.analysis.proxy import build_proxy_args
from app.media.ffmpeg import run_ffmpeg
from app.render.plan import RenderSource, build_render_plan, frame_boundaries
from app.render.runner import render_timeline
from app.schemas.timeline import Clip, MainTrack, OutputSettings, Rational, Timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel, probe

pytestmark = pytest.mark.ffmpeg
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")

RED, GREEN, BLUE = (255, 0, 0), (0, 128, 0), (0, 0, 255)
YELLOW, MAGENTA, BLACK = (255, 255, 0), (255, 0, 255), (0, 0, 0)


@pytest.fixture(scope="module")
def media(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if not (FFMPEG and FFPROBE):
        pytest.skip("ffmpeg not on PATH")
    d = tmp_path_factory.mktemp("media")
    return {
        # 3 s, 16:9-ish 320x240 actually 4:3, 30 fps, with audio
        "a": make_color_video(d / "a.mp4", ["red", "green", "blue"]),
        # 2 s, 4:3, 25 fps, NO audio
        "b": make_color_video(
            d / "b.mp4", ["yellow", "magenta"], size="480x360", fps=25, audio=False
        ),
    }


async def _sources(media: dict[str, Path]) -> tuple[dict[str, RenderSource], Timeline]:
    pa = await probe_file(FFPROBE or "ffprobe", media["a"])
    pb = await probe_file(FFPROBE or "ffprobe", media["b"])
    sources = {
        "ast_AAAA": RenderSource(media["a"], pa.video_stream, pa.audio_stream),
        "ast_BBBB": RenderSource(media["b"], pb.video_stream, pb.audio_stream),
    }
    tl = Timeline(
        output=OutputSettings(width=640, height=360, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": pa.ref, "ast_BBBB": pb.ref},
        main=MainTrack(
            clips=(
                Clip(id="clp_1111", asset_id="ast_AAAA", in_ms=0, out_ms=1000),  # red
                Clip(id="clp_2222", asset_id="ast_BBBB", in_ms=1000, out_ms=2000),  # magenta
                Clip(id="clp_3333", asset_id="ast_AAAA", in_ms=2000, out_ms=2500),  # blue
            )
        ),
    )
    return sources, tl


@needs_ffmpeg
async def test_probe(media: dict[str, Path]) -> None:
    p = await probe_file(FFPROBE or "ffprobe", media["b"])
    assert p.ref.has_video and not p.ref.has_audio
    assert (p.ref.width, p.ref.height) == (480, 360)
    assert p.ref.fps == Rational(num=25, den=1)
    assert 1950 <= p.ref.duration_ms <= 2050


def test_frame_boundaries_do_not_drift() -> None:
    a = {"duration_ms": 100_000, "has_video": True, "has_audio": True}
    clips = tuple(
        Clip(id=f"clp_{i:04d}", asset_id="ast_AAAA", in_ms=i * 100, out_ms=i * 100 + 37)
        for i in range(300)
    )
    tl = Timeline(
        output=OutputSettings(width=640, height=360, fps=Rational(num=30000, den=1001)),
        assets={"ast_AAAA": a},
        main=MainTrack(clips=clips),  # type: ignore[dict-item]
    )
    b = frame_boundaries(tl)
    # 300 clips × 37 ms = 11.1 s → 332.667 frames @ 29.97 → 333 (no accumulated drift)
    assert b[-1] == 333
    assert all(b[i + 1] - b[i] >= 1 for i in range(len(b) - 1))


@needs_ffmpeg
async def test_render_matches_timeline(media: dict[str, Path], tmp_path: Path) -> None:
    sources, tl = await _sources(media)
    out = tmp_path / "out.mp4"
    outcome = await render_timeline(
        tl, sources, out, tmp_path / "work", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264"
    )
    assert outcome.encoder == "x264"
    assert outcome.frames == 75
    assert out.exists() and not (tmp_path / "out.part.mp4").exists()

    info = probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (v["width"], v["height"]) == (640, 360)
    assert int(v["nb_read_frames"]) == 75
    assert abs(float(a["duration"]) - 2.5) < 0.05
    assert a["sample_rate"] == "48000"

    assert close(pixel(out, 0.5), RED)
    assert close(pixel(out, 1.5), MAGENTA)  # B[1000..2000] is magenta
    assert close(pixel(out, 2.25), BLUE)
    assert close(pixel(out, 1.5, x_frac=0.03), BLACK)  # 4:3 source pillarboxed into 16:9
    assert close(pixel(out, 0.5, x_frac=0.03), BLACK)


@needs_ffmpeg
async def test_render_auto_encoder(media: dict[str, Path], tmp_path: Path) -> None:
    """auto = NVENC when it really works on this machine, otherwise x264."""
    sources, tl = await _sources(media)
    out = tmp_path / "auto.mp4"
    outcome = await render_timeline(
        tl, sources, out, tmp_path / "work", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="auto"
    )
    assert outcome.encoder in ("nvenc", "x264")
    assert (
        int(next(s for s in probe(out)["streams"] if s["codec_type"] == "video")["nb_read_frames"])
        == 75
    )


@needs_ffmpeg
async def test_progress_is_reported(media: dict[str, Path], tmp_path: Path) -> None:
    sources, tl = await _sources(media)
    seen: list[float] = []

    async def on_progress(p: float) -> None:
        seen.append(p)

    await render_timeline(
        tl,
        sources,
        tmp_path / "p.mp4",
        tmp_path / "work",
        ffmpeg_bin=FFMPEG or "ffmpeg",
        encoder_pref="x264",
        on_progress=on_progress,
    )
    assert seen and max(seen) > 0.5 and all(0 <= p <= 1 for p in seen)


@needs_ffmpeg
async def test_cancel_removes_partial_file(media: dict[str, Path], tmp_path: Path) -> None:
    from app.media.ffmpeg import FFmpegCancelled

    sources, tl = await _sources(media)

    async def cancel() -> bool:
        return True

    with pytest.raises(FFmpegCancelled):
        await render_timeline(
            tl,
            sources,
            tmp_path / "c.mp4",
            tmp_path / "work",
            ffmpeg_bin=FFMPEG or "ffmpeg",
            encoder_pref="x264",
            should_cancel=cancel,
        )
    assert not (tmp_path / "c.mp4").exists()
    assert not (tmp_path / "c.part.mp4").exists()


@needs_ffmpeg
async def test_proxy_keeps_source_timing(media: dict[str, Path], tmp_path: Path) -> None:
    p = await probe_file(FFPROBE or "ffprobe", media["a"])
    dst = tmp_path / "proxy.mp4"
    await run_ffmpeg(FFMPEG or "ffmpeg", build_proxy_args(media["a"], dst, p, height=120))
    pp = await probe_file(FFPROBE or "ffprobe", dst)
    assert pp.ref.height == 120 and pp.ref.has_audio
    assert abs(pp.ref.duration_ms - p.ref.duration_ms) < 100
    assert close(pixel(dst, 1.5), GREEN)


def test_plan_rejects_empty_timeline(tmp_path: Path) -> None:
    from app.render.plan import RenderPlanError

    with pytest.raises(RenderPlanError):
        build_render_plan(Timeline(), {}, tmp_path / "x.mp4", tmp_path / "f.txt", "x264")
