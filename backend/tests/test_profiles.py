"""Channel profiles (P1–P3): the default one made from the old settings, CRUD, projects and
what follows the profile (glossary, language, publishing defaults, the assistant's role)."""

import json
from collections.abc import AsyncIterator

import httpx
import pytest

from app.config import get_settings
from app.main import app
from app.services import profiles


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    s = get_settings()
    s.glossary_path.unlink(missing_ok=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c
    s.glossary_path.unlink(missing_ok=True)


@pytest.mark.db
async def test_fresh_install_needs_setup(client: httpx.AsyncClient) -> None:
    meta = (await client.get("/api/profiles/meta")).json()
    assert meta["setup_needed"] is True and "cooking" in meta["topics"]
    ps = (await client.get("/api/profiles")).json()
    assert len(ps) == 1 and ps[0]["is_default"] and ps[0]["setup_done"] is False
    assert "Được TỰ trả lời" in ps[0]["comment_rules"]  # the default rules
    r = await client.patch(f"/api/profiles/{ps[0]['id']}", json={"setup_done": True})
    assert r.json()["setup_done"] is True
    assert (await client.get("/api/profiles/meta")).json()["setup_needed"] is False


@pytest.mark.db
async def test_existing_install_becomes_the_first_profile(client: httpx.AsyncClient) -> None:
    s = get_settings()
    s.glossary_path.parent.mkdir(parents=True, exist_ok=True)
    s.glossary_path.write_text("Kinmedai\n", "utf-8")
    yt = s.data_dir / "youtube"
    yt.mkdir(parents=True, exist_ok=True)
    (yt / "channel.json").write_text(json.dumps({"id": "UCold", "title": "Kênh cũ"}), "utf-8")
    (yt / "settings.json").write_text(json.dumps({"auto_reply": True}), "utf-8")
    from app.db import get_sessionmaker
    from app.models import Project

    async with get_sessionmaker()() as session:  # a project from before profiles existed
        import uuid

        session.add(Project(id=uuid.uuid4(), name="cũ", head_version=1))
        await session.commit()
    p = (await client.get("/api/profiles")).json()[0]
    assert p["setup_done"] is True and p["topic"] == "cooking" and p["auto_reply"] is True
    assert p["youtube_channel_id"] == "UCold" and p["projects"] == 1
    assert (await client.get("/api/glossary")).json()["terms"] == ["Kinmedai"]
    assert (profiles.youtube_dir(s, __import__("uuid").UUID(p["id"])) / "channel.json").is_file()
    assert not (yt / "channel.json").exists()  # moved into the profile


@pytest.mark.db
async def test_projects_follow_their_profile(client: httpx.AsyncClient) -> None:
    default = (await client.get("/api/profiles")).json()[0]
    travel = (await client.post("/api/profiles", json={
        "name": "Đi đây đi đó", "topic": "travel", "language": "en",
        "address_self": "tôi", "address_viewer": "các bạn", "style": "kể chuyện",
    })).json()  # fmt: skip
    assert travel["youtube_defaults"]["category_id"] == "19" and not travel["is_default"]
    assert (
        await client.post("/api/profiles", json={"name": "x", "topic": "nope"})
    ).status_code == 422

    a = (await client.post("/api/projects", json={"name": "A"})).json()
    b = (await client.post("/api/projects", json={"name": "B", "profile_id": travel["id"]})).json()
    assert a["profile_id"] == default["id"] and b["profile_id"] == travel["id"]
    r = await client.patch(f"/api/projects/{a['id']}", json={"profile_id": travel["id"]})
    assert (
        r.status_code == 200 and r.json()["profile_id"] == travel["id"] and r.json()["name"] == "A"
    )

    prompt = (await client.get(f"/api/profiles/{travel['id']}/prompt")).json()["prompt"]
    assert "Đi đây đi đó" in prompt and 'xưng "tôi"' in prompt and "English" in prompt
    assert f"`{travel['id']}`" in prompt  # tools that need a profile_id get the real one

    # deleting: not the default, not while used
    assert (await client.delete(f"/api/profiles/{default['id']}")).status_code == 409
    assert (await client.delete(f"/api/profiles/{travel['id']}")).status_code == 409
    await client.post(f"/api/profiles/{travel['id']}/default")
    assert (await client.get(f"/api/profiles/{default['id']}")).json()["is_default"] is False
    for pid in (a["id"], b["id"]):
        await client.patch(f"/api/projects/{pid}", json={"profile_id": travel["id"]})
    assert (await client.delete(f"/api/profiles/{default['id']}")).status_code == 204


@pytest.mark.db
async def test_upload_drafts_take_the_profile_defaults(client: httpx.AsyncClient) -> None:
    from tests.test_youtube import _render

    p = (await client.post("/api/profiles", json={
        "name": "Game", "topic": "gaming",
        "youtube_defaults": {"privacy": "unlisted", "category_id": "20", "tags": ["game"],
                             "made_for_kids": False}})).json()  # fmt: skip
    pid = (
        await client.post("/api/projects", json={"name": "Trận 1", "profile_id": p["id"]})
    ).json()["id"]
    rid = await _render(pid)
    body = {"project_id": pid, "render_job_id": rid}
    up = (await client.post("/api/youtube/uploads", json=body)).json()
    d = up["draft"]
    assert (d["privacy"], d["category_id"], d["tags"], d["made_for_kids"]) == (
        "unlisted", "20", ["game"], False)  # fmt: skip
    assert d["title"] == "Trận 1" and up["problems"] == []


@pytest.mark.db
async def test_two_first_requests_make_one_default_profile(db: None) -> None:
    """Two requests at the very first start used to create two default profiles (0012)."""
    import asyncio

    from sqlalchemy import func, select

    from app.config import get_settings
    from app.db import get_sessionmaker
    from app.models import ChannelProfile
    from app.services import profiles

    sm = get_sessionmaker()
    async with sm() as s:
        await s.execute(ChannelProfile.__table__.delete())
        await s.commit()

    async def first() -> object:
        async with sm() as s:
            return (await profiles.default_profile(s, get_settings())).id

    ids = await asyncio.gather(*(first() for _ in range(4)))
    assert len(set(ids)) == 1
    async with sm() as s:
        assert await s.scalar(select(func.count()).select_from(ChannelProfile)) == 1
