"""Deleting rendered MP4s: one at a time from the editor, or "Dọn" on the system page.
A render whose YouTube draft is not uploaded yet is never deleted."""

import shutil
import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.config import get_settings
from app.db import get_sessionmaker
from app.main import app
from app.models import Job, YouTubeUpload
from tests.media_helpers import make_color_video

AGENT = {"X-Actor": "agent"}


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _render(pid: str, status: str = "succeeded") -> tuple[uuid.UUID, Path]:
    s = get_settings()
    jid = uuid.uuid4()
    d = s.renders_dir / pid
    d.mkdir(parents=True, exist_ok=True)
    name = f"{jid}.mp4" if status == "succeeded" else f"{jid}.part.mp4"
    out = make_color_video(d / name, ["red", "blue"])
    job = Job(id=jid, kind="render", queue="gpu", status=status, project_id=uuid.UUID(pid),
              payload={"version": 1}, attempts=1, max_attempts=1,
              result={"output_path": f"renders/{pid}/{jid}.mp4", "version": 1,
                      "duration_ms": 2000} if status == "succeeded" else None)  # fmt: skip
    async with get_sessionmaker()() as session:
        session.add(job)
        await session.commit()
    return jid, out


async def _upload(pid: str, jid: uuid.UUID, status: str) -> uuid.UUID:
    up = YouTubeUpload(project_id=uuid.UUID(pid), render_job_id=jid, version=1, status=status,
                       draft={"title": "x"})  # fmt: skip
    async with get_sessionmaker()() as session:
        session.add(up)
        await session.commit()
        return up.id


async def _set_upload(uid: uuid.UUID, status: str) -> None:
    async with get_sessionmaker()() as session:
        up = await session.get(YouTubeUpload, uid)
        assert up is not None
        up.status = status
        await session.commit()


@pytest.mark.db
async def test_delete_one_render(http: httpx.AsyncClient) -> None:
    pid = (await http.post("/api/projects", json={"name": "Cá"})).json()["id"]
    jid, path = await _render(pid)
    uid = await _upload(pid, jid, "draft")
    url = f"/api/jobs/{jid}/output"

    assert (await http.delete(url, headers=AGENT)).status_code == 403
    r = await http.delete(url)  # a draft waits on this file
    assert r.status_code == 409 and "vẫn dùng file này" in r.json()["detail"]
    assert path.is_file()

    await _set_upload(uid, "uploaded")
    r = await http.delete(url)
    assert r.status_code == 200 and r.json()["result"]["file_deleted"] is True, r.text
    assert not path.exists() and not path.parent.exists()  # empty project folder removed too
    assert (await http.get(url)).status_code == 404
    r = await http.post("/api/youtube/uploads", json={"project_id": pid, "render_job_id": str(jid)})
    assert r.status_code == 422 and "render lại" in r.json()["detail"]
    assert (await http.delete(f"/api/jobs/{uuid.uuid4()}/output")).status_code == 404


@pytest.mark.db
async def test_cleanup_keeps_what_is_still_needed(http: httpx.AsyncClient) -> None:
    shutil.rmtree(get_settings().renders_dir, ignore_errors=True)  # other tests' renders
    pid = (await http.post("/api/projects", json={"name": "Cá"})).json()["id"]
    on_yt, on_yt_path = await _render(pid)
    await _upload(pid, on_yt, "uploaded")
    waiting, waiting_path = await _render(pid)
    await _upload(pid, waiting, "queued")
    _, never_path = await _render(pid)  # not uploaded: kept, the owner may still want it
    _, running_path = await _render(pid, status="running")  # being written
    stray = make_color_video(get_settings().renders_dir / pid / f"{uuid.uuid4()}.part.mp4", ["red"])

    u = (await http.get("/api/system/renders")).json()
    assert u["total"]["files"] == 5
    assert u["uploaded"]["files"] == 1 and u["uploaded"]["bytes"] == on_yt_path.stat().st_size
    assert u["orphan"]["files"] == 1

    assert (await http.post("/api/system/renders/cleanup", headers=AGENT)).status_code == 403
    r = (await http.post("/api/system/renders/cleanup")).json()
    assert r["deleted_files"] == 2 and r["freed_bytes"] > 0
    assert r["after"]["total"]["files"] == 3 and r["after"]["uploaded"]["files"] == 0
    assert not on_yt_path.exists() and not stray.exists()
    assert waiting_path.is_file() and never_path.is_file() and running_path.is_file()
    job = (await http.get(f"/api/jobs/{on_yt}")).json()
    assert job["result"]["file_deleted"] is True
