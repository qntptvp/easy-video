"""Render mixes audio tracks: levels are measured on the rendered file."""

import re
import subprocess
from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.operations import OpContext, apply_operations
from app.render.audio import db_to_gain, duck_gain, duck_intervals, timeline_speech
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import (
    AddItem,
    AddTrack,
    InsertClip,
    SetClipVolume,
    SetItemAudio,
    SetTrack,
    SplitClip,
)
from app.schemas.timeline import Ducking, OutputSettings, Rational, Timeline
from tests.media_helpers import FFMPEG, FFPROBE, make_color_video, probe

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
OUT = OutputSettings(width=320, height=180, fps=Rational(num=30, den=1))


def level(path: Path, start: float, dur: float, band_hz: int | None = None) -> float:
    """Mean volume (dB) of a window, optionally only around one frequency."""
    af = "volumedetect"
    if band_hz:
        af = f"bandpass=f={band_hz}:width_type=h:w=100,volumedetect"
    err = subprocess.run(
        [FFMPEG or "ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(dur), "-i", str(path),
         "-vn", "-af", af, "-f", "null", "-"],
        capture_output=True, text=True,
    ).stderr  # fmt: skip
    m = re.search(r"mean_volume: (-?[\d.]+|-inf) dB", err)
    assert m, err[-400:]
    return float(m.group(1)) if m.group(1) != "-inf" else -120.0


def test_duck_envelope_math() -> None:
    held = duck_intervals([(2000, 2500), (2700, 3000), (8000, 9000)], fade_ms=300)
    assert held == [(2000, 3000), (8000, 9000)]  # the 200 ms pause is merged
    assert duck_gain(1000, held, -20, 300) == pytest.approx(1.0)
    assert duck_gain(2500, held, -20, 300) == pytest.approx(db_to_gain(-20))
    assert duck_gain(1850, held, -20, 300) == pytest.approx(1 - 0.9 * 0.5)  # halfway down
    assert duck_gain(3300, held, -20, 300) == pytest.approx(1.0)


@pytest.fixture(scope="module")
def media(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    if not (FFMPEG and FFPROBE):
        pytest.skip("ffmpeg not on PATH")
    d = tmp_path_factory.mktemp("a")
    music = d / "music.m4a"
    subprocess.run(
        [FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "sine=frequency=1000:sample_rate=48000:d=10", "-c:a", "aac", str(music)],
        check=True,
    )  # fmt: skip
    return {
        "mute": make_color_video(d / "mute.mp4", ["red"] * 6, audio=False),  # 6 s, no audio
        "talk": make_color_video(d / "talk.mp4", ["blue"] * 6),  # 6 s with a 440 Hz tone
        "music": music,
    }


async def build(media: dict[str, Path], main: str, extra_ops: list[object]):  # type: ignore[no-untyped-def]
    refs, sources = {}, {}
    for name, aid in (("mute", "ast_MUTE"), ("talk", "ast_TALK"), ("music", "ast_SONG")):
        p = await probe_file(FFPROBE or "ffprobe", media[name])
        refs[aid] = p.ref
        sources[aid] = RenderSource(media[name], p.video_stream, p.audio_stream)
    ids = iter(["clp_main1", "trk_music", "itm_song1", *[f"clp_x{i:04d}" for i in range(50)]])
    ctx = OpContext(assets=refs, new_id=lambda _p: next(ids))
    ops = [InsertClip(asset_id=main), AddTrack(name="m"), *extra_ops]
    return apply_operations(Timeline(output=OUT), ops, ctx), sources  # type: ignore[arg-type]


async def render(tl: Timeline, sources, out: Path, **kw):  # type: ignore[no-untyped-def]
    return await render_timeline(
        tl, sources, out, out.parent / "w", ffmpeg_bin=FFMPEG or "ffmpeg", encoder_pref="x264", **kw
    )


@needs_ffmpeg
async def test_music_position_volume_and_fade(media: dict[str, Path], tmp_path: Path) -> None:
    # music from t = 2 s, 3 s long, with a 1 s fade-in, over a silent main clip
    item = AddItem(track_id="trk_music", asset_id="ast_SONG", out_ms=3000, at_ms=2000)
    tl, sources = await build(
        media, "ast_MUTE", [item, SetItemAudio(item_id="itm_song1", fade_in_ms=1000)]
    )
    ref = tmp_path / "ref.mp4"
    await render(tl, sources, ref)
    assert level(ref, 0.2, 1.5) < -70  # nothing before the item starts
    full = level(ref, 3.2, 1.5)
    assert full > -30
    assert level(ref, 2.0, 0.4) < full - 8  # the start of the fade-in is much quieter
    assert level(ref, 5.3, 0.6) < -70  # the item ended at 5 s
    a = next(s for s in probe(ref)["streams"] if s["codec_type"] == "audio")
    assert abs(float(a["duration"]) - 6.0) < 0.03  # music never changes the length

    # -12 dB on the track: 12 dB quieter
    tl2, _ = await build(media, "ast_MUTE", [item, SetTrack(track_id="trk_music", volume_db=-12)])
    quiet = tmp_path / "quiet.mp4"
    await render(tl2, sources, quiet)
    assert level(quiet, 3.2, 1.5) == pytest.approx(full - 12, abs=1.0)


@needs_ffmpeg
async def test_long_music_is_cut_and_muted_track_is_silent(
    media: dict[str, Path], tmp_path: Path
) -> None:
    # 10 s of music starting at 4 s on a 6 s timeline
    tl, sources = await build(
        media, "ast_MUTE", [AddItem(track_id="trk_music", asset_id="ast_SONG", at_ms=4000)]
    )
    out = tmp_path / "cut.mp4"
    res = await render(tl, sources, out)
    assert res.frames == 180
    assert level(out, 4.5, 1.0) > -30
    tl_m = apply_operations(tl, [SetTrack(track_id="trk_music", muted=True)], OpContext())
    muted = tmp_path / "muted.mp4"
    await render(tl_m, sources, muted)
    assert level(muted, 4.5, 1.0) < -70


@needs_ffmpeg
async def test_ducking_and_clip_volume(media: dict[str, Path], tmp_path: Path) -> None:
    # the main clip has a 440 Hz tone; pretend analysis found speech from 2 s to 4 s
    tl, sources = await build(
        media,
        "ast_TALK",
        [
            AddItem(track_id="trk_music", asset_id="ast_SONG", out_ms=6000),
            SetTrack(track_id="trk_music", ducking=Ducking(under_speech_db=-20, fade_ms=200)),
            SetClipVolume(clip_id="clp_main1", volume_db=-10),
        ],
    )
    speech = {"ast_TALK": [(2000, 4000)]}
    assert timeline_speech(tl, speech) == [(2000, 4000)]
    out = tmp_path / "duck.mp4"
    await render(tl, sources, out, speech_by_asset=speech)
    music_open = level(out, 0.3, 1.2, band_hz=1000)
    assert level(out, 2.5, 1.0, band_hz=1000) == pytest.approx(music_open - 20, abs=2.0)
    assert level(out, 4.6, 1.0, band_hz=1000) == pytest.approx(music_open, abs=1.5)

    # clip volume: the 440 Hz main audio is 10 dB lower than without the setting
    tl0, _ = await build(media, "ast_TALK", [])
    plain = tmp_path / "plain.mp4"
    await render(tl0, sources, plain)
    assert level(out, 0.3, 1.2, band_hz=440) == pytest.approx(
        level(plain, 0.3, 1.2, band_hz=440) - 10, abs=1.5
    )


@needs_ffmpeg
async def test_chunked_render_mixes_the_same(media: dict[str, Path], tmp_path: Path) -> None:
    tl, sources = await build(
        media,
        "ast_MUTE",
        [
            AddItem(track_id="trk_music", asset_id="ast_SONG", out_ms=3000, at_ms=2000),
            SplitClip(at_ms=2000),
            SplitClip(at_ms=4000),
        ],
    )
    one, many = tmp_path / "one.mp4", tmp_path / "many.mp4"
    r1 = await render(tl, sources, one)
    r2 = await render(tl, sources, many, max_clips_per_pass=1)
    assert (r1.chunks, r2.chunks) == (1, 3) and r1.frames == r2.frames == 180
    for t in (0.3, 3.2, 5.3):
        assert level(many, t, 0.6) == pytest.approx(level(one, t, 0.6), abs=1.0)
