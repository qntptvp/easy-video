"""Job `youtube_stats` (G1): the numbers of one profile's channel, without any LLM.

YouTube Data API (fresh): every video with its privacy, duration, views, likes, comments.
YouTube Analytics API (about two days behind, needs the yt-analytics.readonly scope): the last
28 days per video (views, watch time, average view duration and percentage, subscribers) and for
the channel (views per day, traffic sources). Thumbnail impressions and click-through rate are
not in the API: those stay in YouTube Studio.
"""

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError
from app.models import ChannelProfile, Job, YouTubeChannelStats, YouTubeVideo
from app.services import profiles
from app.youtube import auth, client

PERIOD_DAYS = 28
REFRESH_AFTER = timedelta(hours=20)  # once a day is plenty (Analytics is two days behind)
SCHEDULE_S = 6 * 3600  # how often the cpu worker checks whether a refresh is due

EMPTY = {"views": 0, "minutes": 0, "avg_view_s": 0, "avg_view_pct": 0, "period_days": PERIOD_DAYS}
_DUR = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?")


def duration_s(iso: str) -> int:
    """ISO 8601 duration of the Data API ("PT1M5S") in seconds."""
    m = _DUR.fullmatch(iso or "")
    if not m:
        return 0
    d, h, mi, se = (int(x) if x else 0 for x in m.groups())
    return ((d * 24 + h) * 60 + mi) * 60 + se


def _dt(v: str | None) -> datetime | None:
    return datetime.fromisoformat(v.replace("Z", "+00:00")) if v else None


def _num(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


async def refresh(s: Settings, session: AsyncSession, profile: ChannelProfile) -> dict[str, Any]:
    """Fetch and store the numbers of the profile's channel; returns a short summary."""
    acct = auth.Account(s, profile.id)
    if not auth.connected(acct):
        raise PermanentJobError(f'hồ sơ "{profile.name}": {auth.not_connected_reason(acct)}')
    try:
        videos = await client.channel_videos(acct)
    except auth.YouTubeAuthError as e:  # refused just now: nothing to retry until a login
        raise PermanentJobError(str(e)) from e
    totals = await client.channel_statistics(acct)

    per_video: dict[str, dict[str, Any]] = {}
    days: list[dict[str, Any]] = []
    traffic: list[dict[str, Any]] = []
    error = None
    ok = auth.has_scope(acct, auth.SCOPE_ANALYTICS)
    if ok:
        end = date.today()
        start = (end - timedelta(days=PERIOD_DAYS - 1)).isoformat()
        try:
            for r in await client.analytics(
                acct, start, end.isoformat(),
                "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,"
                "likes,comments,shares,subscribersGained",
                "video", sort="-views", max_results=200,
            ):  # fmt: skip
                per_video[str(r["video"])] = {
                    "views": int(_num(r.get("views"))),
                    "minutes": round(_num(r.get("estimatedMinutesWatched")), 1),
                    "avg_view_s": int(_num(r.get("averageViewDuration"))),
                    "avg_view_pct": round(_num(r.get("averageViewPercentage")), 1),
                    "likes": int(_num(r.get("likes"))),
                    "comments": int(_num(r.get("comments"))),
                    "shares": int(_num(r.get("shares"))),
                    "subs_gained": int(_num(r.get("subscribersGained"))),
                    "period_days": PERIOD_DAYS,
                }
            days = [
                {"day": str(r["day"]), "views": int(_num(r.get("views"))),
                 "minutes": round(_num(r.get("estimatedMinutesWatched")), 1),
                 "subs_gained": int(_num(r.get("subscribersGained"))),
                 "subs_lost": int(_num(r.get("subscribersLost")))}
                for r in await client.analytics(
                    acct, start, end.isoformat(),
                    "views,estimatedMinutesWatched,subscribersGained,subscribersLost", "day",
                    sort="day",
                )
            ]  # fmt: skip
            traffic = [
                {"source": str(r["insightTrafficSourceType"]), "views": int(_num(r.get("views"))),
                 "minutes": round(_num(r.get("estimatedMinutesWatched")), 1)}
                for r in await client.analytics(
                    acct, start, end.isoformat(), "views,estimatedMinutesWatched",
                    "insightTrafficSourceType", sort="-views",
                )
            ]  # fmt: skip
        except client.YouTubeApiError as e:
            ok, error = False, f"không đọc được YouTube Analytics: {e}"
    else:
        error = "chưa có quyền đọc số liệu: bấm Kết nối lại ở trang YouTube"

    now = datetime.now(UTC)
    seen = set()
    for v in videos:
        vid = v["id"]
        seen.add(vid)
        sn, st, stat = v.get("snippet", {}), v.get("status", {}), v.get("statistics", {})
        row = await session.get(YouTubeVideo, vid)
        if row is None:
            row = YouTubeVideo(id=vid, profile_id=profile.id)
            session.add(row)
        row.profile_id = profile.id
        row.title = str(sn.get("title", ""))
        row.published_at = _dt(sn.get("publishedAt"))
        row.privacy = str(st.get("privacyStatus", "private"))
        row.publish_at = _dt(st.get("publishAt"))
        row.duration_s = duration_s(v.get("contentDetails", {}).get("duration", ""))
        row.views = int(_num(stat.get("viewCount")))
        row.likes = int(_num(stat.get("likeCount")))
        row.comments = int(_num(stat.get("commentCount")))
        if ok:  # keep the last numbers when Analytics failed this time
            row.analytics = per_video.get(vid) or dict(EMPTY)
        row.fetched_at = now
    # videos deleted on YouTube
    gone = delete(YouTubeVideo).where(
        YouTubeVideo.profile_id == profile.id, YouTubeVideo.id.not_in(seen or {""})
    )
    await session.execute(gone)
    ch = await session.get(YouTubeChannelStats, profile.id)
    if ch is None:
        ch = YouTubeChannelStats(profile_id=profile.id, days=[], traffic=[])
        session.add(ch)
    if ok:
        ch.days, ch.traffic = days, traffic
    if totals is not None:
        ch.channel = totals
    ch.analytics_ok, ch.error, ch.fetched_at = ok, error, now
    await session.commit()
    private = sum(1 for v in videos if v.get("status", {}).get("privacyStatus") == "private")
    return {"videos": len(videos), "private": private, "analytics": ok, "error": error}


async def run_stats(ctx: JobContext) -> dict[str, Any]:
    async with ctx.sessionmaker() as session:
        raw = ctx.payload.get("profile_id")
        profile = await profiles.get(session, ctx.settings, uuid.UUID(raw) if raw else None)
        await ctx.progress(0.1, "reading the channel")
        return await refresh(ctx.settings, session, profile)


HANDLERS["youtube_stats"] = Handler(run_stats)


async def maybe_schedule(session: AsyncSession, s: Settings) -> int:
    """Called by the cpu worker every SCHEDULE_S: queue a refresh for every connected profile
    whose numbers are older than REFRESH_AFTER (one waiting job per profile at most)."""
    from app.jobs.queue import new_job

    queued = 0
    now = datetime.now(UTC)
    for prof in await session.scalars(select(ChannelProfile)):
        if not auth.connected(auth.Account(s, prof.id)):
            continue
        ch = await session.get(YouTubeChannelStats, prof.id)
        if ch is not None and now - ch.fetched_at < REFRESH_AFTER:
            continue
        busy = await session.scalar(select(Job.id).where(
            Job.kind == "youtube_stats", Job.status.in_(("queued", "running")),
            Job.payload["profile_id"].astext == str(prof.id)).limit(1))  # fmt: skip
        if busy is not None:
            continue
        session.add(new_job("youtube_stats", {"profile_id": str(prof.id)}, max_attempts=2,
                            priority=9))  # fmt: skip
        queued += 1
    if queued:
        await session.commit()
    return queued
