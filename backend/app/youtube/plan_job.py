"""Jobs of the content plan (G2/G3).

`content_plan`: the assistant (the user's Claude Code, locked down like the chat) reads the
library, the channel numbers and the comments, and writes proposals with propose_* tools. It
cannot approve, build or publish anything. Out of quota or offline: the job fails with the
reason and the owner can run it again (CLAUDE.md §4.6).
`plan_build`: an approved Short, built by the app (app.services.plan); the assistant only
proofreads its captions (text of each caption, checked by app.services.proofread). Out of
quota or offline: the Short is built anyway with a note "phụ đề chưa soát".
"""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import REPO_ROOT, Settings
from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError
from app.models import ChannelProfile, Job, PlanItem
from app.services import plan, profiles, proofread
from app.youtube import auth

STRATEGY = REPO_ROOT / "docs" / "channel-growth.md"

INSTRUCTION = """\
Nhiệm vụ: lên kế hoạch nội dung cho tuần bắt đầu {week_start} của hồ sơ kênh {profile_id}, \
theo đúng chiến lược ở cuối (chủ kênh đã duyệt). Bạn CHỈ đề xuất; chủ kênh duyệt từng dòng, app \
tự dựng Short đã duyệt, chủ kênh tự bấm Đăng. Không sửa timeline, không làm việc gì khác.

Thông tin app tính sẵn (JSON): {facts}

Cách làm:
1. Gọi get_plan(profile_id, week_start) để biết tuần này đã có gì (không đề xuất trùng).
2. Gọi get_channel_stats(profile_id): video nào đang tốt, nguồn người xem, video Riêng tư.
3. Gọi recent_comments(profile_id): câu hỏi lặp lại của người xem.
4. Gọi search_library(profile_id) (và với query khi cần) rồi get_file_transcript(asset_id, …) \
để đọc lời thoại của file có thể làm Short.
5. Đề xuất Short bằng propose_short, mỗi khung giờ trống ở trên tối đa một Short (tổng 3–4 \
Short/tuần): đoạn 20–30 giây (tối đa 40) tự đứng được; giây đầu phải là thành phẩm, cảnh đẹp \
nhất hoặc vấn đề của người xem, không phải câu dẫn hay thao tác chậm (chiến lược §4 Short); \
không cắt giữa câu (start_ms/end_ms theo mốc lời thoại). Tiêu đề gợi tò mò, không nói hết \
đáp án. Mỗi file nguồn tối đa 3 Short, không trùng đoạn. \
evidence = mốc và câu thoại làm căn cứ. Viết tiêu đề, mô tả theo hồ sơ kênh và chiến lược §4.
6. Đề xuất 1–2 video dài tiếp theo bằng propose_next_video (lý do: bình luận nào, video nào \
đang tốt, mảng nào chưa có; liệt kê cảnh cần quay).
7. Nếu có video đã đăng cần sửa (theo chiến lược §6): propose_improvement. Short đã đăng có \
avg_view_pct dưới 60: nói rõ trong lý do của Short mới là đã sửa gì so với Short đó.
8. Không có file nào hợp để làm Short thì nói rõ, đừng đề xuất cho đủ số.
9. Cuối cùng trả lời một dòng: đã đề xuất mấy Short, mấy video.

Chiến lược kênh:

"""


async def run_plan(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    async with ctx.sessionmaker() as session:
        raw = ctx.payload.get("profile_id")
        profile = await profiles.get(session, s, uuid.UUID(raw) if raw else None)
        wk = ctx.payload.get("week_start")
        week = datetime.fromisoformat(wk).date() if wk else plan.target_week(datetime.now(UTC))
        facts = await plan.profile_prompt_week(session, profile, week)
    import json

    from app.agent import chat  # the only place that knows the LLM (CLAUDE.md §4.6)

    message = INSTRUCTION.format(
        week_start=week.isoformat(), profile_id=profile.id,
        facts=json.dumps(facts, ensure_ascii=False),
    ) + STRATEGY.read_text("utf-8")  # fmt: skip
    api_url = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")
    await ctx.progress(0.1, "assistant is planning")
    try:
        run = await asyncio.to_thread(
            chat.Run, message, None, api_url, "sonnet", "medium",
            profiles.prompt(profile), str(profile.id),
        )  # fmt: skip
    except chat.ChatUnavailable as e:
        raise PermanentJobError(f"không chạy được trợ lý: {e}") from e

    def drain() -> dict[str, Any]:
        last: dict[str, Any] = {}
        for ev in run.events():
            if ev["type"] in ("done", "error"):
                last = ev
        return last

    try:
        last = await asyncio.wait_for(asyncio.to_thread(drain), timeout=25 * 60)
    except TimeoutError:
        run.stop()
        last = {"type": "error", "message": "quá 25 phút"}
    if last.get("type") == "error":
        raise PermanentJobError(str(last.get("message") or "trợ lý lỗi"))
    async with ctx.sessionmaker() as session:
        n = len(list(await session.scalars(select(PlanItem.id).where(
            PlanItem.profile_id == profile.id, PlanItem.week_start == week,
            PlanItem.created_by == "agent"))))  # fmt: skip
    return {"week_start": week.isoformat(), "proposals": n, "assistant": last.get("result")}


PROOFREAD_TIMEOUT_S = 10 * 60


async def proofread_captions(profile: ChannelProfile, project_id: str) -> dict[str, Any]:
    """The assistant proofreads the Short's captions; the app keeps only plain fixes.
    Returns {"total", "changed", "refused", "error"?} and never raises for the assistant."""
    version, caps = await plan.captions_of(project_id)
    out: dict[str, Any] = {"total": len(caps), "changed": 0, "refused": []}
    if not caps:
        return out
    from app.agent import chat  # the only place that knows the LLM (CLAUDE.md §4.6)

    text, _ = profiles.glossary_text(profile)
    api_url = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")

    run = None

    def drain() -> dict[str, Any]:
        assert run is not None
        last: dict[str, Any] = {}
        for ev in run.events():
            if ev["type"] in ("done", "error"):
                last = ev
        return last

    try:
        run = await asyncio.to_thread(
            chat.Run, proofread.message(caps, text), None, api_url, "sonnet", "low",
            profiles.prompt(profile), str(profile.id),
        )  # fmt: skip
        try:
            last = await asyncio.wait_for(asyncio.to_thread(drain), timeout=PROOFREAD_TIMEOUT_S)
        finally:
            run.stop()
        if last.get("type") != "done":
            raise ValueError(str(last.get("message") or "trợ lý lỗi"))
        ops, out["refused"] = proofread.to_ops(caps, proofread.parse_reply(last.get("result")))
    except (chat.ChatUnavailable, ValueError, TimeoutError) as e:
        out["error"] = str(e) or "quá thời gian"
        return out
    if ops:
        try:
            await plan.apply_ops(project_id, version, ops)
        except plan.PlanError as e:
            out["error"] = str(e)
            return out
    out["changed"] = len(ops)
    return out


def proofread_note(r: dict[str, Any]) -> str:
    if r.get("error"):
        return f"phụ đề chưa soát ({r['error'][:200]})"
    note = f"trợ lý đã sửa {r['changed']}/{r['total']} câu phụ đề"
    if r["refused"]:
        note += f", bỏ {len(r['refused'])} chỗ sửa quá tay"
    return note


async def run_build(ctx: JobContext) -> dict[str, Any]:
    async with ctx.sessionmaker() as session:
        item = await session.get(PlanItem, uuid.UUID(ctx.payload["item_id"]))
        if item is None:
            raise PermanentJobError("plan item is gone")
        await ctx.progress(0.1, "building the Short")
        try:
            res = await plan.build_short(session, item)
            profile = await profiles.get(session, ctx.settings, item.profile_id)
            sid = res["short_project_id"]
            await ctx.progress(0.4, "assistant proofreads the captions")
            pr = await proofread_captions(profile, sid)
            if pr["total"]:
                res["proofread"] = pr
                res["notes"].append(proofread_note(pr))
            res["render_job_id"] = await plan.render_short(sid)
        except plan.PlanError as e:
            item.status, item.error = "failed", str(e)
            await session.commit()
            raise PermanentJobError(str(e)) from e
        # a rebuild makes a new Short project: the old line's draft is not reused
        old = {k: v for k, v in (item.result or {}).items() if k != "upload_id"}
        item.result = {**old, **res}
        item.status, item.error = "rendering", None
        await session.commit()
        return res


HANDLERS["content_plan"] = Handler(run_plan)
HANDLERS["plan_build"] = Handler(run_build)

SCHEDULE_S = 3600  # how often the cpu worker checks whether a weekly plan is due
ADVANCE_S = 30  # how often built lines are moved forward (render done → draft)
PLAN_DAY, PLAN_HOUR = 6, 20  # Sunday from 20:00 local time (proposal §6.3)


async def maybe_schedule(session: AsyncSession, s: Settings, now: datetime | None = None) -> int:
    """Sunday evening: one planning job per connected profile with planner_weekly on, for the
    week that follows (once per week)."""
    from app.jobs.queue import new_job

    local = (now or datetime.now(UTC)).astimezone()
    if local.weekday() != PLAN_DAY or local.hour < PLAN_HOUR:
        return 0
    week = plan.week_start(local.date()) + timedelta(days=7)
    queued = 0
    for prof in await session.scalars(select(ChannelProfile).where(ChannelProfile.planner_weekly)):
        if not auth.connected(auth.Account(s, prof.id)):
            continue
        done = await session.scalar(select(Job.id).where(
            Job.kind == "content_plan", Job.payload["profile_id"].astext == str(prof.id),
            Job.payload["week_start"].astext == week.isoformat()).limit(1))  # fmt: skip
        if done is not None:
            continue
        payload = {"profile_id": str(prof.id), "week_start": week.isoformat()}
        session.add(new_job("content_plan", payload, max_attempts=1))
        queued += 1
    if queued:
        await session.commit()
    return queued
