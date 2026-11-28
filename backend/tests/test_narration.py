"""Narration (N2b): captions read aloud by TTS onto the "Lời đọc" track. TTS itself is faked."""

import asyncio
import subprocess
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.analysis.glossary import parse_glossary, speak_text
from app.config import Settings, get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.media import tts
from app.models import Asset, AssetAnalysis
from app.operations import OperationError, apply_operations
from app.operations.context import OpContext, sequential_ids
from app.schemas.analysis import TranscriptAnalysis, TranscriptSegment, TranscriptWord
from app.schemas.operations import AddCaption, AddItem, AddTrack, DeleteItem
from app.schemas.timeline import AssetRef, Caption, Captions, Clip, MainTrack, Timeline
from app.services import narration as nar
from tests.media_helpers import FFMPEG, make_color_video

V = "ast_NARR01"
VIDEO = AssetRef(duration_ms=10_000, has_video=True, has_audio=True)
SAY = parse_glossary("sake ~> xa kê\nKinmedai ~> kin mê đai").say


# ------------------------------------------------------------------ pure


def test_say_rules_change_only_the_spoken_text() -> None:
    assert speak_text("Cá Kinmedai hấp rượu sake.", SAY) == "Cá kin mê đai hấp rượu xa kê."
    assert speak_text("(sake)", SAY) == "(xa kê)"
    assert speak_text("không đổi", SAY) == "không đổi"
    g = parse_glossary("cá chích => cá trích\nsake ~>\n ~> x")
    assert g.say == () and len(g.errors) == 2 and len(g.fixes) == 1


def _tl(caps: list[tuple[str, int, int, str]], items: tuple[Any, ...] = ()) -> Timeline:
    clip = Clip(id="clp_0001", asset_id=V, in_ms=0, out_ms=10_000)
    from app.schemas.timeline import Anchor

    captions = tuple(
        Caption(id=i, anchor=Anchor(clip_id="clp_0001", offset_ms=s), duration_ms=d, text=t)
        for i, s, d, t in caps
    )
    return Timeline(assets={V: VIDEO}, main=MainTrack(clips=(clip,)), tracks=items,
                    captions=Captions(items=captions))  # fmt: skip


def test_room_of_each_line() -> None:
    tl = _tl([("cap_0001", 500, 1500, "Xin chào"), ("cap_0002", 3000, 2000, "sake ngon")])
    lines = nar.lines_for(tl, None, SAY)
    assert [(ln.caption_id, ln.start_ms, ln.room_ms, ln.speak) for ln in lines] == [
        ("cap_0001", 500, 2500, "Xin chào"),  # until the next caption
        ("cap_0002", 3000, 7000, "xa kê ngon"),  # until the end of the main track
    ]
    assert [ln.caption_id for ln in nar.lines_for(tl, ["cap_0002"])] == ["cap_0002"]


def test_room_stops_at_other_items_on_the_narration_track() -> None:
    tl = _tl([("cap_0001", 500, 1500, "Xin chào")])
    ctx = OpContext(assets={V: VIDEO}, new_id=sequential_ids())
    tl = apply_operations(tl, [AddTrack(name=nar.TRACK_NAME, track_id="trk_0nar"),
                               AddItem(track_id="trk_0nar", asset_id=V, in_ms=0, out_ms=1000,
                                       at_ms=4000, item_id="itm_0own"),
                               AddItem(track_id="trk_0nar", asset_id=V, in_ms=0, out_ms=1000,
                                       at_ms=0, item_id="itm_0cov")], ctx)  # fmt: skip
    assert nar.lines_for(tl, None)[0].room_ms == 0  # its start is covered by itm_0cov
    assert nar.lines_for(tl, None, replaced_items=["itm_0cov"])[0].room_ms == 3500  # → itm_0own


def test_fit_rules() -> None:
    assert nar.fit(2000, 2000) == "fit"
    assert nar.fit(2300, 2000) == "force"  # 15% over: squeezed
    assert nar.fit(2301, 2000) == "too_long"
    assert nar.fit(650, 600) == "too_long"  # no room to squeeze into
    assert nar.forced_ms(2000) == 2000 - tts.PAD_MS


def test_build_ops_adds_the_track_once() -> None:
    tl = _tl([("cap_0001", 500, 1500, "Xin chào")])
    ln = nar.lines_for(tl, None)[0]
    p = nar.Placement(ln, V, 900, "itm_0new")
    ops = nar.build_ops(tl, [p], ["itm_gone"], "trk_0new")
    assert [o.op for o in ops] == ["add_track", "add_item"]  # unknown old item: not deleted
    ctx = OpContext(assets={V: VIDEO})
    tl2 = apply_operations(tl, ops, ctx)
    track = nar.narration_track(tl2)
    assert track is not None and track.id == "trk_0new"
    assert track.items[0].id == "itm_0new" and track.items[0].anchor is not None
    assert tl2.item_start_ms(track.items[0]) == 500
    again = nar.build_ops(tl2, [nar.Placement(ln, V, 900, "itm_0two")], ["itm_0new"], "trk_x")
    assert [o.op for o in again] == ["delete_item", "add_item"]
    assert isinstance(again[0], DeleteItem)


def test_caller_chosen_ids_must_be_unused() -> None:
    tl = _tl([])
    ctx = OpContext(assets={V: VIDEO})
    tl = apply_operations(tl, [AddTrack(track_id="trk_0one")], ctx)
    with pytest.raises(OperationError) as e:
        apply_operations(tl, [AddTrack(track_id="trk_0one")], ctx)
    assert e.value.code == "id_in_use"
    tl = apply_operations(tl, [AddItem(track_id="trk_0one", asset_id=V, out_ms=500,
                                       item_id="itm_0one")], ctx)  # fmt: skip
    with pytest.raises(OperationError) as e:
        apply_operations(tl, [AddItem(track_id="trk_0one", asset_id=V, out_ms=500, at_ms=2000,
                                      item_id="itm_0one")], ctx)  # fmt: skip
    assert e.value.code == "id_in_use"


def test_statuses() -> None:
    tl = _tl([("cap_0001", 500, 1500, "Xin chào"), ("cap_0002", 3000, 2000, "mới"),
              ("cap_0003", 6000, 1000, "dài"), ("cap_0004", 8000, 1000, "chưa")])  # fmt: skip
    rec = {"cap_0001": nar.Recorded("Xin chào", "itm_gone"),
           "cap_0002": nar.Recorded("cũ", "itm_x"),
           "cap_0003": nar.Recorded("dài", None, over_ms=400)}  # fmt: skip
    assert nar.statuses(tl, rec) == {"cap_0001": "none", "cap_0002": "stale",
                                     "cap_0003": "too_long", "cap_0004": "none"}  # fmt: skip


# ------------------------------------------------------------------ job + API


class FakeTTS:
    """Reads 100 ms per character (of the SPOKEN text); forced lengths are honoured."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def __call__(self, s: Settings, items: list[tts.TTSItem], **kw: Any) -> dict[str, int]:
        self.calls.append({"items": items, **kw})
        out = {}
        for it in items:
            ms = (it.duration_ms + tts.PAD_MS) if it.duration_ms else 100 * len(it.text)
            it.out.parent.mkdir(parents=True, exist_ok=True)
            assert FFMPEG
            args = [FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"sine=frequency=300:sample_rate=24000:d={ms / 1000}", str(it.out)]  # fmt: skip
            await asyncio.to_thread(subprocess.run, args, check=True)
            out[it.key] = ms
        return out


@pytest.fixture
def fake_tts(monkeypatch: pytest.MonkeyPatch) -> FakeTTS:
    fake = FakeTTS()
    monkeypatch.setattr(tts, "synthesize", fake)
    monkeypatch.setattr(Settings, "tts_installed", property(lambda self: True))
    return fake


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    get_settings().glossary_path.unlink(missing_ok=True)  # the data dir is shared by all tests
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c
    get_settings().glossary_path.unlink(missing_ok=True)


async def _project_with_captions(client: httpx.AsyncClient, tmp: Path) -> tuple[str, list[str]]:
    from app.analysis.probe import probe_file

    s = get_settings()
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    src = make_color_video(s.originals_dir / f"{V}.mp4", ["red", "blue"], seconds_each=5.0)
    p = await probe_file(s.ffprobe_bin, src)
    words = [TranscriptWord(start_ms=a, end_ms=a + 400, text=f" từ{k}", prob=0.9)
             for k, a in enumerate(range(1000, 5000, 500))]  # fmt: skip
    seg = TranscriptSegment(start_ms=1000, end_ms=4900, text=" ".join(w.text for w in words),
                            words=words)  # fmt: skip
    tr = TranscriptAnalysis(duration_ms=10_000, language="vi", segments=[seg])
    async with get_sessionmaker()() as session:
        session.add(Asset(id=V, original_name="silent.mp4", original_path=f"originals/{V}.mp4",
                          size_bytes=1, status="ready",
                          probe=p.model_dump(mode="json")))  # fmt: skip
        session.add(AssetAnalysis(asset_id=V, kind="transcript", params={},
                                  data=tr.model_dump(mode="json")))  # fmt: skip
        await session.commit()
    pid = (await client.post("/api/projects", json={"name": "Lời đọc"})).json()["id"]
    caps = [
        AddCaption(at_ms=500, duration_ms=1500, text="Xin chào"),  # 0.8 s, room 2.5 s
        AddCaption(at_ms=3000, duration_ms=2000, text="Mình làm cá sake nhé"),  # room 3 s
        AddCaption(at_ms=6000, duration_ms=1000, text="Câu này hơi dài một tý"),  # 2.2 s / 2 s
        AddCaption(at_ms=8000, duration_ms=1000, text="Câu này thì dài quá nên không vừa"),
    ]
    ops = [{"op": "insert_clip", "asset_id": V}, *(c.model_dump(mode="json") for c in caps)]
    r = await client.post(f"/api/projects/{pid}/timeline/ops",
                          json={"base_version": 1, "ops": ops})  # fmt: skip
    assert r.status_code == 200, r.text
    ids = [c["id"] for c in r.json()["timeline"]["captions"]["items"]]
    return pid, ids


@pytest.mark.db
async def test_narrate_places_readings_in_one_version(
    client: httpx.AsyncClient, fake_tts: FakeTTS, tmp_path: Path
) -> None:
    s = get_settings()
    s.glossary_path.parent.mkdir(parents=True, exist_ok=True)
    s.glossary_path.write_text("sake ~> xa kê\n", "utf-8")
    pid, caps = await _project_with_captions(client, tmp_path)

    r = await client.post(f"/api/projects/{pid}/narrate", json={})
    assert r.status_code == 202, r.text
    assert r.json()["queue"] == "gpu"
    await run_worker("gpu", once=True)
    job = (await client.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["status"] == "succeeded", job
    res = job["result"]
    assert res["version"] == 3 and res["read"] == 4 and res["placed"] == 3 and res["squeezed"] == 1
    assert [x["caption_id"] for x in res["too_long"]] == [caps[3]]
    spoken = [it.text for it in fake_tts.calls[0]["items"]]
    assert "Mình làm cá xa kê nhé" in spoken  # the glossary's "say" rule
    assert fake_tts.calls[1]["items"][0].duration_ms == 2000 - tts.PAD_MS  # squeezed into room

    st = (await client.get(f"/api/projects/{pid}/timeline")).json()
    track = next(t for t in st["timeline"]["tracks"] if t["name"] == nar.TRACK_NAME)
    assert [i["anchor"]["offset_ms"] for i in track["items"]] == [500, 3000, 6000]
    assert [i["out_ms"] for i in track["items"]] == [800, 2100, 2000]
    narr = (await client.get(f"/api/projects/{pid}/narration")).json()
    assert narr["track_id"] == track["id"]
    assert [ln["status"] for ln in narr["lines"]] == ["ok", "ok", "ok", "too_long"]
    assert narr["lines"][3]["over_ms"] == 3300 - 2000
    # the readings are hidden assets (not in the library)
    lib = (await client.get("/api/assets")).json()
    assert [a["id"] for a in lib] == [V]

    # one undo removes the whole run
    r = await client.post(f"/api/projects/{pid}/timeline/undo", json={"base_version": 3})
    assert r.status_code == 200 and not r.json()["timeline"]["tracks"]
    r = await client.post(f"/api/projects/{pid}/timeline/redo", json={"base_version": 2})
    assert r.status_code == 200

    # edit a caption: it is "stale"; only_stale reads it (and retries the too-long one) only
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 3, "ops": [
        {"op": "set_caption", "caption_id": caps[0], "text": "Chào cả nhà"}]})  # fmt: skip
    assert r.status_code == 200, r.text
    narr = (await client.get(f"/api/projects/{pid}/narration")).json()
    assert narr["lines"][0]["status"] == "stale"
    r = await client.post(f"/api/projects/{pid}/narrate", json={"only_stale": True})
    await run_worker("gpu", once=True)
    res = (await client.get(f"/api/jobs/{r.json()['id']}")).json()["result"]
    assert res["read"] == 2 and res["placed"] == 1
    # the too-long line's audio is reused (same text and voice), the edited one is read
    assert [it.text for it in fake_tts.calls[2]["items"]] == ["Chào cả nhà"]
    st = (await client.get(f"/api/projects/{pid}/timeline")).json()
    track = next(t for t in st["timeline"]["tracks"] if t["name"] == nar.TRACK_NAME)
    assert len(track["items"]) == 3 and track["items"][0]["out_ms"] == 1100  # old one replaced
    statuses = [
        ln["status"] for ln in (await client.get(f"/api/projects/{pid}/narration")).json()["lines"]
    ]
    assert statuses == ["ok", "ok", "ok", "too_long"]


@pytest.mark.db
async def test_voices_and_errors(
    client: httpx.AsyncClient, fake_tts: FakeTTS, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid, caps = await _project_with_captions(client, tmp_path)
    assert (await client.get("/api/tts/status")).json()["installed"] is True

    # a voice from the timeline range 1.0-4.5 s; what is said comes from the transcript
    r = await client.post("/api/voices", json={"name": "Giọng mình", "project_id": pid,
                                               "start_ms": 1000, "end_ms": 4500})  # fmt: skip
    assert r.status_code == 201, r.text
    v = r.json()
    # words at 1000-1400, ..., 4000-4400; the one at 4500-4900 sticks out past 4.5 s: left out
    assert v["sample_text"] == " ".join(f"từ{k}" for k in range(7)) and v["duration_ms"] == 3500
    r = await client.post("/api/voices", json={"name": "x", "project_id": pid,
                                               "start_ms": 1150, "end_ms": 4450})  # fmt: skip
    assert r.json()["sample_text"] == " ".join(f"từ{k}" for k in range(1, 7))  # "từ0" is cut
    assert (await client.delete(f"/api/voices/{r.json()['id']}")).status_code == 204
    assert (get_settings().voices_dir / f"{v['id']}.wav").is_file()
    for bad in ({"start_ms": 0, "end_ms": 2000}, {"start_ms": 0, "end_ms": 20_000}):
        r = await client.post("/api/voices", json={"name": "x", "project_id": pid, **bad})
        assert r.status_code == 422
    assert [x["id"] for x in (await client.get("/api/voices")).json()] == [v["id"]]

    r = await client.post(f"/api/projects/{pid}/narrate",
                          json={"voice_id": v["id"], "caption_ids": [caps[1]]})  # fmt: skip
    assert r.status_code == 202
    await run_worker("gpu", once=True)
    call = fake_tts.calls[-1]
    assert call["voice"][1] == v["sample_text"] and call["voice"][0].is_file()
    assert [it.text for it in call["items"]] == ["Mình làm cá sake nhé"]

    assert (await client.post(f"/api/projects/{pid}/narrate",
                              json={"voice_id": "voi_nope"})).status_code == 404  # fmt: skip
    assert (await client.post(f"/api/projects/{pid}/narrate",
                              json={"caption_ids": ["cap_nope"]})).status_code == 422  # fmt: skip
    r = await client.get(f"/api/voices/{v['id']}/sample")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert (await client.delete(f"/api/voices/{v['id']}")).status_code == 204
    assert (await client.get(f"/api/voices/{v['id']}/sample")).status_code == 404
    assert not (get_settings().voices_dir / f"{v['id']}.wav").exists()
    monkeypatch.setattr(Settings, "tts_installed", property(lambda self: False))
    r = await client.post(f"/api/projects/{pid}/narrate", json={})
    assert r.status_code == 422 and "uv sync" in r.json()["detail"]
