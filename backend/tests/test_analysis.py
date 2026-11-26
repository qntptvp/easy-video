"""Local analysis: speech (Silero VAD via faster-whisper) and scene changes (FFmpeg)."""

from pathlib import Path

import pytest

from app.analysis.probe import probe_file
from app.analysis.scenes import detect_scenes, parse_scene_output
from app.analysis.speech import clamp_segments, detect_speech
from app.schemas.analysis import SceneParams, SpeechParams
from tests.media_helpers import FFMPEG, FFPROBE, make_color_video, make_speech_wav

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


def test_parse_scene_output() -> None:
    text = (
        "frame:0    pts:30720  pts_time:1.000\nlavfi.scene_score=1.000000\n"
        "frame:1    pts:30750  pts_time:1.0333\nlavfi.scene_score=0.5\n"  # duplicate within 200 ms
        "frame:2    pts:61440  pts_time:2.000\nlavfi.scene_score=0.9\n"
    )
    assert parse_scene_output(text) == [1000, 2000]
    assert parse_scene_output("") == []


def test_clamp_segments() -> None:
    assert clamp_segments([(0, 500), (900, 1200), (1500, 1600)], 1000) == [(0, 500), (900, 1000)]


@needs_ffmpeg
async def test_scene_changes_found(tmp_path: Path) -> None:
    # colours differ in brightness: the scene score is mostly luma-based
    src = make_color_video(tmp_path / "bwr.mp4", ["black", "white", "red"], audio=False)
    p = await probe_file(FFPROBE or "ffprobe", src)
    assert p.video_stream is not None
    scenes = await detect_scenes(FFMPEG or "ffmpeg", src, p.video_stream, SceneParams())
    assert len(scenes.cuts_ms) == 2
    assert abs(scenes.cuts_ms[0] - 1000) <= 40 and abs(scenes.cuts_ms[1] - 2000) <= 40


@needs_ffmpeg
async def test_tone_is_not_speech(tmp_path: Path) -> None:
    """A pure tone is loud but is not speech: VAD must not report it."""
    src = make_color_video(tmp_path / "tone.mp4", ["red", "green"])
    p = await probe_file(FFPROBE or "ffprobe", src)
    assert p.audio_stream is not None
    r = await detect_speech(FFMPEG or "ffmpeg", src, p.audio_stream, p.ref.duration_ms,
                            tmp_path / "w", SpeechParams())  # fmt: skip
    assert r.segments == []


@needs_ffmpeg
async def test_speech_pauses_found(tmp_path: Path) -> None:
    wav = make_speech_wav(tmp_path / "speech.wav")
    if wav is None:
        pytest.skip("Windows SAPI text-to-speech not available")
    p = await probe_file(FFPROBE or "ffprobe", wav)
    assert p.audio_stream is not None
    r = await detect_speech(FFMPEG or "ffmpeg", wav, p.audio_stream, p.ref.duration_ms,
                            tmp_path / "w", SpeechParams())  # fmt: skip
    gaps = [(a[1], b[0]) for a, b in zip(r.segments, r.segments[1:], strict=False)]
    long_gaps = [g for g in gaps if g[1] - g[0] >= 1300]
    # the scripted 1.5 s and 3 s breaks are found (plus natural sentence pauses)
    assert len(long_gaps) >= 2
    assert any(g[1] - g[0] >= 2800 for g in long_gaps)
    assert r.segments[0][0] < 500 and r.segments[-1][1] > p.ref.duration_ms - 2000
    assert not (tmp_path / "w" / "speech16k.f32").exists()  # temp audio cleaned up
