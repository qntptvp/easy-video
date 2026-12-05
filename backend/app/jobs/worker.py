"""Worker process.  Usage:  uv run python -m app.jobs.worker --queue cpu|gpu

The gpu worker holds a Postgres advisory lock for its lifetime, so only one gpu
job can ever run at a time even if the worker is started twice.
"""

import argparse
import asyncio
import contextlib
import logging
import os
import socket
import time
import traceback
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.analysis.transcribe import TranscriptionCancelled
from app.config import Settings, get_settings
from app.db import get_engine, get_sessionmaker
from app.jobs import local_import_job as _local_import  # noqa: F401 (registers its job kind)
from app.jobs import queue as q
from app.jobs.handlers import HANDLERS, JobContext, PermanentJobError
from app.media.ffmpeg import FFmpegCancelled
from app.media.tts import TTSCancelled
from app.models import Job
from app.services import plan as _plan_service
from app.services import system
from app.youtube import comment_job as _youtube_comments
from app.youtube import free_audio_job as _free_audio  # noqa: F401 (registers its job kind)
from app.youtube import plan_job as _plan
from app.youtube import stats as _youtube_stats
from app.youtube import upload as _youtube_upload  # noqa: F401 (registers its job kind)

logger = logging.getLogger("worker")

GPU_LOCK_KEY = 0x45565F475055  # "EV_GPU"


class JobCancelled(Exception):
    pass


async def _update_job(
    sm: async_sessionmaker[AsyncSession], job_id: uuid.UUID, **fields: Any
) -> None:
    async with sm() as session:
        job = await session.get(Job, job_id)
        if job is None:
            return
        for k, v in fields.items():
            setattr(job, k, v)
        await session.commit()


async def run_job(job: Job, settings: Settings, sm: async_sessionmaker[AsyncSession]) -> None:
    job_id = job.id
    handler = HANDLERS.get(job.kind)
    cancel_flag = False

    async def is_cancelled() -> bool:
        nonlocal cancel_flag
        async with sm() as session:
            cancel_flag = await q.heartbeat(session, job_id)
        return cancel_flag

    last_written = -1.0

    async def progress(p: float, message: str | None) -> None:
        nonlocal last_written
        p = max(0.0, min(1.0, p))
        if p - last_written < 0.01 and p < 1.0:
            return
        last_written = p
        fields: dict[str, Any] = {"progress": p, "heartbeat_at": q.now()}
        if message is not None:
            fields["message"] = message
        await _update_job(sm, job_id, **fields)

    ctx = JobContext(
        job_id=job_id,
        kind=job.kind,
        payload=dict(job.payload),
        attempt=job.attempts,
        settings=settings,
        sessionmaker=sm,
        progress=progress,
        is_cancelled=is_cancelled,
    )

    async def heartbeat_loop() -> None:
        while True:
            await asyncio.sleep(settings.job_heartbeat_s)
            with contextlib.suppress(Exception):
                await is_cancelled()

    hb = asyncio.create_task(heartbeat_loop())
    logger.info("job %s (%s) attempt %d started", job_id, job.kind, job.attempts)
    try:
        if handler is None:
            raise PermanentJobError(f"unknown job kind {job.kind!r}")
        result = await handler.run(ctx)
        if cancel_flag:
            raise JobCancelled()
        await _update_job(
            sm,
            job_id,
            status="succeeded",
            result=result,
            progress=1.0,
            message="done",
            error=None,
            finished_at=q.now(),
        )
        logger.info("job %s succeeded", job_id)
    except (FFmpegCancelled, JobCancelled, TranscriptionCancelled, TTSCancelled):
        await _update_job(sm, job_id, status="cancelled", message="cancelled", finished_at=q.now())
        logger.info("job %s cancelled", job_id)
    except Exception as e:
        err = "".join(traceback.format_exception_only(e)).strip()
        logger.exception("job %s failed", job_id)
        final = isinstance(e, PermanentJobError) or job.attempts >= job.max_attempts
        if final:
            await _update_job(
                sm, job_id, status="failed", error=err, message="failed", finished_at=q.now()
            )
            if handler and handler.on_final_failure:
                with contextlib.suppress(Exception):
                    await handler.on_final_failure(ctx, err)
        else:
            backoff = timedelta(seconds=30 * job.attempts)
            await _update_job(
                sm,
                job_id,
                status="queued",
                error=err,
                message=f"retrying (attempt {job.attempts} failed)",
                run_after=q.now() + backoff,
                worker_id=None,
            )
    finally:
        hb.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await hb


async def run_worker(queue: q.Queue, *, once: bool = False) -> None:
    settings = get_settings()
    sm = get_sessionmaker()
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{queue}"
    lock_conn = None
    if queue == "gpu":
        lock_conn = await get_engine().connect()
        got = (
            await lock_conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": GPU_LOCK_KEY})
        ).scalar()
        if not got:
            await lock_conn.close()
            raise SystemExit("another gpu worker is already running — only one is allowed")
    logger.info("worker %s started (data dir %s)", worker_id, settings.data_dir)
    current: dict[str, Any] | None = None  # the job being run, for the heartbeat

    async def heartbeat() -> None:
        while True:
            with contextlib.suppress(OSError):
                system.write_heartbeat(settings, queue, current)
            await asyncio.sleep(system.HEARTBEAT_S)

    beat = None if once else asyncio.create_task(heartbeat())
    next_comments = 0.0  # cpu worker: when to check the "Tự trả lời" schedule (Y4)
    next_stats = 0.0  # cpu worker: when to check whether the channel numbers are due (G1)
    next_plan = 0.0  # cpu worker: weekly plan due? (G2)
    next_advance = 0.0  # cpu worker: move built plan lines forward (G3)
    try:
        while True:
            if queue == "cpu" and not once and time.monotonic() >= next_comments:
                next_comments = time.monotonic() + _youtube_comments.SCHEDULE_S
                with contextlib.suppress(Exception):  # never let the schedule stop the worker
                    async with sm() as session:
                        await _youtube_comments.maybe_schedule(session, settings)
            if queue == "cpu" and not once and time.monotonic() >= next_stats:
                next_stats = time.monotonic() + _youtube_stats.SCHEDULE_S
                with contextlib.suppress(Exception):
                    async with sm() as session:
                        await _youtube_stats.maybe_schedule(session, settings)
            if queue == "cpu" and not once and time.monotonic() >= next_plan:
                next_plan = time.monotonic() + _plan.SCHEDULE_S
                with contextlib.suppress(Exception):
                    async with sm() as session:
                        await _plan.maybe_schedule(session, settings)
            if queue == "cpu" and time.monotonic() >= next_advance:
                next_advance = time.monotonic() + _plan.ADVANCE_S
                try:
                    async with sm() as session:
                        await _plan_service.advance(session)
                except Exception:  # never let it stop the worker
                    logger.exception("advancing the content plan failed")
            async with sm() as session:
                for row in await q.requeue_stale(session, queue, settings.job_stale_after_s):
                    logger.warning("job %s lost its worker → %s", row[0], row[1])
                job = await q.claim(session, queue, worker_id)
            if job is not None:
                current = {"id": str(job.id), "kind": job.kind}
                if not once:
                    system.write_heartbeat(settings, queue, current)
                try:
                    await run_job(job, settings, sm)
                finally:
                    current = None
                if once:
                    return
                continue
            if once:
                return
            await asyncio.sleep(settings.worker_poll_interval_s)
    finally:
        if beat is not None:
            beat.cancel()
            with contextlib.suppress(OSError):
                (system.run_dir(settings) / f"worker-{queue}.json").unlink(missing_ok=True)
        if lock_conn is not None:
            # close() only returns the connection to the pool; the lock lives on the session.
            with contextlib.suppress(Exception):
                await lock_conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": GPU_LOCK_KEY})
            await lock_conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="easy-video job worker")
    parser.add_argument("--queue", choices=["cpu", "gpu"], required=True)
    parser.add_argument("--once", action="store_true", help="process at most one job, then exit")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # Note (Windows): asyncio subprocesses need the Proactor event loop, which is the default.
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(run_worker(args.queue, once=args.once))


if __name__ == "__main__":
    main()
