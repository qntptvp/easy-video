"""The agent may render (owner's decision 2026-12-02): Shorts only, one at a time, no
re-render of a rendered version, and its own older renders are removed afterwards."""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.agent.mcp_server import build_server
from app.db import get_sessionmaker
from app.jobs.queue import new_job
from app.jobs.worker import run_worker
from app.main import app
from app.models import Asset, Job
from tests.media_helpers import FFMPEG, make_color_video
from tests.test_api import upload_ready_asset

AGENT = {"X-Actor": "agent"}

pytestmark = pytest.mark.db


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _project_with(http: httpx.AsyncClient, asset_id: str, out_ms: int | None = None) -> str:
    p = (await http.post("/api/projects", json={"name": "Agent render"})).json()
    ops = {"base_version": 1, "ops": [{"op": "insert_clip", "asset_id": asset_id,
                                       "out_ms": out_ms}]}  # fmt: skip
    r = await http.post(f"/api/projects/{p['id']}/timeline/ops", json=ops)
    assert r.status_code == 200, r.text
    return str(p["id"])


async def test_agent_render_limits(http: httpx.AsyncClient) -> None:
    ref = {"duration_ms": 200_000, "has_video": True, "has_audio": False}
    async with get_sessionmaker()() as s:
        s.add(Asset(id="ast_LONG01", original_name="long.mp4", original_path="originals/l.mp4",
                    size_bytes=1, status="ready",
                    probe={"ref": ref, "video_stream": 0, "audio_stream": None}))  # fmt: skip
        await s.commit()
    pid = await _project_with(http, "ast_LONG01")
    r = await http.post(f"/api/projects/{pid}/renders", json={}, headers=AGENT)
    assert r.status_code == 422 and "3 phút" in r.json()["detail"]
    # the owner renders anything
    r = await http.post(f"/api/projects/{pid}/renders", json={})
    assert r.status_code == 202 and r.json()["payload"]["actor"] == "user"

    short = await _project_with(http, "ast_LONG01", out_ms=20_000)
    async with get_sessionmaker()() as s:
        s.add(new_job("render", {"project_id": short, "version": 2},
                      project_id=uuid.UUID(short)))  # fmt: skip
        await s.commit()
    r = await http.post(f"/api/projects/{short}/renders", json={}, headers=AGENT)
    assert r.status_code == 409 and "đang có bản render" in r.json()["detail"]


@pytest.mark.skipif(not FFMPEG, reason="needs ffmpeg")
async def test_agent_renders_and_drops_its_older_render(
    http: httpx.AsyncClient, tmp_path: Path
) -> None:
    vid = await upload_ready_asset(http, make_color_video(tmp_path / "v.mp4", ["red", "blue"]))
    pid = await _project_with(http, vid)
    owner = (await http.post(f"/api/projects/{pid}/renders", json={})).json()
    await run_worker("gpu", once=True)
    # the owner already rendered this version: the agent gets that render back
    r = (await http.post(f"/api/projects/{pid}/renders", json={}, headers=AGENT)).json()
    assert r["id"] == owner["id"]

    st = (await http.get(f"/api/projects/{pid}/timeline")).json()
    ops = {"base_version": st["version"], "ops": [{"op": "set_output", "fit": "blur"}]}
    assert (await http.post(f"/api/projects/{pid}/timeline/ops", json=ops)).status_code == 200
    first = (await http.post(f"/api/projects/{pid}/renders", json={}, headers=AGENT)).json()
    await run_worker("gpu", once=True)
    first = (await http.get(f"/api/jobs/{first['id']}")).json()
    assert first["status"] == "succeeded", first
    # same version again: that render back, nothing queued
    again = (await http.post(f"/api/projects/{pid}/renders", json={}, headers=AGENT)).json()
    assert again["id"] == first["id"]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t",
                                 headers=AGENT) as agent:  # fmt: skip
        server = build_server(agent, session_id="agent-render")
        res = await server.call_tool("render_video", {"project_id": pid, "summary": "Xem thử"})
    assert res.structured_content is not None
    assert res.structured_content["job_id"] == first["id"]  # still that version

    st = (await http.get(f"/api/projects/{pid}/timeline")).json()
    ops = {"base_version": st["version"], "ops": [{"op": "set_output", "fit": "cover"}]}
    assert (await http.post(f"/api/projects/{pid}/timeline/ops", json=ops)).status_code == 200
    second = (await http.post(f"/api/projects/{pid}/renders", json={}, headers=AGENT)).json()
    assert second["id"] != first["id"]
    await run_worker("gpu", once=True)
    second = (await http.get(f"/api/jobs/{second['id']}")).json()
    assert second["status"] == "succeeded" and second["result"]["older_agent_renders_removed"] == 1

    async with get_sessionmaker()() as s:
        j1, j0 = await s.get(Job, uuid.UUID(first["id"])), await s.get(Job, uuid.UUID(owner["id"]))
        assert j1 is not None and j0 is not None
        assert j1.result and j1.result.get("file_deleted")  # the agent's older render: gone
        assert j0.result and not j0.result.get("file_deleted")  # the owner's: kept
    log = (await http.get("/api/agent-actions", params={"project_id": pid})).json()
    assert "render_video" in {x["tool"] for x in log}
