"""Silence cut through the API (marker `db`)."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.models import Asset, AssetAnalysis
from tests.media_helpers import FFMPEG, make_speech_wav, make_talking_video, probe

pytestmark = pytest.mark.db

REF = {"duration_ms": 14_000, "has_video": True, "has_audio": True}
SPEECH = {"duration_ms": 14_000, "segments": [[1000, 3000], [4000, 8000], [12_000, 13_000]]}


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _asset(asset_id: str, analysed: bool) -> None:
    async with get_sessionmaker()() as s:
        s.add(Asset(id=asset_id, original_name="x.mp4", original_path="originals/x.mp4",
                    size_bytes=1, status="ready",
                    probe={"ref": REF, "video_stream": 0, "audio_stream": 1}))  # fmt: skip
        if analysed:
            s.add(AssetAnalysis(asset_id=asset_id, kind="speech", params={}, data=SPEECH))
        await s.commit()


async def _project_with(c: httpx.AsyncClient, asset_id: str) -> str:
    pid = str((await c.post("/api/projects", json={"name": "p"})).json()["id"])
    r = await c.post(
        f"/api/projects/{pid}/timeline/ops",
        json={"base_version": 1, "ops": [{"op": "insert_clip", "asset_id": asset_id}]},
    )
    assert r.status_code == 200, r.text
    return pid


async def test_dry_run_apply_and_undo(client: httpx.AsyncClient) -> None:
    await _asset("ast_SPCH", analysed=True)
    pid = await _project_with(client, "ast_SPCH")
    url = f"/api/projects/{pid}/timeline/silence-cut"
    rule = {"min_silence_ms": 600, "padding_ms": 100}

    r = await client.post(url, json={"base_version": 2, "rule": rule, "dry_run": True})
    assert r.status_code == 200, r.text
    plan = r.json()
    assert plan["state"] is None
    assert [(x["start_ms"], x["end_ms"]) for x in plan["ranges"]] == [
        (13_100, 14_000), (8100, 11_900), (3100, 3900), (0, 900)]  # fmt: skip
    assert plan["removed_ms"] == 900 + 3800 + 800 + 900
    assert (await client.get(f"/api/projects/{pid}/timeline")).json()["version"] == 2

    r = await client.post(url, json={"base_version": 2, "rule": rule})
    body = r.json()
    assert body["state"]["version"] == 3
    assert body["state"]["duration_ms"] == 14_000 - plan["removed_ms"]
    v = (await client.get(f"/api/projects/{pid}/timeline/versions")).json()[0]
    assert {op["op"] for op in v["ops"]} == {"cut_range"} and len(v["ops"]) == 4

    # one undo reverts the whole automatic cut
    r = await client.post(f"/api/projects/{pid}/timeline/undo")
    assert r.json()["version"] == 2 and r.json()["duration_ms"] == 14_000

    # nothing left to cut on an already-cut version
    r = await client.post(url, json={"base_version": 2, "rule": {"min_silence_ms": 60_000,
                                                                 "padding_ms": 0}})  # fmt: skip
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_op"


async def test_missing_analysis_and_conflict(client: httpx.AsyncClient) -> None:
    await _asset("ast_NOAN", analysed=False)
    pid = await _project_with(client, "ast_NOAN")
    url = f"/api/projects/{pid}/timeline/silence-cut"
    r = await client.post(url, json={"base_version": 2})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "analysis_missing",
        "message": "no speech analysis yet for assets: ast_NOAN",
        "asset_ids": ["ast_NOAN"],
    }
    r = await client.post(url, json={"base_version": 1})
    assert r.status_code in (409, 422)  # v1 is empty (nothing to analyse) or stale


async def test_bad_rule_rejected(client: httpx.AsyncClient) -> None:
    await _asset("ast_SPCH", analysed=True)
    pid = await _project_with(client, "ast_SPCH")
    r = await client.post(f"/api/projects/{pid}/timeline/silence-cut",
                          json={"base_version": 2, "rule": {"min_silence_ms": 200,
                                                            "padding_ms": 150}})  # fmt: skip
    assert r.status_code == 422


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg not on PATH")
async def test_full_pipeline_with_real_speech(client: httpx.AsyncClient, tmp_path: Path) -> None:
    """upload → ingest → analyze (VAD) → silence cut → render (Windows: needs SAPI speech)."""
    wav = make_speech_wav(tmp_path / "speech.wav")
    if wav is None:
        pytest.skip("Windows SAPI text-to-speech not available")
    src = make_talking_video(tmp_path / "talk.mp4", wav)
    r = await client.post("/api/assets", params={"filename": "talk.mp4"}, content=src.read_bytes())
    aid = r.json()["id"]
    await run_worker("cpu", once=True)  # ingest (chains analyze_asset)
    await run_worker("cpu", once=True)  # analyze_asset
    an = (await client.get(f"/api/assets/{aid}/analysis")).json()
    assert an["speech"]["segments"] and an["scenes"] is not None

    pid = await _project_with(client, aid)
    before = (await client.get(f"/api/projects/{pid}/timeline")).json()["duration_ms"]
    r = await client.post(f"/api/projects/{pid}/timeline/silence-cut", json={"base_version": 2})
    assert r.status_code == 200, r.text
    after = r.json()["state"]["duration_ms"]
    assert before - after >= 3500  # at least the scripted 1.5 s + 3 s pauses (minus padding)

    job = (await client.post(f"/api/projects/{pid}/renders")).json()
    await run_worker("gpu", once=True)
    job = (await client.get(f"/api/jobs/{job['id']}")).json()
    assert job["status"] == "succeeded", job
    out = tmp_path / "cut.mp4"
    out.write_bytes((await client.get(f"/api/jobs/{job['id']}/output")).content)
    audio = next(s for s in probe(out)["streams"] if s["codec_type"] == "audio")
    assert abs(float(audio["duration"]) * 1000 - after) < 60
