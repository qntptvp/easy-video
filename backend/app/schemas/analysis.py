"""Local analysis results (phase 2). All times are SOURCE milliseconds of one asset."""

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SpeechParams(_M):
    """Silero VAD settings. Kept fine-grained on purpose: the silence-cut rule decides later
    which gaps are long enough to remove."""

    threshold: float = Field(default=0.5, gt=0, lt=1)
    min_speech_ms: int = Field(default=100, ge=0)
    min_gap_ms: int = Field(default=100, ge=0, description="Shorter pauses are merged into speech")


class SpeechAnalysis(_M):
    """Speech segments [start_ms, end_ms), sorted and non-overlapping."""

    duration_ms: int = Field(gt=0)
    segments: list[tuple[int, int]]

    @model_validator(mode="after")
    def _sorted(self) -> Self:
        prev = 0
        for s, e in self.segments:
            if not (prev <= s < e <= self.duration_ms):
                raise ValueError("speech segments must be sorted, non-overlapping and in range")
            prev = e
        return self


class SceneParams(_M):
    threshold: float = Field(default=0.3, gt=0, lt=1, description="FFmpeg scene score 0..1")


class SceneAnalysis(_M):
    """Source times where a new shot starts."""

    cuts_ms: list[int]


class TranscriptParams(_M):
    """How a transcript was made (stored with it, so a re-run with other settings is visible)."""

    model: str
    device: str
    compute_type: str
    language: str | None = Field(default=None, description="Forced language; null = auto-detect")
    beam_size: int = 5
    hotwords: str | None = Field(default=None, description="From the channel glossary")
    fixes: list[tuple[str, str]] = Field(
        default_factory=list, description="Glossary fix rules applied after transcription"
    )


class TranscriptWord(_M):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(description="As produced by Whisper, usually with a leading space")
    prob: float = Field(ge=0, le=1)


class TranscriptSegment(_M):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str
    words: list[TranscriptWord]


class TranscriptLine(_M):
    """A transcript segment as it is on a timeline (timeline time, cut-away words removed)."""

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    clip_id: str
    text: str
    unsure: list[str] = Field(description="Words Whisper was not confident about")


class TimelineScene(_M):
    """One shot as it is on a timeline (timeline time): a stretch of one main-track clip
    between scene changes (or the clip's own ends)."""

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    clip_id: str
    asset_id: str


class TranscriptAnalysis(_M):
    """Speech-to-text of one asset (faster-whisper), in SOURCE time.

    Segments are sorted by start; every time is inside [0, duration_ms] and start < end.
    """

    duration_ms: int = Field(gt=0)
    language: str | None = Field(description="Detected (or forced) language; null if no speech")
    language_prob: float | None = None
    segments: list[TranscriptSegment]

    @model_validator(mode="after")
    def _in_range(self) -> Self:
        prev = 0
        for seg in self.segments:
            if not (prev <= seg.start_ms < seg.end_ms <= self.duration_ms):
                raise ValueError("transcript segments must be sorted and inside the asset")
            prev = seg.start_ms
            for w in seg.words:
                if not (w.start_ms < w.end_ms <= self.duration_ms):
                    raise ValueError("transcript words must be inside the asset")
        return self


DEFAULT_FILLERS = ("ừ", "ừm", "ờ", "ờm", "ơ", "ư", "hừm", "um", "uh", "uhm", "hmm", "mm")


class FillerRule(_M):
    """Which transcript words the automatic filler cut removes.

    "à"/"a"/"ạ" are NOT in the default list: in Vietnamese they are often real particles
    ("vậy à?", "dạ"), not hesitation sounds.
    """

    words: list[str] = Field(default_factory=lambda: list(DEFAULT_FILLERS), min_length=1)
    padding_ms: int = Field(
        default=40, ge=0, le=500, description="Also cut this much around each word (never into "
        "the neighbouring words)"
    )  # fmt: skip


class CaptionRule(_M):
    """How captions are cut from the transcript."""

    max_chars: int = Field(default=42, ge=10, le=200, description="Characters per caption")
    max_ms: int = Field(default=5000, ge=1000, le=15_000, description="Longest caption")
    gap_ms: int = Field(default=600, ge=100, le=5000, description="A pause this long ends one")
    min_ms: int = Field(
        default=800, ge=200, le=5000, description="Short captions stay this long (if room)"
    )


class SilenceRule(_M):
    """How the automatic silence cut decides what to remove."""

    min_silence_ms: int = Field(default=600, ge=100, le=60_000, description="Only longer pauses")
    padding_ms: int = Field(
        default=150, ge=0, le=5_000, description="Silence kept next to speech on each side"
    )

    @model_validator(mode="after")
    def _sane(self) -> Self:
        if 2 * self.padding_ms >= self.min_silence_ms:
            raise ValueError("padding_ms must be less than half of min_silence_ms")
        return self


class ThumbnailParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tile_height: int = 72
    max_frames: int = 240
    min_interval_ms: int = 1000
    cols: int = 10
    poster_height: int = 360


class ThumbnailSheet(BaseModel):
    """Layout of `thumbs.jpg` (and the poster time)."""

    model_config = ConfigDict(extra="forbid")
    interval_ms: int = Field(gt=0)
    count: int = Field(gt=0)
    cols: int = Field(gt=0)
    rows: int = Field(gt=0)
    tile_width: int = Field(gt=0)
    tile_height: int = Field(gt=0)
    poster_ms: int = Field(ge=0)
