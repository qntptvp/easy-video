import os
import re
import shutil
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import select, type_coerce
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.probe import ProbeResult
from app.config import get_settings
from app.db import get_session
from app.jobs.handlers import from_data, rel_to_data
from app.jobs.queue import new_job
from app.models import Asset, AssetAnalysis, Job, Project, TimelineVersion
from app.operations import random_id
from app.schemas.analysis import (
    SceneAnalysis,
    SpeechAnalysis,
    ThumbnailSheet,
    TranscriptAnalysis,
    TranscriptParams,
)
from app.schemas.api import (
    AssetAnalysisOut,
    AssetOut,
    AssetUsageOut,
    AssetUsageProject,
    JobOut,
    TranscribeIn,
    TranscriptOut,
)

router = APIRouter(prefix="/api/assets", tags=["assets"])
Session = Annotated[AsyncSession, Depends(get_session)]

_EXT = re.compile(r"^\.[a-z0-9]{1,10}$")


def asset_out(a: Asset, kinds: set[str] | None = None) -> AssetOut:
    """`kinds`: analysis kinds stored for this asset."""
    kinds = kinds or set()
    ref = ProbeResult.model_validate(a.probe).ref if a.probe else None
    return AssetOut(
        id=a.id,
        original_name=a.original_name,
        size_bytes=a.size_bytes,
        status=a.status,
        error=a.error,
        ref=ref,
        has_proxy=a.proxy_path is not None,
        has_thumbnails="thumbnails" in kinds,
        # stills get their poster at ingest (no analysis); videos from the thumbnails analysis
        has_poster=(get_settings().derived_dir / a.id / "poster.jpg").is_file(),
        has_transcript="transcript" in kinds,
        hidden=a.hidden_at is not None,
        created_at=a.created_at,
    )


async def _analysis_kinds(session: AsyncSession, ids: list[str]) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    if ids:
        rows = await session.execute(
            select(AssetAnalysis.asset_id, AssetAnalysis.kind).where(
                AssetAnalysis.asset_id.in_(ids)
            )
        )
        for asset_id, kind in rows:
            out.setdefault(asset_id, set()).add(kind)
    return out


async def _get(session: AsyncSession, asset_id: str) -> Asset:
    a = await session.get(Asset, asset_id)
    if a is None:
        raise HTTPException(404, "asset not found")
    return a


@router.get("", response_model=list[AssetOut])
async def list_assets(
    session: Session, hidden: Literal["exclude", "only", "include"] = "exclude"
) -> list[AssetOut]:
    """Library. Hidden assets are left out unless asked for (they stay usable by timelines)."""
    stmt = select(Asset).order_by(Asset.created_at.desc())
    if hidden == "exclude":
        stmt = stmt.where(Asset.hidden_at.is_(None))
    elif hidden == "only":
        stmt = stmt.where(Asset.hidden_at.is_not(None))
    rows = list(await session.scalars(stmt))
    kinds = await _analysis_kinds(session, [a.id for a in rows])
    return [asset_out(a, kinds.get(a.id)) for a in rows]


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
    a = await _get(session, asset_id)
    return asset_out(a, (await _analysis_kinds(session, [asset_id])).get(asset_id))


def _file(rel: str | None, what: str) -> FileResponse:
    if rel is None:
        raise HTTPException(404, f"{what} not available")
    path = from_data(get_settings(), rel)
    if not path.is_file():
        raise HTTPException(404, f"{what} file missing")
    media = {".mp4": "video/mp4", ".png": "image/png"}.get(path.suffix, "image/jpeg")
    return FileResponse(path, media_type=media)


@router.get(
    "/{asset_id}/proxy",
    response_class=FileResponse,
    responses={200: {"content": {"video/mp4": {}, "image/png": {}}}},
)
async def get_proxy(asset_id: str, session: Session) -> FileResponse:
    """Preview proxy (supports HTTP Range, so the browser can seek)."""
    return _file((await _get(session, asset_id)).proxy_path, "proxy")


@router.get(
    "/{asset_id}/poster",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def get_poster(asset_id: str, session: Session) -> FileResponse:
    await _get(session, asset_id)
    return _file(f"derived/{asset_id}/poster.jpg", "poster")


@router.get(
    "/{asset_id}/thumbnails",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}},
)
async def get_thumbnail_sheet(asset_id: str, session: Session) -> FileResponse:
    """Sprite sheet of frames; layout in GET /analysis → thumbnails."""
    await _get(session, asset_id)
    return _file(f"derived/{asset_id}/thumbs.jpg", "thumbnails")


@router.get("/{asset_id}/analysis", response_model=AssetAnalysisOut)
async def get_analysis(asset_id: str, session: Session) -> AssetAnalysisOut:
    await _get(session, asset_id)
    rows = {
        r.kind: r.data
        for r in await session.scalars(
            select(AssetAnalysis).where(AssetAnalysis.asset_id == asset_id)
        )
    }
    return AssetAnalysisOut(
        speech=SpeechAnalysis.model_validate(rows["speech"]) if "speech" in rows else None,
        scenes=SceneAnalysis.model_validate(rows["scenes"]) if "scenes" in rows else None,
        thumbnails=(
            ThumbnailSheet.model_validate(rows["thumbnails"]) if "thumbnails" in rows else None
        ),
    )


@router.post("/{asset_id}/analyze", response_model=JobOut, status_code=202)
async def analyze_asset(asset_id: str, session: Session) -> Job:
    """(Re-)run local analysis: thumbnails, speech/silence (Silero VAD) and scene changes."""
    a = await _get(session, asset_id)
    if a.status != "ready":
        raise HTTPException(409, "asset is not ready yet")
    job = new_job("analyze_asset", {"asset_id": asset_id}, asset_id=asset_id)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


@router.get("/{asset_id}/transcript", response_model=TranscriptOut)
async def get_transcript(asset_id: str, session: Session) -> TranscriptOut:
    """Speech-to-text in SOURCE time of the asset. `transcript` is null until transcribed."""
    await _get(session, asset_id)
    row = await session.get(AssetAnalysis, (asset_id, "transcript"))
    if row is None:
        return TranscriptOut(transcript=None, params=None)
    return TranscriptOut(
        transcript=TranscriptAnalysis.model_validate(row.data),
        params=TranscriptParams.model_validate(row.params),
    )


@router.post("/{asset_id}/transcribe", response_model=JobOut, status_code=202)
async def transcribe_asset(
    asset_id: str, session: Session, body: TranscribeIn | None = None
) -> Job:
    """(Re-)run speech-to-text (faster-whisper, gpu queue). Replaces the stored transcript."""
    a = await _get(session, asset_id)
    if a.status != "ready" or not a.probe:
        raise HTTPException(409, "asset is not ready yet")
    if ProbeResult.model_validate(a.probe).audio_stream is None:
        raise HTTPException(422, "asset has no audio")
    payload: dict[str, object] = {"asset_id": asset_id}
    if body is not None and "language" in body.model_fields_set:
        payload["language"] = body.language
    if body is not None and body.project_id is not None:
        payload["project_id"] = str(body.project_id)
    job = new_job("transcribe_asset", payload, asset_id=asset_id)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


# ---------------------------------------------------------------- hide / delete


@router.post("/{asset_id}/hide", response_model=AssetOut)
async def hide_asset(asset_id: str, session: Session) -> AssetOut:
    """Hide from the library. Nothing is deleted; timelines using it keep working."""
    a = await _get(session, asset_id)
    a.hidden_at = a.hidden_at or datetime.now(UTC)
    await session.commit()
    return await get_asset(asset_id, session)


@router.post("/{asset_id}/unhide", response_model=AssetOut)
async def unhide_asset(asset_id: str, session: Session) -> AssetOut:
    a = await _get(session, asset_id)
    a.hidden_at = None
    await session.commit()
    return await get_asset(asset_id, session)


async def _usage(session: AsyncSession, asset_id: str) -> AssetUsageOut:
    uses_asset = type_coerce(TimelineVersion.timeline, JSONB)["assets"].has_key(asset_id)
    rows = (
        await session.execute(
            select(TimelineVersion.project_id, TimelineVersion.version, Project.name,
                   Project.head_version)
            .join(Project, Project.id == TimelineVersion.project_id)
            .where(uses_asset)
            .order_by(Project.name, TimelineVersion.version)
        )
    ).all()  # fmt: skip
    projects: dict[object, AssetUsageProject] = {}
    for project_id, version, name, head in rows:
        p = projects.setdefault(
            project_id,
            AssetUsageProject(project_id=project_id, name=name, versions=[], in_current=False),
        )
        p.versions.append(version)
        p.in_current = p.in_current or version == head
    return AssetUsageOut(projects=list(projects.values()), deletable=not projects)


@router.get("/{asset_id}/usage", response_model=AssetUsageOut)
async def asset_usage(asset_id: str, session: Session) -> AssetUsageOut:
    """Which projects (and which timeline versions, incl. undo history) use this asset."""
    await _get(session, asset_id)
    return await _usage(session, asset_id)


@router.delete(
    "/{asset_id}",
    status_code=204,
    response_class=Response,
    responses={409: {"description": "Still used by a timeline version, or a job is running"}},
)
async def delete_asset(asset_id: str, session: Session) -> Response:
    """Permanently delete the asset: original file, proxy/thumbnails and analysis.

    Refused (409) while ANY timeline version of any project uses it, because undo and
    renders of old versions need the original. Delete those projects first, or just hide it.
    """
    a = await _get(session, asset_id)
    usage = await _usage(session, asset_id)
    if not usage.deletable:
        return JSONResponse(
            status_code=409,
            content={"detail": {"code": "asset_in_use", "message": "asset is used by timelines",
                                "usage": usage.model_dump(mode="json")}},
        )  # fmt: skip
    active = await session.scalar(
        select(Job.id).where(Job.asset_id == asset_id, Job.status.in_(("queued", "running")))
    )
    if active is not None:
        return JSONResponse(
            status_code=409,
            content={"detail": {"code": "job_active", "message": "a job is still processing it"}},
        )
    s = get_settings()
    original = from_data(s, a.original_path)
    await session.delete(a)  # analyses cascade; jobs keep their history (asset_id → NULL)
    await session.commit()
    original.unlink(missing_ok=True)
    shutil.rmtree(s.derived_dir / asset_id, ignore_errors=True)
    return Response(status_code=204)
