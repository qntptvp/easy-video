"""Postgres-backed job queue (decision 0004). Works on Postgres 12+."""

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job

Queue = Literal["cpu", "gpu"]
TERMINAL = ("succeeded", "failed", "cancelled")

# Which queue each job kind runs on.
KIND_QUEUE: dict[str, Queue] = {
    "ingest_asset": "cpu",
    "analyze_asset": "cpu",
    "render": "gpu",
    "transcribe_asset": "gpu",
    "narrate": "gpu",
    "youtube_upload": "cpu",
    "youtube_comments": "cpu",
    "youtube_stats": "cpu",
    "content_plan": "cpu",
    "plan_build": "cpu",
}


class JobStateError(Exception):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def new_job(
    kind: str,
    payload: dict[str, Any],
    *,
    project_id: uuid.UUID | None = None,
    asset_id: str | None = None,
    priority: int = 5,
    max_attempts: int = 2,
) -> Job:
    """Create (not yet added) a queued job. Caller adds it to the session and commits."""
    return Job(
        id=uuid.uuid4(),
        kind=kind,
        queue=KIND_QUEUE[kind],
        status="queued",
        priority=priority,
        project_id=project_id,
        asset_id=asset_id,
        payload=payload,
        progress=0.0,
        attempts=0,
        max_attempts=max_attempts,
        cancel_requested=False,
    )


_CLAIM = text("""
UPDATE jobs SET status = 'running', attempts = attempts + 1, worker_id = :worker,
       started_at = now(), heartbeat_at = now(), updated_at = now(),
       progress = 0, message = NULL
WHERE id = (
    SELECT id FROM jobs
    WHERE queue = :queue AND status = 'queued' AND run_after <= now()
    ORDER BY priority, created_at
    FOR UPDATE SKIP LOCKED
    LIMIT 1
)
RETURNING id
""")


async def claim(session: AsyncSession, queue: Queue, worker_id: str) -> Job | None:
    job_id = (await session.execute(_CLAIM, {"queue": queue, "worker": worker_id})).scalar()
    await session.commit()
    if job_id is None:
        return None
    return await session.get(Job, job_id, populate_existing=True)


_REQUEUE_STALE = text("""
UPDATE jobs SET
    status = CASE WHEN attempts < max_attempts THEN 'queued' ELSE 'failed' END,
    error = 'worker stopped responding (heartbeat lost)',
    finished_at = CASE WHEN attempts < max_attempts THEN NULL ELSE now() END,
    worker_id = NULL, updated_at = now()
WHERE queue = :queue AND status = 'running'
  AND heartbeat_at < now() - make_interval(secs => :stale)
RETURNING id, status
""")


async def requeue_stale(session: AsyncSession, queue: Queue, stale_after_s: float) -> list[Any]:
    rows = (await session.execute(_REQUEUE_STALE, {"queue": queue, "stale": stale_after_s})).all()
    await session.commit()
    return list(rows)


async def heartbeat(session: AsyncSession, job_id: uuid.UUID) -> bool:
    """Touch heartbeat; returns cancel_requested."""
    row = (
        await session.execute(
            text("UPDATE jobs SET heartbeat_at = now() WHERE id = :id RETURNING cancel_requested"),
            {"id": job_id},
        )
    ).scalar()
    await session.commit()
    return bool(row)


async def request_cancel(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise LookupError(str(job_id))
    if job.status in TERMINAL:
        status = job.status
        await session.rollback()
        raise JobStateError(f"job is already {status}")
    if job.status in ("queued", "waiting_quota"):
        job.status = "cancelled"
        job.finished_at = now()
    else:
        job.cancel_requested = True
        job.message = "cancelling…"
    await session.commit()
    await session.refresh(job)
    return job


async def retry(session: AsyncSession, job_id: uuid.UUID) -> Job:
    job = await session.scalar(select(Job).where(Job.id == job_id).with_for_update())
    if job is None:
        raise LookupError(str(job_id))
    if job.status not in ("failed", "cancelled"):
        status = job.status
        await session.rollback()
        raise JobStateError(f"only failed or cancelled jobs can be retried (is {status})")
    job.status = "queued"
    job.attempts = 0
    job.cancel_requested = False
    job.error = None
    job.message = None
    job.progress = 0.0
    job.finished_at = None
    job.run_after = now()
    await session.commit()
    await session.refresh(job)
    return job
