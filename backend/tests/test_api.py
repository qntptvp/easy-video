"""API + job system tests against a real Postgres (marker `db`)."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs import queue as q
from app.jobs.worker import run_worker
from app.main import app
from app.models import Job
from app.schemas.timeline import SCHEMA_VERSION
from app.services.migrations import UnsupportedSchemaVersion, load_timeline
from tests.media_helpers import FFMPEG, close, make_color_video, pixel, probe

pytestmark = pytest.mark.db


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def new_project(c: httpx.AsyncClient, name: str = "Demo") -> str:
    r = await c.post("/api/projects", json={"name": name})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def ops(c: httpx.AsyncClient, pid: str, base: int, *ops_: dict[str, Any]) -> httpx.Response:
    return await c.post(
        f"/api/projects/{pid}/timeline/ops", json={"base_version": base, "ops": list(ops_)}
    )


async def upload_ready_asset(c: httpx.AsyncClient, src: Path) -> str:
    r = await c.post(
        "/api/assets",
        params={"filename": src.name},
        content=src.read_bytes(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert r.status_code == 201, r.text
    asset = r.json()
    assert asset["status"] == "pending"
    await run_worker("cpu", once=True)
    r = await c.get(f"/api/assets/{asset['id']}")
    assert r.json()["status"] == "ready", r.json()
    return str(asset["id"])


# ------------------------------------------------------------------ projects & timeline


async def test_create_project_has_empty_v1(client: httpx.AsyncClient) -> None:
    pid = await new_project(client)
    r = await client.get(f"/api/projects/{pid}/timeline")
    body = r.json()
    assert body["version"] == 1 and body["duration_ms"] == 0
    assert not body["can_undo"] and not body["can_redo"]
    assert body["timeline"]["schema_version"] == SCHEMA_VERSION
    assert (await client.get("/api/projects")).json()[0]["name"] == "Demo"


async def test_unknown_project_404(client: httpx.AsyncClient) -> None:
    r = await client.get(f"/api/projects/{uuid.uuid4()}/timeline")
    assert r.status_code == 404


async def test_operation_error_is_422_with_code(client: httpx.AsyncClient) -> None:
    pid = await new_project(client)
    r = await ops(client, pid, 1, {"op": "insert_clip", "asset_id": "ast_nope"})
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "asset_not_found"
    assert r.json()["detail"]["op_index"] == 0
    assert (await client.get(f"/api/projects/{pid}/timeline")).json()["version"] == 1


async def test_malformed_operation_is_422(client: httpx.AsyncClient) -> None:
    pid = await new_project(client)
    r = await ops(client, pid, 1, {"op": "replace_timeline", "timeline": {}})
    assert r.status_code == 422


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg not on PATH")
async def test_edit_undo_redo_render_flow(client: httpx.AsyncClient, tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "clip.mp4", ["red", "green", "blue"])
    aid = await upload_ready_asset(client, src)
    pid = await new_project(client)

    # v2: insert whole asset; v3: cut the green second
    r = await ops(client, pid, 1, {"op": "insert_clip", "asset_id": aid})
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 2 and r.json()["duration_ms"] >= 2900
    r = await ops(client, pid, 2, {"op": "cut_range", "start_ms": 1000, "end_ms": 2000})
    assert r.json()["version"] == 3
    assert len(r.json()["timeline"]["main"]["clips"]) == 2

    # stale base_version → 409, nothing written
    r = await ops(client, pid, 2, {"op": "split_clip", "at_ms": 500})
    assert r.status_code == 409 and r.json()["detail"]["head_version"] == 3

    # undo → v2, redo → v3
    r = await client.post(f"/api/projects/{pid}/timeline/undo")
    assert r.json()["version"] == 2 and r.json()["can_redo"]
    r = await client.post(f"/api/projects/{pid}/timeline/redo", json={"base_version": 2})
    assert r.json()["version"] == 3 and not r.json()["can_redo"]

    # undo then new edit → new branch; redo no longer reaches v3
    await client.post(f"/api/projects/{pid}/timeline/undo")
    r = await ops(client, pid, 2, {"op": "split_clip", "at_ms": 500})
    assert r.json()["version"] == 4
    await client.post(f"/api/projects/{pid}/timeline/undo")
    r = await client.post(f"/api/projects/{pid}/timeline/redo")
    assert r.json()["version"] == 4
    r = await client.post(f"/api/projects/{pid}/timeline/redo")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "nothing_to_do"

    versions = (await client.get(f"/api/projects/{pid}/timeline/versions")).json()
    assert [v["version"] for v in versions] == [4, 3, 2, 1]
    assert versions[0]["ops"][0]["op"] == "split_clip" and versions[0]["actor"] == "user"

    # render version 3 (red + blue) explicitly, not head
    r = await client.post(f"/api/projects/{pid}/renders", json={"version": 3})
    assert r.status_code == 202
    job_id = r.json()["id"]
    assert r.json()["queue"] == "gpu"
    await run_worker("gpu", once=True)
    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "succeeded", job
    assert job["result"]["version"] == 3 and job["progress"] == 1.0
    assert job["result"]["captions"] == 0 and job["result"]["captions_burnt"] is False

    r = await client.get(f"/api/jobs/{job_id}/output")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
    out = tmp_path / "out.mp4"
    out.write_bytes(r.content)
    v = next(s for s in probe(out)["streams"] if s["codec_type"] == "video")
    assert int(v["nb_read_frames"]) == 60  # 2 s @ 30 fps
    assert close(pixel(out, 0.5), (255, 0, 0)) and close(pixel(out, 1.5), (0, 0, 255))

    # the preview proxy is served with range support
    r = await client.get(f"/api/assets/{aid}/proxy", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100

    # original file is untouched (principle 1)
    stored = next(get_settings().originals_dir.glob(f"{aid}.*"))
    assert stored.read_bytes() == src.read_bytes()


async def test_render_empty_timeline_fails_permanently(client: httpx.AsyncClient) -> None:
    pid = await new_project(client)
    job_id = (await client.post(f"/api/projects/{pid}/renders")).json()["id"]
    await run_worker("gpu", once=True)
    job = (await client.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "failed" and "empty" in job["error"]


async def test_bad_upload_marks_asset_failed(client: httpx.AsyncClient) -> None:
    r = await client.post("/api/assets", params={"filename": "junk.mp4"}, content=b"not a video")
    aid = r.json()["id"]
    await run_worker("cpu", once=True)
    a = (await client.get(f"/api/assets/{aid}")).json()
    assert a["status"] == "failed" and a["error"]


# ------------------------------------------------------------------ job queue


async def _add(kind: str = "render", **kw: Any) -> uuid.UUID:
    async with get_sessionmaker()() as s:
        job = q.new_job(kind, {}, **kw)
        s.add(job)
        await s.commit()
        return job.id


async def test_cancel_queued_and_retry(client: httpx.AsyncClient) -> None:
    jid = await _add()
    r = await client.post(f"/api/jobs/{jid}/cancel")
    assert r.json()["status"] == "cancelled"
    assert (await client.post(f"/api/jobs/{jid}/cancel")).status_code == 409
    r = await client.post(f"/api/jobs/{jid}/retry")
    assert r.json()["status"] == "queued" and r.json()["attempts"] == 0


async def test_cancel_running_sets_flag(client: httpx.AsyncClient) -> None:
    jid = await _add()
    async with get_sessionmaker()() as s:
        await q.claim(s, "gpu", "test")
    r = await client.post(f"/api/jobs/{jid}/cancel")
    assert r.json()["status"] == "running" and r.json()["cancel_requested"]


async def test_skip_locked_gives_each_worker_a_different_job(db: None) -> None:
    ids = {await _add() for _ in range(3)}
    sm = get_sessionmaker()

    async def claim_one(n: int) -> uuid.UUID | None:
        async with sm() as s:
            job = await q.claim(s, "gpu", f"w{n}")
            return job.id if job else None

    got = await asyncio.gather(*(claim_one(i) for i in range(5)))
    claimed = [g for g in got if g is not None]
    assert len(claimed) == 3 and set(claimed) == ids


async def test_queues_are_separate(db: None) -> None:
    await _add("ingest_asset")
    async with get_sessionmaker()() as s:
        assert await q.claim(s, "gpu", "w") is None
        assert await q.claim(s, "cpu", "w") is not None


async def test_stale_running_job_is_requeued(db: None) -> None:
    jid = await _add(max_attempts=2)
    sm = get_sessionmaker()
    async with sm() as s:
        await q.claim(s, "gpu", "dead-worker")
    async with sm() as s:
        rows = await q.requeue_stale(s, "gpu", stale_after_s=0)
        assert [(r[0], r[1]) for r in rows] == [(jid, "queued")]
    async with sm() as s:
        await q.claim(s, "gpu", "dead-again")
        rows = await q.requeue_stale(s, "gpu", stale_after_s=0)
        assert [r[1] for r in rows] == ["failed"]  # attempts exhausted
        job = await s.get(Job, jid, populate_existing=True)
        assert job is not None and job.status == "failed"


async def test_only_one_gpu_worker(db: None) -> None:
    from sqlalchemy import text

    from app.db import get_engine
    from app.jobs.worker import GPU_LOCK_KEY

    async with get_engine().connect() as conn:
        assert (
            await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": GPU_LOCK_KEY})
        ).scalar()
        with pytest.raises(SystemExit):
            await run_worker("gpu", once=True)
        await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": GPU_LOCK_KEY})


# ------------------------------------------------------------------ schema migration


def test_load_rejects_future_schema() -> None:
    with pytest.raises(UnsupportedSchemaVersion):
        load_timeline({"schema_version": 99})


def test_openapi_has_operation_union() -> None:
    schema = app.openapi()
    assert "OperationBatch" in schema["components"]["schemas"]
    assert "/api/projects/{project_id}/timeline/ops" in schema["paths"]
