"""Operation payloads — the only way to change a timeline (CLAUDE.md §4.2).

Shared by the REST API and (in phase 3) agent tools.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.timeline import (
    MAX_CAPTION_CHARS,
    Animation,
    AssetId,
    CaptionId,
    CaptionStyle,
    CaptionWord,
    ClipEffects,
    ClipId,
    Ducking,
    Fit,
    ItemId,
    Rational,
    Rotation,
    TitleId,
    TitleStyle,
    TitleTemplate,
    TrackId,
    Transform,
    TransitionKind,
    VolumeDb,
)


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class InsertClip(_Op):
    """Insert a source range at timeline time `at_ms` (default: end). Splits a clip if needed."""

    op: Literal["insert_clip"] = "insert_clip"
    asset_id: AssetId
    in_ms: int | None = Field(default=None, ge=0, description="Source start; default 0")
    out_ms: int | None = Field(default=None, gt=0, description="Source end; default full length")
    at_ms: int | None = Field(default=None, ge=0, description="Timeline position; default end")
    volume_db: VolumeDb = 0
    frame_x: float = Field(default=0.5, ge=0, le=1, description="See Clip.frame_x")


class CutRange(_Op):
    """Remove timeline range [start_ms, end_ms) and close the gap (ripple)."""

    op: Literal["cut_range"] = "cut_range"
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.start_ms >= self.end_ms:
            raise ValueError("start_ms must be < end_ms")
        return self


class SplitClip(_Op):
    """Split the clip under timeline time `at_ms` into two clips."""

    op: Literal["split_clip"] = "split_clip"
    at_ms: int = Field(gt=0)


class DeleteClip(_Op):
    """Delete a whole clip and close the gap (ripple)."""

    op: Literal["delete_clip"] = "delete_clip"
    clip_id: ClipId


class MoveClip(_Op):
    """Move a clip so that it ends up at position `to_index` in the main track."""

    op: Literal["move_clip"] = "move_clip"
    clip_id: ClipId
    to_index: int = Field(ge=0)


class TrimClip(_Op):
    """Set a clip's source range. Omitted fields keep their current value."""

    op: Literal["trim_clip"] = "trim_clip"
    clip_id: ClipId
    in_ms: int | None = Field(default=None, ge=0)
    out_ms: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.in_ms is None and self.out_ms is None:
            raise ValueError("trim_clip needs in_ms and/or out_ms")
        return self


class SetOutput(_Op):
    """Change output resolution and/or frame rate."""

    op: Literal["set_output"] = "set_output"
    width: int | None = Field(default=None, ge=16, le=7680, multiple_of=2)
    height: int | None = Field(default=None, ge=16, le=4320, multiple_of=2)
    fps: Rational | None = None
    fit: Fit | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.width is None and self.height is None and self.fps is None and self.fit is None:
            raise ValueError("set_output needs width, height, fps and/or fit")
        return self


class SetClipFrame(_Op):
    """With fit=cover: which part of a too-wide picture stays (0 left, 0.5 centre, 1 right)."""

    op: Literal["set_clip_frame"] = "set_clip_frame"
    clip_id: ClipId
    frame_x: float = Field(ge=0, le=1)


class SetTransition(_Op):
    """v7: the transition into clip `clip_id` from the clip before it, or `kind: null` for a
    straight cut. The two clips overlap for `duration_ms` (the video gets that much shorter);
    at most half of the shorter of the two clips, 100–2000 ms."""

    op: Literal["set_transition"] = "set_transition"
    clip_id: ClipId
    kind: TransitionKind | None
    duration_ms: int = Field(default=500, ge=100, le=2000)


class SetClipEffects(_Op):
    """v7: colour (brightness, contrast, saturation, warmth), blur, vignette and slow zoom of
    clip `clip_id`; replaces all of its effects. `effects: null` removes them."""

    op: Literal["set_clip_effects"] = "set_clip_effects"
    clip_id: ClipId
    effects: ClipEffects | None


class SetAnimation(_Op):
    """v7: how a text (`ttl_…`) or a picture on a video track (`itm_…`) comes in and goes out;
    replaces both (null = none). Texts: fade, pop, zoom_in, slide_*; pictures: fade, slide_*."""

    op: Literal["set_animation"] = "set_animation"
    target_id: str = Field(pattern=r"^(ttl|itm)_[A-Za-z0-9]{4,32}$")
    animation_in: Animation | None = None
    animation_out: Animation | None = None


class SetClipVolume(_Op):
    """Volume of a main-track clip's own audio, in dB (0 = unchanged)."""

    op: Literal["set_clip_volume"] = "set_clip_volume"
    clip_id: ClipId
    volume_db: VolumeDb


class AddTrack(_Op):
    """Add an empty track: "audio" (music, sound effects) or "video" (b-roll cutaways)."""

    op: Literal["add_track"] = "add_track"
    name: str = Field(default="", max_length=100)
    kind: Literal["audio", "video"] = "audio"
    track_id: TrackId | None = Field(
        default=None, description="Id for the new track (unused); default: a new random id. Lets "
        "later ops in the same batch refer to it",
    )  # fmt: skip


class RemoveTrack(_Op):
    """Remove a track and everything on it."""

    op: Literal["remove_track"] = "remove_track"
    track_id: TrackId


class SetTrack(_Op):
    """Change track settings. Omitted fields keep their value; `ducking_off` removes ducking."""

    op: Literal["set_track"] = "set_track"
    track_id: TrackId
    name: str | None = Field(default=None, max_length=100)
    volume_db: VolumeDb | None = None
    muted: bool | None = None
    ducking: Ducking | None = None
    ducking_off: bool = False

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.ducking is not None and self.ducking_off:
            raise ValueError("give either ducking or ducking_off")
        if (
            self.name is None
            and self.volume_db is None
            and self.muted is None
            and self.ducking is None
            and not self.ducking_off
        ):
            raise ValueError("set_track needs at least one setting")
        return self


class AddItem(_Op):
    """Place a source range on a track at timeline time `at_ms`.

    placement "anchored": attached to the main-track clip under `at_ms`, follows it on edits
    (default on video tracks). "absolute": fixed timeline position (default on audio tracks).
    """

    op: Literal["add_item"] = "add_item"
    track_id: TrackId
    asset_id: AssetId
    in_ms: int | None = Field(default=None, ge=0)
    out_ms: int | None = Field(default=None, gt=0)
    at_ms: int = Field(default=0, ge=0)
    placement: Literal["anchored", "absolute"] | None = None
    transform: Transform | None = Field(
        default=None, description="Video tracks: place as an overlay (picture-in-picture)"
    )
    item_id: ItemId | None = Field(
        default=None, description="Id for the new item (unused); default: a new random id"
    )


class MoveItem(_Op):
    """Move an item to timeline time `at_ms`, optionally onto another track.

    An anchored item is re-anchored to the clip under the new position."""

    op: Literal["move_item"] = "move_item"
    item_id: ItemId
    at_ms: int = Field(ge=0)
    track_id: TrackId | None = None


class TrimItem(_Op):
    """Set an item's source range (its start on the timeline stays)."""

    op: Literal["trim_item"] = "trim_item"
    item_id: ItemId
    in_ms: int | None = Field(default=None, ge=0)
    out_ms: int | None = Field(default=None, gt=0)

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.in_ms is None and self.out_ms is None:
            raise ValueError("trim_item needs in_ms and/or out_ms")
        return self


class SetItemTransform(_Op):
    """Move / resize / fade an overlay; `transform: null` makes it full frame again."""

    op: Literal["set_item_transform"] = "set_item_transform"
    item_id: ItemId
    transform: Transform | None


class DeleteItem(_Op):
    """Remove one item from its track (nothing else moves)."""

    op: Literal["delete_item"] = "delete_item"
    item_id: ItemId


class SetItemAudio(_Op):
    """Volume (dB) and fades of one item."""

    op: Literal["set_item_audio"] = "set_item_audio"
    item_id: ItemId
    volume_db: VolumeDb | None = None
    fade_in_ms: int | None = Field(default=None, ge=0)
    fade_out_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.volume_db is None and self.fade_in_ms is None and self.fade_out_ms is None:
            raise ValueError("set_item_audio needs at least one setting")
        return self


# ---------------------------------------------------------------- captions (v3)


class AddCaption(_Op):
    """Add a subtitle line at timeline time `at_ms` (anchored to the clip under it)."""

    op: Literal["add_caption"] = "add_caption"
    at_ms: int = Field(ge=0)
    duration_ms: int = Field(gt=0, le=60_000)
    text: str = Field(min_length=1, max_length=MAX_CAPTION_CHARS)
    words: tuple[CaptionWord, ...] = Field(
        default=(), description="Word timings relative to the caption start (from a transcript)"
    )


class SetCaption(_Op):
    """Edit a caption. New `text` with the same number of words keeps each word's timing
    (a spelling or accent fix); otherwise the word timings are dropped (they no longer match)."""

    op: Literal["set_caption"] = "set_caption"
    caption_id: CaptionId
    text: str | None = Field(default=None, min_length=1, max_length=MAX_CAPTION_CHARS)
    duration_ms: int | None = Field(default=None, gt=0, le=60_000)

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.text is None and self.duration_ms is None:
            raise ValueError("set_caption needs text and/or duration_ms")
        return self


class MoveCaption(_Op):
    """Move a caption to timeline time `at_ms` (re-anchored to the clip under it)."""

    op: Literal["move_caption"] = "move_caption"
    caption_id: CaptionId
    at_ms: int = Field(ge=0)


class DeleteCaption(_Op):
    """Remove one caption (the video is not cut)."""

    op: Literal["delete_caption"] = "delete_caption"
    caption_id: CaptionId


class SplitCaption(_Op):
    """Split a caption with word timings at timeline time `at_ms` (between two words)."""

    op: Literal["split_caption"] = "split_caption"
    caption_id: CaptionId
    at_ms: int = Field(gt=0)


class MergeCaptions(_Op):
    """Merge a caption with the next one."""

    op: Literal["merge_captions"] = "merge_captions"
    caption_id: CaptionId


class SetCaptionTrack(_Op):
    """Caption look (whole style) and/or whether captions are burnt into renders."""

    op: Literal["set_caption_track"] = "set_caption_track"
    style: CaptionStyle | None = None
    muted: bool | None = None

    @model_validator(mode="after")
    def _something(self) -> Self:
        if self.style is None and self.muted is None:
            raise ValueError("set_caption_track needs style and/or muted")
        return self


class ClearCaptions(_Op):
    """Remove every caption (style and settings stay)."""

    op: Literal["clear_captions"] = "clear_captions"


# ---------------------------------------------------------------- titles (v4)


class AddTitle(_Op):
    """Add a text element at timeline time `at_ms` (anchored to the clip under it)."""

    op: Literal["add_title"] = "add_title"
    at_ms: int = Field(ge=0)
    duration_ms: int = Field(default=3000, gt=0, le=600_000)
    template: TitleTemplate = "title"
    text: str = Field(min_length=1, max_length=200)
    subtitle: str | None = Field(default=None, max_length=200)
    x: float | None = Field(default=None, ge=-0.5, le=1.5, description="Default: the template's")
    y: float | None = Field(default=None, ge=-0.5, le=1.5)
    rotation: Rotation = 0
    size: int | None = Field(default=None, ge=8, le=600, description="Default: the template's")
    width: float | None = Field(default=None, ge=0.05, le=1, description=(
        "Text box width in frame-width fractions, centred on x; the text wraps inside it. "
        "Default: 0.9, less when x is near an edge"))  # fmt: skip
    style: TitleStyle | None = Field(default=None, description="Own look; default: the template's")


class SetTitle(_Op):
    """Edit a text element. Omitted fields keep their value; `subtitle: ""` removes it."""

    op: Literal["set_title"] = "set_title"
    title_id: TitleId
    text: str | None = Field(default=None, min_length=1, max_length=200)
    subtitle: str | None = Field(default=None, max_length=200)
    template: TitleTemplate | None = None
    duration_ms: int | None = Field(default=None, gt=0, le=600_000)
    x: float | None = Field(default=None, ge=-0.5, le=1.5)
    y: float | None = Field(default=None, ge=-0.5, le=1.5)
    rotation: Rotation | None = None
    size: int | None = Field(default=None, ge=8, le=600)
    width: float | None = Field(
        default=None,
        ge=0.05,
        le=1,
        description=(
            "Text box width in frame-width fractions, centred on x; the text wraps inside it"
        ),
    )
    opacity: float | None = Field(default=None, ge=0.05, le=1)
    style: TitleStyle | None = Field(default=None, description="Replace the whole look")
    style_reset: bool = Field(default=False, description="Back to the template's look")

    @model_validator(mode="after")
    def _something(self) -> Self:
        fields = (self.text, self.subtitle, self.template, self.duration_ms, self.x, self.y,
                  self.rotation, self.size, self.width, self.opacity, self.style)  # fmt: skip
        if all(v is None for v in fields) and not self.style_reset:
            raise ValueError("set_title needs at least one field")
        if self.style is not None and self.style_reset:
            raise ValueError("style and style_reset exclude each other")
        return self


class MoveTitle(_Op):
    """Move a text element to timeline time `at_ms` (re-anchored to the clip under it)."""

    op: Literal["move_title"] = "move_title"
    title_id: TitleId
    at_ms: int = Field(ge=0)


class DeleteTitle(_Op):
    """Remove one text element."""

    op: Literal["delete_title"] = "delete_title"
    title_id: TitleId


Operation = Annotated[
    InsertClip
    | CutRange
    | SplitClip
    | DeleteClip
    | MoveClip
    | TrimClip
    | SetOutput
    | SetClipVolume
    | SetTransition
    | SetClipEffects
    | SetAnimation
    | SetClipFrame
    | AddTrack
    | RemoveTrack
    | SetTrack
    | AddItem
    | MoveItem
    | TrimItem
    | DeleteItem
    | SetItemTransform
    | SetItemAudio
    | AddCaption
    | SetCaption
    | MoveCaption
    | DeleteCaption
    | SplitCaption
    | MergeCaptions
    | SetCaptionTrack
    | ClearCaptions
    | AddTitle
    | SetTitle
    | MoveTitle
    | DeleteTitle,
    Field(discriminator="op"),
]

MAX_OPS_PER_BATCH = 500


class OperationBatch(BaseModel):
    """Apply `ops` in order, atomically, on top of `base_version`. Produces one new version."""

    model_config = ConfigDict(extra="forbid")

    base_version: int = Field(ge=1)
    ops: list[Operation] = Field(min_length=1, max_length=MAX_OPS_PER_BATCH)
