import os
import re
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.probe import ProbeResult
from app.config import get_settings
from app.db import get_session
from app.jobs.handlers import from_data, rel_to_data
from app.jobs.queue import new_job
from app.models import Asset, AssetAnalysis, Job
from app.operations import random_id
from app.schemas.analysis import SceneAnalysis, SpeechAnalysis
from app.schemas.api import AssetAnalysisOut, AssetOut, JobOut

router = APIRouter(prefix="/api/assets", tags=["assets"])
Session = Annotated[AsyncSession, Depends(get_session)]

_EXT = re.compile(r"^\.[a-z0-9]{1,10}$")


def asset_out(a: Asset) -> AssetOut:
    ref = ProbeResult.model_validate(a.probe).ref if a.probe else None
    return AssetOut(
        id=a.id,
        original_name=a.original_name,
        size_bytes=a.size_bytes,
        status=a.status,
        error=a.error,
        ref=ref,
        has_proxy=a.proxy_path is not None,
        created_at=a.created_at,
    )


@router.get("", response_model=list[AssetOut])
async def list_assets(session: Session) -> list[AssetOut]:
    rows = await session.scalars(select(Asset).order_by(Asset.created_at.desc()))
    return [asset_out(a) for a in rows]


@router.post(
    "",
    response_model=AssetOut,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            },
        }
    },
)
async def upload_asset(
    request: Request,
    session: Session,
    filename: Annotated[str, Query(min_length=1, max_length=500)],
) -> AssetOut:
    """Upload a media file as the raw request body (streamed straight to data/originals).

    Then a cpu job probes it and creates the preview proxy.
    """
    s = get_settings()
    ext = os.path.splitext(filename)[1].lower()
    if not _EXT.match(ext):
        ext = ".bin"
    asset_id = random_id("ast")
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    dest = s.originals_dir / f"{asset_id}{ext}"
    part = dest.with_name(dest.name + ".part")
    size = 0
    try:
        with part.open("wb") as f:
            async for chunk in request.stream():
                f.write(chunk)
                size += len(chunk)
        if size == 0:
            raise HTTPException(400, "empty upload")
        os.replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise

    asset = Asset(
        id=asset_id,
        original_name=os.path.basename(filename),
        status="pending",
        original_path=rel_to_data(s, dest),
        size_bytes=size,
    )
    session.add(asset)
    await session.flush()
    session.add(new_job("ingest_asset", {"asset_id": asset_id}, asset_id=asset_id))
    await session.commit()
    await session.refresh(asset)
    return asset_out(asset)


@router.get("/{asset_id}", response_model=AssetOut)
async def get_asset(asset_id: str, session: Session) -> AssetOut:
    a = await session.get(Asset, asset_id)
    if a is None:
        raise HTTPException(404, "asset not found")
    return asset_out(a)


@router.get(
    "/{asset_id}/proxy",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}}}},
)
async def get_proxy(asset_id: str, session: Session) -> FileResponse:
    """Preview proxy (supports HTTP Range, so the browser can seek)."""
    a = await session.get(Asset, asset_id)
    if a is None or a.proxy_path is None:
        raise HTTPException(404, "proxy not available")
    path = from_data(get_settings(), a.proxy_path)
    if not path.is_file():
        raise HTTPException(404, "proxy file missing")
    return FileResponse(path, media_type="video/mp4")


@router.get("/{asset_id}/analysis", response_model=AssetAnalysisOut)
async def get_analysis(asset_id: str, session: Session) -> AssetAnalysisOut:
    if await session.get(Asset, asset_id) is None:
        raise HTTPException(404, "asset not found")
    speech = await session.get(AssetAnalysis, (asset_id, "speech"))
    scenes = await session.get(AssetAnalysis, (asset_id, "scenes"))
    return AssetAnalysisOut(
        speech=SpeechAnalysis.model_validate(speech.data) if speech else None,
        scenes=SceneAnalysis.model_validate(scenes.data) if scenes else None,
    )


@router.post("/{asset_id}/analyze", response_model=JobOut, status_code=202)
async def analyze_asset(asset_id: str, session: Session) -> Job:
    """(Re-)run local analysis: speech/silence (Silero VAD) and scene changes."""
    a = await session.get(Asset, asset_id)
    if a is None:
        raise HTTPException(404, "asset not found")
    if a.status != "ready":
        raise HTTPException(409, "asset is not ready yet")
    job = new_job("analyze_asset", {"asset_id": asset_id}, asset_id=asset_id)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job
