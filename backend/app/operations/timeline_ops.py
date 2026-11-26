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
    AddItem,
    AddTrack,
    CutRange,
    DeleteClip,
    DeleteItem,
    InsertClip,
    MoveClip,
    MoveItem,
    Operation,
    RemoveTrack,
    SetClipVolume,
    SetItemAudio,
    SetOutput,
    SetTrack,
    SplitClip,
    TrimClip,
    TrimItem,
)
from app.schemas.timeline import (
    MAX_TRACKS,
    AssetRef,
    AudioItem,
    Clip,
    MainTrack,
    OutputSettings,
    Timeline,
    Track,
)

# ---------------------------------------------------------------- helpers


def _rebuild(
    tl: Timeline,
    clips: Sequence[Clip],
    *,
    output: OutputSettings | None = None,
    extra_assets: Mapping[str, AssetRef] | None = None,
    tracks: Sequence[Track] | None = None,
) -> Timeline:
    """Build the new timeline, pruning unused assets, and validate all invariants.

    Audio tracks are absolute: edits of the main track leave them untouched.
    """
    pool = {**tl.assets, **(extra_assets or {})}
    new_tracks = tuple(tracks) if tracks is not None else tl.tracks
    used = {c.asset_id for c in clips} | {i.asset_id for t in new_tracks for i in t.items}
    try:
        return Timeline(
            output=output or tl.output,
            assets={k: v for k, v in pool.items() if k in used},
            main=MainTrack(clips=tuple(clips)),
            tracks=new_tracks,
        )
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise OperationError(
            "invalid_result", f"operation would produce an invalid timeline: {msg}"
        ) from None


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
    right = clip.model_copy(update={"id": ctx.new_id("clp"), "in_ms": cut})  # keeps volume etc.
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
    in_ms = op.in_ms if op.in_ms is not None else 0
    out_ms = op.out_ms if op.out_ms is not None else asset.duration_ms
    _check_source_range(op.asset_id, asset, in_ms, out_ms, tl.output.fps.min_clip_ms)

    at_ms = op.at_ms if op.at_ms is not None else tl.duration_ms
    index, offset = _locate(tl, at_ms)
    clips = list(tl.main.clips)
    if offset > 0:
        left, right = _split(tl, index, offset, ctx)
        clips[index : index + 1] = [left, right]
        index += 1
    new = Clip(id=ctx.new_id("clp"), asset_id=op.asset_id, in_ms=in_ms, out_ms=out_ms)
    clips.insert(index, new)
    return _rebuild(tl, clips, extra_assets={op.asset_id: asset})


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
        right: Clip | None = None
        if op.end_ms < p.end_ms:
            new_in = c.in_ms + (op.end_ms - p.start_ms)
            right = c.model_copy(update={"in_ms": new_in})
            if right.duration_ms < min_ms:
                right = None
            elif left is not None:
                right = right.model_copy(update={"id": ctx.new_id("clp")})
        clips.extend(x for x in (left, right) if x is not None)
    return _rebuild(tl, clips)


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
    return _rebuild(tl, clips)


def delete_clip(tl: Timeline, op: DeleteClip, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    del clips[index]
    return _rebuild(tl, clips)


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
    return _rebuild(tl, clips)


def set_output(tl: Timeline, op: SetOutput, ctx: OpContext) -> Timeline:
    cur = tl.output
    new = OutputSettings(
        width=op.width if op.width is not None else cur.width,
        height=op.height if op.height is not None else cur.height,
        fps=op.fps if op.fps is not None else cur.fps,
    )
    if new == cur:
        raise OperationError("no_op", "output settings unchanged")
    return _rebuild(tl, tl.main.clips, output=new)


# ---------------------------------------------------------------- audio tracks (v2)


def set_clip_volume(tl: Timeline, op: SetClipVolume, ctx: OpContext) -> Timeline:
    index = _find(tl, op.clip_id)
    clips = list(tl.main.clips)
    clips[index] = clips[index].model_copy(update={"volume_db": op.volume_db})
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


def _with_items(track: Track, items: Sequence[AudioItem]) -> Track:
    """Track with `items` sorted by start; overlapping items are an error."""
    ordered = sorted(items, key=lambda i: i.start_ms)
    for a, b in itertools.pairwise(ordered):
        if b.start_ms < a.end_ms:
            raise OperationError(
                "item_overlap",
                f"items {a.id} and {b.id} would overlap on track {track.id}",
                details={"track_id": track.id, "items": [a.id, b.id]},
            )
    return track.model_copy(update={"items": tuple(ordered)})


def _replace_track(tl: Timeline, index: int, track: Track) -> list[Track]:
    tracks = list(tl.tracks)
    tracks[index] = track
    return tracks


def add_track(tl: Timeline, op: AddTrack, ctx: OpContext) -> Timeline:
    if len(tl.tracks) >= MAX_TRACKS:
        raise OperationError("too_many_tracks", f"at most {MAX_TRACKS} tracks are allowed")
    track = Track(id=ctx.new_id("trk"), name=op.name)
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


def _audio_range(asset_id: str, asset: AssetRef, in_ms: int, out_ms: int, min_ms: int) -> None:
    if not asset.has_audio:
        raise OperationError(
            "no_audio", f"asset {asset_id} has no audio", details={"asset_id": asset_id}
        )
    _check_source_range(asset_id, asset, in_ms, out_ms, min_ms)


def add_item(tl: Timeline, op: AddItem, ctx: OpContext) -> Timeline:
    index = _track_index(tl, op.track_id)
    asset = tl.assets.get(op.asset_id) or ctx.assets.get(op.asset_id)
    if asset is None:
        raise OperationError(
            "asset_not_found",
            f"asset {op.asset_id} not found or not ready",
            details={"asset_id": op.asset_id},
        )
    in_ms = op.in_ms if op.in_ms is not None else 0
    out_ms = op.out_ms if op.out_ms is not None else asset.duration_ms
    _audio_range(op.asset_id, asset, in_ms, out_ms, tl.output.fps.min_clip_ms)
    item = AudioItem(
        id=ctx.new_id("itm"), asset_id=op.asset_id, in_ms=in_ms, out_ms=out_ms, start_ms=op.at_ms
    )
    track = _with_items(tl.tracks[index], [*tl.tracks[index].items, item])
    return _rebuild(
        tl,
        tl.main.clips,
        tracks=_replace_track(tl, index, track),
        extra_assets={op.asset_id: asset},
    )


def move_item(tl: Timeline, op: MoveItem, ctx: OpContext) -> Timeline:
    ti, ii = _item_pos(tl, op.item_id)
    target = _track_index(tl, op.track_id) if op.track_id is not None else ti
    item = tl.tracks[ti].items[ii]
    if target == ti and item.start_ms == op.at_ms:
        raise OperationError("no_op", f"item {item.id} is already there")
    moved = item.model_copy(update={"start_ms": op.at_ms})
    tracks = list(tl.tracks)
    tracks[ti] = tracks[ti].model_copy(
        update={"items": tuple(x for x in tracks[ti].items if x.id != item.id)}
    )
    tracks[target] = _with_items(tracks[target], [*tracks[target].items, moved])
    return _rebuild(tl, tl.main.clips, tracks=tracks)


def _update_item(tl: Timeline, item_id: str, update: Mapping[str, object]) -> Timeline:
    ti, ii = _item_pos(tl, item_id)
    old = tl.tracks[ti].items[ii]
    try:
        new = AudioItem.model_validate({**old.model_dump(), **update})
    except ValidationError as e:
        msg = "; ".join(err["msg"] for err in e.errors())
        raise OperationError("invalid_result", f"invalid item settings: {msg}") from None
    if new == old:
        raise OperationError("no_op", f"item {item_id} unchanged")
    items = [new if x.id == item_id else x for x in tl.tracks[ti].items]
    return _rebuild(
        tl, tl.main.clips, tracks=_replace_track(tl, ti, _with_items(tl.tracks[ti], items))
    )


def trim_item(tl: Timeline, op: TrimItem, ctx: OpContext) -> Timeline:
    ti, ii = _item_pos(tl, op.item_id)
    item = tl.tracks[ti].items[ii]
    in_ms = op.in_ms if op.in_ms is not None else item.in_ms
    out_ms = op.out_ms if op.out_ms is not None else item.out_ms
    _audio_range(item.asset_id, tl.assets[item.asset_id], in_ms, out_ms, tl.output.fps.min_clip_ms)
    return _update_item(tl, op.item_id, {"in_ms": in_ms, "out_ms": out_ms})


def delete_item(tl: Timeline, op: DeleteItem, ctx: OpContext) -> Timeline:
    ti, _ = _item_pos(tl, op.item_id)
    track = tl.tracks[ti]
    track = track.model_copy(update={"items": tuple(x for x in track.items if x.id != op.item_id)})
    return _rebuild(tl, tl.main.clips, tracks=_replace_track(tl, ti, track))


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
    AddTrack: add_track,  # type: ignore[dict-item]
    RemoveTrack: remove_track,  # type: ignore[dict-item]
    SetTrack: set_track,  # type: ignore[dict-item]
    AddItem: add_item,  # type: ignore[dict-item]
    MoveItem: move_item,  # type: ignore[dict-item]
    TrimItem: trim_item,  # type: ignore[dict-item]
    DeleteItem: delete_item,  # type: ignore[dict-item]
    SetItemAudio: set_item_audio,  # type: ignore[dict-item]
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
