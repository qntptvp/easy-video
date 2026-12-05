"""G2/G3: the weekly content plan. The assistant proposes, the owner approves, the app builds
(real tiny render), the owner publishes. Claude and YouTube are replaced."""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import date, datetime, timedelta
from typing import Any, ClassVar

import httpx
import pytest
from sqlalchemy import select

from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.models import Job, PlanItem, YouTubeUpload
from app.services import plan
from app.youtube import auth, plan_job
from tests.media_helpers import make_color_video
from tests.test_api import upload_ready_asset

AGENT = {"X-Actor": "agent"}
H = {"X-EasyVideo": "youtube", "Origin": "http://localhost:3000"}


def test_weeks_and_slots() -> None:
    assert plan.week_start(date(2026, 12, 3)) == date(2026, 11, 30)  # Thursday → Monday
    thu = datetime(2026, 12, 3, 12, 0).astimezone()
    sat = datetime(2026, 12, 5, 12, 0).astimezone()
    assert plan.target_week(thu) == date(2026, 11, 30)
    assert plan.target_week(sat) == date(2026, 12, 7)  # from Friday on: next week
    assert len(plan.SHORT_SLOTS) == 4  # chiến lược §3: 3–4 Shorts a week


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _job(http: httpx.AsyncClient, kind: str) -> dict[str, Any]:
    jobs = (await http.get("/api/jobs")).json()
    return next(j for j in jobs if j["kind"] == kind)


async def _drain(queue: str, until: Any, rounds: int = 12) -> None:
    for _ in range(rounds):
        if await until():
            return
        await run_worker(queue, once=True)
    assert await until()


@pytest.mark.db
async def test_propose_approve_build_publish(
    http: httpx.AsyncClient, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = make_color_video(tmp_path / "bep.mp4", ["red", "green", "blue", "white"] * 2)
    aid = await upload_ready_asset(http, src)
    lib = (await http.get("/api/plan/library")).json()
    assert [f["asset_id"] for f in lib] == [aid] and lib[0]["duration_ms"] >= 7900

    week = (await http.get("/api/plan")).json()
    slot = week["free_short_slots"][-1]  # a free slot of the planned week (local time)

    # the assistant proposes (checked by the app)
    base = {"kind": "short", "title": "Mẹo nhỏ", "reason": "đoạn đẹp nhất",
            "evidence": "00:01 màu xanh", "asset_id": aid, "start_ms": 1000, "end_ms": 7000,
            "publish_at": slot,
            "draft": {"title": "Mẹo nhỏ khi nấu", "tags": ["nấu ăn"]}}  # fmt: skip
    r = await http.post("/api/plan/items", json=base, headers=AGENT)
    assert r.status_code == 201 and r.json()["status"] == "proposed", r.text
    item = r.json()
    for bad, why in [({"start_ms": 1500, "end_ms": 6500}, "trùng"),
                     ({"start_ms": 0, "end_ms": 2000}, "dài"),
                     ({"end_ms": 99_000}, "vượt"),
                     ({"project_id": str(uuid.uuid4())}, "một nguồn")]:  # fmt: skip
        r = await http.post("/api/plan/items", json={**base, **bad}, headers=AGENT)
        assert r.status_code == 422 and why in r.json()["detail"], (bad, r.text)
    idea = {"kind": "video", "title": "Cá Kinmedai nướng muối", "reason": "3 người hỏi"}
    assert (await http.post("/api/plan/items", json=idea, headers=AGENT)).status_code == 201

    # only the owner approves
    url = f"/api/plan/items/{item['id']}"
    assert (await http.patch(url, json={"status": "approved"}, headers=AGENT)).status_code == 403
    assert (await http.post("/api/plan/approve", headers=AGENT)).status_code == 403
    assert (await http.post("/api/plan/run", headers=AGENT)).status_code == 403
    r = await http.post("/api/plan/approve")
    assert {i["status"] for i in r.json()} == {"approved", "building"}

    # the app builds it: Short project, render (gpu), draft upload with the planned time
    async def built() -> bool:
        async with get_sessionmaker()() as s:
            i = await s.get(PlanItem, uuid.UUID(item["id"]))
            return i is not None and i.status in ("rendering", "built", "failed")

    await _drain("cpu", built)
    async with get_sessionmaker()() as s:
        i = await s.get(PlanItem, uuid.UUID(item["id"]))
        assert i is not None and i.status == "rendering", i.error
        short_id = i.result["short_project_id"]
    short = (await http.get(f"/api/projects/{short_id}/timeline")).json()
    assert short["timeline"]["output"]["height"] == 1920 and short["duration_ms"] == 6000
    await run_worker("gpu", once=True)  # the render
    await run_worker("cpu", once=True)  # advance: render done → draft
    got = (await http.get("/api/plan")).json()["items"]
    mine = next(x for x in got if x["id"] == item["id"])
    assert mine["status"] == "built" and mine["upload_status"] == "draft", mine
    up = (await http.get("/api/youtube/uploads", params={"project_id": short_id})).json()[0]
    assert up["draft"]["title"] == "Mẹo nhỏ khi nấu" and up["draft"]["privacy"] == "private"
    assert datetime.fromisoformat(up["draft"]["publish_at"]) == datetime.fromisoformat(slot)
    assert slot not in (await http.get("/api/plan")).json()["free_short_slots"]  # taken

    # the owner edits the Short, then "Render lại": same draft, the new file, watch it again
    rr = f"/api/plan/items/{item['id']}/rerender"
    assert (await http.post(rr, headers=AGENT)).status_code == 403
    await http.patch(url, json={"reviewed": True})
    r = await http.post(rr)
    assert r.status_code == 202 and r.json()["status"] == "rendering", r.text
    assert r.json()["reviewed"] is False
    await run_worker("gpu", once=True)
    await run_worker("cpu", once=True)
    got = next(x for x in (await http.get("/api/plan")).json()["items"] if x["id"] == item["id"])
    assert got["status"] == "built" and got["result"]["upload_id"] == up["id"], got
    ups = (await http.get("/api/youtube/uploads", params={"project_id": short_id})).json()
    assert len(ups) == 1 and ups[0]["render_job_id"] == got["result"]["render_job_id"]
    assert ups[0]["render_job_id"] != up["render_job_id"]

    # publish: only built + watched lines, only by the owner's click on the app's page
    body = {"item_ids": [item["id"]], "confirm": True}
    assert (await http.post("/api/plan/publish", json=body, headers=H)).status_code == 409
    await http.patch(url, json={"reviewed": True})
    assert (await http.post("/api/plan/publish", json=body)).status_code == 403
    monkeypatch.setattr(auth, "connected", lambda a: True)
    await http.patch(f"/api/youtube/uploads/{up['id']}",
                     json={"draft": {**up["draft"], "made_for_kids": False}})  # fmt: skip
    r = await http.post("/api/plan/publish", json=body, headers=H)
    assert r.status_code == 202 and r.json()[0]["upload_status"] == "queued", r.text
    assert (await _job(http, "youtube_upload"))["status"] == "queued"


@pytest.mark.db
async def test_owner_published_a_newer_render_of_the_short(http: httpx.AsyncClient) -> None:
    """Edited after the build, rendered again, published from a new draft: the line is
    published and the plan's superseded draft goes (so its render file can be deleted)."""
    pid = uuid.UUID((await http.post("/api/projects", json={"name": "Short"})).json()["id"])
    prof = uuid.UUID((await http.get("/api/profiles")).json()[0]["id"])
    async with get_sessionmaker()() as s:
        old = YouTubeUpload(project_id=pid, render_job_id=uuid.uuid4(), version=4,
                            status="draft", draft={"title": "cũ"})  # fmt: skip
        new = YouTubeUpload(project_id=pid, render_job_id=uuid.uuid4(), version=11,
                            status="uploaded", video_id="vid_new",
                            draft={"title": "mới"})  # fmt: skip
        s.add_all([old, new])
        await s.flush()
        item = PlanItem(profile_id=prof, week_start=date(2026, 11, 30), kind="short",
                        status="built", title="x", reason="r",
                        result={"short_project_id": str(pid), "upload_id": str(old.id),
                                "render_job_id": str(old.render_job_id)})  # fmt: skip
        s.add(item)
        await s.commit()
        assert await plan.advance(s) == 1
    async with get_sessionmaker()() as s:
        i = await s.get(PlanItem, item.id)
        assert i is not None and i.status == "published"
        assert i.result["video_id"] == "vid_new" and i.result["upload_id"] == str(new.id)
        assert await s.get(YouTubeUpload, old.id) is None
        assert await plan.advance(s) == 0


class FakeRun:
    messages: ClassVar[list[str]] = []

    def __init__(self, message: str, resume: Any, api_url: str, model: str, effort: str,
                 role_extra: str = "", role_key: str = "default") -> None:  # fmt: skip
        FakeRun.messages.append(message)
        assert "Hồ sơ kênh" in role_extra

    def events(self) -> Iterator[dict[str, Any]]:
        yield {"type": "done", "result": "Đã đề xuất 0 Short, 0 video."}

    def stop(self) -> None:
        pass


@pytest.mark.db
async def test_planning_job_and_weekly_schedule(
    http: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent import chat

    monkeypatch.setattr(chat, "Run", FakeRun)
    r = await http.post("/api/plan/run")
    assert r.status_code == 202
    await run_worker("cpu", once=True)
    job = (await http.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["status"] == "succeeded" and job["result"]["assistant"].startswith("Đã đề xuất")
    msg = FakeRun.messages[-1]
    assert "free_short_slots" in msg and "Chiến lược kênh" in msg and "Ba trụ nội dung" in msg
    assert (await http.get("/api/plan")).json()["job"]["id"] == r.json()["id"]

    monkeypatch.setattr(auth, "connected", lambda a: True)
    # far from today: the manual run above plans the coming week, which must not be this one
    sunday = datetime(2030, 3, 3, 21, 0).astimezone()
    async with get_sessionmaker()() as s:
        assert await plan_job.maybe_schedule(s, get_settings(), sunday - timedelta(hours=3)) == 0
        assert await plan_job.maybe_schedule(s, get_settings(), sunday) == 1
        assert await plan_job.maybe_schedule(s, get_settings(), sunday) == 0  # once a week
        weeks = [j.payload.get("week_start") for j in await s.scalars(select(Job))
                 if j.kind == "content_plan"]  # fmt: skip
        assert "2030-03-04" in weeks  # the week after that Sunday
    # off for the profile: no weekly job
    prof = (await http.get("/api/profiles")).json()[0]
    await http.patch(f"/api/profiles/{prof['id']}", json={"planner_weekly": False})
    async with get_sessionmaker()() as s:
        await s.execute(Job.__table__.delete())
        await s.commit()
        assert await plan_job.maybe_schedule(s, get_settings(), sunday) == 0
