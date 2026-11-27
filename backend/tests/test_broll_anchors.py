"""Video tracks and anchored items: b-roll follows its clip through main-track edits."""

import pytest
from pydantic import ValidationError

from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.schemas.operations import (
    AddItem,
    AddTrack,
    CutRange,
    DeleteClip,
    InsertClip,
    MoveClip,
    MoveItem,
    SplitClip,
    TrimClip,
)
from app.schemas.timeline import Anchor, AssetRef, Timeline, TrackItem, empty_timeline

TALK, CITY, SONG = "ast_TALK", "ast_CITY", "ast_SONG"
ASSETS = {
    TALK: AssetRef(duration_ms=60_000, has_video=True, has_audio=True),
    CITY: AssetRef(duration_ms=10_000, has_video=True, has_audio=True),
    SONG: AssetRef(duration_ms=60_000, has_video=False, has_audio=True),
}


def ctx() -> OpContext:
    return OpContext(assets=ASSETS)


def base() -> Timeline:
    """Main: clp_00001 = TALK[0..10 s], clp_00002 = TALK[20..30 s].
    Video track trk_00003 with b-roll itm_00004 (CITY[0..3 s]) at timeline 12 s,
    i.e. anchored to clp_00002 at offset 2000."""
    return apply_operations(
        empty_timeline(),
        [
            InsertClip(asset_id=TALK, in_ms=0, out_ms=10_000),
            InsertClip(asset_id=TALK, in_ms=20_000, out_ms=30_000),
            AddTrack(name="B-roll", kind="video"),
            AddItem(track_id="trk_00003", asset_id=CITY, out_ms=3000, at_ms=12_000),
        ],
        OpContext(assets=ASSETS, new_id=sequential_ids()),
    )


def item(tl: Timeline) -> TrackItem:
    return tl.tracks[0].items[0]


def err(code: str, tl: Timeline, op: object) -> None:
    with pytest.raises(OperationError) as ei:
        apply_operation(tl, op, ctx())  # type: ignore[arg-type]
    assert ei.value.code == code, ei.value.message


def test_video_track_defaults() -> None:
    tl = base()
    track = tl.tracks[0]
    assert (track.kind, track.muted) == ("video", True)  # b-roll sound is off by default
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=2000)
    assert item(tl).start_ms is None
    assert tl.item_start_ms(item(tl)) == 12_000


def test_cut_before_moves_broll_with_its_clip() -> None:
    tl = apply_operation(base(), CutRange(start_ms=2000, end_ms=6000), ctx())
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=2000)
    assert tl.item_start_ms(item(tl)) == 8000  # 4 s earlier, still on the same words


def test_cut_inside_host_clip_before_and_after_the_anchor() -> None:
    # cut 10.5–11.5 s (before the anchor, inside the host): the clip's head keeps the id
    tl = apply_operation(base(), CutRange(start_ms=10_500, end_ms=11_500), ctx())
    a = item(tl).anchor
    assert a is not None and a.clip_id != "clp_00002"  # now on the right-hand part
    assert tl.item_start_ms(item(tl)) == 11_000
    host = next(c for c in tl.main.clips if c.id == a.clip_id)
    assert host.in_ms + a.offset_ms == 22_000  # same source moment as before

    # cut after the anchor: nothing changes for the item
    tl = apply_operation(base(), CutRange(start_ms=16_000, end_ms=18_000), ctx())
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=2000)


def test_cut_over_the_anchor_snaps_to_the_cut_point() -> None:
    tl = apply_operation(base(), CutRange(start_ms=11_000, end_ms=14_000), ctx())
    assert tl.item_start_ms(item(tl)) == 11_000


def test_cut_whole_host_clip_reanchors_to_neighbour() -> None:
    tl = apply_operation(base(), CutRange(start_ms=10_000, end_ms=20_000), ctx())
    assert [c.id for c in tl.main.clips] == ["clp_00001"]
    assert item(tl).anchor == Anchor(clip_id="clp_00001", offset_ms=9999)
    # cutting everything removes the item too
    tl = apply_operation(base(), CutRange(start_ms=0, end_ms=20_000), ctx())
    assert tl.tracks[0].items == () and CITY not in tl.assets


def test_split_host_clip() -> None:
    tl = apply_operation(base(), SplitClip(at_ms=11_000), ctx())  # before the anchor
    a = item(tl).anchor
    assert a is not None and a.clip_id != "clp_00002" and a.offset_ms == 1000
    assert tl.item_start_ms(item(tl)) == 12_000  # a split never moves anything
    tl = apply_operation(base(), SplitClip(at_ms=15_000), ctx())  # after the anchor
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=2000)


def test_delete_host_clip_removes_item_and_move_clip_carries_it() -> None:
    tl = apply_operation(base(), DeleteClip(clip_id="clp_00002"), ctx())
    assert tl.tracks[0].items == ()
    tl = apply_operation(base(), DeleteClip(clip_id="clp_00001"), ctx())
    assert tl.item_start_ms(item(tl)) == 2000
    tl = apply_operation(base(), MoveClip(clip_id="clp_00002", to_index=0), ctx())
    assert tl.item_start_ms(item(tl)) == 2000


def test_trim_host_clip_keeps_the_source_moment() -> None:
    tl = apply_operation(base(), TrimClip(clip_id="clp_00002", in_ms=21_000), ctx())
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=1000)
    tl = apply_operation(base(), TrimClip(clip_id="clp_00002", in_ms=25_000), ctx())
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=0)  # moment trimmed away
    tl = apply_operation(base(), TrimClip(clip_id="clp_00002", out_ms=21_000), ctx())
    assert item(tl).anchor == Anchor(clip_id="clp_00002", offset_ms=999)


def test_move_item_reanchors_and_absolute_placement_is_possible() -> None:
    tl = apply_operation(base(), MoveItem(item_id="itm_00004", at_ms=3000), ctx())
    assert item(tl).anchor == Anchor(clip_id="clp_00001", offset_ms=3000)
    tl = apply_operation(
        base(),
        AddItem(track_id="trk_00003", asset_id=CITY, out_ms=1000, at_ms=1000, placement="absolute"),
        ctx(),
    )
    first = tl.tracks[0].items[0]
    assert first.start_ms == 1000 and first.anchor is None  # sorted before the anchored one


def test_invalid_requests() -> None:
    tl = base()
    err("no_video", tl, AddItem(track_id="trk_00003", asset_id=SONG, at_ms=1000))
    err("range_out_of_bounds", tl, AddItem(track_id="trk_00003", asset_id=CITY, at_ms=20_000))
    err("item_overlap", tl, AddItem(track_id="trk_00003", asset_id=CITY, out_ms=2000, at_ms=13_000))
    with pytest.raises(ValidationError):
        TrackItem(id="itm_x001", asset_id=CITY, in_ms=0, out_ms=10)  # no placement
    with pytest.raises(ValidationError):
        TrackItem(
            id="itm_x001", asset_id=CITY, in_ms=0, out_ms=10, start_ms=0,
            anchor=Anchor(clip_id="clp_00001", offset_ms=0),
        )  # fmt: skip


def test_many_cuts_keep_the_timeline_valid() -> None:
    """Silence-cut style batch over a timeline with b-roll: must never fail."""
    tl = base()
    cuts = [CutRange(start_ms=s, end_ms=s + 700) for s in range(19_000, 0, -1500)]
    out = apply_operations(tl, cuts, ctx())
    assert len(out.tracks[0].items) == 1
    assert 0 <= out.item_start_ms(item(out)) < out.duration_ms
    assert Timeline.model_validate_json(out.model_dump_json()) == out


# ------------------------------------------------------------------ edge trims (E4)


def test_start_edge_trim_keeps_the_end_in_one_batch() -> None:
    """What the UI sends when the START edge of an item is dragged: the end stays put."""
    from app.schemas.operations import TrimItem

    tl = base()  # b-roll itm_00004 = CITY[0..3 s] at 12 s (anchored to clp_00002)
    item = tl.tracks[0].items[0]
    end = tl.item_start_ms(item) + item.duration_ms
    # shrink by 1 s from the left: trim first, then move
    t = apply_operations(tl, [TrimItem(item_id=item.id, in_ms=1000, out_ms=3000),
                              MoveItem(item_id=item.id, at_ms=13_000)], ctx())  # fmt: skip
    it2 = t.tracks[0].items[0]
    assert (t.item_start_ms(it2), it2.in_ms, t.item_start_ms(it2) + it2.duration_ms) == (
        13_000,
        1000,
        end,
    )
    # grow it back by 1 s to the left: move first, then trim
    t = apply_operations(t, [MoveItem(item_id=item.id, at_ms=12_000),
                             TrimItem(item_id=item.id, in_ms=0, out_ms=3000)], ctx())  # fmt: skip
    it3 = t.tracks[0].items[0]
    assert (t.item_start_ms(it3), it3.in_ms, it3.out_ms) == (12_000, 0, 3000)
    assert it3.anchor is not None and it3.anchor.clip_id == "clp_00002"
