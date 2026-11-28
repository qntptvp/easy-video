"""Comments (Y4): sync from YouTube, the app's own limits on automatic replies, sending.

The rules of WHAT to answer are in docs/youtube-comment-rules.md (sections 1–4, read by the
assistant). This module enforces section 5 whatever the assistant does: the switch, at most
DAILY_CAP automatic replies a day, only comments newer than MAX_AGE_DAYS, one reply per thread,
no links / phone numbers / e-mail addresses, short text. The owner's own replies (sent from the
app after review) only need the owner's click.
"""

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import REPO_ROOT, Settings
from app.models import YouTubeComment, YouTubeUpload
from app.operations.planners import timeline_transcript
from app.services import filler_cut
from app.services import timeline_service as ts
from app.youtube import auth, client

DAILY_CAP = 30
MAX_AGE_DAYS = 14
MAX_REPLY_CHARS = 500
RULES_PATH = REPO_ROOT / "docs" / "youtube-comment-rules.md"
_FORBIDDEN = [
    (re.compile(r"https?://|www\.|\b[\w-]+\.(com|net|org|vn|io|me|ly|gl)\b", re.I), "có link"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "có địa chỉ email"),
    (re.compile(r"(?:\+?\d[\s.-]?){9,}"), "có số điện thoại"),
]


class ReplyRefused(Exception):
    """The app's limits refuse this automatic reply (the reason is for the log and the owner)."""


# ------------------------------------------------------------------ the switch


def _settings_file(s: Settings) -> Any:
    return auth.ydir(s) / "settings.json"


def auto_reply_on(s: Settings) -> bool:
    f = _settings_file(s)
    try:
        return bool(json.loads(f.read_text("utf-8")).get("auto_reply", False))
    except (OSError, ValueError):
        return False


def set_auto_reply(s: Settings, on: bool) -> None:
    f = _settings_file(s)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"auto_reply": on}), "utf-8")


def rules_text() -> str:
    """Sections 1–4 of the rules file (what the assistant must follow)."""
    text = RULES_PATH.read_text("utf-8")
    start = text.find("## 1.")
    end = text.find("## 5.")
    return text[start:end].strip() if start >= 0 else text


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


async def auto_replies_today(session: AsyncSession, now: datetime) -> int:
    q = (
        select(func.count())
        .select_from(YouTubeComment)
        .where(YouTubeComment.replied_by == "agent", YouTubeComment.replied_at >= day_start(now))
    )
    n = await session.scalar(q)
    return int(n or 0)


async def check_auto_reply(
    s: Settings, session: AsyncSession, c: YouTubeComment, now: datetime
) -> None:
    if not auto_reply_on(s):
        raise ReplyRefused("công tắc Tự trả lời đang tắt")
    if c.status not in ("new", "queued") or c.reply_id or c.owner_replied:
        raise ReplyRefused("bình luận này đã được trả lời")
    if now - c.published_at > timedelta(days=MAX_AGE_DAYS):
        raise ReplyRefused(f"bình luận cũ hơn {MAX_AGE_DAYS} ngày")
    if await auto_replies_today(session, now) >= DAILY_CAP:
        raise ReplyRefused(f"đã đủ {DAILY_CAP} câu tự trả lời hôm nay")


async def send(
    s: Settings,
    session: AsyncSession,
    c: YouTubeComment,
    text: str,
    by: str,
    evidence: str | None = None,
) -> YouTubeComment:
    """Post the reply on YouTube and record it. `by` "agent" goes through every limit."""
    now = datetime.now(UTC)
    text = check_text(text)
    if by == "agent":
        await check_auto_reply(s, session, c, now)
    elif c.reply_id:
        raise ReplyRefused("bình luận này đã được trả lời từ app")
    rid = await client.reply_to(s, c.id, text)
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


async def sync(s: Settings, session: AsyncSession, channel_id: str, max_pages: int = 3) -> int:
    """Fetch the newest threads (up to max_pages × 100) into the DB; returns how many are new.
    Threads the owner answered elsewhere (in YouTube Studio) are marked so."""
    new = 0
    token: str | None = None
    seen_videos: set[str] = set()
    for _ in range(max_pages):
        page = await client.comment_threads(s, channel_id, token)
        for item in page.get("items", []):
            d = _parse(item, channel_id)
            if d["author_channel_id"] == channel_id:
                continue  # the owner's own comments
            row = await session.get(YouTubeComment, d["id"])
            if row is None:
                session.add(YouTubeComment(**d, status="new"))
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
        snippets = await client.video_snippets(s, sorted(seen_videos))
        q2 = select(YouTubeComment).where(
            YouTubeComment.video_id.in_(seen_videos), YouTubeComment.video_title.is_(None)
        )
        rows = await session.scalars(q2)
        for r in rows:
            r.video_title = (snippets.get(r.video_id) or {}).get("title")
        await session.commit()
    return new


# ------------------------------------------------------------------ what the video says


async def video_context(s: Settings, session: AsyncSession, video_id: str) -> dict[str, Any]:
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
        sn = (await client.video_snippets(s, [video_id])).get(video_id) or {}
        out |= {"title": sn.get("title"), "description": sn.get("description"),
                "transcript": None}  # fmt: skip
    return out
