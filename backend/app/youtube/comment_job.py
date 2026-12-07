"""Job `youtube_comments` (Y4): fetch new comments; with the switch on, the assistant handles
them by the comment rules of the channel's profile (one job per profile, P5).

The assistant is the user's Claude Code (app.agent.chat, same lock-down as the chat) with a
fixed instruction. It can only use the app's tools: reply_comment goes through the app's limits
(app.youtube.comments), queue_for_owner leaves a draft for the owner. Out of quota or offline:
the comments simply stay "new" for the next run (CLAUDE.md §4.6).
"""

import asyncio
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError
from app.models import YouTubeComment
from app.services import profiles
from app.youtube import auth, client, comments

INSTRUCTION = """\
Nhiệm vụ: xử lý bình luận YouTube mới của kênh, theo đúng bộ quy tắc dưới đây (chủ kênh đã \
duyệt). Không làm việc gì khác, không sửa timeline.

Cách làm:
1. Gọi list_new_comments(profile_id="{profile_id}") (chỉ bình luận của kênh này).
2. Với từng bình luận: gọi get_video_context(video_id) (mỗi video một lần) để biết video nói gì.
3. Nếu bình luận thuộc mục "Được TỰ trả lời" VÀ có căn cứ rõ trong video (lời thoại có mốc \
thời gian, mô tả, hoặc chỉ là lời khen/cảm ơn): gọi reply_comment(comment_id, text, evidence). \
evidence = mốc và câu trong video làm căn cứ (với lời cảm ơn: "cảm ơn").
4. Mọi trường hợp khác, hoặc khi không chắc: gọi queue_for_owner(comment_id, draft, reason): \
draft là câu trả lời gợi ý cho chủ kênh (có thể để trống), reason nói ngắn vì sao để chủ kênh.
5. Nếu reply_comment bị từ chối (app có giới hạn riêng): không thử lại, bình luận đã tự sang \
hàng chờ.
6. Cuối cùng trả lời một dòng: đã tự trả lời mấy câu, để chủ kênh mấy câu.

Bộ quy tắc:

"""


async def run_comments(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    async with ctx.sessionmaker() as session:
        raw = ctx.payload.get("profile_id")
        profile = await profiles.get(session, s, uuid.UUID(raw) if raw else None)
    acct = auth.Account(s, profile.id)
    if not auth.connected(acct):
        raise PermanentJobError(f'hồ sơ "{profile.name}": {auth.not_connected_reason(acct)}')
    ch_file = acct.dir / "channel.json"
    channel = None
    if ch_file.is_file():
        channel = json.loads(ch_file.read_text("utf-8")).get("id")
    if not channel:
        ch = await client.my_channel(acct)
        channel = ch["id"] if ch else None
    if not channel:
        raise PermanentJobError("tài khoản chưa có kênh YouTube")
    await ctx.progress(0.05, "fetching comments")
    async with ctx.sessionmaker() as session:
        new = await comments.sync(acct, session, channel)
        cutoff = datetime.now(UTC) - timedelta(days=comments.MAX_AGE_DAYS)
        waiting = list(await session.scalars(select(YouTubeComment.id).where(
            YouTubeComment.profile_id == profile.id, YouTubeComment.status == "new",
            YouTubeComment.published_at >= cutoff)))  # fmt: skip
    result: dict[str, Any] = {"new": new, "waiting": len(waiting), "assistant": None,
                              "profile_id": str(profile.id)}  # fmt: skip
    if not (ctx.payload.get("assistant") and profile.auto_reply and waiting):
        return result

    await ctx.progress(0.3, f"assistant handles {len(waiting)} comments")
    from app.agent import chat  # the only place that knows the LLM (CLAUDE.md §4.6)

    message = INSTRUCTION.replace("{profile_id}", str(profile.id)) + comments.rules_text(profile)
    api_url = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")
    try:
        run = await asyncio.to_thread(
            chat.Run, message, None, api_url, "sonnet", "low",
            profiles.prompt(profile), str(profile.id),
        )  # fmt: skip
    except chat.ChatUnavailable as e:
        result["assistant"] = f"không chạy được trợ lý: {e}"
        return result

    def drain() -> dict[str, Any]:
        last: dict[str, Any] = {}
        for ev in run.events():
            if ev["type"] in ("done", "error"):
                last = ev
        return last

    try:
        last = await asyncio.wait_for(asyncio.to_thread(drain), timeout=15 * 60)
    except TimeoutError:
        run.stop()
        last = {"type": "error", "message": "quá 15 phút"}
    result["assistant"] = last.get("result") or last.get("message")
    return result


HANDLERS["youtube_comments"] = Handler(run_comments)


SCHEDULE_S = 30 * 60


async def maybe_schedule(session: Any, s: Any) -> int:
    """Called by the cpu worker every SCHEDULE_S: for each profile with the switch on and a
    connected channel, queue one run (unless one is already waiting or running for it).
    Returns how many it queued."""
    from app.jobs.queue import new_job
    from app.models import ChannelProfile, Job

    queued = 0
    for prof in await session.scalars(select(ChannelProfile).where(ChannelProfile.auto_reply)):
        if not auth.connected(auth.Account(s, prof.id)):
            continue
        q = (
            select(Job.id)
            .where(
                Job.kind == "youtube_comments",
                Job.status.in_(("queued", "running")),
                Job.payload["profile_id"].astext == str(prof.id),
            )
            .limit(1)
        )
        if await session.scalar(q) is not None:
            continue
        payload = {"assistant": True, "profile_id": str(prof.id)}
        session.add(new_job("youtube_comments", payload, max_attempts=1, priority=8))
        queued += 1
    if queued:
        await session.commit()
    return queued
