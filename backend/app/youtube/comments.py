"""Comments (Y4): sync from YouTube, the app's own limits on automatic replies, sending.

The rules of WHAT to answer belong to the channel profile (its comment rules, by default
sections 1–4 of docs/youtube-comment-rules.md), and so does the switch (P5: one channel per
profile). This module enforces section 5 whatever the assistant does: the switch, at most
DAILY_CAP automatic replies a day per channel, only comments newer than MAX_AGE_DAYS, one reply
per thread, no links / phone numbers / e-mail addresses, short text. The owner's own replies
(sent from the app after review) only need the owner's click.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models import ChannelProfile, YouTubeComment, YouTubeUpload
from app.operations.planners import timeline_transcript
from app.services import filler_cut, profiles
from app.services import timeline_service as ts
from app.youtube import auth, client

DAILY_CAP = 30
MAX_AGE_DAYS = 14
MAX_REPLY_CHARS = 500
_FORBIDDEN = [
    (re.compile(r"https?://|www\.|\b[\w-]+\.(com|net|org|vn|io|me|ly|gl)\b", re.I), "có link"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "có địa chỉ email"),
    (re.compile(r"(?:\+?\d[\s.-]?){9,}"), "có số điện thoại"),
]


class ReplyRefused(Exception):
    """The app's limits refuse this automatic reply (the reason is for the log and the owner)."""


# ------------------------------------------------------------------ the profile


async def profile_of(session: AsyncSession, s: Settings, c: YouTubeComment) -> ChannelProfile:
    """The profile (channel) a comment belongs to."""
    return await profiles.get(session, s, c.profile_id)


def rules_text(p: ChannelProfile) -> str:
    """What the assistant must follow when answering this channel's comments."""
    return profiles.comment_rules(p)


# ------------------------------------------------------------------ limits


def check_text(text: str) -> str:
    t = " ".join(text.split()) if "\n" not in text else text.strip()
    if not t:
        raise ReplyRefused("câu trả lời trống")
    if len(t) > MAX_REPLY_CHARS:
        raise ReplyRefused(f"dài quá {MAX_REPLY_CHARS} ký tự")
    for rx, why in _FORBIDDEN:
        if rx.search(t):
            raise ReplyRefused(why)
    return t


def day_start(now: datetime) -> datetime:
    local = now.astimezone()
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


async def auto_replies_today(
    session: AsyncSession, now: datetime, profile_id: uuid.UUID | None = None
) -> int:
    """Automatic replies sent today (for one profile: the cap is per channel)."""
    q = (
        select(func.count())
        .select_from(YouTubeComment)
        .where(YouTubeComment.replied_by == "agent", YouTubeComment.replied_at >= day_start(now))
    )
    if profile_id is not None:
        q = q.where(YouTubeComment.profile_id == profile_id)
    n = await session.scalar(q)
    return int(n or 0)


async def check_auto_reply(
    p: ChannelProfile, session: AsyncSession, c: YouTubeComment, now: datetime
) -> None:
    if not p.auto_reply:
        raise ReplyRefused("công tắc Tự trả lời đang tắt")
    if c.status not in ("new", "queued") or c.reply_id or c.owner_replied:
        raise ReplyRefused("bình luận này đã được trả lời")
    if now - c.published_at > timedelta(days=MAX_AGE_DAYS):
        raise ReplyRefused(f"bình luận cũ hơn {MAX_AGE_DAYS} ngày")
    if await auto_replies_today(session, now, p.id) >= DAILY_CAP:
        raise ReplyRefused(f"đã đủ {DAILY_CAP} câu tự trả lời hôm nay")


async def send(
    s: Settings,
    session: AsyncSession,
    c: YouTubeComment,
    text: str,
    by: str,
    evidence: str | None = None,
) -> YouTubeComment:
    """Post the reply on YouTube (the comment's channel) and record it. `by` "agent" goes
    through every limit."""
    now = datetime.now(UTC)
    text = check_text(text)
    p = await profile_of(session, s, c)
    if by == "agent":
        await check_auto_reply(p, session, c, now)
    elif c.reply_id:
        raise ReplyRefused("bình luận này đã được trả lời từ app")
    rid = await client.reply_to(auth.Account(s, p.id), c.id, text)
    c.reply_id, c.reply_text, c.replied_by, c.replied_at = rid, text, by, now
    c.status = "auto_replied" if by == "agent" else "replied"
    if evidence:
        c.evidence = evidence
    await session.commit()
    return c


# ------------------------------------------------------------------ sync


def _parse(item: dict[str, Any], channel_id: str) -> dict[str, Any]:
    top = item["snippet"]["topLevelComment"]["snippet"]
    replies = (item.get("replies") or {}).get("comments", [])
    owner = any(r["snippet"].get("authorChannelId", {}).get("value") == channel_id
                for r in replies)  # fmt: skip
    return {
        "id": item["id"],
        "video_id": item["snippet"].get("videoId") or top.get("videoId", ""),
        "author": top.get("authorDisplayName", "")[:200],
        "author_channel_id": (top.get("authorChannelId") or {}).get("value"),
        "text": top.get("textOriginal") or top.get("textDisplay", ""),
        "published_at": datetime.fromisoformat(top["publishedAt"].replace("Z", "+00:00")),
        "owner_replied": owner,
    }


async def sync(a: auth.Account, session: AsyncSession, channel_id: str, max_pages: int = 3) -> int:
    """Fetch the newest threads (up to max_pages × 100) into the DB; returns how many are new.
    Threads the owner answered elsewhere (in YouTube Studio) are marked so."""
    new = 0
    token: str | None = None
    seen_videos: set[str] = set()
    for _ in range(max_pages):
        page = await client.comment_threads(a, channel_id, token)
        for item in page.get("items", []):
            d = _parse(item, channel_id)
            if d["author_channel_id"] == channel_id:
                continue  # the owner's own comments
            row = await session.get(YouTubeComment, d["id"])
            if row is None:
                session.add(YouTubeComment(**d, status="new", profile_id=a.profile_id))
                new += 1
                seen_videos.add(d["video_id"])
            elif d["owner_replied"] and not row.owner_replied:
                row.owner_replied = True
                if row.status in ("new", "queued"):
                    row.status = "replied"
        token = page.get("nextPageToken")
        if not token:
            break
    await session.commit()
    if seen_videos:
        snippets = await client.video_snippets(a, sorted(seen_videos))
        q2 = select(YouTubeComment).where(
            YouTubeComment.video_id.in_(seen_videos), YouTubeComment.video_title.is_(None)
        )
        rows = await session.scalars(q2)
        for r in rows:
            r.video_title = (snippets.get(r.video_id) or {}).get("title")
        await session.commit()
    return new


# ------------------------------------------------------------------ what the video says


async def video_context(a: auth.Account, session: AsyncSession, video_id: str) -> dict[str, Any]:
    """Title, description and (for videos made in the app) the spoken lines with times: the
    only ground an automatic answer may stand on (rules §2)."""
    up = await session.scalar(select(YouTubeUpload).where(YouTubeUpload.video_id == video_id))
    out: dict[str, Any] = {"video_id": video_id, "from_app": up is not None}
    if up is not None:
        d = up.approved or up.draft
        out |= {"title": d.get("title"), "description": d.get("description")}
        tl = await ts.get_version(session, up.project_id, up.version)
        if tl is not None:
            ids = [c.asset_id for c in tl.main.clips if tl.assets[c.asset_id].has_audio]
            try:
                found = await filler_cut.transcripts_for(session, ids)
            except filler_cut.TranscriptMissing as e:
                found = await filler_cut.transcripts_for(
                    session, [a for a in ids if a not in e.asset_ids]
                )
            lines = timeline_transcript(tl, found)
            out["transcript"] = [f"{ln.start_ms // 60000:02d}:{ln.start_ms // 1000 % 60:02d} "
                                 f"{ln.text}" for ln in lines][:600]  # fmt: skip
            out["captions"] = [c.text for c in tl.captions.items][:600]
    else:
        sn = (await client.video_snippets(a, [video_id])).get(video_id) or {}
        out |= {"title": sn.get("title"), "description": sn.get("description"),
                "transcript": None}  # fmt: skip
    return out
