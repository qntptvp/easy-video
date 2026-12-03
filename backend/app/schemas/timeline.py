"""Timeline schema v8 — see docs/timeline-schema.md.

All times are integer milliseconds. The main track is magnetic: a clip starts where the
clip before it ends, minus the length of its transition (v7: the two overlap while it runs).
"""

from collections.abc import Iterator
from typing import Annotated, Final, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION: Final = 8

AssetId = Annotated[str, Field(pattern=r"^ast_[A-Za-z0-9]{4,32}$")]
ClipId = Annotated[str, Field(pattern=r"^clp_[A-Za-z0-9]{4,32}$")]
TrackId = Annotated[str, Field(pattern=r"^trk_[A-Za-z0-9]{4,32}$")]
ItemId = Annotated[str, Field(pattern=r"^itm_[A-Za-z0-9]{4,32}$")]
CaptionId = Annotated[str, Field(pattern=r"^cap_[A-Za-z0-9]{4,32}$")]
TitleId = Annotated[str, Field(pattern=r"^ttl_[A-Za-z0-9]{4,32}$")]
TitleTemplate = Literal["title", "lower_third", "label"]
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
MAX_CAPTION_CHARS: Final = 500
# A still image has no duration of its own: it gets this nominal length, so an item can show it
# for any time up to that (in/out ranges and trims work as for video).
STILL_DURATION_MS: Final = 3_600_000
STILL_DEFAULT_MS: Final = 5000  # length of a still placed without an explicit out point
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


Fit = Literal["contain", "cover", "blur"]


class OutputSettings(_Frozen):
    width: int = Field(ge=16, le=7680, multiple_of=2)
    height: int = Field(ge=16, le=4320, multiple_of=2)
    fps: Rational
    fit: Fit = Field(
        default="contain",
        description="Picture of another aspect ratio: contain = whole picture with black bars, "
        "cover = fill the frame and crop, blur = whole picture over a blurred copy of itself",
    )


DEFAULT_OUTPUT = OutputSettings(width=1920, height=1080, fps=Rational(num=30, den=1))


class AssetRef(_Frozen):
    """Immutable ffprobe snapshot of a source file. Paths are NOT stored here."""

    duration_ms: int = Field(gt=0)
    has_video: bool
    has_audio: bool
    width: int | None = Field(default=None, gt=0)
    height: int | None = Field(default=None, gt=0)
    fps: Rational | None = None
    still: bool = Field(default=False, description="A still image (PNG/JPG/WebP), see STILL_*")

    @model_validator(mode="after")
    def _has_something(self) -> Self:
        if not (self.has_video or self.has_audio):
            raise ValueError("asset must have a video or an audio stream")
        if self.still and (self.has_audio or not self.has_video):
            raise ValueError("a still image has a picture and no sound")
        return self


TransitionKind = Literal[
    "dissolve", "dip_black", "dip_white", "slide_left", "slide_right", "slide_up", "wipe", "zoom"
]
TRANSITION_MIN_MS: Final = 100
TRANSITION_MAX_MS: Final = 2000


class Transition(_Frozen):
    """v7: how a clip comes in over the end of the clip before it. The two clips overlap for
    `duration_ms`, so the video gets that much shorter (as in Premiere / Final Cut)."""

    kind: TransitionKind
    duration_ms: int = Field(ge=TRANSITION_MIN_MS, le=TRANSITION_MAX_MS)


def max_transition_ms(prev: "Clip", clip: "Clip") -> int:
    """Longest transition between two clips: at most half of the shorter one."""
    return min(TRANSITION_MAX_MS, prev.duration_ms // 2, clip.duration_ms // 2)


class ColorFx(_Frozen):
    """v7 (E5c): colour of a clip. Neutral values change nothing."""

    brightness: float = Field(default=0, ge=-0.5, le=0.5)
    contrast: float = Field(default=1, ge=0.5, le=2)
    saturation: float = Field(default=1, ge=0, le=3, description="0 = black and white")
    warmth: float = Field(default=0, ge=-1, le=1, description="-1 cold (blue) .. 1 warm (orange)")


class SlowZoom(_Frozen):
    """v7 (E5c): slow zoom and pan over the clip (Ken Burns), from the first to the last frame.
    `scale` 1 = the whole picture; (x, y) = centre of what is seen, as fractions of the frame."""

    from_scale: float = Field(default=1, ge=1, le=2)
    to_scale: float = Field(default=1.2, ge=1, le=2)
    from_x: float = Field(default=0.5, ge=0, le=1)
    from_y: float = Field(default=0.5, ge=0, le=1)
    to_x: float = Field(default=0.5, ge=0, le=1)
    to_y: float = Field(default=0.5, ge=0, le=1)


class ClipEffects(_Frozen):
    """v7 (E5c): effects on a main clip, applied after it is fitted to the output frame."""

    color: ColorFx | None = None
    blur: float = Field(default=0, ge=0, le=1, description="0 none .. 1 very blurred")
    vignette: float = Field(default=0, ge=0, le=1, description="dark corners, 0 none .. 1 strong")
    zoom: SlowZoom | None = None

    @property
    def empty(self) -> bool:
        neutral = self.color is None or self.color == ColorFx()
        return neutral and self.blur == 0 and self.vignette == 0 and self.zoom is None


class Clip(_Frozen):
    id: ClipId
    asset_id: AssetId
    in_ms: int = Field(ge=0)
    out_ms: int = Field(gt=0)
    volume_db: VolumeDb = 0
    frame_x: float = Field(
        default=0.5, ge=0, le=1,
        description="With fit=cover: which part of a too-wide picture stays (0 left .. 1 right)",
    )  # fmt: skip
    transition_in: Transition | None = Field(
        default=None, description="v7: transition from the clip before (None: a straight cut)"
    )
    effects: ClipEffects | None = Field(default=None, description="v7: colour, blur, slow zoom")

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


Rotation = Annotated[float, Field(ge=-180, le=180, description="Degrees, clockwise")]


class Transform(_Frozen):
    """Where an overlay sits in the output frame (video tracks only). Fractions of the frame:
    (x, y) is the centre of the overlay (anywhere, even partly outside), `scale` its width;
    the height follows the picture. Rotation is clockwise, around the centre."""

    x: float = Field(default=0.5, ge=-0.5, le=1.5)
    y: float = Field(default=0.5, ge=-0.5, le=1.5)
    scale: float = Field(default=0.3, ge=0.02, le=3)
    opacity: float = Field(default=1.0, ge=0.05, le=1)
    rotation: Rotation = 0
    flip_h: bool = False
    flip_v: bool = False


AnimationKind = Literal[
    "fade", "pop", "zoom_in", "slide_up", "slide_down", "slide_left", "slide_right"
]
# what pictures on a video track can do (a size change of a moving overlay is not supported)
ITEM_ANIMATIONS: Final = frozenset({"fade", "slide_up", "slide_down", "slide_left", "slide_right"})


class Animation(_Frozen):
    """v7 (E5d): how a text or a picture on a video track comes in (or goes out). The out
    animation plays the same movement backwards. Longer than half the element: shortened when
    rendered."""

    kind: AnimationKind
    duration_ms: int = Field(default=400, ge=100, le=3000)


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
    transform: Transform | None = Field(
        default=None, description="Video tracks: an overlay at this place; none = full frame"
    )
    animation_in: Animation | None = None  # v7 (E5d), video tracks only
    animation_out: Animation | None = None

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


class CaptionWord(_Frozen):
    """Timing of one word, relative to the start of its caption (from the transcript)."""

    offset_ms: int = Field(ge=0)
    duration_ms: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=100)


class Caption(_Frozen):
    """One subtitle line, always anchored to a main-track clip (follows it on edits).

    When the main track is cut under a caption, the caption gets shorter; with `words`
    the words that were cut away are removed from `text` too (see cut_range).
    """

    id: CaptionId
    anchor: Anchor
    duration_ms: int = Field(gt=0)
    text: str = Field(min_length=1, max_length=MAX_CAPTION_CHARS)
    words: tuple[CaptionWord, ...] = ()

    @model_validator(mode="after")
    def _words_inside(self) -> Self:
        prev = 0
        for w in self.words:
            if w.offset_ms < prev or w.offset_ms + w.duration_ms > self.duration_ms:
                raise ValueError("caption words must be sorted and inside the caption")
            prev = w.offset_ms
        return self


class CaptionStyle(_Frozen):
    """Look of all captions (a parameterised template, decision 0006 §4).

    Sizes are for a 1080-pixel-high frame and scaled to the output height.
    """

    font: str = Field(default="Arial", min_length=1, max_length=64, pattern=r"^[\w .\-]+$")
    size: int = Field(default=48, ge=12, le=200)
    bold: bool = False
    color: HexColor = "#FFFFFF"
    outline_color: HexColor = "#000000"
    outline: int = Field(default=3, ge=0, le=12)
    box: bool = Field(default=False, description="Semi-transparent box behind the text")
    position: Literal["bottom", "middle", "top"] = "bottom"
    margin_v: int = Field(default=60, ge=0, le=500)
    highlight: HexColor | None = Field(
        default=None,
        description="v6: colour of the word being spoken (karaoke style); null = off. "
        "Only captions that still have their word timings are highlighted.",
    )


class Captions(_Frozen):
    """The subtitle track. `muted`: not burnt into renders (SRT export still works)."""

    muted: bool = False
    style: CaptionStyle = CaptionStyle()
    items: tuple[Caption, ...] = ()


# Fonts a text element may use: installed with Windows and complete for Vietnamese (decision
# 0010: no downloaded fonts). The preview uses the same names, so it matches the render.
TITLE_FONTS: Final = ("Arial", "Segoe UI", "Tahoma", "Verdana", "Times New Roman", "Georgia",
                      "Bahnschrift", "Cambria", "Calibri")  # fmt: skip
TitleFont = Literal["Arial", "Segoe UI", "Tahoma", "Verdana", "Times New Roman", "Georgia",
                    "Bahnschrift", "Cambria", "Calibri"]  # fmt: skip


class TitleStyle(_Frozen):
    """Look of one text element (v5). Sizes are pixels at 1080p, scaled to the output height."""

    font: TitleFont = "Arial"
    bold: bool = True
    italic: bool = False
    color: HexColor = "#FFFFFF"
    outline: float = Field(default=4, ge=0, le=20)
    outline_color: HexColor = "#000000"
    shadow: float = Field(default=0, ge=0, le=20, description="Offset of the drop shadow")
    shadow_color: HexColor = "#000000"
    box: bool = Field(default=False, description="A background box behind the text")
    box_color: HexColor = "#000000"
    box_opacity: float = Field(default=0.7, ge=0, le=1)
    box_padding: float = Field(default=14, ge=0, le=60)
    fade_ms: int = Field(default=250, ge=0, le=1000, description="Fade in and out")


class Title(_Frozen):
    """A text element from a template (decision 0006 §4): `title` (big, centred),
    `lower_third` (name + description, bottom left), `label` (small, top left).
    Anchored to a clip like b-roll: it moves with the clip, and goes when the clip is deleted."""

    id: TitleId
    anchor: Anchor
    duration_ms: int = Field(gt=0, le=600_000)
    template: TitleTemplate = "title"
    text: str = Field(min_length=1, max_length=200)
    subtitle: str | None = Field(default=None, max_length=200, description="lower_third: 2nd line")
    # free placement: (x, y) = centre of the text in frame fractions. None = the template's
    # fixed layout (titles saved before free placement existed keep rendering as they did).
    x: float | None = Field(default=None, ge=-0.5, le=1.5)
    y: float | None = Field(default=None, ge=-0.5, le=1.5)
    rotation: Rotation = 0
    size: int | None = Field(default=None, ge=8, le=600, description="Font size at 1080p")
    # v8: width of the text box in frame-width fractions, centred on x; the text wraps inside
    # it (preview and render alike). None = wraps at the frame edge (texts saved before v8).
    width: float | None = Field(default=None, ge=0.05, le=1)
    opacity: float = Field(default=1.0, ge=0.05, le=1)
    # v5: own look; None = the template's built-in look (as before v5)
    style: TitleStyle | None = None
    animation_in: Animation | None = None  # v7 (E5d)
    animation_out: Animation | None = None

    @property
    def placed(self) -> bool:
        """Rendered at (x, y) with rotation/size, instead of the template's fixed layout."""
        return (
            self.style is not None
            or self.x is not None
            or self.y is not None
            or self.rotation != 0
            or (self.size is not None)
            or self.width is not None
            or self.opacity != 1
            or self.animation_in is not None  # moving needs a position (the template's place)
            or self.animation_out is not None
        )


# where a template's text sits when it is placed freely (and its default size at 1080p)
TEMPLATE_PLACE: Final = {"title": (0.5, 0.5, 100), "lower_third": (0.25, 0.8, 54),
                         "label": (0.12, 0.07, 38)}  # fmt: skip


def default_title_width(x: float) -> float:
    """Width of a new text box centred at x: 90% of the frame, less when it would cross an edge."""
    room = 2 * min(x, 1 - x)
    return round(min(0.9, room) if room >= 0.2 else 0.9, 3)


class PlacedClip(_Frozen):
    """A clip together with its derived timeline position (not persisted)."""

    index: int
    start_ms: int
    end_ms: int
    clip: Clip


class Timeline(_Frozen):
    schema_version: Literal[8] = 8
    output: OutputSettings = DEFAULT_OUTPUT
    assets: dict[AssetId, AssetRef] = Field(default_factory=dict)
    main: MainTrack = MainTrack()
    tracks: tuple[Track, ...] = Field(default=(), max_length=MAX_TRACKS)
    captions: Captions = Captions()
    titles: tuple[Title, ...] = ()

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
        for i, clip in enumerate(self.main.clips):
            t = clip.transition_in
            if t is None:
                continue
            if i == 0:
                raise ValueError(f"clip {clip.id}: the first clip has no transition in")
            if t.duration_ms > max_transition_ms(self.main.clips[i - 1], clip):
                raise ValueError(
                    f"clip {clip.id}: transition of {t.duration_ms} ms is longer than half of "
                    "a clip it joins"
                )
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
                if track.kind == "audio" and item.transform is not None:
                    raise ValueError(f"item {item.id}: only video items have a position")
                for an in (item.animation_in, item.animation_out):
                    if an is not None and (track.kind == "audio" or an.kind not in ITEM_ANIMATIONS):
                        raise ValueError(
                            f"item {item.id}: animation {an.kind} is not possible here"
                        )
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
        prev_start = 0
        for cap in self.captions.items:
            if cap.id in seen:
                raise ValueError(f"duplicate caption id {cap.id}")
            seen.add(cap.id)
            host = clip_pos.get(cap.anchor.clip_id)
            if host is None:
                raise ValueError(f"caption {cap.id} is anchored to a missing clip")
            if cap.anchor.offset_ms >= host.clip.duration_ms:
                raise ValueError(f"caption {cap.id}: anchor offset is outside its clip")
            start = host.start_ms + cap.anchor.offset_ms
            if start < prev_start:
                raise ValueError("captions are not sorted by start")
            prev_start = start
        prev_start = 0
        for ttl in self.titles:
            if ttl.id in seen:
                raise ValueError(f"duplicate title id {ttl.id}")
            seen.add(ttl.id)
            host = clip_pos.get(ttl.anchor.clip_id)
            if host is None:
                raise ValueError(f"title {ttl.id} is anchored to a missing clip")
            if ttl.anchor.offset_ms >= host.clip.duration_ms:
                raise ValueError(f"title {ttl.id}: anchor offset is outside its clip")
            start = host.start_ms + ttl.anchor.offset_ms
            if start < prev_start:
                raise ValueError("titles are not sorted by start")
            prev_start = start
        unused = set(self.assets) - used
        if unused:
            raise ValueError(f"unused assets in timeline: {sorted(unused)}")
        return self

    @property
    def duration_ms(self) -> int:
        return clip_spans(self.main.clips)[-1][1] if self.main.clips else 0

    def item_start_ms(self, item: TrackItem) -> int:
        """Timeline position of a track item (resolves anchors)."""
        if item.anchor is None:
            return item.start_ms or 0
        for p in self.placed():
            if p.clip.id == item.anchor.clip_id:
                return p.start_ms + item.anchor.offset_ms
        raise KeyError(item.anchor.clip_id)

    def anchor_ms(self, anchor: Anchor) -> int:
        for p in self.placed():
            if p.clip.id == anchor.clip_id:
                return p.start_ms + anchor.offset_ms
        raise KeyError(anchor.clip_id)

    def caption_start_ms(self, cap: Caption) -> int:
        for p in self.placed():
            if p.clip.id == cap.anchor.clip_id:
                return p.start_ms + cap.anchor.offset_ms
        raise KeyError(cap.anchor.clip_id)

    def placed(self) -> Iterator[PlacedClip]:
        for i, (c, (a, b)) in enumerate(
            zip(self.main.clips, clip_spans(self.main.clips), strict=True)
        ):
            yield PlacedClip(index=i, start_ms=a, end_ms=b, clip=c)


def clip_spans(clips: "tuple[Clip, ...] | list[Clip]") -> list[tuple[int, int]]:
    """(start, end) of each main clip on the timeline: each starts where the one before ends,
    minus its transition (the overlap)."""
    out: list[tuple[int, int]] = []
    end = 0
    for i, c in enumerate(clips):
        start = end - (c.transition_in.duration_ms if c.transition_in and i else 0)
        end = start + c.duration_ms
        out.append((start, end))
    return out


def fit_transitions(clips: "list[Clip] | tuple[Clip, ...]") -> list[Clip]:
    """After an edit: the first clip loses its transition, the others are shortened to fit the
    clips they join (dropped when shorter than TRANSITION_MIN_MS)."""
    out = list(clips)
    for i, c in enumerate(out):
        t = c.transition_in
        if t is None:
            continue
        cap = max_transition_ms(out[i - 1], c) if i else 0
        if cap < TRANSITION_MIN_MS:
            out[i] = c.model_copy(update={"transition_in": None})
        elif t.duration_ms > cap:
            out[i] = c.model_copy(
                update={"transition_in": t.model_copy(update={"duration_ms": cap})}
            )
    return out


def empty_timeline(output: OutputSettings | None = None) -> Timeline:
    return Timeline(output=output or DEFAULT_OUTPUT)
