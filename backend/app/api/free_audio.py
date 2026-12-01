"""Free music and sound effects (E5f): search Openverse / Freesound, fetch into the library.

The assistant may fetch on its own (owner's decision 2026-12-01): only CC0 and CC BY files are
ever returned or downloaded, each with its licence kept for the credits."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.jobs.queue import new_job
from app.schemas.api import JobOut
from app.services import free_audio
from app.youtube import free_audio_job  # noqa: F401 (the job kind and its queue)

router = APIRouter(prefix="/api/free-audio", tags=["free-audio"])
Session = Annotated[AsyncSession, Depends(get_session)]


class FreeAudioStatus(BaseModel):
    openverse: bool = True
    freesound: bool = Field(description="FREESOUND_API_KEY is set in .env")


class FreeAudioHit(BaseModel):
    provider: str
    id: str
    title: str
    creator: str
    license: str
    license_version: str
    license_url: str
    page_url: str
    duration_ms: int | None
    preview_url: str | None
    attribution: str
    credit: str


class FetchIn(BaseModel):
    provider: Literal["openverse", "freesound"]
    id: str = Field(pattern=r"^[A-Za-z0-9-]{1,64}$")


@router.get("/status", response_model=FreeAudioStatus)
async def free_audio_status() -> FreeAudioStatus:
    return FreeAudioStatus(freesound=bool(get_settings().freesound_api_key))


@router.get("/search", response_model=list[FreeAudioHit])
async def free_audio_search(
    q: Annotated[str, Query(min_length=1, max_length=200)],
    provider: Literal["openverse", "freesound"] = "openverse",
    kind: Literal["music", "sfx"] = "music",
    max_seconds: Annotated[int | None, Query(ge=1, le=3600)] = None,
) -> list[FreeAudioHit]:
    """Up to 20 files (CC0 / CC BY only). English words find much more."""
    try:
        hits = await free_audio.search(get_settings(), provider, q, kind, max_seconds)
    except free_audio.FreeAudioError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:  # network down, catalogue changed…
        raise HTTPException(502, f"không tìm được trên {provider}: {e}") from e
    return [FreeAudioHit(**h.as_dict(), credit=free_audio.credit_line(h)) for h in hits]


@router.post("/fetch", response_model=JobOut, status_code=202)
async def free_audio_fetch(body: FetchIn, session: Session) -> JobOut:
    """Download one file into the library (a cpu job; its result has the new `asset_id`)."""
    job = new_job("fetch_free_audio", body.model_dump(), max_attempts=2)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return JobOut.model_validate(job)
