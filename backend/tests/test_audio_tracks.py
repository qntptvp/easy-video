"""Schema v2: audio tracks with absolute items, volumes, v1 -> v2 migration."""

import pytest
from pydantic import ValidationError

from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.operations.context import sequential_ids
from app.schemas.operations import (
    AddItem,
    AddTrack,
    CutRange,
    DeleteItem,
    InsertClip,
    MoveItem,
    OperationBatch,
    RemoveTrack,
    SetClipVolume,
    SetItemAudio,
    SetTrack,
    TrimItem,
)
from app.schemas.timeline import (
    MAX_TRACKS,
    SCHEMA_VERSION,
    AssetRef,
    Ducking,
    Timeline,
    empty_timeline,
)
from app.services.migrations import load_timeline

TALK, SONG, MUTE = "ast_TALK", "ast_SONG", "ast_MUTE"
ASSETS = {
    TALK: AssetRef(duration_ms=20_000, has_video=True, has_audio=True),
    SONG: AssetRef(duration_ms=60_000, has_video=False, has_audio=True),
    MUTE: AssetRef(duration_ms=5_000, has_video=True, has_audio=False),
}


def ctx() -> OpContext:
    """Random ids: must not collide with the sequential ids used to build `base()`."""
    return OpContext(assets=ASSETS)


def base() -> Timeline:
    """talk clip (clp_00001) + one track (trk_00002) with the song at 0 (itm_00003)."""
    return apply_operations(
        empty_timeline(),
        [InsertClip(asset_id=TALK), AddTrack(name="Nhạc"),
         AddItem(track_id="trk_00002", asset_id=SONG, out_ms=30_000)],
        OpContext(assets=ASSETS, new_id=sequential_ids()),
    )  # fmt: skip


def err(code: str, tl: Timeline, op: object) -> None:
    with pytest.raises(OperationError) as ei:
        apply_operation(tl, op, ctx())  # type: ignore[arg-type]
    assert ei.value.code == code, ei.value.message


def test_add_track_and_item() -> None:
    tl = base()
    assert tl.schema_version == SCHEMA_VERSION
    (track,) = tl.tracks
    assert (track.id, track.name, track.kind) == ("trk_00002", "Nhạc", "audio")
    (item,) = track.items
    assert (item.asset_id, item.in_ms, item.out_ms, item.start_ms) == (SONG, 0, 30_000, 0)
    assert set(tl.assets) == {TALK, SONG}
    assert tl.duration_ms == 20_000  # music never extends the timeline


def test_cutting_main_track_leaves_music_alone() -> None:
    tl = apply_operation(base(), CutRange(start_ms=2000, end_ms=12_000), ctx())
    assert tl.duration_ms == 10_000
    assert tl.tracks == base().tracks


def test_items_are_sorted_and_cannot_overlap() -> None:
    tl = base()
    err("item_overlap", tl, AddItem(track_id="trk_00002", asset_id=SONG, at_ms=29_999))
    tl = apply_operation(
        tl, AddItem(track_id="trk_00002", asset_id=SONG, out_ms=1000, at_ms=40_000), ctx()
    )
    tl = apply_operation(tl, MoveItem(item_id="itm_00003", at_ms=50_000), ctx())
    assert [i.start_ms for i in tl.tracks[0].items] == [40_000, 50_000]
    err("item_overlap", tl, MoveItem(item_id="itm_00003", at_ms=40_500))
    err("no_op", tl, MoveItem(item_id="itm_00003", at_ms=50_000))


def test_move_item_to_other_track() -> None:
    tl = apply_operation(base(), AddTrack(name="SFX"), ctx())
    other = tl.tracks[1].id
    tl = apply_operation(tl, MoveItem(item_id="itm_00003", at_ms=500, track_id=other), ctx())
    assert tl.tracks[0].items == () and tl.tracks[1].items[0].start_ms == 500
    err("track_not_found", tl, MoveItem(item_id="itm_00003", at_ms=0, track_id="trk_nope"))


def test_trim_and_audio_settings() -> None:
    tl = apply_operation(base(), TrimItem(item_id="itm_00003", in_ms=5000, out_ms=15_000), ctx())
    assert tl.tracks[0].items[0].duration_ms == 10_000
    tl = apply_operation(
        tl, SetItemAudio(item_id="itm_00003", volume_db=-6, fade_in_ms=500, fade_out_ms=2000), ctx()
    )
    item = tl.tracks[0].items[0]
    assert (item.volume_db, item.fade_in_ms, item.fade_out_ms) == (-6, 500, 2000)
    err("invalid_result", tl, SetItemAudio(item_id="itm_00003", fade_in_ms=9000))  # > item
    err("range_out_of_bounds", tl, TrimItem(item_id="itm_00003", out_ms=60_001))
    err("no_op", tl, SetItemAudio(item_id="itm_00003", volume_db=-6))
    err("item_not_found", tl, TrimItem(item_id="itm_nope", in_ms=1))


def test_track_settings_and_ducking() -> None:
    tl = apply_operation(
        base(), SetTrack(track_id="trk_00002", volume_db=-18, ducking=Ducking()), ctx()
    )
    t = tl.tracks[0]
    assert t.volume_db == -18 and t.ducking == Ducking(under_speech_db=-10, fade_ms=300)
    tl = apply_operation(tl, SetTrack(track_id="trk_00002", muted=True, ducking_off=True), ctx())
    assert tl.tracks[0].muted and tl.tracks[0].ducking is None and tl.tracks[0].volume_db == -18
    err("no_op", tl, SetTrack(track_id="trk_00002", muted=True))
    err("track_not_found", tl, SetTrack(track_id="trk_nope", muted=True))


def test_delete_item_and_remove_track_prune_assets() -> None:
    tl = apply_operation(base(), DeleteItem(item_id="itm_00003"), ctx())
    assert tl.tracks[0].items == () and SONG not in tl.assets
    tl = apply_operation(base(), RemoveTrack(track_id="trk_00002"), ctx())
    assert tl.tracks == () and SONG not in tl.assets
    err("track_not_found", tl, RemoveTrack(track_id="trk_00002"))


def test_clip_volume() -> None:
    tl = apply_operation(base(), SetClipVolume(clip_id="clp_00001", volume_db=-3.5), ctx())
    assert tl.main.clips[0].volume_db == -3.5
    err("no_op", tl, SetClipVolume(clip_id="clp_00001", volume_db=-3.5))
    err("clip_not_found", tl, SetClipVolume(clip_id="clp_nope", volume_db=0))
    # a split keeps the volume on both halves
    from app.schemas.operations import SplitClip

    tl = apply_operation(tl, SplitClip(at_ms=5000), ctx())
    assert [c.volume_db for c in tl.main.clips] == [-3.5, -3.5]


def test_invalid_requests() -> None:
    tl = base()
    err("no_audio", tl, AddItem(track_id="trk_00002", asset_id=MUTE, at_ms=40_000))
    err("asset_not_found", tl, AddItem(track_id="trk_00002", asset_id="ast_NOPE"))
    err("track_not_found", tl, AddItem(track_id="trk_nope", asset_id=SONG))
    for _ in range(MAX_TRACKS - 1):
        tl = apply_operation(tl, AddTrack(), OpContext(assets=ASSETS))
    err("too_many_tracks", tl, AddTrack())
    with pytest.raises(ValidationError):
        SetClipVolume(clip_id="clp_00001", volume_db=40)
    with pytest.raises(ValidationError):
        SetTrack(track_id="trk_00002")
    with pytest.raises(ValidationError):
        SetTrack(track_id="trk_00002", ducking=Ducking(), ducking_off=True)
    with pytest.raises(ValidationError):
        OperationBatch.model_validate(
            {"base_version": 1, "ops": [{"op": "add_item", "track_id": "x", "asset_id": SONG}]}
        )


def test_v1_timeline_migrates_to_v2() -> None:
    v1 = {
        "schema_version": 1,
        "output": {"width": 1920, "height": 1080, "fps": {"num": 30, "den": 1}},
        "assets": {TALK: {"duration_ms": 20_000, "has_video": True, "has_audio": True}},
        "main": {"clips": [{"id": "clp_old1", "asset_id": TALK, "in_ms": 0, "out_ms": 5000}]},
    }
    tl = load_timeline(v1)
    assert tl.schema_version == SCHEMA_VERSION and tl.tracks == () and tl.captions.items == ()
    assert tl.main.clips[0].volume_db == 0
    assert v1["schema_version"] == 1  # the stored version is not modified
    assert Timeline.model_validate_json(tl.model_dump_json()) == tl
