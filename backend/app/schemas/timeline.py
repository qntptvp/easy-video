"""Timeline schema v1 — see docs/timeline-schema.md.

All times are integer milliseconds. The main track is magnetic: a clip's
position on the timeline is the sum of the durations of the clips before it.
"""

from collections.abc import Iterator
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Final = 1

AssetId = Annotated[str, Field(pattern=r"^ast_[A-Za-z0-9]{4,32}$")]
ClipId = Annotated[str, Field(pattern=r"^clp_[A-Za-z0-9]{4,32}$")]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rational(_Frozen):
    """Exact frame rate, e.g. 30000/1001."""

    num: int = Field(gt=0, le=1_000_000)
    den: int = Field(gt=0, le=1_000_000)

    @model_validator(mode="after")
    def _sane(self) -> Self:
        if not 1 <= self.num / self.den <= 240:
            raise ValueError("frame rate must be between 1 and 240 fps")
        return self

    @property
    def min_clip_ms(self) -> int:
        """Shortest clip that still covers at least one output frame (ceil of frame duration)."""
        return -(-1000 * self.den // self.num)


class OutputSettings(_Frozen):
    width: int = Field(ge=16, le=7680, multiple_of=2)
    height: int = Field(ge=16, le=4320, multiple_of=2)
    fps: Rational


DEFAULT_OUTPUT = OutputSettings(width=1920, height=1080, fps=Rational(num=30, den=1))


class AssetRef(_Frozen):
    """Immutable ffprobe snapshot of a source file. Paths are NOT stored here."""

    duration_ms: int = Field(gt=0)
    has_video: bool
    has_audio: bool
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    fps: Rational | None = None

    @model_validator(mode="after")
    def _has_something(self) -> Self:
        if not (self.has_video or self.has_audio):
            raise ValueError("asset must have a video or an audio stream")
        return self


class Clip(_Frozen):
    id: ClipId
    asset_id: AssetId
    in_ms: int = Field(ge=0)
    out_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.in_ms >= self.out_ms:
            raise ValueError("in_ms must be < out_ms")
        return self

    @property
    def duration_ms(self) -> int:
        return self.out_ms - self.in_ms


class MainTrack(_Frozen):
    clips: tuple[Clip, ...] = ()


class PlacedClip(_Frozen):
    """A clip together with its derived timeline position (not persisted)."""

    index: int
    start_ms: int
    end_ms: int
    clip: Clip


class Timeline(_Frozen):
    schema_version: Literal[1] = 1
    output: OutputSettings = DEFAULT_OUTPUT
    assets: dict[AssetId, AssetRef] = Field(default_factory=dict)
    main: MainTrack = MainTrack()

    @model_validator(mode="after")
    def _invariants(self) -> Self:
        seen: set[str] = set()
        used: set[str] = set()
        min_ms = self.output.fps.min_clip_ms
        for clip in self.main.clips:
            if clip.id in seen:
                raise ValueError(f"duplicate clip id {clip.id}")
            seen.add(clip.id)
            asset = self.assets.get(clip.asset_id)
            if asset is None:
                raise ValueError(f"clip {clip.id} references unknown asset {clip.asset_id}")
            if clip.out_ms > asset.duration_ms:
                raise ValueError(
                    f"clip {clip.id} out_ms {clip.out_ms} exceeds asset duration "
                    f"{asset.duration_ms}"
                )
            if clip.duration_ms < min_ms:
                raise ValueError(
                    f"clip {clip.id} is {clip.duration_ms} ms, shorter than one frame ({min_ms} ms)"
                )
            used.add(clip.asset_id)
        unused = set(self.assets) - used
        if unused:
            raise ValueError(f"unused assets in timeline: {sorted(unused)}")
        return self

    @property
    def duration_ms(self) -> int:
        return sum(c.duration_ms for c in self.main.clips)

    def placed(self) -> Iterator[PlacedClip]:
        t = 0
        for i, c in enumerate(self.main.clips):
            yield PlacedClip(index=i, start_ms=t, end_ms=t + c.duration_ms, clip=c)
            t += c.duration_ms


def empty_timeline(output: OutputSettings | None = None) -> Timeline:
    return Timeline(output=output or DEFAULT_OUTPUT)
