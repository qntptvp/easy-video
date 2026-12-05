"""Media files on the owner's disks (decision 0018): browse the allowed folders, import a file.

Read only, inside IMPORT_ROOTS, media files only. Importing copies the file into the library
(a cpu job, then the usual ingest, analysis and transcription); the original is not touched.
"""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.jobs import local_import_job
from app.jobs.queue import new_job
from app.models import Asset
from app.schemas.api import JobOut
from app.services import local_files

router = APIRouter(prefix="/api/local-files", tags=["local-files"])
Session = Annotated[AsyncSession, Depends(get_session)]


class LocalEntryOut(BaseModel):
    name: str
    path: str
    is_dir: bool
    kind: str | None = Field(default=None, description="video / audio / image")
    size_bytes: int | None = None
    modified: datetime | None = None
    asset_id: str | None = Field(default=None, description="already in the library as this")


class LocalDirOut(BaseModel):
    path: str | None = Field(description="null: the list is the allowed folders themselves")
    roots: list[str]
    entries: list[LocalEntryOut]
    truncated: bool


class ImportIn(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class ImportOut(BaseModel):
    asset_id: str | None = Field(default=None, description="set when it is already in the library")
    job: JobOut | None = Field(default=None, description="the copy job otherwise")


@router.get("", response_model=LocalDirOut)
async def browse(
    session: Session, path: Annotated[str | None, Query(max_length=1000)] = None
) -> LocalDirOut:
    """Folders and media files of one folder (newest files first); no path: the allowed roots."""
    s = get_settings()
    try:
        where, entries, truncated = local_files.list_dir(s, path)
    except local_files.LocalFileError as e:
        raise HTTPException(422, str(e)) from e
    rows = await session.scalars(
        select(Asset).where(Asset.source["provider"].astext == "local", Asset.hidden_at.is_(None))
    )
    known = {((a.source or {}).get("path"), (a.source or {}).get("size")): a.id for a in rows}
    out = [LocalEntryOut(name=e.name, path=e.path, is_dir=e.is_dir, kind=e.kind,
                         size_bytes=e.size_bytes, modified=e.modified,
                         asset_id=known.get((e.path, e.size_bytes)) if not e.is_dir else None)
           for e in entries]  # fmt: skip
    roots = [str(r) for r in s.import_root_list]
    return LocalDirOut(path=where, roots=roots, entries=out, truncated=truncated)


@router.post("/import", response_model=ImportOut, status_code=202)
async def import_file(body: ImportIn, session: Session) -> ImportOut:
    """Copy one media file into the library (or give back the asset it already is)."""
    s = get_settings()
    try:
        p = local_files.check(s, body.path, want_dir=False)
    except local_files.LocalFileError as e:
        raise HTTPException(422, str(e)) from e
    same = await local_import_job.find_same(session, local_files.source_record(p))
    if same is not None and same.hidden_at is None:
        return ImportOut(asset_id=same.id)
    job = new_job("import_local", {"path": str(p)}, max_attempts=2)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return ImportOut(job=JobOut.model_validate(job))
