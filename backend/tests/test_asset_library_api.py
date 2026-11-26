"""Hiding and deleting library assets (marker `db`)."""

from collections.abc import AsyncIterator

import httpx
import pytest

from app.config import get_settings
from app.db import get_sessionmaker
from app.main import app
from app.models import Asset, AssetAnalysis

pytestmark = pytest.mark.db

REF = {"duration_ms": 5000, "has_video": True, "has_audio": True}


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _asset(asset_id: str) -> None:
    s = get_settings()
    (s.originals_dir).mkdir(parents=True, exist_ok=True)
    (s.originals_dir / f"{asset_id}.mp4").write_bytes(b"x")
    (s.derived_dir / asset_id).mkdir(parents=True, exist_ok=True)
    (s.derived_dir / asset_id / "proxy.mp4").write_bytes(b"x")
    async with get_sessionmaker()() as session:
        session.add(Asset(id=asset_id, original_name=f"{asset_id}.mp4",
                          original_path=f"originals/{asset_id}.mp4", size_bytes=1,
                          status="ready", proxy_path=f"derived/{asset_id}/proxy.mp4",
                          probe={"ref": REF, "video_stream": 0, "audio_stream": 1}))  # fmt: skip
        session.add(AssetAnalysis(asset_id=asset_id, kind="speech", params={},
                                  data={"duration_ms": 5000, "segments": []}))  # fmt: skip
        await session.commit()


async def test_hide_and_unhide(client: httpx.AsyncClient) -> None:
    await _asset("ast_HIDE")
    assert [a["id"] for a in (await client.get("/api/assets")).json()] == ["ast_HIDE"]
    r = await client.post("/api/assets/ast_HIDE/hide")
    assert r.json()["hidden"] is True
    assert (await client.get("/api/assets")).json() == []
    assert [a["id"] for a in (await client.get("/api/assets?hidden=only")).json()] == ["ast_HIDE"]
    assert len((await client.get("/api/assets?hidden=include")).json()) == 1
    # a hidden asset can still be used by a timeline
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={
        "base_version": 1, "ops": [{"op": "insert_clip", "asset_id": "ast_HIDE"}]})  # fmt: skip
    assert r.status_code == 200
    r = await client.post("/api/assets/ast_HIDE/unhide")
    assert r.json()["hidden"] is False


async def test_delete_only_when_no_version_uses_it(client: httpx.AsyncClient) -> None:
    await _asset("ast_USED")
    s = get_settings()
    pid = (await client.post("/api/projects", json={"name": "Vlog"})).json()["id"]
    await client.post(f"/api/projects/{pid}/timeline/ops", json={
        "base_version": 1, "ops": [{"op": "insert_clip", "asset_id": "ast_USED"}]})  # fmt: skip
    cut = {"op": "cut_range", "start_ms": 0, "end_ms": 5000}
    await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 2, "ops": [cut]})

    # not in the current version any more, but v2 (undo history) still uses it
    u = (await client.get("/api/assets/ast_USED/usage")).json()
    assert u["deletable"] is False
    assert u["projects"] == [{"project_id": pid, "name": "Vlog", "versions": [2],
                              "in_current": False}]  # fmt: skip
    r = await client.delete("/api/assets/ast_USED")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "asset_in_use"
    assert (s.originals_dir / "ast_USED.mp4").exists()

    # once the project is gone nothing references it → permanent delete works
    await client.delete(f"/api/projects/{pid}")
    assert (await client.get("/api/assets/ast_USED/usage")).json()["deletable"] is True
    assert (await client.delete("/api/assets/ast_USED")).status_code == 204
    assert (await client.get("/api/assets/ast_USED")).status_code == 404
    assert not (s.originals_dir / "ast_USED.mp4").exists()
    assert not (s.derived_dir / "ast_USED").exists()


async def test_delete_refused_while_job_active(client: httpx.AsyncClient) -> None:
    from app.jobs.queue import new_job

    await _asset("ast_BUSY")
    async with get_sessionmaker()() as session:
        session.add(new_job("analyze_asset", {"asset_id": "ast_BUSY"}, asset_id="ast_BUSY"))
        await session.commit()
    r = await client.delete("/api/assets/ast_BUSY")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "job_active"
