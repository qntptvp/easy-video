"""Job `youtube_comments` (Y4): fetch new comments; with the switch on, the assistant handles
them by docs/youtube-comment-rules.md.

The assistant is the user's Claude Code (app.agent.chat, same lock-down as the chat) with a
fixed instruction. It can only use the app's tools: reply_comment goes through the app's limits
(app.youtube.comments), queue_for_owner leaves a draft for the owner. Out of quota or offline:
the comments simply stay "new" for the next run (CLAUDE.md §4.6).
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError
from app.models import YouTubeComment
from app.youtube import auth, client, comments

INSTRUCTION = """\
Nhiệm vụ: xử lý bình luận YouTube mới của kênh, theo đúng bộ quy tắc dưới đây (chủ kênh đã \
duyệt). Không làm việc gì khác, không sửa timeline.

Cách làm:
1. Gọi list_new_comments.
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
    if not auth.connected(s):
        raise PermanentJobError("chưa kết nối YouTube")
    ch_file = auth.ydir(s) / "channel.json"
    channel = None
    if ch_file.is_file():
        import json

        channel = json.loads(ch_file.read_text("utf-8")).get("id")
    if not channel:
        ch = await client.my_channel(s)
        channel = ch["id"] if ch else None
    if not channel:
        raise PermanentJobError("tài khoản chưa có kênh YouTube")
    await ctx.progress(0.05, "fetching comments")
    async with ctx.sessionmaker() as session:
        new = await comments.sync(s, session, channel)
        cutoff = datetime.now(UTC) - timedelta(days=comments.MAX_AGE_DAYS)
        waiting = list(await session.scalars(select(YouTubeComment.id).where(
            YouTubeComment.status == "new", YouTubeComment.published_at >= cutoff)))  # fmt: skip
    result: dict[str, Any] = {"new": new, "waiting": len(waiting), "assistant": None}
    if not (ctx.payload.get("assistant") and comments.auto_reply_on(s) and waiting):
        return result

    await ctx.progress(0.3, f"assistant handles {len(waiting)} comments")
    from app.agent import chat  # the only place that knows the LLM (CLAUDE.md §4.6)

    message = INSTRUCTION + comments.rules_text()
    api_url = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")
    try:
        run = await asyncio.to_thread(chat.Run, message, None, api_url, "sonnet", "low")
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


async def maybe_schedule(session: Any, s: Any) -> bool:
    """Called by the cpu worker every SCHEDULE_S: with the switch on, queue one run (unless one
    is already waiting or running). Returns True if it queued one."""
    from app.jobs.queue import new_job
    from app.models import Job

    if not (auth.connected(s) and comments.auto_reply_on(s)):
        return False
    active = ("queued", "running")
    q = select(Job.id).where(Job.kind == "youtube_comments", Job.status.in_(active)).limit(1)
    busy = await session.scalar(q)
    if busy is not None:
        return False
    session.add(new_job("youtube_comments", {"assistant": True}, max_attempts=1, priority=8))
    await session.commit()
    return True
