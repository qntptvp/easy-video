"""Y4: comments sync, the app's limits on automatic replies, owner replies, the job, schedule.
No network: YouTube and Claude Code are replaced."""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar

import httpx
import pytest

from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.models import Job, YouTubeComment
from app.services import profiles
from app.youtube import auth, client, comment_job, comments

CH = "UCowner"
H = {"X-EasyVideo": "youtube", "Origin": "http://localhost:3000"}
AGENT = {"X-Actor": "agent"}


def _thread(cid: str, text: str, days_ago: float = 1, author: str = "UCfan", replies: Any = None):  # type: ignore[no-untyped-def]
    at = (datetime.now(UTC) - timedelta(days=days_ago)).isoformat().replace("+00:00", "Z")
    return {"id": cid, "snippet": {"videoId": "vid1", "topLevelComment": {"snippet": {
        "authorDisplayName": "Fan", "authorChannelId": {"value": author}, "textOriginal": text,
        "publishedAt": at}}}, "replies": {"comments": replies or []}}  # fmt: skip


def test_reply_text_limits() -> None:
    assert comments.check_text("Cảm ơn bạn đã xem nhé 😊") == "Cảm ơn bạn đã xem nhé 😊"
    for bad in ("xem tại https://x.vn", "vào www.abc nhé", "web shop.com", "gọi 0912 345 678",
                "mail a@b.com", " ", "x" * 501):  # fmt: skip
        with pytest.raises(comments.ReplyRefused):
            comments.check_text(bad)


async def _default() -> Any:
    async with get_sessionmaker()() as session:
        return await profiles.default_profile(session, get_settings())


async def _set_auto(on: bool) -> None:
    async with get_sessionmaker()() as session:
        p = await profiles.default_profile(session, get_settings())
        p.auto_reply = on
        await session.commit()


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"threads": [], "sent": []}

    async def threads(s: Any, channel: str, token: str | None = None) -> dict[str, Any]:
        return {"items": state["threads"]}

    async def reply_to(s: Any, parent: str, text: str) -> str:
        state["sent"].append((parent, text))
        return f"r_{parent}"

    async def snippets(s: Any, ids: list[str]) -> dict[str, Any]:
        return {i: {"title": "Cá Kinmedai", "description": "00:00 Mở đầu"} for i in ids}

    async def channel(s: Any) -> dict[str, str]:
        return {"id": CH, "title": "Kênh"}

    monkeypatch.setattr(client, "comment_threads", threads)
    monkeypatch.setattr(client, "reply_to", reply_to)
    monkeypatch.setattr(client, "video_snippets", snippets)
    monkeypatch.setattr(client, "my_channel", channel)
    monkeypatch.setattr(auth, "connected", lambda s: True)
    return state


async def _sync(fake: dict[str, Any], profile_id: Any = None) -> int:
    async with get_sessionmaker()() as session:
        pid = profile_id or (await profiles.default_profile(session, get_settings())).id
        return await comments.sync(auth.Account(get_settings(), pid), session, CH)


@pytest.mark.db
async def test_sync_and_automatic_reply_limits(
    http: httpx.AsyncClient, fake: dict[str, Any]
) -> None:
    owner_reply = [{"snippet": {"authorChannelId": {"value": CH}}}]
    fake["threads"] = [
        _thread("c1", "Ngon quá!"),
        _thread("c2", "Ướp bao lâu vậy?"),
        _thread("c3", "Cũ rồi", days_ago=20),
        _thread("c4", "Đã trả lời trong Studio", replies=owner_reply),
        _thread("c5", "của chủ kênh", author=CH),
    ]
    assert await _sync(fake) == 4  # the owner's own comment is left out
    assert await _sync(fake) == 0  # nothing twice
    listed = (await http.get("/api/youtube/comments")).json()
    by_id = {c["id"]: c for c in listed["comments"]}
    assert by_id["c1"]["video_title"] == "Cá Kinmedai" and by_id["c4"]["owner_replied"]
    assert listed["auto_reply"] is False and listed["daily_cap"] == comments.DAILY_CAP

    url = "/api/youtube/comments/c1/agent-reply"
    body = {"text": "Cảm ơn bạn đã xem nhé 😊", "evidence": "cảm ơn"}
    r = await http.post(url, json=body, headers=AGENT)
    assert r.status_code == 422 and "công tắc" in r.json()["detail"]  # switch off: queued
    assert (await http.get("/api/youtube/comments", params={"status": "queued"})).json()[
        "comments"][0]["draft_reply"] == body["text"]  # fmt: skip

    # only the owner turns the switch on, from the app
    assert (
        await http.put("/api/youtube/comments/settings", json={"auto_reply": True})
    ).status_code == 403
    assert (await http.put("/api/youtube/comments/settings", json={"auto_reply": True},
                           headers=H)).json()["auto_reply"] is True  # fmt: skip
    assert (await http.post(url, json=body)).status_code == 403  # not the assistant
    r = await http.post("/api/youtube/comments/c2/agent-reply", headers=AGENT,
                        json={"text": "Mình ướp 15 phút bạn nhé",
                              "evidence": "02:10 ướp 15 phút"})  # fmt: skip
    assert r.status_code == 200 and r.json()["status"] == "auto_replied"
    assert fake["sent"] == [("c2", "Mình ướp 15 phút bạn nhé")]
    again = await http.post("/api/youtube/comments/c2/agent-reply", headers=AGENT, json=body)
    assert again.status_code == 422  # one reply per thread
    old = await http.post("/api/youtube/comments/c3/agent-reply", headers=AGENT, json=body)
    assert old.status_code == 422 and "14 ngày" in old.json()["detail"]
    link = await http.post("/api/youtube/comments/c1/agent-reply", headers=AGENT,
                           json={"text": "xem https://x.vn", "evidence": "x"})  # fmt: skip
    assert link.status_code == 422 and "link" in link.json()["detail"]

    # the daily cap
    async with get_sessionmaker()() as session:
        for i in range(comments.DAILY_CAP):
            session.add(YouTubeComment(id=f"x{i}", video_id="v", author="a", text="t",
                                       profile_id=(await _default()).id,
                                       published_at=datetime.now(UTC), status="auto_replied",
                                       replied_by="agent",
                                       replied_at=datetime.now(UTC)))  # fmt: skip
        await session.commit()
    capped = await http.post(url, headers=AGENT, json=body)
    assert capped.status_code == 422 and "đủ" in capped.json()["detail"]

    # the owner sends from the review queue (needs the app's own click)
    reply = {"text": "Cảm ơn bạn nhiều!"}
    assert (await http.post("/api/youtube/comments/c1/reply", json=reply)).status_code == 403
    r = await http.post("/api/youtube/comments/c1/reply", json=reply, headers=H)
    assert (
        r.status_code == 200
        and r.json()["status"] == "replied"
        and r.json()["replied_by"] == "user"
    )


class FakeRun:
    messages: ClassVar[list[str]] = []

    def __init__(self, message: str, resume: Any, api_url: str, model: str, effort: str,
                 role_extra: str = "", role_key: str = "default") -> None:  # fmt: skip
        FakeRun.messages.append(message)
        assert "Hồ sơ kênh" in role_extra  # the channel's profile goes in the role
        assert (model, effort) == ("sonnet", "low")

    def events(self) -> Iterator[dict[str, Any]]:
        yield {"type": "done", "result": "Đã tự trả lời 1 câu, để chủ kênh 1 câu."}

    def stop(self) -> None:
        pass


@pytest.mark.db
async def test_job_and_schedule(
    http: httpx.AsyncClient, fake: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent import chat

    monkeypatch.setattr(chat, "Run", FakeRun)
    fake["threads"] = [_thread("c1", "Ngon quá!")]
    r = await http.post("/api/youtube/comments/sync", params={"assistant": True}, headers=H)
    assert r.status_code == 202
    await run_worker("cpu", once=True)
    job = (await http.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["status"] == "succeeded" and job["result"]["new"] == 1
    assert job["result"]["assistant"] is None and not FakeRun.messages  # switch off: sync only

    await _set_auto(True)
    fake["threads"].append(_thread("c2", "Cá gì vậy?"))
    r = await http.post("/api/youtube/comments/sync", params={"assistant": True}, headers=H)
    await run_worker("cpu", once=True)
    job = (await http.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["result"]["assistant"].startswith("Đã tự trả lời")
    assert "Được TỰ trả lời" in FakeRun.messages[0]  # the profile's rules go in
    assert str((await _default()).id) in FakeRun.messages[0]  # only this channel's comments

    async with get_sessionmaker()() as session:
        assert await comment_job.maybe_schedule(session, get_settings()) == 1
        assert await comment_job.maybe_schedule(session, get_settings()) == 0  # one at a time
        await session.execute(Job.__table__.delete())
        await session.commit()
    await _set_auto(False)
    async with get_sessionmaker()() as session:
        assert await comment_job.maybe_schedule(session, get_settings()) == 0  # switch off


@pytest.mark.db
async def test_comments_and_switch_belong_to_one_profile(
    http: httpx.AsyncClient, fake: dict[str, Any]
) -> None:
    """P5: each profile is one channel; its comments, switch and daily cap are its own."""
    other = (await http.post("/api/profiles", json={"name": "Kênh 2"})).json()["id"]
    fake["threads"] = [_thread("a1", "Ngon!")]
    await _sync(fake)
    fake["threads"] = [_thread("b1", "Hay!")]
    await _sync(fake, uuid.UUID(other))
    mine = (await http.get("/api/youtube/comments")).json()
    theirs = (await http.get("/api/youtube/comments", params={"profile_id": other})).json()
    assert [c["id"] for c in mine["comments"]] == ["a1"]
    assert [c["id"] for c in theirs["comments"]] == ["b1"]
    r = await http.put("/api/youtube/comments/settings", params={"profile_id": other},
                       json={"auto_reply": True}, headers=H)  # fmt: skip
    assert r.json()["auto_reply"] is True
    assert (await http.get("/api/youtube/comments")).json()["auto_reply"] is False
    # the switch of the default profile is off: its comment is refused, the other is sent
    body = {"text": "Cảm ơn bạn nhé", "evidence": "cảm ơn"}
    assert (await http.post("/api/youtube/comments/a1/agent-reply", json=body,
                            headers=AGENT)).status_code == 422  # fmt: skip
    assert (await http.post("/api/youtube/comments/b1/agent-reply", json=body,
                            headers=AGENT)).status_code == 200  # fmt: skip
    assert (await http.get("/api/youtube/comments", params={"profile_id": str(uuid.uuid4())})
            ).status_code == 404  # fmt: skip


def test_one_channel_is_never_linked_to_two_profiles(fake: dict[str, Any]) -> None:
    from app.api.youtube import _after_login

    s = get_settings()
    a, b = auth.Account(s, uuid.uuid4()), auth.Account(s, uuid.uuid4())
    a.dir.mkdir(parents=True)
    b.dir.mkdir(parents=True)
    _after_login(a)  # my_channel is faked: CH
    assert (a.dir / "channel.json").is_file()
    with pytest.raises(auth.YouTubeAuthError, match="hồ sơ khác"):
        _after_login(b)
