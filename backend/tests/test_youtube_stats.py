"""G1: the channel's numbers (Data API + Analytics), stored per profile. No network."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.services import profiles
from app.youtube import auth, client, secure, stats


def test_duration() -> None:
    assert stats.duration_s("PT1M5S") == 65
    assert stats.duration_s("PT2H") == 7200
    assert stats.duration_s("P1DT1S") == 86401
    assert stats.duration_s("") == 0


def _video(vid: str, privacy: str, views: str, dur: str = "PT8M") -> dict[str, Any]:
    return {"id": vid, "snippet": {"title": f"Video {vid}", "publishedAt": "2026-11-20T10:00:00Z"},
            "status": {"privacyStatus": privacy}, "contentDetails": {"duration": dur},
            "statistics": {"viewCount": views, "likeCount": "1", "commentCount": "0"}}  # fmt: skip


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    state: dict[str, Any] = {"videos": [], "reports": [],
                             "channel": {"subscribers": 5, "hidden_subscribers": False,
                                         "views": 8674, "videos": 14}}  # fmt: skip

    async def channel_statistics(a: Any) -> dict[str, Any]:
        return state["channel"]

    async def channel_videos(a: Any, max_videos: int = 500) -> list[dict[str, Any]]:
        return state["videos"]

    async def analytics(a: Any, start: str, end: str, metrics: str, dimensions: str,
                        **kw: Any) -> list[dict[str, Any]]:  # fmt: skip
        state["reports"].append(dimensions)
        if dimensions == "video":
            return [{"video": "v1", "views": 3, "estimatedMinutesWatched": 2.5,
                     "averageViewDuration": 50, "averageViewPercentage": 41.7}]  # fmt: skip
        if dimensions == "day":
            return [{"day": "2026-11-27", "views": 1, "estimatedMinutesWatched": 1.0,
                     "subscribersGained": 1, "subscribersLost": 0},
                    {"day": "2026-11-28", "views": 2, "estimatedMinutesWatched": 1.5,
                     "subscribersGained": 0, "subscribersLost": 0}]  # fmt: skip
        return [{"insightTrafficSourceType": "YT_SEARCH", "views": 3,
                 "estimatedMinutesWatched": 2.5}]  # fmt: skip

    monkeypatch.setattr(client, "channel_videos", channel_videos)
    monkeypatch.setattr(client, "analytics", analytics)
    monkeypatch.setattr(client, "channel_statistics", channel_statistics)
    return state


async def _connect(scope: str) -> None:
    async with get_sessionmaker()() as session:
        p = await profiles.default_profile(session, get_settings())
    a = auth.Account(get_settings(), p.id)
    secure.write_secret(
        auth.token_path(a), json.dumps({"refresh_token": "x", "scope": scope}).encode()
    )


@pytest.mark.db
async def test_stats_job_stores_numbers_per_profile(
    http: httpx.AsyncClient, fake: dict[str, Any]
) -> None:
    assert (await http.post("/api/youtube/stats/sync")).status_code == 422  # not connected
    await _connect(auth.SCOPE_YOUTUBE)  # an old token: no analytics scope
    st = (await http.get("/api/youtube/status")).json()
    assert st["connected"] and st["analytics"] is False

    fake["videos"] = [_video("v1", "public", "4"), _video("v2", "private", "0", "PT40S")]
    r = await http.post("/api/youtube/stats/sync")
    assert r.status_code == 202
    await run_worker("cpu", once=True)
    job = (await http.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["status"] == "succeeded" and job["result"]["private"] == 1
    assert not fake["reports"]  # no scope: Analytics is not asked
    out = (await http.get("/api/youtube/stats")).json()
    assert out["analytics_ok"] is False and "Kết nối lại" in out["error"]
    assert {v["id"]: v["privacy"] for v in out["videos"]} == {"v1": "public", "v2": "private"}

    await _connect(auth.SCOPE)  # connected again with the analytics scope
    assert (await http.get("/api/youtube/status")).json()["analytics"] is True
    fake["videos"] = [_video("v1", "public", "5")]  # v2 deleted on YouTube
    await http.post("/api/youtube/stats/sync")
    await run_worker("cpu", once=True)
    out = (await http.get("/api/youtube/stats")).json()
    assert out["analytics_ok"] and out["error"] is None
    assert out["totals"]["views"] == 3 and out["totals"]["subs_gained"] == 1
    assert out["traffic"][0]["source"] == "YT_SEARCH"
    (v1,) = out["videos"]
    assert v1["views"] == 5 and v1["analytics"]["avg_view_pct"] == 41.7
    assert out["channel"]["subscribers"] == 5  # current, like Studio (Analytics lags)
    assert out["login_expired_at"] is None

    other = (await http.post("/api/profiles", json={"name": "Kênh 2"})).json()["id"]
    assert (await http.get("/api/youtube/stats", params={"profile_id": other})).json()[
        "videos"] == []  # fmt: skip

    # the daily schedule: fresh numbers → nothing; the other profile is not connected
    async with get_sessionmaker()() as session:
        assert await stats.maybe_schedule(session, get_settings()) == 0


@pytest.mark.db
async def test_an_expired_login_stops_the_jobs_and_says_so(
    http: httpx.AsyncClient, fake: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _connect(auth.SCOPE)
    async with get_sessionmaker()() as session:
        p = await profiles.default_profile(session, get_settings())
    a = auth.Account(get_settings(), p.id)
    auth.save_client(get_settings(), json.dumps({"installed": {
        "client_id": "c", "client_secret": "s", "project_id": "x"}}).encode())  # fmt: skip
    auth._access.pop(p.id, None)
    monkeypatch.setattr(auth.httpx, "post", lambda *a, **k: httpx.Response(
        400, json={"error": "invalid_grant"}))  # fmt: skip
    with pytest.raises(auth.YouTubeAuthError, match="hết hạn"):
        auth.access_token(a)
    assert not auth.connected(a) and auth.expired_at(a) is not None

    # the schedulers wait instead of failing every few hours; the API says why
    async with get_sessionmaker()() as session:
        assert await stats.maybe_schedule(session, get_settings()) == 0
    r = await http.post("/api/youtube/stats/sync")
    assert r.status_code == 422 and "hết hạn" in r.json()["detail"]
    alerts = (await http.get("/api/youtube/alerts")).json()
    assert [x["profile_id"] for x in alerts] == [str(p.id)]
    assert (await http.get("/api/youtube/stats")).json()["login_expired_at"]
    assert (await http.get("/api/youtube/status")).json()["expired_at"]

    # a new login clears it
    auth._store_refresh_token(a, {"refresh_token": "new", "scope": auth.SCOPE})
    assert auth.connected(a) and auth.expired_at(a) is None
    assert (await http.get("/api/youtube/alerts")).json() == []
