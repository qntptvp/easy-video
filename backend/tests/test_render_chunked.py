"""Chunked rendering for long timelines (hundreds of clips)."""

from pathlib import Path

import pytest

import app.render.runner as runner_mod
from app.analysis.probe import probe_file
from app.media.ffmpeg import FFmpegError
from app.render.plan import RenderSource, chunk_ranges, concat_list
from app.render.runner import render_timeline
from app.schemas.timeline import Clip, MainTrack, OutputSettings, Rational, Timeline
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel, probe

pytestmark = pytest.mark.ffmpeg
needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")

RED, GREEN, BLUE = (255, 0, 0), (0, 128, 0), (0, 0, 255)


def test_chunk_ranges() -> None:
    assert chunk_ranges(5, 2) == [range(0, 2), range(2, 4), range(4, 5)]
    assert chunk_ranges(3, 40) == [range(0, 3)]
    with pytest.raises(ValueError):
        chunk_ranges(3, 0)


def test_concat_list_quotes_paths(tmp_path: Path) -> None:
    text = concat_list([tmp_path / "a.mov", tmp_path / "it's.mov"])
    lines = text.strip().splitlines()
    assert lines[0].startswith("file '") and lines[0].endswith("/a.mov'")
    assert lines[1].endswith("/it'\\''s.mov'")
    assert "\\" not in lines[0]  # forward slashes only


@pytest.fixture(scope="module")
def src(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if not (FFMPEG and FFPROBE):
        pytest.skip("ffmpeg not on PATH")
    return make_color_video(tmp_path_factory.mktemp("m") / "rgb.mp4", ["red", "green", "blue"])


async def _timeline(src: Path, clips: list[tuple[int, int]], w: int = 320, h: int = 180):
    p = await probe_file(FFPROBE or "ffprobe", src)
    tl = Timeline(
        output=OutputSettings(width=w, height=h, fps=Rational(num=30, den=1)),
        assets={"ast_AAAA": p.ref},
        main=MainTrack(
            clips=tuple(
                Clip(id=f"clp_{i:05d}", asset_id="ast_AAAA", in_ms=a, out_ms=b)
                for i, (a, b) in enumerate(clips)
            )
        ),
    )
    return tl, {"ast_AAAA": RenderSource(src, p.video_stream, p.audio_stream)}


def _counts(out: Path) -> tuple[int, float]:
    info = probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    return int(v["nb_read_frames"]), float(a["duration"])


@needs_ffmpeg
async def test_chunked_equals_single_pass(src: Path, tmp_path: Path) -> None:
    clips = [(0, 1000), (1000, 2000), (2000, 2500)]  # red, green, blue
    tl, sources = await _timeline(src, clips)
    one = await render_timeline(
        tl, sources, tmp_path / "one.mp4", tmp_path / "w",
        ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264",
    )  # fmt: skip
    many = await render_timeline(
        tl, sources, tmp_path / "many.mp4", tmp_path / "w",
        ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264", max_clips_per_pass=1,
    )  # fmt: skip
    assert (one.chunks, many.chunks) == (1, 3)
    assert one.frames == many.frames == 75
    for out in (tmp_path / "one.mp4", tmp_path / "many.mp4"):
        frames, audio_s = _counts(out)
        assert frames == 75 and abs(audio_s - 2.5) < 0.03
        assert close(pixel(out, 0.5), RED)
        assert close(pixel(out, 1.5), GREEN)
        assert close(pixel(out, 2.25), BLUE)
    assert not list((tmp_path / "w").glob("*.chunks-*"))  # chunk dirs cleaned up


@needs_ffmpeg
async def test_two_hundred_clips(src: Path, tmp_path: Path) -> None:
    """200 alternating 100 ms clips → 5 chunks of 40, exact length, correct order."""
    clips = [(0, 100) if i % 2 == 0 else (2000, 2100) for i in range(200)]  # red / blue
    tl, sources = await _timeline(src, clips)
    out = tmp_path / "long.mp4"
    seen: list[float] = []

    async def on_progress(p: float) -> None:
        seen.append(p)

    res = await render_timeline(
        tl, sources, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg",
        encoder_pref="x264", on_progress=on_progress,
    )  # fmt: skip
    assert res.chunks == 5 and res.frames == 600
    frames, audio_s = _counts(out)
    assert frames == 600
    assert abs(audio_s - 20.0) < 0.03
    # sample around the 40-clip chunk joins (clip 39 → 40 at t = 4.0 s, 79 → 80 at 8.0 s)
    for t, color in [(0.05, RED), (0.15, BLUE), (3.95, BLUE), (4.05, RED), (8.05, RED),
                     (19.95, BLUE)]:  # fmt: skip
        assert close(pixel(out, t), color), t
    assert seen == sorted(seen) and seen[-1] > 0.95


@needs_ffmpeg
async def test_failed_chunked_render_reuses_finished_chunks(
    src: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tl, sources = await _timeline(src, [(0, 500)] * 1 + [(500, 1000), (2000, 2500)])
    broken = {"ast_AAAA": RenderSource(tmp_path / "missing.mp4", 0, 1)}
    calls = 0
    real = runner_mod.run_ffmpeg

    async def counting(*a, **kw):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        if calls == 2:  # second chunk fails as if the source vanished
            return await real(a[0], ["-i", str(broken["ast_AAAA"].path), "-f", "null", "-"])
        return await real(*a, **kw)

    monkeypatch.setattr(runner_mod, "run_ffmpeg", counting)
    work = tmp_path / "w"
    with pytest.raises(FFmpegError):
        await render_timeline(
            tl, sources, tmp_path / "x.mp4", work, ffmpeg_bin=FFMPEG or "ffmpeg",
            encoder_pref="x264", max_clips_per_pass=1,
        )  # fmt: skip
    kept = sorted(p.name for p in (work / "x.chunks-x264").glob("*.mov"))
    assert kept == ["chunk_0000.mov"]  # finished chunk kept, partial one removed

    calls = 0
    monkeypatch.setattr(runner_mod, "run_ffmpeg", counting_ok := _counter(real))
    res = await render_timeline(
        tl, sources, tmp_path / "x.mp4", work, ffmpeg_bin=FFMPEG or "ffmpeg",
        encoder_pref="x264", max_clips_per_pass=1,
    )  # fmt: skip
    assert counting_ok.calls == 3  # chunks 1 and 2 + concat; chunk 0 reused
    assert res.frames == 45 and _counts(tmp_path / "x.mp4")[0] == 45


def _counter(real):  # type: ignore[no-untyped-def]
    async def f(*a, **kw):  # type: ignore[no-untyped-def]
        f.calls += 1  # type: ignore[attr-defined]
        return await real(*a, **kw)

    f.calls = 0  # type: ignore[attr-defined]
    return f
