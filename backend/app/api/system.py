"""Status of the services on this machine and their logs (the "Hệ thống" panel)."""

import asyncio
import os
import shutil
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import chat
from app.config import get_settings
from app.db import get_session
from app.models import Job
from app.schemas.api import ClaudeStatus, GPUStatus, LogOut, SystemOut, WorkerStatus
from app.services import system

router = APIRouter(prefix="/api/system", tags=["system"])
Session = Annotated[AsyncSession, Depends(get_session)]
LogName = Literal["api", "worker-cpu", "worker-gpu", "frontend"]


@router.get("", response_model=SystemOut)
async def status(session: Session) -> SystemOut:
    s = get_settings()
    queued = {"cpu": 0, "gpu": 0}
    try:
        await session.execute(text("SELECT 1"))
        rows = await session.execute(
            select(Job.queue, func.count()).where(Job.status == "queued").group_by(Job.queue)
        )
        queued.update({q: int(n) for q, n in rows.all()})
        db_ok = True
    except Exception:  # the panel must still answer when the DB is down
        db_ok = False
    g = system.gpu()
    d = s.data_dir if s.data_dir.exists() else s.data_dir.anchor or "."
    return SystemOut(
        api_pid=os.getpid(),
        db_ok=db_ok,
        workers=[WorkerStatus.model_validate(w) for w in system.workers(s)],
        queued=queued,
        gpu=GPUStatus.model_validate(g) if g else None,
        tts_installed=s.tts_installed,
        claude=ClaudeStatus.model_validate(await asyncio.to_thread(chat.auth_status)),
        disk_free_gb=round(shutil.disk_usage(d).free / 2**30, 1),
        logs=[n for n in system.LOG_NAMES if (system.logs_dir(s) / f"{n}.log").is_file()],
    )


@router.get("/logs/{name}", response_model=LogOut)
async def log_tail(name: LogName, lines: Annotated[int, Query(ge=10, le=2000)] = 300) -> LogOut:
    """The end of one service's log (written when scripts\start.ps1 runs it hidden)."""
    path = system.logs_dir(get_settings()) / f"{name}.log"
    if not path.is_file():
        raise HTTPException(404, "no log yet: start the app with scripts\start.ps1")
    return LogOut(name=name, path=str(path), lines=system.tail(path, lines))
