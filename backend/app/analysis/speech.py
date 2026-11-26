"""Speech detection with Silero VAD (the ONNX model bundled in faster-whisper, no torch).

Audio is decoded by our own ffmpeg to 16 kHz mono float32, so faster-whisper's PyAV
decoder is never used here.
"""

import asyncio
from pathlib import Path

import numpy as np

from app.media.ffmpeg import CancelFn, ProgressFn, run_ffmpeg
from app.schemas.analysis import SpeechAnalysis, SpeechParams

SAMPLE_RATE = 16_000


def extract_audio_args(src: Path, dst: Path, audio_stream: int) -> list[str]:
    return [
        "-i", str(src), "-map", f"0:{audio_stream}", "-vn", "-sn", "-dn",
        "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", str(dst),
    ]  # fmt: skip


def _vad(pcm_path: Path, params: SpeechParams) -> list[tuple[int, int]]:
    from faster_whisper.vad import VadOptions, get_speech_timestamps  # heavy import, lazy

    audio = np.fromfile(pcm_path, dtype=np.float32)
    if audio.size == 0:
        return []
    opts = VadOptions(
        threshold=params.threshold,
        min_speech_duration_ms=params.min_speech_ms,
        min_silence_duration_ms=params.min_gap_ms,
        speech_pad_ms=0,
    )
    out: list[tuple[int, int]] = []
    for seg in get_speech_timestamps(audio, opts, sampling_rate=SAMPLE_RATE):
        s = int(seg["start"]) * 1000 // SAMPLE_RATE
        e = -(-int(seg["end"]) * 1000 // SAMPLE_RATE)
        if out and s <= out[-1][1]:  # defensive: merge touching segments
            out[-1] = (out[-1][0], max(out[-1][1], e))
        elif e > s:
            out.append((s, e))
    return out


def clamp_segments(segments: list[tuple[int, int]], duration_ms: int) -> list[tuple[int, int]]:
    return [
        (s, min(e, duration_ms)) for s, e in segments if s < duration_ms and min(e, duration_ms) > s
    ]


async def detect_speech(
    ffmpeg_bin: str,
    src: Path,
    audio_stream: int,
    duration_ms: int,
    work_dir: Path,
    params: SpeechParams,
    *,
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
) -> SpeechAnalysis:
    work_dir.mkdir(parents=True, exist_ok=True)
    pcm = work_dir / "speech16k.f32"
    try:
        await run_ffmpeg(
            ffmpeg_bin,
            extract_audio_args(src, pcm, audio_stream),
            total_ms=duration_ms,
            on_progress=on_progress,
            should_cancel=should_cancel,
        )
        segments = await asyncio.to_thread(_vad, pcm, params)  # CPU-bound: keep the loop free
    finally:
        pcm.unlink(missing_ok=True)
    return SpeechAnalysis(duration_ms=duration_ms, segments=clamp_segments(segments, duration_ms))
