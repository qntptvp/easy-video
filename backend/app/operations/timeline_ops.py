"""Pure timeline operations: (timeline, op, ctx) -> new timeline.

No I/O, no FastAPI, no database. Every function either returns a new, fully
validated Timeline or raises OperationError.
"""

import itertools
from collections.abc import Callable, Mapping, Sequence

from pydantic import ValidationError

from app.operations.context import OpContext
from app.operations.errors import OperationError
from app.schemas.operations import (
    AddCaption,
    AddItem,
    AddTitle,
    AddTrack,
    ClearCaptions,
    CutRange,
    DeleteCaption,
    DeleteClip,
    DeleteItem,
    DeleteTitle,
    InsertClip,
    MergeCaptions,
    MoveCaption,
    MoveClip,
    MoveItem,
    MoveTitle,
    Operation,
    RemoveTrack,
    SetAnimation,
    SetCaption,
    SetCaptionTrack,
    SetClipEffects,
    SetClipFrame,
    SetClipVolume,
    SetItemAudio,
    SetItemTransform,
    SetOutput,
    SetTitle,
    SetTrack,
    SetTransition,
    SplitCaption,
    SplitClip,
    TrimClip,
    TrimItem,
)
from app.schemas.timeline import (
    ITEM_ANIMATIONS,
    MAX_TRACKS,
    STILL_DEFAULT_MS,
    TEMPLATE_PLACE,
    Anchor,
    AssetRef,
    Caption,
    Captions,
    CaptionWord,
    Clip,
    MainTrack,
    OutputSettings,
    Timeline,
    Title,
    Track,
    TrackItem,
    Transition,
    clip_spans,
    default_title_width,
    fit_transitions,
    max_transition_ms,
)

# ---------------------------------------------------------------- helpers


Remap = Callable[[Anchor], Anchor | None]


def _starts(clips: Sequence[Clip]) -> dict[str, tuple[int, Clip]]:
    return {c.id: (a, c) for c, (a, _) in zip(clips, clip_spans(list(clips)), strict=True)}


def _item_start(item: TrackItem, starts: Mapping[str, tuple[int, Clip]]) -> int:
    if item.anchor is None:
        return item.start_ms or 0
    return starts[item.anchor.clip_id][0] + item.anchor.offset_ms


def _follow(
    tracks: Sequence[Track], clips: Sequence[Clip], remap: Remap | None
) -> tuple[Track, ...]:
    """Make anchored items follow their clips after a main-track edit.

    `remap` says where an anchor goes (None = the item is removed). Anchors to clips that
    no longer exist are dropped, offsets are kept inside their clip, items are re-sorted.
    """
    starts = _starts(clips)
    out: list[Track] = []
    for track in tracks:
        items: list[TrackItem] = []
        for item in track.items:
            if item.anchor is not None:
                anchor = remap(item.anchor) if remap else item.anchor
                if anchor is None or anchor.clip_id not in starts:
                    continue
                host = starts[anchor.clip_id][1]
                offset = min(anchor.offset_ms, host.duration_ms - 1)
                if (anchor.clip_id, offset) != (item.anchor.clip_id, item.anchor.offset_ms):
                    item = item.model_copy(
                        update={"anchor": Anchor(clip_id=anchor.clip_id, offset_ms=offset)}
                    )
            items.append(item)
        items.sort(key=lambda i: _item_start(i, starts))
        out.append(track.model_copy(update={"items": tuple(items)}))
    return tuple(out)


def _follow_captions(captions: Captions, clips: Sequence[Clip], remap: Remap | None) -> Captions:
    """Captions follow their clip like anchored items (see `_follow`)."""
    starts = _starts(clips)
    items: list[Caption] = []
    for cap in captions.items:
        anchor = remap(cap.anchor) if remap else cap.anchor
        if anchor is None or anchor.clip_id not in starts:
            continue
        offset = min(anchor.offset_ms, starts[anchor.clip_id][1].duration_ms - 1)
        if (anchor.clip_id, offset) != (cap.anchor.clip_id, cap.anchor.offset_ms):
            cap = cap.model_copy(
                update={"anchor": Anchor(clip_id=anchor.clip_id, offset_ms=offset)}
            )
        items.append(cap)
    items.sort(key=lambda c: starts[c.anchor.clip_id][0] + c.anchor.offset_ms)
    return captions.model_copy(update={"items": tuple(items)})


def _follow_titles(
    titles: Sequence[Title], clips: Sequence[Clip], remap: Remap | None
) -> tuple[Title, ...]:
    """Titles follow their clip like anchored b-roll (dropped when the anchor goes)."""
    starts = _starts(clips)
    out: list[Title] = []
    for t in titles:
        anchor = remap(t.anchor) if remap else t.anchor
        if anchor is None or anchor.clip_id not in starts:
            continue
        offset = min(anchor.offset_ms, starts[anchor.clip_id][1].duration_ms - 1)
        if (anchor.clip_id, offset) != (t.anchor.clip_id, t.anchor.offset_ms):
            t = t.model_copy(update={"anchor": Anchor(clip_id=anchor.clip_id, offset_ms=offset)})
        out.append(t)
    out.sort(key=lambda t: starts[t.anchor.clip_id][0] + t.anchor.offset_ms)
    return tuple(out)


def _cut_captions(tl: Timeline, a: int, b: int, captions: Captions | None = None) -> Captions:
    """Shorten captions for the removal of timeline range [a, b) (OLD timeline coordinates).

    A caption entirely inside the range is deleted. One that overlaps it gets shorter; its
    words inside the range (by midpoint) are dropped and `text` is rebuilt from the rest.
    A caption whose words were all cut is deleted. Anchors are moved by the op's remap.
    """
    caps = captions if captions is not None else tl.captions
    starts = _starts(tl.main.clips)
    removed = b - a

    def pos(t: int) -> int:  # old timeline time (outside the cut) -> new timeline time
        return t if t < a else (a if t < b else t - removed)

    out: list[Caption] = []
    for cap in caps.items:
        s = starts[cap.anchor.clip_id][0] + cap.anchor.offset_ms
        e = s + cap.duration_ms
        if e <= a or s >= b:
            out.append(cap)
            continue
        overlap = min(e, b) - max(s, a)
        if overlap >= cap.duration_ms:
            continue
        new_s, new_dur = pos(s), cap.duration_ms - overlap
        if not cap.words:
            out.append(cap.model_copy(update={"duration_ms": new_dur}))
            continue
        words: list[CaptionWord] = []
        for w in cap.words:
            ws, we = s + w.offset_ms, s + w.offset_ms + w.duration_ms
            if a <= (ws + we) // 2 < b:
                continue
            off = pos(ws) - new_s
            dur = max(1, min(pos(we) - pos(ws), new_dur - off))
            if 0 <= off < new_dur:
                words.append(CaptionWord(offset_ms=off, duration_ms=dur, text=w.text))
        if not words:
            continue
        text = " ".join(w.text.strip() for w in words if w.text.strip())
        out.append(cap.model_copy(update={"duration_ms": new_dur, "words": tuple(words),
                                          "text": text or cap.text}))  # fmt: skip
    return caps.model_copy(update={"items": tuple(out)})


def _rebuild(
    tl: Timeline,
    clips: Sequence[Clip],
    *,
    output: OutputSettings | None = None,
    extra_assets: Mapping[str, AssetRef] | None = None,
    tracks: Sequence[Track] | None = None,
    remap: Remap | None = None,
    captions: Captions | None = None,
    caption_remap: Remap | None = None,
    titles: Sequence[Title] | None = None,
) -> Timeline:
    """Build the new timeline, pruning unused assets, and validate all invariants.

    Absolute items (music) are untouched by main-track edits; anchored items (b-roll)
    follow their clip, see `_follow`.
    """
    pool = {**tl.assets, **(extra_assets or {})}
    clips = fit_transitions(
        list(clips)
    )  # v7: transitions shrink or go when their clips got shorter
    new_tracks = _follow(tracks if tracks is not None else tl.tracks, clips, remap)
    new_captions = _follow_captions(
        captions if captions is not None else tl.captions, clips, caption_remap or remap
    )
    new_titles = _follow_titles(titles if titles is not None else tl.titles, clips, remap)
    used = {c.asset_id for c in clips} | {i.asset_id for t in new_tracks for i in t.items}
    try:
        return Timeline(
            output=output or tl.output,
            assets={k: v for k, v in pool.items() if k in used},
            main=MainTrack(clips=tuple(clips)),
            tracks=new_tracks,
            captions=new_captions,
            titles=new_titles,
        )
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise OperationError(
            "invalid_result", f"operation would produce an invalid timeline: {msg}"
        ) from None


def _split_remap(clip_id: str, offset: int, right_id: str) -> Remap:
    def remap(a: Anchor) -> Anchor | None:
        if a.clip_id == clip_id and a.offset_ms >= offset:
            return Anchor(clip_id=right_id, offset_ms=a.offset_ms - offset)
        return a

    return remap


def _locate(tl: Timeline, at_ms: int) -> tuple[int, int]:
    """Map timeline time to (clip index, offset inside that clip).

    A time on a boundary maps to the *next* clip with offset 0; the end of the
    timeline maps to (len(clips), 0).
    """
    if at_ms < 0 or at_ms > tl.duration_ms:
        raise OperationError(
            "range_out_of_bounds",
            f"time {at_ms} ms is outside the timeline (0..{tl.duration_ms} ms)",
            details={"at_ms": at_ms, "duration_ms": tl.duration_ms},
        )
    for p in tl.placed():
        if p.start_ms <= at_ms < p.end_ms:
            return p.index, at_ms - p.start_ms
    return len(tl.main.clips), 0


def _find(tl: Timeline, clip_id: str) -> int:
    for i, c in enumerate(tl.main.clips):
        if c.id == clip_id:
            return i
    raise OperationError(
        "clip_not_found", f"clip {clip_id} not found", details={"clip_id": clip_id}
    )


def _split(tl: Timeline, index: int, offset: int, ctx: OpContext) -> tuple[Clip, Clip]:
    """Split clip `index` at `offset` ms. Left part keeps the id; right part gets a new one."""
    clip = tl.main.clips[index]
    min_ms = tl.output.fps.min_clip_ms
    if offset < min_ms or clip.duration_ms - offset < min_ms:
        raise OperationError(
            "clip_too_short",
            f"splitting {clip.id} at {offset} ms would leave a part shorter than one frame "
            f"({min_ms} ms)",
            details={"clip_id": clip.id, "offset_ms": offset, "min_clip_ms": min_ms},
        )
    cut = clip.in_ms + offset
    left = clip.model_copy(update={"out_ms": cut})
    # keeps volume etc.; a split is a straight cut (the transition stays on the left part)
    right = clip.model_copy(update={"id": ctx.new_id("clp"), "in_ms": cut, "transition_in": None})
    return left, right


def _check_source_range(
    asset_id: str, asset: AssetRef, in_ms: int, out_ms: int, min_ms: int
) -> None:
    if not 0 <= in_ms < out_ms <= asset.duration_ms:
        raise OperationError(
            "range_out_of_bounds",
            f"source range {in_ms}..{out_ms} ms is invalid for asset {asset_id} "
            f"(0..{asset.duration_ms} ms)",
            details={
                "asset_id": asset_id,
                "in_ms": in_ms,
                "out_ms": out_ms,
                "asset_duration_ms": asset.duration_ms,
            },
        )
    if out_ms - in_ms < min_ms:
        raise OperationError(
            "clip_too_short",
            f"clip would be {out_ms - in_ms} ms, shorter than one frame ({min_ms} ms)",
            details={"min_clip_ms": min_ms},
        )


# ---------------------------------------------------------------- operations


def insert_clip(tl: Timeline, op: InsertClip, ctx: OpContext) -> Timeline:
    asset = tl.assets.get(op.asset_id) or ctx.assets.get(op.asset_id)
    if asset is None:
        raise OperationError(
            "asset_not_found",
            f"asset {op.asset_id} not found or not ready",
            details={"asset_id": op.asset_id},
        )
    if asset.still:
        raise OperationError(
            "still_on_main",
            f"asset {op.asset_id} is a still image: put it on a video track (cutaway or overlay)",
            details={"asset_id": op.asset_id},
        )
    in_ms = op.in_ms if op.in_ms is not None else 0
    out_ms = op.out_ms if op.out_ms is not None else asset.duration_ms
    _check_source_range(op.asset_id, asset, in_ms, out_ms, tl.output.fps.min_clip_ms)

    at_ms = op.at_ms if op.at_ms is not None else tl.duration_ms
    index, offset = _locate(tl, at_ms)
    clips = list(tl.main.clips)
    remap: Remap | None = None
    if offset > 0:
        left, right = _split(tl, index, offset, ctx)
        clips[index : index + 1] = [left, right]
        remap = _split_remap(left.id, offset, right.id)
        index += 1
    new = Clip(id=ctx.new_id("clp"), asset_id=op.asset_id, in_ms=in_ms, out_ms=out_ms,
               volume_db=op.volume_db, frame_x=op.frame_x)  # fmt: skip
    clips.insert(index, new)
    return _rebuild(tl, clips, extra_assets={op.asset_id: asset}, remap=remap)


def cut_range(tl: Timeline, op: CutRange, ctx: OpContext) -> Timeline:
    duration = tl.duration_ms
    if op.end_ms > duration:
        raise OperationError(
            "range_out_of_bounds",
            f"range {op.start_ms}..{op.end_ms} ms exceeds timeline duration {duration} ms",
            details={"start_ms": op.start_ms, "end_ms": op.end_ms, "duration_ms": duration},
        )
    min_ms = tl.output.fps.min_clip_ms
    clips: list[Clip] = []
    # per affected clip: (removed offsets [oa, ob), left part, right part, index of what follows)
    fate: dict[str, tuple[int, int, Clip | None, Clip | None, int]] = {}
    for p in tl.placed():
        c = p.clip
        if p.end_ms <= op.start_ms or p.start_ms >= op.end_ms:
            clips.append(c)
            continue
        # Left remainder keeps the original id; a right remainder gets a new id only
        # when the left remainder also survives (cut strictly inside the clip).
        left: Clip | None = None
        if op.start_ms > p.start_ms:
            left = c.model_copy(update={"out_ms": c.in_ms + (op.start_ms - p.start_ms)})
            if left.duration_ms < min_ms:  # sub-frame sliver: invisible, drop it
                left = None
            elif c.transition_in and left.duration_ms <= c.transition_in.duration_ms:
                left = None  # only the part fading in over the clip before: the cut takes it
        right: Clip | None = None
        if op.end_ms < p.end_ms:
            new_in = c.in_ms + (op.end_ms - p.start_ms)
            right = c.model_copy(update={"in_ms": new_in, "transition_in": None})
            if right.duration_ms < min_ms:
                right = None
            elif left is not None:
                right = right.model_copy(update={"id": ctx.new_id("clp")})
        oa = max(0, op.start_ms - p.start_ms)
        ob = min(c.duration_ms, op.end_ms - p.start_ms)
        fate[c.id] = (oa, ob, left, right, len(clips))
        clips.extend(x for x in (left, right) if x is not None)

    def remap(a: Anchor) -> Anchor | None:
        f = fate.get(a.clip_id)
        if f is None:
            return a
        oa, ob, left, right, nxt = f
        if a.offset_ms < oa and left is not None:
            return Anchor(clip_id=left.id, offset_ms=a.offset_ms)
        if a.offset_ms >= ob and right is not None:
            return Anchor(clip_id=right.id, offset_ms=a.offset_ms - ob)
        # the anchor point itself was cut away: snap to the cut point
        if right is not None:
            return Anchor(clip_id=right.id, offset_ms=0)
        if left is not None:
            return Anchor(clip_id=left.id, offset_ms=left.duration_ms - 1)
        if nxt < len(clips):
            return Anchor(clip_id=clips[nxt].id, offset_ms=0)
        if clips:
            return Anchor(clip_id=clips[-1].id, offset_ms=clips[-1].duration_ms - 1)
        return None

    return _rebuild(tl, clips, remap=remap, captions=_cut_captions(tl, op.start_ms, op.end_ms))


def split_clip(tl: Timeline, op: SplitClip, ctx: OpContext) -> Timeline:
    if op.at_ms >= tl.duration_ms:
        raise OperationError(
            "range_out_of_bounds",
            f"time {op.at_ms} ms is not inside the timeline (0..{tl.duration_ms} ms)",
            details={"at_ms": op.at_ms, "duration_ms": tl.duration_ms},
        )
    index, offset = _locate(tl, op.at_ms)
    if offset == 0:
        raise OperationError(
            "not_inside_clip",
            f"time {op.at_ms} ms is already a clip boundary",
            details={"at_ms": op.at_ms},
        )
    left, right = _split(tl, index, offset, ctx)
    clips = list(tl.main.clips)
    clips[index : index + 1] = [left, right]
    return _rebuild(tl, clips, remap=_split_remap(left.id, offset, right.id))


def delete_clip(tl: Timeline, op: DeleteClip, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    span = next(p for p in tl.placed() if p.index == index)
    del clips[index]

    def caption_remap(a: Anchor) -> Anchor | None:
        # a caption that outlives the deleted clip continues at the cut point
        if a.clip_id != op.clip_id:
            return a
        if index < len(clips):
            return Anchor(clip_id=clips[index].id, offset_ms=0)
        return None

    # items attached to the deleted clip go with it (same version, so undo restores them)
    return _rebuild(
        tl,
        clips,
        remap=lambda a: None if a.clip_id == op.clip_id else a,
        captions=_cut_captions(tl, span.start_ms, span.end_ms),
        caption_remap=caption_remap,
    )


def move_clip(tl: Timeline, op: MoveClip, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    n = len(tl.main.clips)
    if op.to_index >= n:
        raise OperationError(
            "index_out_of_bounds",
            f"to_index {op.to_index} is out of range (0..{n - 1})",
            details={"to_index": op.to_index, "clip_count": n},
        )
    if op.to_index == index:
        raise OperationError("no_op", f"clip {op.clip_id} is already at index {index}")
    clips = list(tl.main.clips)
    clip = clips.pop(index)
    clips.insert(op.to_index, clip)
    return _rebuild(tl, clips)


def trim_clip(tl: Timeline, op: TrimClip, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clip = tl.main.clips[index]
    in_ms = op.in_ms if op.in_ms is not None else clip.in_ms
    out_ms = op.out_ms if op.out_ms is not None else clip.out_ms
    if (in_ms, out_ms) == (clip.in_ms, clip.out_ms):
        raise OperationError("no_op", f"clip {clip.id} already has range {in_ms}..{out_ms} ms")
    _check_source_range(
        clip.asset_id, tl.assets[clip.asset_id], in_ms, out_ms, tl.output.fps.min_clip_ms
    )
    clips = list(tl.main.clips)
    clips[index] = clip.model_copy(update={"in_ms": in_ms, "out_ms": out_ms})
    shift = in_ms - clip.in_ms  # keep items on the same source moment of the clip

    def remap(a: Anchor) -> Anchor | None:
        if a.clip_id != clip.id:
            return a
        return Anchor(clip_id=a.clip_id, offset_ms=max(0, a.offset_ms - shift))

    # shortened clip: captions over the removed part get shorter (tail first, then head).
    # Only this clip's own span is cut: a range moved past its old end (or start) must not
    # reach the captions of the neighbouring clips.
    start = next(p.start_ms for p in tl.placed() if p.index == index)
    caps = tl.captions
    if out_ms < clip.out_ms:
        cut_from = start + max(out_ms, clip.in_ms) - clip.in_ms
        caps = _cut_captions(tl, cut_from, start + clip.duration_ms, caps)
    if in_ms > clip.in_ms:
        caps = _cut_captions(tl, start, start + min(in_ms, clip.out_ms) - clip.in_ms, caps)
    return _rebuild(tl, clips, remap=remap, captions=caps)


def set_output(tl: Timeline, op: SetOutput, ctx: OpContext) -> Timeline:
    cur = tl.output
    new = OutputSettings(
        width=op.width if op.width is not None else cur.width,
        height=op.height if op.height is not None else cur.height,
        fps=op.fps if op.fps is not None else cur.fps,
        fit=op.fit if op.fit is not None else cur.fit,
    )
    if new == cur:
        raise OperationError("no_op", "output settings unchanged")
    return _rebuild(tl, tl.main.clips, output=new)


def set_clip_frame(tl: Timeline, op: SetClipFrame, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    if clips[index].frame_x == op.frame_x:
        raise OperationError("no_op", f"clip {op.clip_id} already has frame_x {op.frame_x}")
    clips[index] = clips[index].model_copy(update={"frame_x": op.frame_x})
    return _rebuild(tl, clips)


# ---------------------------------------------------------------- audio tracks (v2)


def set_clip_volume(tl: Timeline, op: SetClipVolume, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    clips[index] = clips[index].model_copy(update={"volume_db": op.volume_db})
    return _rebuild(tl, clips)


def set_clip_effects(tl: Timeline, op: SetClipEffects, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    fx = None if op.effects is None or op.effects.empty else op.effects
    clips[index] = clips[index].model_copy(update={"effects": fx})
    return _rebuild(tl, clips)


def set_animation(tl: Timeline, op: SetAnimation, ctx: OpContext) -> Timeline:
    upd = {"animation_in": op.animation_in, "animation_out": op.animation_out}
    if op.target_id.startswith("ttl_"):
        titles = list(tl.titles)
        i = next((n for n, t in enumerate(titles) if t.id == op.target_id), None)
        if i is None:
            raise OperationError(
                "title_not_found", f"title {op.target_id} not found",
                details={"title_id": op.target_id},
            )  # fmt: skip
        titles[i] = titles[i].model_copy(update=upd)
        return _rebuild(tl, tl.main.clips, titles=titles)
    for ti, track in enumerate(tl.tracks):
        for ii, item in enumerate(track.items):
            if item.id != op.target_id:
                continue
            ok = track.kind == "video"
            bad = [
                a.kind
                for a in (op.animation_in, op.animation_out)
                if a is not None and (not ok or a.kind not in ITEM_ANIMATIONS)
            ]
            if bad:
                raise OperationError(
                    "animation_not_supported",
                    f"{bad[0]} is not possible for this item (pictures on a video track: fade, "
                    "slide_up, slide_down, slide_left, slide_right)",
                    details={"item_id": item.id, "kind": bad[0]},
                )
            items = list(track.items)
            items[ii] = item.model_copy(update=upd)
            tracks = list(tl.tracks)
            tracks[ti] = track.model_copy(update={"items": tuple(items)})
            return _rebuild(tl, tl.main.clips, tracks=tracks)
    raise OperationError(
        "item_not_found", f"item {op.target_id} not found", details={"item_id": op.target_id}
    )


def set_transition(tl: Timeline, op: SetTransition, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    if op.kind is None:
        clips[index] = clips[index].model_copy(update={"transition_in": None})
        return _rebuild(tl, clips)
    if index == 0:
        raise OperationError(
            "first_clip",
            "the first clip has nothing before it to transition from",
            details={"clip_id": op.clip_id},
        )
    cap = max_transition_ms(clips[index - 1], clips[index])
    if op.duration_ms > cap:
        raise OperationError(
            "transition_too_long",
            f"a transition here can be at most {cap} ms (half of the shorter clip)",
            details={"clip_id": op.clip_id, "max_ms": cap},
        )
    t = Transition(kind=op.kind, duration_ms=op.duration_ms)
    clips[index] = clips[index].model_copy(update={"transition_in": t})
    return _rebuild(tl, clips)


def _track_index(tl: Timeline, track_id: str) -> int:
    for i, t in enumerate(tl.tracks):
        if t.id == track_id:
            return i
    raise OperationError(
        "track_not_found", f"track {track_id} not found", details={"track_id": track_id}
    )


def _item_pos(tl: Timeline, item_id: str) -> tuple[int, int]:
    for ti, t in enumerate(tl.tracks):
        for ii, item in enumerate(t.items):
            if item.id == item_id:
                return ti, ii
    raise OperationError(
        "item_not_found", f"item {item_id} not found", details={"item_id": item_id}
    )


def _with_items(tl: Timeline, track: Track, items: Sequence[TrackItem]) -> Track:
    """Track with `items` sorted by start. Used by item operations, which refuse overlaps."""
    starts = _starts(tl.main.clips)
    ordered = sorted(items, key=lambda i: _item_start(i, starts))
    for a, b in itertools.pairwise(ordered):
        if _item_start(b, starts) < _item_start(a, starts) + a.duration_ms:
            raise OperationError(
                "item_overlap",
                f"items {a.id} and {b.id} would overlap on track {track.id}",
                details={"track_id": track.id, "items": [a.id, b.id]},
            )
    return track.model_copy(update={"items": tuple(ordered)})


def _placement(tl: Timeline, at_ms: int, anchored: bool) -> dict[str, object]:
    """Placement fields of an item put at timeline time `at_ms`."""
    if not anchored:
        return {"start_ms": at_ms, "anchor": None}
    index, offset = _locate(tl, at_ms)
    if index >= len(tl.main.clips):
        raise OperationError(
            "range_out_of_bounds",
            "an anchored item must be placed over a clip of the main track",
            details={"at_ms": at_ms, "duration_ms": tl.duration_ms},
        )
    clip_id = tl.main.clips[index].id
    return {"start_ms": None, "anchor": Anchor(clip_id=clip_id, offset_ms=offset)}


def _replace_track(tl: Timeline, index: int, track: Track) -> list[Track]:
    tracks = list(tl.tracks)
    tracks[index] = track
    return tracks


def add_track(tl: Timeline, op: AddTrack, ctx: OpContext) -> Timeline:
    if len(tl.tracks) >= MAX_TRACKS:
        raise OperationError("too_many_tracks", f"at most {MAX_TRACKS} tracks are allowed")
    # b-roll is a picture cutaway: its own sound is off unless the track is unmuted
    if op.track_id is not None and any(t.id == op.track_id for t in tl.tracks):
        raise OperationError("id_in_use", f"track id {op.track_id} is already used",
                             details={"track_id": op.track_id})  # fmt: skip
    tid = op.track_id or ctx.new_id("trk")
    track = Track(id=tid, name=op.name, kind=op.kind, muted=op.kind == "video")
    return _rebuild(tl, tl.main.clips, tracks=[*tl.tracks, track])


def remove_track(tl: Timeline, op: RemoveTrack, ctx: OpContext) -> Timeline:
    index = _track_index(tl, op.track_id)
    return _rebuild(tl, tl.main.clips, tracks=[t for i, t in enumerate(tl.tracks) if i != index])


def set_track(tl: Timeline, op: SetTrack, ctx: OpContext) -> Timeline:
    index = _track_index(tl, op.track_id)
    update: dict[str, object] = {}
    if op.name is not None:
        update["name"] = op.name
    if op.volume_db is not None:
        update["volume_db"] = op.volume_db
    if op.muted is not None:
        update["muted"] = op.muted
    if op.ducking is not None:
        update["ducking"] = op.ducking
    if op.ducking_off:
        update["ducking"] = None
    track = tl.tracks[index].model_copy(update=update)
    return _rebuild(tl, tl.main.clips, tracks=_replace_track(tl, index, track))


def _check_item_source(
    track: Track, asset_id: str, asset: AssetRef, in_ms: int, out_ms: int, min_ms: int
) -> None:
    if track.kind == "audio" and not asset.has_audio:
        raise OperationError(
            "no_audio", f"asset {asset_id} has no audio", details={"asset_id": asset_id}
        )
    if track.kind == "video" and not asset.has_video:
        raise OperationError(
            "no_video", f"asset {asset_id} has no video", details={"asset_id": asset_id}
        )
    _check_source_range(asset_id, asset, in_ms, out_ms, min_ms)


def add_item(tl: Timeline, op: AddItem, ctx: OpContext) -> Timeline:
    index = _track_index(tl, op.track_id)
    track = tl.tracks[index]
    asset = tl.assets.get(op.asset_id) or ctx.assets.get(op.asset_id)
    if asset is None:
        raise OperationError(
            "asset_not_found",
            f"asset {op.asset_id} not found or not ready",
            details={"asset_id": op.asset_id},
        )
    in_ms = op.in_ms if op.in_ms is not None else 0
    full = STILL_DEFAULT_MS if asset.still else asset.duration_ms
    out_ms = op.out_ms if op.out_ms is not None else in_ms + full
    _check_item_source(track, op.asset_id, asset, in_ms, out_ms, tl.output.fps.min_clip_ms)
    placement = op.placement or ("anchored" if track.kind == "video" else "absolute")
    if op.item_id is not None and any(i.id == op.item_id for t in tl.tracks for i in t.items):
        raise OperationError("id_in_use", f"item id {op.item_id} is already used",
                             details={"item_id": op.item_id})  # fmt: skip
    item = TrackItem.model_validate(
        {
            "id": op.item_id or ctx.new_id("itm"),
            "asset_id": op.asset_id,
            "in_ms": in_ms,
            "out_ms": out_ms,
            "transform": op.transform,
            **_placement(tl, op.at_ms, placement == "anchored"),
        }
    )
    if op.transform is not None and track.kind != "video":
        raise OperationError(
            "not_a_video_track", "only items on video tracks can be overlays",
            details={"track_id": track.id},
        )  # fmt: skip
    new_track = _with_items(tl, track, [*track.items, item])
    return _rebuild(
        tl,
        tl.main.clips,
        tracks=_replace_track(tl, index, new_track),
        extra_assets={op.asset_id: asset},
    )


def move_item(tl: Timeline, op: MoveItem, ctx: OpContext) -> Timeline:
    ti, ii = _item_pos(tl, op.item_id)
    target = _track_index(tl, op.track_id) if op.track_id is not None else ti
    item = tl.tracks[ti].items[ii]
    if target == ti and tl.item_start_ms(item) == op.at_ms:
        raise OperationError("no_op", f"item {item.id} is already there")
    moved = item.model_copy(update=_placement(tl, op.at_ms, item.anchor is not None))
    tracks = list(tl.tracks)
    tracks[ti] = tracks[ti].model_copy(
        update={"items": tuple(x for x in tracks[ti].items if x.id != item.id)}
    )
    tracks[target] = _with_items(tl, tracks[target], [*tracks[target].items, moved])
    return _rebuild(tl, tl.main.clips, tracks=tracks)


def _update_item(tl: Timeline, item_id: str, update: Mapping[str, object]) -> Timeline:
    ti, ii = _item_pos(tl, item_id)
    old = tl.tracks[ti].items[ii]
    try:
        new = TrackItem.model_validate({**old.model_dump(), **update})
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise OperationError("invalid_result", f"invalid item settings: {msg}") from None
    if new == old:
        raise OperationError("no_op", f"item {item_id} unchanged")
    items = [new if x.id == item_id else x for x in tl.tracks[ti].items]
    return _rebuild(
        tl, tl.main.clips, tracks=_replace_track(tl, ti, _with_items(tl, tl.tracks[ti], items))
    )


def trim_item(tl: Timeline, op: TrimItem, ctx: OpContext) -> Timeline:
    ti, ii = _item_pos(tl, op.item_id)
    item = tl.tracks[ti].items[ii]
    in_ms = op.in_ms if op.in_ms is not None else item.in_ms
    out_ms = op.out_ms if op.out_ms is not None else item.out_ms
    _check_item_source(
        tl.tracks[ti], item.asset_id, tl.assets[item.asset_id], in_ms, out_ms,
        tl.output.fps.min_clip_ms,
    )  # fmt: skip
    return _update_item(tl, op.item_id, {"in_ms": in_ms, "out_ms": out_ms})


def delete_item(tl: Timeline, op: DeleteItem, ctx: OpContext) -> Timeline:
    ti, _ = _item_pos(tl, op.item_id)
    track = tl.tracks[ti]
    track = track.model_copy(update={"items": tuple(x for x in track.items if x.id != op.item_id)})
    return _rebuild(tl, tl.main.clips, tracks=_replace_track(tl, ti, track))


def set_item_transform(tl: Timeline, op: SetItemTransform, ctx: OpContext) -> Timeline:
    ti, _ = _item_pos(tl, op.item_id)
    if op.transform is not None and tl.tracks[ti].kind != "video":
        raise OperationError(
            "not_a_video_track", "only items on video tracks can be overlays",
            details={"track_id": tl.tracks[ti].id},
        )  # fmt: skip
    return _update_item(tl, op.item_id, {"transform": op.transform})


def set_item_audio(tl: Timeline, op: SetItemAudio, ctx: OpContext) -> Timeline:
    update = {
        k: v
        for k, v in (
            ("volume_db", op.volume_db),
            ("fade_in_ms", op.fade_in_ms),
            ("fade_out_ms", op.fade_out_ms),
        )
        if v is not None
    }
    return _update_item(tl, op.item_id, update)


# ---------------------------------------------------------------- captions (v3)


def _caption_pos(tl: Timeline, caption_id: str) -> int:
    for i, c in enumerate(tl.captions.items):
        if c.id == caption_id:
            return i
    raise OperationError(
        "caption_not_found", f"caption {caption_id} not found", details={"caption_id": caption_id}
    )


def _anchor_at(tl: Timeline, at_ms: int) -> Anchor:
    placement = _placement(tl, at_ms, anchored=True)
    anchor = placement["anchor"]
    assert isinstance(anchor, Anchor)
    return anchor


def _with_captions(tl: Timeline, items: Sequence[Caption]) -> Timeline:
    """Timeline with these captions (sorted). Caption operations refuse overlaps."""
    starts = _starts(tl.main.clips)

    def st(c: Caption) -> int:
        return starts[c.anchor.clip_id][0] + c.anchor.offset_ms

    ordered = sorted(items, key=st)
    for x, y in itertools.pairwise(ordered):
        if st(y) < st(x) + x.duration_ms:
            raise OperationError(
                "caption_overlap",
                f"captions {x.id} and {y.id} would overlap",
                details={"captions": [x.id, y.id]},
            )
    caps = tl.captions.model_copy(update={"items": tuple(ordered)})
    return _rebuild(tl, tl.main.clips, captions=caps)


def _new_caption(**fields: object) -> Caption:
    try:
        return Caption.model_validate(fields)
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise OperationError("invalid_result", f"invalid caption: {msg}") from None


def add_caption(tl: Timeline, op: AddCaption, ctx: OpContext) -> Timeline:
    cap = _new_caption(id=ctx.new_id("cap"), anchor=_anchor_at(tl, op.at_ms),
                       duration_ms=op.duration_ms, text=op.text, words=op.words)  # fmt: skip
    return _with_captions(tl, [*tl.captions.items, cap])


def set_caption(tl: Timeline, op: SetCaption, ctx: OpContext) -> Timeline:
    i = _caption_pos(tl, op.caption_id)
    old = tl.captions.items[i]
    dur = op.duration_ms if op.duration_ms is not None else old.duration_ms
    words: tuple[CaptionWord, ...]
    if op.text is not None and op.text != old.text:
        # same number of words (a spelling, accent or punctuation fix): keep each word's timing
        # so word highlighting still works; otherwise the timings no longer match
        tokens = op.text.split()
        text = op.text
        words = (
            tuple(
                w.model_copy(update={"text": tok}) for w, tok in zip(old.words, tokens, strict=True)
            )
            if old.words and len(tokens) == len(old.words) and op.duration_ms is None
            else ()
        )
    else:
        text = old.text
        words = tuple(w for w in old.words if w.offset_ms + w.duration_ms <= dur)
    new = _new_caption(**{**old.model_dump(), "duration_ms": dur, "text": text, "words": words})
    if new == old:
        raise OperationError("no_op", f"caption {op.caption_id} unchanged")
    items = list(tl.captions.items)
    items[i] = new
    return _with_captions(tl, items)


def move_caption(tl: Timeline, op: MoveCaption, ctx: OpContext) -> Timeline:
    i = _caption_pos(tl, op.caption_id)
    old = tl.captions.items[i]
    if tl.caption_start_ms(old) == op.at_ms:
        raise OperationError("no_op", f"caption {old.id} is already there")
    items = list(tl.captions.items)
    items[i] = old.model_copy(update={"anchor": _anchor_at(tl, op.at_ms)})
    return _with_captions(tl, items)


def delete_caption(tl: Timeline, op: DeleteCaption, ctx: OpContext) -> Timeline:
    i = _caption_pos(tl, op.caption_id)
    return _with_captions(tl, [c for k, c in enumerate(tl.captions.items) if k != i])


def split_caption(tl: Timeline, op: SplitCaption, ctx: OpContext) -> Timeline:
    i = _caption_pos(tl, op.caption_id)
    cap = tl.captions.items[i]
    rel = op.at_ms - tl.caption_start_ms(cap)
    if not 0 < rel < cap.duration_ms:
        raise OperationError(
            "range_out_of_bounds",
            f"time {op.at_ms} ms is not inside caption {cap.id}",
            details={"caption_id": cap.id, "at_ms": op.at_ms},
        )
    if not cap.words:
        raise OperationError(
            "no_word_timings",
            f"caption {cap.id} has no word timings (edited by hand): edit its text instead",
            details={"caption_id": cap.id},
        )
    left = [w for w in cap.words if w.offset_ms + w.duration_ms // 2 < rel]
    right = [w for w in cap.words if w.offset_ms + w.duration_ms // 2 >= rel]
    if not left or not right:
        raise OperationError(
            "not_between_words",
            f"splitting caption {cap.id} at {op.at_ms} ms would leave one side without words",
            details={"caption_id": cap.id, "at_ms": op.at_ms},
        )

    def join(ws: Sequence[CaptionWord]) -> str:
        return " ".join(w.text.strip() for w in ws if w.text.strip()) or "…"

    a = cap.model_copy(update={"duration_ms": rel, "words": tuple(
        w.model_copy(update={"duration_ms": min(w.duration_ms, rel - w.offset_ms)})
        if w.offset_ms < rel else w for w in left), "text": join(left)})  # fmt: skip
    right_dur = cap.duration_ms - rel

    def shifted(w: CaptionWord) -> CaptionWord:
        off = max(0, w.offset_ms - rel)
        return CaptionWord(
            offset_ms=off, duration_ms=max(1, min(w.duration_ms, right_dur - off)), text=w.text
        )

    b = _new_caption(
        id=ctx.new_id("cap"), anchor=_anchor_at(tl, op.at_ms), duration_ms=right_dur,
        text=join(right), words=tuple(shifted(w) for w in right),
    )  # fmt: skip
    items = list(tl.captions.items)
    items[i : i + 1] = [a, b]
    return _with_captions(tl, items)


def merge_captions(tl: Timeline, op: MergeCaptions, ctx: OpContext) -> Timeline:
    i = _caption_pos(tl, op.caption_id)
    if i + 1 >= len(tl.captions.items):
        raise OperationError(
            "no_next_caption", f"caption {op.caption_id} is the last one",
            details={"caption_id": op.caption_id},
        )  # fmt: skip
    a, b = tl.captions.items[i], tl.captions.items[i + 1]
    gap = tl.caption_start_ms(b) - tl.caption_start_ms(a)
    merged = _new_caption(
        id=a.id, anchor=a.anchor, duration_ms=gap + b.duration_ms,
        text=f"{a.text} {b.text}"[:500],
        words=(*a.words, *(w.model_copy(update={"offset_ms": w.offset_ms + gap})
                           for w in b.words)) if a.words and b.words else (),
    )  # fmt: skip
    items = list(tl.captions.items)
    items[i : i + 2] = [merged]
    return _with_captions(tl, items)


def set_caption_track(tl: Timeline, op: SetCaptionTrack, ctx: OpContext) -> Timeline:
    update: dict[str, object] = {}
    if op.style is not None:
        update["style"] = op.style
    if op.muted is not None:
        update["muted"] = op.muted
    return _rebuild(tl, tl.main.clips, captions=tl.captions.model_copy(update=update))


def clear_captions(tl: Timeline, op: ClearCaptions, ctx: OpContext) -> Timeline:
    if not tl.captions.items:
        raise OperationError("no_op", "there are no captions")
    return _rebuild(tl, tl.main.clips, captions=tl.captions.model_copy(update={"items": ()}))


# ---------------------------------------------------------------- titles (v4)


def _title_pos(tl: Timeline, title_id: str) -> int:
    for i, t in enumerate(tl.titles):
        if t.id == title_id:
            return i
    raise OperationError(
        "title_not_found", f"title {title_id} not found", details={"title_id": title_id}
    )


def _new_title(**fields: object) -> Title:
    try:
        return Title.model_validate(fields)
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise OperationError("invalid_result", f"invalid title: {msg}") from None


def add_title(tl: Timeline, op: AddTitle, ctx: OpContext) -> Timeline:
    # new text is a free element: it starts where the template puts it, and can go anywhere
    dx, dy, dsize = TEMPLATE_PLACE[op.template]
    x = dx if op.x is None else op.x
    t = _new_title(
        id=ctx.new_id("ttl"), anchor=_anchor_at(tl, op.at_ms), duration_ms=op.duration_ms,
        template=op.template, text=op.text, subtitle=op.subtitle or None,
        x=x, y=dy if op.y is None else op.y, rotation=op.rotation,
        size=dsize if op.size is None else op.size, style=op.style,
        width=default_title_width(x) if op.width is None else op.width,
    )  # fmt: skip
    return _rebuild(tl, tl.main.clips, titles=[*tl.titles, t])


def set_title(tl: Timeline, op: SetTitle, ctx: OpContext) -> Timeline:
    i = _title_pos(tl, op.title_id)
    old = tl.titles[i]
    update: dict[str, object] = {
        k: v for k, v in (("text", op.text), ("template", op.template),
                          ("duration_ms", op.duration_ms), ("x", op.x), ("y", op.y),
                          ("rotation", op.rotation), ("size", op.size),
                          ("width", op.width), ("opacity", op.opacity)) if v is not None
    }  # fmt: skip
    if op.subtitle is not None:
        update["subtitle"] = op.subtitle or None
    if op.style is not None:
        update["style"] = op.style.model_dump()
    elif op.style_reset:
        update["style"] = None
    new = _new_title(**{**old.model_dump(), **update})
    if new == old:
        raise OperationError("no_op", f"title {op.title_id} unchanged")
    titles = list(tl.titles)
    titles[i] = new
    return _rebuild(tl, tl.main.clips, titles=titles)


def move_title(tl: Timeline, op: MoveTitle, ctx: OpContext) -> Timeline:
    i = _title_pos(tl, op.title_id)
    old = tl.titles[i]
    if tl.anchor_ms(old.anchor) == op.at_ms:
        raise OperationError("no_op", f"title {old.id} is already there")
    titles = list(tl.titles)
    titles[i] = old.model_copy(update={"anchor": _anchor_at(tl, op.at_ms)})
    return _rebuild(tl, tl.main.clips, titles=titles)


def delete_title(tl: Timeline, op: DeleteTitle, ctx: OpContext) -> Timeline:
    i = _title_pos(tl, op.title_id)
    return _rebuild(tl, tl.main.clips, titles=[t for k, t in enumerate(tl.titles) if k != i])


# ---------------------------------------------------------------- dispatch

_HANDLERS: dict[type, Callable[[Timeline, Operation, OpContext], Timeline]] = {
    InsertClip: insert_clip,  # type: ignore[dict-item]
    CutRange: cut_range,  # type: ignore[dict-item]
    SplitClip: split_clip,  # type: ignore[dict-item]
    DeleteClip: delete_clip,  # type: ignore[dict-item]
    MoveClip: move_clip,  # type: ignore[dict-item]
    TrimClip: trim_clip,  # type: ignore[dict-item]
    SetOutput: set_output,  # type: ignore[dict-item]
    SetClipVolume: set_clip_volume,  # type: ignore[dict-item]
    SetTransition: set_transition,  # type: ignore[dict-item]
    SetClipEffects: set_clip_effects,  # type: ignore[dict-item]
    SetAnimation: set_animation,  # type: ignore[dict-item]
    SetClipFrame: set_clip_frame,  # type: ignore[dict-item]
    AddTrack: add_track,  # type: ignore[dict-item]
    RemoveTrack: remove_track,  # type: ignore[dict-item]
    SetTrack: set_track,  # type: ignore[dict-item]
    AddItem: add_item,  # type: ignore[dict-item]
    MoveItem: move_item,  # type: ignore[dict-item]
    TrimItem: trim_item,  # type: ignore[dict-item]
    DeleteItem: delete_item,  # type: ignore[dict-item]
    SetItemAudio: set_item_audio,  # type: ignore[dict-item]
    SetItemTransform: set_item_transform,  # type: ignore[dict-item]
    AddCaption: add_caption,  # type: ignore[dict-item]
    SetCaption: set_caption,  # type: ignore[dict-item]
    MoveCaption: move_caption,  # type: ignore[dict-item]
    DeleteCaption: delete_caption,  # type: ignore[dict-item]
    SplitCaption: split_caption,  # type: ignore[dict-item]
    MergeCaptions: merge_captions,  # type: ignore[dict-item]
    SetCaptionTrack: set_caption_track,  # type: ignore[dict-item]
    ClearCaptions: clear_captions,  # type: ignore[dict-item]
    AddTitle: add_title,  # type: ignore[dict-item]
    SetTitle: set_title,  # type: ignore[dict-item]
    MoveTitle: move_title,  # type: ignore[dict-item]
    DeleteTitle: delete_title,  # type: ignore[dict-item]
}


def apply_operation(tl: Timeline, op: Operation, ctx: OpContext) -> Timeline:
    result = _HANDLERS[type(op)](tl, op, ctx)
    if result == tl:
        raise OperationError("no_op", f"{op.op} did not change the timeline")
    return result


def apply_operations(tl: Timeline, ops: Sequence[Operation], ctx: OpContext) -> Timeline:
    """Apply ops in order. All-or-nothing: the first failure aborts the whole batch."""
    for i, op in enumerate(ops):
        try:
            tl = apply_operation(tl, op, ctx)
        except OperationError as e:
            raise e.with_index(i) from None
    return tl
