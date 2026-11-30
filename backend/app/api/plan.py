"""The weekly content plan (G2/G3): lines proposed by the assistant, approved by the owner,
built by the app, published by the owner's click (level B, docs/content-planner-proposal.md)."""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.actor import Actor
from app.api.youtube import approve_and_queue, require_user_click
from app.config import get_settings
from app.db import get_session
from app.jobs.queue import new_job
from app.models import Asset, ChannelProfile, Job, PlanItem, Project, YouTubeUpload
from app.schemas.api import (
    JobOut,
    PlanItemIn,
    PlanItemOut,
    PlanItemUpdate,
    PlanPublishIn,
    PlanWeekOut,
    UploadDraft,
    upload_problems,
)
from app.services import plan, profiles

router = APIRouter(prefix="/api/plan", tags=["plan"])
Session = Annotated[AsyncSession, Depends(get_session)]
ProfileQ = Annotated[uuid.UUID | None, Query(description="channel profile (default if empty)")]
WeekQ = Annotated[date | None, Query(description="any day of the week; default: the week to plan")]


async def _profile(session: AsyncSession, profile_id: uuid.UUID | None) -> ChannelProfile:
    if profile_id is not None and await session.get(ChannelProfile, profile_id) is None:
        raise HTTPException(404, "profile not found")
    return await profiles.get(session, get_settings(), profile_id)


def _week(d: date | None) -> date:
    return plan.week_start(d) if d else plan.target_week(datetime.now(UTC))


def _owner_only(actor: str, what: str) -> None:
    if actor == "agent":
        raise HTTPException(403, f"chỉ chủ kênh mới {what} (trợ lý chỉ đề xuất)")


async def _out(session: AsyncSession, i: PlanItem) -> PlanItemOut:
    o = PlanItemOut.model_validate(i)
    if i.asset_id:
        a = await session.get(Asset, i.asset_id)
        o.source_name = a.original_name if a else None
    elif i.project_id:
        p = await session.get(Project, i.project_id)
        o.source_name = p.name if p else None
    if uid := (i.result or {}).get("upload_id"):
        up = await session.get(YouTubeUpload, uuid.UUID(uid))
        if up is not None:
            o.upload_status = up.status
            o.upload_problems = upload_problems(
                UploadDraft.model_validate(up.draft), datetime.now(UTC)
            )
    return o


async def _item(session: AsyncSession, item_id: uuid.UUID) -> PlanItem:
    i = await session.get(PlanItem, item_id)
    if i is None:
        raise HTTPException(404, "plan item not found")
    return i


def _queue_build(session: AsyncSession, i: PlanItem) -> None:
    i.status, i.error = "building", None
    session.add(new_job("plan_build", {"item_id": str(i.id)}, max_attempts=1))


@router.get("", response_model=PlanWeekOut)
async def get_week(
    session: Session, profile_id: ProfileQ = None, week: WeekQ = None
) -> PlanWeekOut:
    prof = await _profile(session, profile_id)
    w = _week(week)
    items = await session.scalars(
        select(PlanItem)
        .where(PlanItem.profile_id == prof.id, PlanItem.week_start == w)
        .order_by(PlanItem.kind, PlanItem.publish_at.nulls_last(), PlanItem.created_at)
    )
    job = await session.scalar(
        select(Job)
        .where(Job.kind == "content_plan", Job.payload["profile_id"].astext == str(prof.id),
               Job.payload["week_start"].astext == w.isoformat())
        .order_by(Job.created_at.desc())
        .limit(1)
    )  # fmt: skip
    meta = await plan.profile_prompt_week(session, prof, w)
    return PlanWeekOut(
        profile_id=prof.id,
        week_start=w,
        free_short_slots=meta["free_short_slots"],
        long_video_slot=meta["long_video_slot"],
        planner_weekly=prof.planner_weekly,
        job=JobOut.model_validate(job) if job else None,
        items=[await _out(session, i) for i in items],
    )


@router.post("/items", response_model=PlanItemOut, status_code=201)
async def add_item(body: PlanItemIn, session: Session, actor: Actor) -> PlanItemOut:
    """The assistant proposes; a line the owner adds is approved (and a Short is built) at once."""
    prof = await _profile(session, body.profile_id)
    if body.kind == "improve" and not body.video_id:
        raise HTTPException(422, "improve cần video_id")
    if body.publish_at is not None and body.publish_at <= datetime.now(UTC):
        raise HTTPException(422, "giờ đăng phải ở tương lai")
    i = PlanItem(
        id=uuid.uuid4(), profile_id=prof.id, week_start=_week(body.week_start), kind=body.kind,
        status="proposed" if actor == "agent" else "approved", title=body.title,
        reason=body.reason, evidence=body.evidence, asset_id=body.asset_id,
        project_id=body.project_id, start_ms=body.start_ms, end_ms=body.end_ms,
        video_id=body.video_id, draft=body.draft.model_dump() if body.draft else None,
        publish_at=body.publish_at, result={}, created_by=actor,
    )  # fmt: skip
    if i.kind == "short":
        try:
            await plan.check_short(session, i)
        except plan.PlanError as e:
            raise HTTPException(422, str(e)) from e
    session.add(i)
    if i.kind == "short" and i.status == "approved":
        _queue_build(session, i)
    await session.commit()
    return await _out(session, i)


@router.patch("/items/{item_id}", response_model=PlanItemOut)
async def update_item(
    item_id: uuid.UUID, body: PlanItemUpdate, session: Session, actor: Actor
) -> PlanItemOut:
    """Edit a line not built yet; the owner approves (→ the app builds a Short) or rejects."""
    i = await _item(session, item_id)
    data = body.model_dump(exclude_unset=True)
    if actor == "agent" and (i.status != "proposed" or "status" in data or "reviewed" in data):
        raise HTTPException(403, "trợ lý chỉ sửa được đề xuất chưa duyệt")
    if "reviewed" in data:
        i.reviewed = bool(body.reviewed)
    editing = {k for k in data if k not in ("status", "reviewed")}
    if editing and i.status not in ("proposed", "approved", "rejected", "failed"):
        raise HTTPException(409, "đã dựng rồi: sửa trong project Short hoặc bản nháp đăng")
    for k in ("title", "start_ms", "end_ms"):
        if k in data:
            setattr(i, k, data[k])
    if body.draft is not None:
        i.draft = body.draft.model_dump()
    if body.clear_publish_at:
        i.publish_at = None
    elif body.publish_at is not None:
        if body.publish_at <= datetime.now(UTC):
            raise HTTPException(422, "giờ đăng phải ở tương lai")
        i.publish_at = body.publish_at
    if i.kind == "short" and editing & {"start_ms", "end_ms"}:
        try:
            await plan.check_short(session, i)
        except plan.PlanError as e:
            raise HTTPException(422, str(e)) from e
    if body.status is not None and body.status != i.status:
        if i.status not in ("proposed", "approved", "rejected", "failed"):
            raise HTTPException(409, "dòng này đang dựng hoặc đã dựng")
        i.status = body.status
        if body.status == "approved" and i.kind == "short":
            _queue_build(session, i)
    await session.commit()
    await session.refresh(i)
    return await _out(session, i)


@router.delete("/items/{item_id}", status_code=204)
async def delete_item(item_id: uuid.UUID, session: Session, actor: Actor) -> None:
    _owner_only(actor, "xoá dòng kế hoạch")
    i = await _item(session, item_id)
    if i.status in ("building", "rendering", "built", "published"):
        raise HTTPException(409, "đã dựng: bỏ bản nháp đăng hoặc project Short thay vì xoá dòng")
    await session.delete(i)
    await session.commit()


@router.post("/approve", response_model=list[PlanItemOut])
async def approve_week(
    session: Session, actor: Actor, profile_id: ProfileQ = None, week: WeekQ = None
) -> list[PlanItemOut]:
    """ "Duyệt cả tuần": every proposed line of the week (Shorts start building)."""
    _owner_only(actor, "duyệt kế hoạch")
    prof = await _profile(session, profile_id)
    rows = list(await session.scalars(select(PlanItem).where(
        PlanItem.profile_id == prof.id, PlanItem.week_start == _week(week),
        PlanItem.status == "proposed")))  # fmt: skip
    for i in rows:
        i.status = "approved"
        if i.kind == "short":
            _queue_build(session, i)
    await session.commit()
    return [await _out(session, i) for i in rows]


@router.post("/items/{item_id}/build", response_model=PlanItemOut, status_code=202)
async def rebuild(item_id: uuid.UUID, session: Session, actor: Actor) -> PlanItemOut:
    """Build an approved (or failed) Short again."""
    _owner_only(actor, "cho dựng lại")
    i = await _item(session, item_id)
    if i.kind != "short" or i.status not in ("approved", "failed"):
        raise HTTPException(409, "chỉ dựng lại được Short đã duyệt hoặc bị lỗi")
    _queue_build(session, i)
    await session.commit()
    return await _out(session, i)


@router.post("/items/{item_id}/rerender", response_model=PlanItemOut, status_code=202)
async def rerender(item_id: uuid.UUID, session: Session, actor: Actor) -> PlanItemOut:
    """Render the Short again after the owner edited it (captions, cuts…): the newest version
    of the Short project, attached to the same upload draft once done. Watch it again."""
    _owner_only(actor, "cho render lại")
    i = await _item(session, item_id)
    res = dict(i.result or {})
    sid = res.get("short_project_id")
    if i.kind != "short" or i.status not in ("built", "failed") or not sid:
        raise HTTPException(409, "chỉ render lại được Short đã dựng")
    if uid := res.get("upload_id"):
        up = await session.get(YouTubeUpload, uuid.UUID(uid))
        if up is not None and up.status != "draft":
            raise HTTPException(409, "bản nháp đăng của Short này đã gửi đi: không đổi file nữa")
    project = await session.get(Project, uuid.UUID(sid))
    if project is None:
        raise HTTPException(409, "project Short đã bị xoá: bấm Dựng lại")
    job = new_job("render", {"project_id": sid, "version": project.head_version},
                  project_id=project.id, max_attempts=1)  # fmt: skip
    session.add(job)
    await session.flush()
    res["render_job_id"] = str(job.id)
    i.result, i.status, i.error, i.reviewed = res, "rendering", None, False
    await session.commit()
    return await _out(session, i)


@router.post("/run", response_model=JobOut, status_code=202)
async def run_planner(
    session: Session, actor: Actor, profile_id: ProfileQ = None, week: WeekQ = None
) -> Job:
    """ "Lên kế hoạch tuần": the assistant looks at the library, the numbers and the comments."""
    _owner_only(actor, "chạy lên kế hoạch")
    prof = await _profile(session, profile_id)
    payload = {"profile_id": str(prof.id), "week_start": _week(week).isoformat()}
    job = new_job("content_plan", payload, max_attempts=1)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


@router.post("/publish", response_model=list[PlanItemOut], status_code=202)
async def publish_reviewed(
    body: PlanPublishIn,
    request: Request,
    session: Session,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> list[PlanItemOut]:
    """ "Đăng các Short đã xem": the owner's click, from the app's own page only. Each line must
    be built and marked as watched; its draft goes through the same checks as one Đăng."""
    require_user_click(request, x_easyvideo)
    out = []
    for item_id in body.item_ids:
        i = await _item(session, item_id)
        if i.status != "built" or not i.reviewed:
            raise HTTPException(409, f'"{i.title}": chưa dựng xong hoặc chưa đánh dấu đã xem')
        up = await session.get(YouTubeUpload, uuid.UUID(i.result["upload_id"]))
        if up is None or up.status not in ("draft", "failed"):
            raise HTTPException(409, f'"{i.title}": bản nháp đăng không còn hoặc đã gửi')
        await approve_and_queue(session, up)
        out.append(i)
    await session.commit()
    return [await _out(session, i) for i in out]


@router.get("/library")
async def library(
    session: Session, profile_id: ProfileQ = None, q: str | None = None
) -> list[dict[str, Any]]:
    """Video files of the library for planning: length, transcript lines (first ones, or those
    matching `q`), Shorts planned from each."""
    prof = await _profile(session, profile_id)
    return await plan.library(session, prof.id, q)
