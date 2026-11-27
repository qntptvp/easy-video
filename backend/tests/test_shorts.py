"""Short from a range: pure planner + API (new vertical project, source untouched)."""

from collections.abc import AsyncIterator

import httpx
import pytest

from app.db import get_sessionmaker
from app.main import app
from app.models import Asset
from app.operations import OpContext, apply_operations
from app.operations.context import sequential_ids
from app.operations.planners import SHORT_CAPTION_SIZE, plan_short
from app.schemas.operations import (
    AddCaption,
    AddItem,
    AddTrack,
    InsertClip,
    SetCaptionTrack,
    SetClipFrame,
    SetClipVolume,
)
from app.schemas.timeline import AssetRef, CaptionWord, Timeline, empty_timeline

A, B = "ast_AAAA", "ast_BBBB"
REF = AssetRef(duration_ms=60_000, has_video=True, has_audio=True)
ASSETS = {A: REF, B: REF}


def W(off: int, dur: int, text: str) -> CaptionWord:
    return CaptionWord(offset_ms=off, duration_ms=dur, text=text)


def source() -> Timeline:
    """clp_00001 = A[0..10 s] (frame_x 0.2, -3 dB), clp_00002 = B[20..30 s] at 10 s.
    Captions: 'một hai ba' 8..11 s (spans the clip boundary), 'xa' at 25 s. Music track."""
    c = OpContext(assets=ASSETS, new_id=sequential_ids())
    tl = apply_operations(empty_timeline(), [
        InsertClip(asset_id=A, in_ms=0, out_ms=10_000),
        InsertClip(asset_id=B, in_ms=20_000, out_ms=30_000),
        SetClipFrame(clip_id="clp_00001", frame_x=0.2),
        SetClipVolume(clip_id="clp_00001", volume_db=-3),
        AddCaption(at_ms=8000, duration_ms=3000, text="một hai ba",
                   words=(W(0, 900, "một"), W(1000, 900, "hai"), W(2000, 900, "ba"))),
        AddCaption(at_ms=15_000, duration_ms=1000, text="xa"),
        AddTrack(kind="audio", name="nhạc"),
    ], c)  # fmt: skip
    return apply_operations(tl, [AddItem(track_id="trk_00005", asset_id=B, at_ms=0)], c)


def test_plan_short_takes_clips_and_captions_of_the_range() -> None:
    tl = source()
    ops = plan_short(tl, 9000, 12_000)  # last 1 s of clip 1 + first 2 s of clip 2
    clips = [o for o in ops if isinstance(o, InsertClip)]
    assert [(o.asset_id, o.in_ms, o.out_ms, o.frame_x, o.volume_db) for o in clips] == [
        (A, 9000, 10_000, 0.2, -3), (B, 20_000, 22_000, 0.5, 0),
    ]  # fmt: skip
    caps = [o for o in ops if isinstance(o, AddCaption)]
    # 'một' (8.0-8.9 s) is before the range: dropped; caption starts at the range start
    assert [(o.at_ms, o.duration_ms, o.text) for o in caps] == [(0, 2000, "hai ba")]
    assert [(w.offset_ms, w.duration_ms) for w in caps[0].words] == [(0, 900), (1000, 900)]
    style = next(o for o in ops if isinstance(o, SetCaptionTrack)).style
    assert style is not None and style.size == SHORT_CAPTION_SIZE

    out = apply_operations(empty_timeline(), ops, OpContext(assets=ASSETS))
    assert out.duration_ms == 3000 and out.tracks == ()  # music is not copied
    assert [c.text for c in out.captions.items] == ["hai ba"]


def test_plan_short_rejects_bad_ranges() -> None:
    tl = source()
    for a, b in [(5000, 5000), (5000, 4000), (0, 99_999), (-1, 100)]:
        with pytest.raises(ValueError):
            plan_short(tl, a, b)


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
async def test_create_short_api(client: httpx.AsyncClient) -> None:
    ref = {"duration_ms": 60_000, "has_video": True, "has_audio": True}
    async with get_sessionmaker()() as s:
        s.add(Asset(id="ast_SHRT1", original_name="x.mp4", original_path="originals/x.mp4",
                    size_bytes=1, status="ready",
                    probe={"ref": ref, "video_stream": 0, "audio_stream": 1}))  # fmt: skip
        await s.commit()
    pid = (await client.post("/api/projects", json={"name": "Cá Kinmedai"})).json()["id"]
    ops = [{"op": "insert_clip", "asset_id": "ast_SHRT1", "in_ms": 0, "out_ms": 20_000},
           {"op": "add_caption", "at_ms": 6000, "duration_ms": 1500, "text": "Xin chào",
            "words": []}]  # fmt: skip
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 1, "ops": ops})
    assert r.status_code == 200, r.text

    r = await client.post(f"/api/projects/{pid}/shorts",
                          json={"version": 2, "start_ms": 65_000, "end_ms": 70_000})  # fmt: skip
    assert r.status_code == 422
    r = await client.post(f"/api/projects/{pid}/shorts",
                          json={"version": 2, "start_ms": 5000, "end_ms": 15_000})  # fmt: skip
    assert r.status_code == 201, r.text
    short = r.json()
    assert short["name"] == "Cá Kinmedai - Short 00:05" and short["id"] != pid
    st = (await client.get(f"/api/projects/{short['id']}/timeline")).json()
    tl = st["timeline"]
    assert (tl["output"]["width"], tl["output"]["height"], tl["output"]["fit"]) == (
        1080,
        1920,
        "blur",
    )
    assert st["duration_ms"] == 10_000 and st["version"] == 2 and st["can_undo"]
    assert [c["text"] for c in tl["captions"]["items"]] == ["Xin chào"]
    src = (await client.get(f"/api/projects/{pid}/timeline")).json()
    assert src["version"] == 2 and src["timeline"]["output"]["width"] == 1920  # untouched
    body = {"version": 2, "start_ms": 0, "end_ms": 1000, "name": "Mở bài"}
    r = await client.post(f"/api/projects/{pid}/shorts", json=body)
    assert r.json()["name"] == "Mở bài"
