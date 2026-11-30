"""Rendered MP4s on disk: how much room they take, deleting one, cleaning up the safe ones.

Deleting a render only removes its file: the timeline version stays, so it can be rendered
again. A render whose YouTube draft is not uploaded yet is never deleted (the upload sends that
file), nor one a planned Short is waiting on (docs/decisions/0017-render-cleanup.md).
"""

import uuid
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.jobs.handlers import from_data
from app.models import Job, PlanItem, YouTubeUpload

PENDING_UPLOAD = ("draft", "queued", "uploading", "failed")


class RenderInUse(Exception):
    """The file is still needed (Vietnamese reason for the owner)."""


def output_path(s: Settings, job: Job) -> Path | None:
    if job.kind != "render" or job.status != "succeeded" or not job.result:
        return None
    rel = job.result.get("output_path")
    return from_data(s, rel) if rel else None


async def in_use(session: AsyncSession, job_id: uuid.UUID) -> str | None:
    """Why this render's file must stay, or None when it can go."""
    ups = list(await session.scalars(select(YouTubeUpload).where(
        YouTubeUpload.render_job_id == job_id)))  # fmt: skip
    for u in ups:
        if u.status == "draft":
            title = (u.draft or {}).get("title") or "không tên"
            return (f'bản nháp đăng YouTube "{title}" vẫn dùng file này: đăng nó, hoặc xoá bản '
                    "nháp đó (chỉ xoá trong app) rồi xoá file")  # fmt: skip
        if u.status in PENDING_UPLOAD:
            return "bản render đang dùng cho một bản đăng YouTube chưa đăng xong"
    waiting = await session.scalars(select(PlanItem).where(PlanItem.status == "rendering"))
    if any((i.result or {}).get("render_job_id") == str(job_id) for i in waiting):
        return "một Short trong kế hoạch đang chờ bản render này"
    return None


def _mark_deleted(job: Job) -> None:
    job.result = {**(job.result or {}), "file_deleted": True}  # new dict: JSON column changes


async def delete_output(session: AsyncSession, s: Settings, job: Job) -> int:
    """Delete one render's file; returns the bytes freed. Raises RenderInUse."""
    path = output_path(s, job)
    if path is None:
        raise LookupError("no render output for this job")
    if why := await in_use(session, job.id):
        raise RenderInUse(why)
    size = path.stat().st_size if path.is_file() else 0
    path.unlink(missing_ok=True)
    _remove_empty_dir(s, path.parent)
    _mark_deleted(job)
    await session.commit()
    return size


def _remove_empty_dir(s: Settings, d: Path) -> None:
    if d != s.renders_dir and d.is_dir() and not any(d.iterdir()):
        d.rmdir()


@dataclass
class Group:
    files: int = 0
    bytes: int = 0
    paths: list[Path] = field(default_factory=list)

    def add(self, p: Path, size: int) -> None:
        self.files += 1
        self.bytes += size
        self.paths.append(p)


@dataclass
class Scan:
    total: Group = field(default_factory=Group)
    uploaded: Group = field(default_factory=Group)  # every upload of it is on YouTube
    orphan: Group = field(default_factory=Group)  # no finished render owns it (leftovers)
    uploaded_jobs: list[Job] = field(default_factory=list)


async def scan(session: AsyncSession, s: Settings) -> Scan:
    out = Scan()
    if not s.renders_dir.is_dir():
        return out
    files = [p for p in s.renders_dir.rglob("*.mp4") if p.is_file()]
    ids: dict[Path, uuid.UUID | None] = {}
    for p in files:
        try:
            ids[p] = uuid.UUID(p.name.split(".")[0])
        except ValueError:
            ids[p] = None
    known = [i for i in ids.values() if i is not None]
    jobs = {j.id: j for j in await session.scalars(select(Job).where(Job.id.in_(known)))}
    ups: dict[uuid.UUID, list[str]] = {}
    for u in await session.scalars(select(YouTubeUpload).where(
            YouTubeUpload.render_job_id.in_(known))):  # fmt: skip
        ups.setdefault(u.render_job_id, []).append(u.status)
    for p in files:
        size = p.stat().st_size
        out.total.add(p, size)
        jid = ids[p]
        job = jobs.get(jid) if jid else None
        if job is None:
            out.orphan.add(p, size)
            continue
        if job.status in ("queued", "running"):
            continue  # being written
        owner = output_path(s, job)
        if owner is None or owner.resolve() != p.resolve():
            out.orphan.add(p, size)
            continue
        st = ups.get(job.id)
        if st and all(x == "uploaded" for x in st) and await in_use(session, job.id) is None:
            out.uploaded.add(p, size)
            out.uploaded_jobs.append(job)
    return out


async def cleanup(session: AsyncSession, s: Settings) -> tuple[int, int]:
    """Delete renders already on YouTube and leftover files. Returns (files, bytes)."""
    found = await scan(session, s)
    n = b = 0
    for g in (found.uploaded, found.orphan):
        for p in g.paths:
            size = p.stat().st_size if p.is_file() else 0
            p.unlink(missing_ok=True)
            _remove_empty_dir(s, p.parent)
            n, b = n + 1, b + size
    for job in found.uploaded_jobs:
        _mark_deleted(job)
    await session.commit()
    return n, b


async def mark_missing(session: AsyncSession, s: Settings) -> int:
    """Flag finished renders whose file is gone (e.g. after `cli clean --renders`)."""
    n = 0
    for job in await session.scalars(select(Job).where(Job.kind == "render",
                                                       Job.status == "succeeded")):  # fmt: skip
        path = output_path(s, job)
        if path is not None and not path.is_file() and not (job.result or {}).get("file_deleted"):
            _mark_deleted(job)
            n += 1
    await session.commit()
    return n
