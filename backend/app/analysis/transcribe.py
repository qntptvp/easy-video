"""Speech-to-text with faster-whisper (CTranslate2), on the GPU when available.

Audio is decoded by our own ffmpeg to 16 kHz mono float32 (as in speech.py); PyAV is not used.
The loaded model is cached per process, so the gpu worker keeps it between jobs.
Decision: docs/decisions/0007-transcription.md.
"""

import asyncio
import os
import sys
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from app.analysis.glossary import apply_fixes
from app.analysis.speech import extract_audio_args
from app.media.ffmpeg import CancelFn, ProgressFn, run_ffmpeg
from app.schemas.analysis import (
    TranscriptAnalysis,
    TranscriptParams,
    TranscriptSegment,
    TranscriptWord,
)

# huggingface_hub warns on every download when Windows has no symlink support (no developer mode)
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

POLL_S = 2.0  # how often progress/cancel are checked while the model runs

# Filler sounds. A run of >= FILLER_RUN of them in a row is a known Whisper hallucination over
# silence/noise ("ừ ừ ừ à à à …") and is dropped. Single fillers in real speech are kept.
FILLERS = frozenset(
    {"ừ", "ừm", "ờ", "ờm", "ơ", "ư", "à", "a", "á", "ạ", "ả", "ã", "hừm", "hử", "ồ",
     "um", "uh", "uhm", "hmm", "mm", "ah", "oh", "eh"}
)  # fmt: skip
FILLER_RUN = 4
# Decoding options against hallucinations (decision 0007): don't let one bad segment steer the
# next, and skip silent stretches the model would otherwise fill with invented text.
DECODE_OPTIONS: dict[str, Any] = {
    "condition_on_previous_text": False,
    "hallucination_silence_threshold": 2.0,
}


class TranscriptionCancelled(Exception):
    pass


class TranscriptionUnavailable(Exception):
    """The configured device cannot be used (e.g. WHISPER_DEVICE=cuda without CUDA)."""


# ------------------------------------------------------------------ device / model


@cache
def load_cuda_libs() -> bool:
    """Make cuBLAS loadable for CTranslate2.

    The Windows CTranslate2 wheel ships cuDNN but loads cuBLAS by name on first GPU use. Preloading
    the DLLs from the `nvidia-cublas-cu12` wheel by full path makes that lookup succeed
    (`os.add_dll_directory` does not help: a plain LoadLibrary ignores it). On other platforms
    the system CUDA libraries are used.
    """
    if sys.platform != "win32":
        return True
    try:
        import nvidia.cublas
    except ImportError:
        return False
    import ctypes

    bin_dir = Path(next(iter(nvidia.cublas.__path__))) / "bin"
    try:
        for name in ("cublasLt64_12.dll", "cublas64_12.dll"):
            ctypes.WinDLL(str(bin_dir / name))
    except OSError:
        return False
    return True


def cuda_available() -> bool:
    import ctranslate2

    return bool(ctranslate2.get_cuda_device_count() > 0) and load_cuda_libs()


@dataclass(frozen=True)
class Runtime:
    model: str
    device: str
    compute_type: str


def resolve_runtime(
    device: str,
    model: str,
    cpu_model: str,
    compute_type: str,
    cuda_ok: Callable[[], bool] = cuda_available,
) -> Runtime:
    """auto → cuda if usable, else cpu. On cpu the (smaller) `cpu_model` is used."""
    if device == "cuda" or (device == "auto" and cuda_ok()):
        if device == "cuda" and not cuda_ok():
            raise TranscriptionUnavailable(
                "WHISPER_DEVICE=cuda but CUDA is not usable (no GPU, or cuBLAS missing: "
                "run `uv sync` so nvidia-cublas-cu12 is installed)"
            )
        return Runtime(model, "cuda", "float16" if compute_type == "auto" else compute_type)
    return Runtime(cpu_model, "cpu", "int8" if compute_type == "auto" else compute_type)


class WhisperLike(Protocol):
    def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Iterable[Any], Any]: ...


_models: dict[Runtime, WhisperLike] = {}
_models_lock = threading.Lock()


def _load_model_sync(rt: Runtime, models_dir: Path) -> WhisperLike:
    with _models_lock:
        m = _models.get(rt)
        if m is None:
            from faster_whisper import WhisperModel  # heavy import, lazy

            _models.clear()  # one model at a time: VRAM is small
            models_dir.mkdir(parents=True, exist_ok=True)
            # first use downloads the model into models_dir; later loads work offline
            m = WhisperModel(
                rt.model, device=rt.device, compute_type=rt.compute_type,
                download_root=str(models_dir),
            )  # fmt: skip
            _models[rt] = m
        return m


def unload_models() -> bool:
    """Free the cached Whisper model (its VRAM), e.g. before TTS needs the GPU. True if one was
    loaded."""
    with _models_lock:
        had = bool(_models)
        _models.clear()
    if had:
        import gc

        gc.collect()
    return had


async def load_model(rt: Runtime, models_dir: Path) -> WhisperLike:
    return await asyncio.to_thread(_load_model_sync, rt, models_dir)


# ------------------------------------------------------------------ conversion (pure)


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def convert_segment(seg: Any, duration_ms: int) -> TranscriptSegment | None:
    """faster-whisper Segment (seconds) → TranscriptSegment (ms, clamped to the asset).

    Whisper can report times slightly past the end, and zero-length words; both are fixed here.
    Returns None for segments without text.
    """
    text = str(seg.text).strip()
    if not text or duration_ms <= 0:
        return None
    last = duration_ms - 1
    s = min(max(_ms(seg.start), 0), last)
    e = min(max(_ms(seg.end), s + 1), duration_ms)
    words: list[TranscriptWord] = []
    for w in getattr(seg, "words", None) or []:
        if not str(w.word).strip():
            continue
        ws = min(max(_ms(w.start), 0), last)
        we = min(max(_ms(w.end), ws + 1), duration_ms)
        prob = min(max(float(w.probability), 0.0), 1.0)
        words.append(TranscriptWord(start_ms=ws, end_ms=we, text=str(w.word), prob=prob))
    return TranscriptSegment(start_ms=s, end_ms=e, text=text, words=words)


def norm_word(text: str) -> str:
    return text.strip().strip(".,!?…;:\"'()-–—").lower()


def drop_filler_runs(seg: TranscriptSegment, min_run: int = FILLER_RUN) -> TranscriptSegment | None:
    """Remove runs of >= min_run consecutive filler words; None if nothing real is left."""
    words = seg.words
    if len(words) < min_run:
        return seg
    keep = [True] * len(words)
    i = 0
    while i < len(words):
        j = i
        while j < len(words) and norm_word(words[j].text) in FILLERS:
            j += 1
        if j - i >= min_run:
            for k in range(i, j):
                keep[k] = False
        i = max(j, i + 1)
    if all(keep):
        return seg
    kept = [w for w, k in zip(words, keep, strict=True) if k]
    text = "".join(w.text for w in kept).strip()
    if not kept or not any(norm_word(w.text) not in FILLERS for w in kept):
        return None
    return TranscriptSegment(
        start_ms=kept[0].start_ms, end_ms=max(w.end_ms for w in kept), text=text, words=kept
    )


BLIP_MS = 1  # a word this short had zero duration in Whisper's output (see convert_segment)
BLIP_HOLD_MS = 300  # a real zero-length word is stretched up to this (or to the next word)


def clean_blips(segments: list[TranscriptSegment], duration_ms: int) -> list[TranscriptSegment]:
    """Fix Whisper's zero-length words (they come in runs, across segment boundaries too).

    - A run that repeats the words right before it ("cái đầu cái đầu", "tiếp theo của tiếp
      theo của") is a decoding repetition: dropped.
    - Otherwise the words are real but untimed: each is stretched to the next word's start
      (at most BLIP_HOLD_MS), so captions and cut-by-text have something to work with.
    Segments left without words are dropped; text is rebuilt where words were removed.
    """
    flat = [(si, w) for si, seg in enumerate(segments) for w in seg.words]
    drop: set[int] = set()
    i = 0
    while i < len(flat):
        if flat[i][1].end_ms - flat[i][1].start_ms > BLIP_MS:
            i += 1
            continue
        j = i
        while j < len(flat) and flat[j][1].end_ms - flat[j][1].start_ms <= BLIP_MS:
            j += 1
        n = j - i
        run = [norm_word(w.text) for _, w in flat[i:j]]
        before = [norm_word(w.text) for _, w in flat[max(0, i - n) : i]]
        if run == before:
            drop.update(range(i, j))
        i = j

    new_words: dict[int, list[TranscriptWord]] = {k: [] for k in range(len(segments))}
    for k, (si, w) in enumerate(flat):
        if k in drop:
            continue
        if w.end_ms - w.start_ms <= BLIP_MS:
            nxt = next((x.start_ms for _, x in flat[k + 1 :] if x.start_ms > w.start_ms), None)
            limit = (
                w.start_ms + BLIP_HOLD_MS if nxt is None else min(nxt, w.start_ms + BLIP_HOLD_MS)
            )
            w = w.model_copy(update={"end_ms": max(w.end_ms, min(limit, duration_ms))})
        new_words[si].append(w)

    out: list[TranscriptSegment] = []
    for si, seg in enumerate(segments):
        words = new_words[si]
        if not words and seg.words:
            continue  # every word was a repetition
        removed = len(words) != len(seg.words)
        text = "".join(w.text for w in words).strip() if removed else seg.text
        end = max([seg.end_ms, *(w.end_ms for w in words)])  # a stretched last word
        out.append(seg.model_copy(update={"words": words, "text": text or seg.text, "end_ms": end}))
    return out


# ------------------------------------------------------------------ running


async def decode_audio(
    ffmpeg_bin: str,
    src: Path,
    audio_stream: int,
    duration_ms: int,
    work_dir: Path,
    *,
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
) -> np.ndarray[Any, np.dtype[np.float32]]:
    """16 kHz mono float32 samples of one audio stream."""
    work_dir.mkdir(parents=True, exist_ok=True)
    pcm = work_dir / "transcribe16k.f32"
    try:
        await run_ffmpeg(
            ffmpeg_bin,
            extract_audio_args(src, pcm, audio_stream),
            total_ms=duration_ms,
            on_progress=on_progress,
            should_cancel=should_cancel,
        )
        return np.fromfile(pcm, dtype=np.float32)
    finally:
        pcm.unlink(missing_ok=True)


@dataclass
class _State:
    progress: float = 0.0


def _transcribe_sync(
    model: WhisperLike,
    audio: np.ndarray[Any, np.dtype[np.float32]],
    params: TranscriptParams,
    duration_ms: int,
    state: _State,
    stop: threading.Event,
) -> TranscriptAnalysis:
    if audio.size == 0:
        return TranscriptAnalysis(duration_ms=duration_ms, language=None, segments=[])
    segments, info = model.transcribe(
        audio,
        language=params.language,
        beam_size=params.beam_size,
        hotwords=params.hotwords,
        word_timestamps=True,
        vad_filter=True,  # skips non-speech: faster, and fewer hallucinations in silence
        **DECODE_OPTIONS,
    )
    out: list[TranscriptSegment] = []
    for seg in segments:  # lazy generator: the model runs while we iterate
        if stop.is_set():
            raise TranscriptionCancelled()
        c = convert_segment(seg, duration_ms)
        if c is not None:
            c = drop_filler_runs(c)
        if c is not None:
            out.append(c)
        state.progress = min(1.0, max(state.progress, _ms(seg.end) / duration_ms))
    out.sort(key=lambda x: x.start_ms)
    out = clean_blips(out, duration_ms)
    out, _ = apply_fixes(out, tuple((tuple(w.split()), tuple(r.split())) for w, r in params.fixes))
    return TranscriptAnalysis(
        duration_ms=duration_ms,
        language=getattr(info, "language", None) or params.language,
        language_prob=getattr(info, "language_probability", None),
        segments=out,
    )


async def run_transcription(
    model: WhisperLike,
    audio: np.ndarray[Any, np.dtype[np.float32]],
    params: TranscriptParams,
    duration_ms: int,
    *,
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
    poll_s: float = POLL_S,
) -> TranscriptAnalysis:
    """Run the model in a thread; report progress and honour cancellation between segments."""
    state, stop = _State(), threading.Event()
    task = asyncio.ensure_future(
        asyncio.to_thread(_transcribe_sync, model, audio, params, duration_ms, state, stop)
    )
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=poll_s)
            if done:
                break
            if on_progress is not None:
                await on_progress(state.progress)
            if should_cancel is not None and await should_cancel():
                stop.set()
    except BaseException:
        stop.set()  # the thread stops at the next segment
        raise
    return task.result()
