"""U5a: the Project page's cards (kind, length, cover, YouTube state)."""

import uuid
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import httpx
import pytest

from app.db import get_sessionmaker
from app.main import app
from app.models import PlanItem, YouTubeUpload, YouTubeVideo
from tests.media_helpers import make_color_video
from tests.test_api import upload_ready_asset


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


async def _project(http: httpx.AsyncClient, name: str, aid: str, **body: object) -> str:
    p = (await http.post("/api/projects", json={"name": name, **body})).json()
    ops = {"base_version": p["head_version"], "ops": [{"op": "insert_clip", "asset_id": aid}]}
    assert (await http.post(f"/api/projects/{p['id']}/timeline/ops", json=ops)).status_code == 200
    return str(p["id"])


@pytest.mark.db
async def test_cards(http: httpx.AsyncClient, tmp_path: Path) -> None:
    aid = await upload_ready_asset(http, make_color_video(tmp_path / "a.mp4", ["red", "blue"]))
    video = await _project(http, "Dài", aid)
    out = {"width": 1080, "height": 1920, "fps": {"num": 30, "den": 1}}
    short = await _project(http, "Short", aid, output=out)
    source = await _project(http, "Nguồn", aid)
    empty = (await http.post("/api/projects", json={"name": "Trống"})).json()["id"]
    prof = uuid.UUID((await http.get("/api/profiles")).json()[0]["id"])
    async with get_sessionmaker()() as s:
        s.add(PlanItem(profile_id=prof, week_start=date(2026, 11, 30), kind="short",
                       status="built", title="x", reason="r",
                       result={"source_project_id": source}))  # fmt: skip
        s.add(YouTubeUpload(project_id=uuid.UUID(short), render_job_id=uuid.uuid4(), version=2,
                            status="uploaded", video_id="v1",
                            draft={"privacy": "private",
                                   "publish_at": "2026-12-09T11:00:00Z"}))  # fmt: skip
        # made public in Studio since: the channel's numbers win over the draft
        s.add(YouTubeVideo(id="v1", profile_id=prof, title="t", privacy="public", views=42))
        await s.commit()

    cards = {c["id"]: c for c in (await http.get("/api/projects/cards")).json()}
    assert next(iter(cards)) == empty  # most recently edited first
    assert cards[video]["kind"] == "video" and cards[video]["duration_ms"] >= 1900
    assert cards[short]["kind"] == "short" and (cards[short]["width"], cards[short]["height"]) == (
        1080,
        1920,
    )
    assert cards[source]["kind"] == "source"
    assert cards[short]["upload_status"] == "uploaded" and cards[short]["video_id"] == "v1"
    assert cards[short]["privacy"] == "public" and cards[short]["publish_at"] is None
    assert cards[short]["views"] == 42 and cards[video]["upload_status"] is None
    d = cards[video]["duration_ms"]
    assert cards[video]["cover_ms"] == d // 2  # one clip: its middle
    assert cards[empty]["cover_ms"] is None and cards[empty]["duration_ms"] == 0
