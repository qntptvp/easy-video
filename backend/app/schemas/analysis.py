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
