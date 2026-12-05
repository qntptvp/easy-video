import asyncio
import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.actor import Actor
from app.config import get_settings
from app.db import get_session, get_sessionmaker
from app.jobs import queue as q
from app.jobs.handlers import from_data
from app.models import Job, Project
from app.schemas.api import JobOut
from app.services import renders

router = APIRouter(prefix="/api/jobs", tags=["jobs"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.get("", response_model=list[JobOut])
async def list_jobs(
    session: Session,
    project_id: uuid.UUID | None = None,
    kind: str | None = None,
    asset_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[Job]:
    stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
    if project_id is not None:
        stmt = stmt.where(Job.project_id == project_id)
    if kind is not None:
        stmt = stmt.where(Job.kind == kind)
    if asset_id is not None:
        stmt = stmt.where(Job.asset_id == asset_id)
    return list(await session.scalars(stmt))


@router.get(
    "/events",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def job_events(request: Request) -> StreamingResponse:
    """Server-Sent Events: one `job` event (JSON JobOut) whenever any job changes."""

    async def stream() -> AsyncIterator[str]:
        sent: dict[uuid.UUID, tuple[str, float, str | None, object]] = {}
        sm = get_sessionmaker()
        idle = 0.0
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            async with sm() as session:
                rows = await session.scalars(
                    select(Job).where(
                        or_(
                            Job.status.in_(("queued", "running")),
                            Job.updated_at > q.now() - timedelta(seconds=30),
                        )
                    )
                )
                for job in rows:
                    key = (job.status, job.progress, job.message, job.updated_at)
                    if sent.get(job.id) != key:
                        sent[job.id] = key
                        data = JobOut.model_validate(job).model_dump_json()
                        yield f"event: job\ndata: {data}\n\n"
                        idle = 0.0
            await asyncio.sleep(0.5)
            idle += 0.5
            if idle >= 15:
                idle = 0.0
                yield ": keep-alive\n\n"

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, session: Session) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return job


@router.post("/{job_id}/cancel", response_model=JobOut)
async def cancel_job(job_id: uuid.UUID, session: Session) -> Job:
    try:
        return await q.request_cancel(session, job_id)
    except LookupError:
        raise HTTPException(404, "job not found") from None
    except q.JobStateError as e:
        raise HTTPException(409, str(e)) from None


@router.post("/{job_id}/retry", response_model=JobOut)
async def retry_job(job_id: uuid.UUID, session: Session) -> Job:
    try:
        return await q.retry(session, job_id)
    except LookupError:
        raise HTTPException(404, "job not found") from None
    except q.JobStateError as e:
        raise HTTPException(409, str(e)) from None


@router.get(
    "/{job_id}/output", response_class=FileResponse, responses={200: {"content": {"video/mp4": {}}}}
)
async def job_output(job_id: uuid.UUID, session: Session) -> FileResponse:
    """Download the MP4 produced by a succeeded render job."""
    job = await session.get(Job, job_id)
    if job is None or job.kind != "render" or job.status != "succeeded" or not job.result:
        raise HTTPException(404, "no render output for this job")
    if job.result.get("file_deleted"):
        raise HTTPException(404, "render file deleted: render this version again")
    path = from_data(get_settings(), job.result["output_path"])
    if not path.is_file():
        raise HTTPException(404, "render file missing")
    name = "render"
    if job.project_id and (p := await session.get(Project, job.project_id)):
        name = "".join(ch if ch.isalnum() or ch in " -_" else "_" for ch in p.name).strip() or name
    filename = f"{name}-v{job.result.get('version', '')}.mp4"
    return FileResponse(path, media_type="video/mp4", filename=filename)


@router.delete("/{job_id}/output", response_model=JobOut, responses={409: {}})
async def delete_output(job_id: uuid.UUID, session: Session, actor: Actor) -> Job:
    """Delete the MP4 of a finished render (not undoable; the timeline version stays, so it can
    be rendered again). Refused while a YouTube draft of it is not uploaded yet."""
    if actor == "agent":
        raise HTTPException(403, "chỉ chủ kênh mới xoá được file")
    job = await session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    try:
        await renders.delete_output(session, get_settings(), job)
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except renders.RenderInUse as e:
        raise HTTPException(409, f"Chưa xoá được: {e}.") from None
    await session.refresh(job)
    return job
