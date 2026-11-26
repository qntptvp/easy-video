"""Timeline schema v1 — see docs/timeline-schema.md.

All times are integer milliseconds. The main track is magnetic: a clip's
position on the timeline is the sum of the durations of the clips before it.
"""

from collections.abc import Iterator
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Final = 2

AssetId = Annotated[str, Field(pattern=r"^ast_[A-Za-z0-9]{4,32}$")]
ClipId = Annotated[str, Field(pattern=r"^clp_[A-Za-z0-9]{4,32}$")]
TrackId = Annotated[str, Field(pattern=r"^trk_[A-Za-z0-9]{4,32}$")]
ItemId = Annotated[str, Field(pattern=r"^itm_[A-Za-z0-9]{4,32}$")]
VolumeDb = Annotated[float, Field(ge=-60, le=12)]  # 0 = unchanged
MAX_TRACKS: Final = 8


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
    volume_db: VolumeDb = 0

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


class Anchor(_Frozen):
    """Attachment point on the main storyline: `offset_ms` after the start of clip `clip_id`."""

    clip_id: ClipId
    offset_ms: int = Field(ge=0)


class TrackItem(_Frozen):
    """A piece of media on a secondary track.

    Exactly one placement:
    - `start_ms`: ABSOLUTE timeline position (music). Edits of the main track never move it.
    - `anchor`: attached to a main-track clip (b-roll, sound effects). It follows that clip
      when the main track is cut, split, trimmed or reordered.
    Whatever extends past the end of the main track is not rendered.
    """

    id: ItemId
    asset_id: AssetId
    in_ms: int = Field(ge=0)
    out_ms: int = Field(gt=0)
    start_ms: int | None = Field(default=None, ge=0)
    anchor: Anchor | None = None
    volume_db: VolumeDb = 0
    fade_in_ms: int = Field(default=0, ge=0)
    fade_out_ms: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.in_ms >= self.out_ms:
            raise ValueError("in_ms must be < out_ms")
        if self.fade_in_ms + self.fade_out_ms > self.out_ms - self.in_ms:
            raise ValueError("fades are longer than the item")
        if (self.start_ms is None) == (self.anchor is None):
            raise ValueError("an item needs exactly one of start_ms and anchor")
        return self

    @property
    def duration_ms(self) -> int:
        return self.out_ms - self.in_ms


class Ducking(_Frozen):
    """Lower this track while there is speech on the main track."""

    under_speech_db: float = Field(default=-10, ge=-40, le=0)
    fade_ms: int = Field(default=300, ge=0, le=5000)


class Track(_Frozen):
    id: TrackId
    kind: Literal["audio", "video"] = "audio"  # video = full-frame cutaway over the main track
    name: str = Field(default="", max_length=100)
    volume_db: VolumeDb = 0
    muted: bool = False
    ducking: Ducking | None = None
    items: tuple[TrackItem, ...] = ()


class PlacedClip(_Frozen):
    """A clip together with its derived timeline position (not persisted)."""

    index: int
    start_ms: int
    end_ms: int
    clip: Clip


class Timeline(_Frozen):
    schema_version: Literal[2] = 2
    output: OutputSettings = DEFAULT_OUTPUT
    assets: dict[AssetId, AssetRef] = Field(default_factory=dict)
    main: MainTrack = MainTrack()
    tracks: tuple[Track, ...] = Field(default=(), max_length=MAX_TRACKS)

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
        clip_pos = {p.clip.id: p for p in self.placed()}
        for track in self.tracks:
            if track.id in seen:
                raise ValueError(f"duplicate track id {track.id}")
            seen.add(track.id)
            prev_start = 0
            for item in track.items:
                if item.id in seen:
                    raise ValueError(f"duplicate item id {item.id}")
                seen.add(item.id)
                asset = self.assets.get(item.asset_id)
                if asset is None:
                    raise ValueError(f"item {item.id} references unknown asset {item.asset_id}")
                if track.kind == "audio" and not asset.has_audio:
                    raise ValueError(f"item {item.id}: asset {item.asset_id} has no audio")
                if track.kind == "video" and not asset.has_video:
                    raise ValueError(f"item {item.id}: asset {item.asset_id} has no video")
                if item.out_ms > asset.duration_ms:
                    raise ValueError(f"item {item.id} out_ms exceeds asset duration")
                if item.anchor is not None:
                    host = clip_pos.get(item.anchor.clip_id)
                    if host is None:
                        raise ValueError(f"item {item.id} is anchored to a missing clip")
                    if item.anchor.offset_ms >= host.clip.duration_ms:
                        raise ValueError(f"item {item.id}: anchor offset is outside its clip")
                    start = host.start_ms + item.anchor.offset_ms
                else:
                    start = item.start_ms or 0
                if start < prev_start:
                    raise ValueError(f"items are not sorted by start in track {track.id}")
                prev_start = start
                used.add(item.asset_id)
        unused = set(self.assets) - used
        if unused:
            raise ValueError(f"unused assets in timeline: {sorted(unused)}")
        return self

    @property
    def duration_ms(self) -> int:
        return sum(c.duration_ms for c in self.main.clips)

    def item_start_ms(self, item: TrackItem) -> int:
        """Timeline position of a track item (resolves anchors)."""
        if item.anchor is None:
            return item.start_ms or 0
        for p in self.placed():
            if p.clip.id == item.anchor.clip_id:
                return p.start_ms + item.anchor.offset_ms
        raise KeyError(item.anchor.clip_id)

    def placed(self) -> Iterator[PlacedClip]:
        t = 0
        for i, c in enumerate(self.main.clips):
            yield PlacedClip(index=i, start_ms=t, end_ms=t + c.duration_ms, clip=c)
            t += c.duration_ms


def empty_timeline(output: OutputSettings | None = None) -> Timeline:
    return Timeline(output=output or DEFAULT_OUTPUT)
