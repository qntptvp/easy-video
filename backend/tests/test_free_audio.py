"""E5f: free music and sounds from Openverse / Freesound (the network is replaced)."""

import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.models import Asset
from app.services import credits, free_audio
from tests.media_helpers import FFMPEG, make_color_video
from tests.test_api import upload_ready_asset

OV_OK = {
    "id": "ov-1", "title": "Bếp vui", "creator": "Ana", "license": "by", "license_version": "4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "foreign_landing_url": "https://jamendo.example/t/1", "duration": 95000,
    "url": "https://cdn.example/ov-1.mp3", "attribution": '"Bếp vui" by Ana, CC BY 4.0',
}  # fmt: skip
OV_NC = {**OV_OK, "id": "ov-2", "license": "by-nc"}
FS_OK = {
    "id": 77, "name": "sizzle pan", "username": "cook", "duration": 4.2,
    "license": "http://creativecommons.org/publicdomain/zero/1.0/",
    "previews": {"preview-hq-mp3": "https://cdn.freesound.example/77.mp3"},
    "url": "https://freesound.org/s/77/",
}  # fmt: skip
FS_NC = {**FS_OK, "id": 78, "license": "http://creativecommons.org/licenses/by-nc/4.0/"}


def _handler(audio: bytes) -> Any:
    seen: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        u = str(req.url)
        if u.startswith("https://api.openverse.org/v1/audio/?"):
            return httpx.Response(200, json={"results": [OV_OK, OV_NC]})
        if u.startswith("https://api.openverse.org/v1/audio/ov-1/"):
            return httpx.Response(200, json=OV_OK)
        if u.startswith("https://api.openverse.org/v1/audio/ov-2/"):
            return httpx.Response(200, json=OV_NC)
        if "freesound.org/apiv2/search/text/" in u:
            return httpx.Response(200, json={"results": [FS_OK, FS_NC]})
        if u.startswith("https://cdn."):
            return httpx.Response(200, content=audio)
        return httpx.Response(404)

    return handle, seen


@pytest.fixture
def fake_net(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[list[httpx.Request]]:
    if FFMPEG:
        wav = make_color_video(tmp_path / "s.mp4", ["red"])  # any file with an audio stream
        audio = wav.read_bytes()
    else:
        audio = b"ID3fake"
    handle, seen = _handler(audio)
    monkeypatch.setattr(
        free_audio, "client_factory",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle)),
    )  # fmt: skip
    yield seen


async def test_search_keeps_only_cc0_and_cc_by(
    fake_net: list[httpx.Request], monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    hits = await free_audio.search(s, "openverse", "cooking", "music")
    assert [h.id for h in hits] == ["ov-1"]  # the NC one is dropped
    assert (
        free_audio.credit_line(hits[0]) == '"Bếp vui" — Ana (CC BY 4.0) https://jamendo.example/t/1'
    )
    q = dict(fake_net[-1].url.params)
    assert q["license"] == "cc0,pdm,by" and q["category"] == "music"
    assert "User-Agent" in fake_net[-1].headers and "@" not in fake_net[-1].headers["User-Agent"]
    with pytest.raises(free_audio.FreeAudioError, match="FREESOUND_API_KEY"):
        await free_audio.search(s.model_copy(update={"freesound_api_key": None}), "freesound", "x")
    fs = await free_audio.search(s.model_copy(update={"freesound_api_key": "k"}), "freesound",
                                 "sizzle", "sfx", max_seconds=10)  # fmt: skip
    assert [(h.id, h.license, h.duration_ms) for h in fs] == [("77", "cc0", 4200)]


def test_credits_block() -> None:
    lines = ["- a", "- b"]
    assert credits.with_credits("Mô tả", lines) == "Mô tả\n\nÂm thanh:\n- a\n- b"
    once = credits.with_credits("Mô tả", lines)
    assert credits.with_credits(once, lines) == once  # never twice
    assert credits.with_credits("x" * 4990, lines) == "x" * 4990  # past YouTube's limit: as is


async def _done(http: httpx.AsyncClient, job_id: str) -> dict[str, Any]:
    """Run the cpu worker until that job is finished (other jobs may be queued before it)."""
    for _ in range(6):
        job: dict[str, Any] = (await http.get(f"/api/jobs/{job_id}")).json()
        if job["status"] in ("succeeded", "failed"):
            return job
        await run_worker("cpu", once=True)
    raise AssertionError(job)


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
async def test_fetch_into_the_library_and_credit_on_upload(
    http: httpx.AsyncClient, fake_net: list[httpx.Request], tmp_path: Path
) -> None:
    r = await http.get("/api/free-audio/search", params={"q": "cooking"})
    assert r.status_code == 200 and [h["id"] for h in r.json()] == ["ov-1"]
    # a file whose licence does not allow it is refused when fetched
    bad = await http.post("/api/free-audio/fetch", json={"provider": "openverse", "id": "ov-2"})
    job = await _done(http, bad.json()["id"])
    assert job["status"] == "failed", job
    assert "giấy phép" in (job["error"] or ""), job

    r = await http.post("/api/free-audio/fetch", json={"provider": "openverse", "id": "ov-1"})
    assert r.status_code == 202
    job = await _done(http, r.json()["id"])
    assert job["status"] == "succeeded", job
    aid = job["result"]["asset_id"]
    async with get_sessionmaker()() as s:
        a = await s.get(Asset, aid)
        assert a is not None and a.source is not None and a.source["license"] == "by"
        assert a.original_name.startswith("Bếp vui — Ana")
    # the same file again: the first asset back, no second download
    again = await http.post("/api/free-audio/fetch", json={"provider": "openverse", "id": "ov-1"})
    assert (await _done(http, again.json()["id"]))["result"]["asset_id"] == aid

    if not FFMPEG:
        return
    for _ in range(3):  # ingest the fetched file
        await run_worker("cpu", once=True)
    vid = await upload_ready_asset(http, make_color_video(tmp_path / "v.mp4", ["blue", "red"]))
    p = (await http.post("/api/projects", json={"name": "Có nhạc"})).json()
    ops = {"base_version": p["head_version"], "ops": [
        {"op": "insert_clip", "asset_id": vid},
        {"op": "add_track", "kind": "audio", "name": "Nhạc"},
    ]}  # fmt: skip
    st = (await http.post(f"/api/projects/{p['id']}/timeline/ops", json=ops)).json()
    tid = st["timeline"]["tracks"][0]["id"]
    ops = {
        "base_version": st["version"],
        "ops": [{"op": "add_item", "track_id": tid, "asset_id": aid, "at_ms": 0, "out_ms": 1000}],
    }
    st = (await http.post(f"/api/projects/{p['id']}/timeline/ops", json=ops)).json()
    assert st.get("version"), st
    async with get_sessionmaker()() as s:
        lines = await credits.credit_lines(s, uuid.UUID(p["id"]), st["version"])
    assert lines == ['- "Bếp vui" — Ana (CC BY 4.0) https://jamendo.example/t/1']
