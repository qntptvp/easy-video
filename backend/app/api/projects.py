import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    Response,
    StreamingResponse,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.actor import Actor
from app.config import get_settings
from app.db import get_session, get_sessionmaker
from app.jobs.handlers import from_data
from app.jobs.queue import new_job
from app.models import (
    AgentAction,
    AssetAnalysis,
    ChannelProfile,
    Job,
    NarrationLine,
    PlanItem,
    Project,
    TimelineVersion,
    Voice,
    YouTubeUpload,
    YouTubeVideo,
)
from app.operations import OperationError
from app.operations.planners import timeline_scenes, timeline_transcript
from app.render.text_fit import title_fit_warnings
from app.schemas.analysis import SceneAnalysis
from app.schemas.api import (
    AnalysisMissingOut,
    CaptionsFromTranscriptIn,
    CaptionsFromTranscriptOut,
    ConflictOut,
    FillerCutIn,
    JobOut,
    LayoutWarning,
    NarrateIn,
    NarrationLineOut,
    NarrationOut,
    OperationErrorOut,
    ProjectCardOut,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    RenderCreate,
    ShortCreate,
    SilenceCutIn,
    SilenceCutOut,
    ThumbnailPreviewIn,
    TimelineHeadEvent,
    TimelineScenesOut,
    TimelineStateOut,
    TimelineTranscriptOut,
    TranscriptMissingOut,
    UndoRedoIn,
    VersionOut,
)
from app.schemas.operations import OperationBatch
from app.schemas.timeline import Timeline
from app.services import captions, filler_cut, frames, profiles, shorts, silence_cut, thumbnails
from app.services import narration as nar
from app.services import timeline_service as ts

router = APIRouter(prefix="/api/projects", tags=["projects"])
Session = Annotated[AsyncSession, Depends(get_session)]


def _out(state: ts.TimelineState) -> TimelineStateOut:
    return TimelineStateOut(
        project_id=state.project_id,
        version=state.version,
        can_undo=state.can_undo,
        can_redo=state.can_redo,
        duration_ms=state.timeline.duration_ms,
        timeline=state.timeline,
        warnings=[
            LayoutWarning(target_id=w.target_id, message=w.message)
            for w in title_fit_warnings(state.timeline)
        ],
    )


def _conflict(e: ts.VersionConflict) -> JSONResponse:
    body = ConflictOut(
        message=f"timeline changed: base_version {e.base_version}, head is {e.head_version}",
        head_version=e.head_version,
    )
    return JSONResponse(status_code=409, content={"detail": body.model_dump()})


async def _project(session: AsyncSession, project_id: uuid.UUID) -> Project:
    p = await session.get(Project, project_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "project not found")
    return p


@router.get("", response_model=list[ProjectOut])
async def list_projects(session: Session) -> list[Project]:
    return list(await session.scalars(select(Project).order_by(Project.updated_at.desc())))


@router.get("/cards", response_model=list[ProjectCardOut])
async def project_cards(session: Session) -> list[ProjectCardOut]:
    """The Project page's cards, most recently edited first (docs/outer-pages-ui-proposal.md)."""
    sources = {
        str((i.result or {}).get("source_project_id"))
        for i in await session.scalars(select(PlanItem).where(PlanItem.result.is_not(None)))
    }
    latest: dict[uuid.UUID, YouTubeUpload] = {}
    for up in await session.scalars(select(YouTubeUpload).order_by(YouTubeUpload.created_at)):
        latest[up.project_id] = up  # the newest one wins
    out = []
    for p in await session.scalars(select(Project).order_by(Project.updated_at.desc())):
        t = (await ts.get_state(session, p.id)).timeline
        # the cover: the thumbnail chosen for YouTube, else the middle of the longest clip (not
        # the channel intro that opens every video)
        pos, best, cover_ms = 0, 0, None
        for c in t.main.clips:
            if c.duration_ms > best:
                best, cover_ms = c.duration_ms, pos + c.duration_ms // 2
            pos += c.duration_ms
        w, h = t.output.width, t.output.height
        kind = "source" if str(p.id) in sources else "short" if h > w else "video"
        last = latest.get(p.id)
        draft = last.draft if last else {}
        if cover_ms is not None and isinstance(draft.get("thumbnail_ms"), int):
            cover_ms = min(draft["thumbnail_ms"], t.duration_ms - 1)
        # what the channel says now (privacy changed in Studio), when the numbers were fetched
        yt = await session.get(YouTubeVideo, last.video_id) if last and last.video_id else None
        out.append(ProjectCardOut(
            id=p.id, name=p.name, head_version=p.head_version, profile_id=p.profile_id,
            created_at=p.created_at, updated_at=p.updated_at, kind=kind,
            duration_ms=t.duration_ms, width=w, height=h, cover_ms=cover_ms,
            upload_status=last.status if last else None,
            video_id=last.video_id if last else None,
            privacy=yt.privacy if yt else draft.get("privacy"),
            publish_at=yt.publish_at if yt else draft.get("publish_at"),
            views=yt.views if yt else None,
        ))  # fmt: skip
    return out


@router.post("", response_model=ProjectOut, status_code=201)
async def create_project(body: ProjectCreate, session: Session) -> Project:
    profile = await profiles.get(session, get_settings(), body.profile_id)
    state = await ts.create_project(session, body.name, body.output, profile.id)
    return await _project(session, state.project_id)


@router.get("/{project_id}", response_model=ProjectOut)
async def get_project(project_id: uuid.UUID, session: Session) -> Project:
    return await _project(session, project_id)


@router.patch("/{project_id}", response_model=ProjectOut)
async def rename_project(project_id: uuid.UUID, body: ProjectUpdate, session: Session) -> Project:
    p = await _project(session, project_id)
    if body.name is not None:
        p.name = body.name
    if body.profile_id is not None:
        if await session.get(ChannelProfile, body.profile_id) is None:
            raise HTTPException(404, "profile not found")
        p.profile_id = body.profile_id
    await session.commit()
    await session.refresh(p)
    return p


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: uuid.UUID, session: Session) -> None:
    """Deletes the project and its timeline history from the DB. Media files are kept."""
    p = await _project(session, project_id)
    await session.delete(p)
    await session.commit()


# ---------------------------------------------------------------- timeline


@router.get("/{project_id}/timeline", response_model=TimelineStateOut)
async def get_timeline(project_id: uuid.UUID, session: Session) -> TimelineStateOut:
    try:
        return _out(await ts.get_state(session, project_id))
    except ts.ProjectNotFound:
        raise HTTPException(404, "project not found") from None


@router.post(
    "/{project_id}/timeline/ops",
    response_model=TimelineStateOut,
    responses={409: {"model": ConflictOut}, 422: {"model": OperationErrorOut}},
)
async def apply_ops(
    project_id: uuid.UUID, body: OperationBatch, session: Session, actor: Actor
) -> TimelineStateOut | JSONResponse:
    """Apply operations atomically on top of `base_version`; creates one new version."""
    try:
        return _out(await ts.apply_ops(session, project_id, body.base_version, body.ops, actor))
    except ts.ProjectNotFound:
        raise HTTPException(404, "project not found") from None
    except ts.VersionConflict as e:
        return _conflict(e)
    except OperationError as e:
        return JSONResponse(status_code=422, content={"detail": e.to_dict()})


async def _undo_redo(
    fn: object, project_id: uuid.UUID, body: UndoRedoIn | None, session: AsyncSession
) -> TimelineStateOut | JSONResponse:
    try:
        state = await fn(session, project_id, body.base_version if body else None)  # type: ignore[operator]
        return _out(state)
    except ts.ProjectNotFound:
        raise HTTPException(404, "project not found") from None
    except ts.VersionConflict as e:
        return _conflict(e)
    except ts.NothingToUndo as e:
        return JSONResponse(
            status_code=422, content={"detail": {"code": "nothing_to_do", "message": str(e)}}
        )


@router.post(
    "/{project_id}/timeline/undo",
    response_model=TimelineStateOut,
    responses={409: {"model": ConflictOut}},
)
async def undo(
    project_id: uuid.UUID, session: Session, body: UndoRedoIn | None = None
) -> TimelineStateOut | JSONResponse:
    return await _undo_redo(ts.undo, project_id, body, session)


@router.post(
    "/{project_id}/timeline/redo",
    response_model=TimelineStateOut,
    responses={409: {"model": ConflictOut}},
)
async def redo(
    project_id: uuid.UUID, session: Session, body: UndoRedoIn | None = None
) -> TimelineStateOut | JSONResponse:
    return await _undo_redo(ts.redo, project_id, body, session)


@router.get("/{project_id}/timeline/transcript", response_model=TimelineTranscriptOut)
async def timeline_transcript_route(
    project_id: uuid.UUID, session: Session, version: int | None = None
) -> TimelineTranscriptOut:
    """What is said on the timeline (default: head), in timeline time; cut words are gone."""
    project = await _project(session, project_id)
    v = version if version is not None else project.head_version
    tl = await ts.get_version(session, project_id, v)
    if tl is None:
        raise HTTPException(404, "version not found")
    ids = [c.asset_id for c in tl.main.clips if tl.assets[c.asset_id].has_audio]
    try:
        found, missing = await filler_cut.transcripts_for(session, ids), []
    except filler_cut.TranscriptMissing as e:
        missing = e.asset_ids
        found = await filler_cut.transcripts_for(session, [a for a in ids if a not in missing])
    return TimelineTranscriptOut(
        version=v, lines=timeline_transcript(tl, found), missing_asset_ids=missing
    )


async def _timeline_at(
    session: AsyncSession, project_id: uuid.UUID, version: int | None
) -> tuple[int, Timeline]:
    project = await _project(session, project_id)
    v = version if version is not None else project.head_version
    tl = await ts.get_version(session, project_id, v)
    if tl is None:
        raise HTTPException(404, "version not found")
    return v, tl


@router.get("/{project_id}/timeline/scenes", response_model=TimelineScenesOut)
async def timeline_scenes_route(
    project_id: uuid.UUID, session: Session, version: int | None = None
) -> TimelineScenesOut:
    """The shots on the main track (default: head), in timeline time: clips split at their
    scene changes. For looking at a video without speech, one frame per shot."""
    v, tl = await _timeline_at(session, project_id, version)
    ids = sorted({c.asset_id for c in tl.main.clips if tl.assets[c.asset_id].has_video})
    rows = await session.scalars(
        select(AssetAnalysis).where(AssetAnalysis.asset_id.in_(ids), AssetAnalysis.kind == "scenes")
    )
    found = {r.asset_id: SceneAnalysis.model_validate(r.data) for r in rows}
    stills = {a for a in ids if tl.assets[a].still}
    return TimelineScenesOut(
        version=v,
        scenes=timeline_scenes(tl, found),
        missing_asset_ids=[a for a in ids if a not in found and a not in stills],
    )


@router.get(
    "/{project_id}/timeline/frame",
    response_class=FileResponse,
    responses={200: {"content": {"image/jpeg": {}}}, 404: {"description": "no picture there"}},
)
async def timeline_frame_route(
    project_id: uuid.UUID,
    session: Session,
    t_ms: Annotated[int, Query(ge=0)],
    width: Annotated[int, Query(ge=frames.MIN_WIDTH, le=frames.MAX_WIDTH)] = 512,
    version: int | None = None,
) -> FileResponse:
    """A JPEG of the MAIN track at timeline time t_ms (no b-roll, overlays or captions)."""
    _, tl = await _timeline_at(session, project_id, version)
    try:
        path = await frames.timeline_frame(session, tl, t_ms, width)
    except frames.FrameError as e:
        raise HTTPException(404, str(e)) from e
    return FileResponse(path, media_type="image/jpeg")


@router.get(
    "/{project_id}/renders/latest/frame",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}, 404: {"description": "no render or picture"}},
)
async def render_frame_route(
    project_id: uuid.UUID,
    session: Session,
    t_ms: Annotated[int, Query(ge=0)],
    width: Annotated[int, Query(ge=frames.MIN_WIDTH, le=frames.MAX_WIDTH)] = 512,
) -> Response:
    """A JPEG of the project's latest finished render at t_ms: the finished picture (texts,
    captions, effects included). Headers X-Render-Version and X-Head-Version tell whether the
    render is older than the timeline."""
    p = await _project(session, project_id)
    job = await session.scalar(
        select(Job)
        .where(Job.project_id == project_id, Job.kind == "render", Job.status == "succeeded")
        .order_by(Job.created_at.desc())
        .limit(1)
    )
    if job is None or not job.result or not job.result.get("output_path"):
        raise HTTPException(404, "no finished render yet")
    path = from_data(get_settings(), job.result["output_path"])
    try:
        jpeg = await frames.render_frame(path, int(job.result.get("duration_ms") or 0), t_ms, width)
    except frames.FrameError as e:
        raise HTTPException(404, str(e)) from e
    headers = {"X-Render-Version": str(job.result.get("version", "")),
               "X-Head-Version": str(p.head_version)}  # fmt: skip
    return Response(jpeg, media_type="image/jpeg", headers=headers)


@router.post(
    "/{project_id}/thumbnail-preview",
    response_class=Response,
    responses={200: {"content": {"image/jpeg": {}}}, 422: {"description": "no picture there"}},
)
async def thumbnail_preview(
    project_id: uuid.UUID, body: ThumbnailPreviewIn, session: Session
) -> Response:
    """E5e: the YouTube thumbnail (frame of the original file plus the text), as a JPEG."""
    v, _ = await _timeline_at(session, project_id, body.version)
    try:
        jpeg = await thumbnails.thumbnail_jpeg(
            session, get_settings(), project_id, v, body.at_ms, body.text
        )
    except thumbnails.ThumbnailError as e:
        raise HTTPException(422, str(e)) from e
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get(
    "/{project_id}/timeline/events",
    response_class=StreamingResponse,
    # `model`: puts TimelineHeadEvent (the data of each event) into the OpenAPI types
    responses={200: {"model": TimelineHeadEvent, "content": {"text/event-stream": {}}}},
)
async def timeline_events(project_id: uuid.UUID, request: Request) -> StreamingResponse:
    """Server-Sent Events: a `head` event (JSON TimelineHeadEvent) at connect and whenever the
    project's head version changes, e.g. when the agent edits while the editor is open."""
    sm = get_sessionmaker()
    async with sm() as session:
        await _project(session, project_id)

    async def stream() -> AsyncIterator[str]:
        last: int | None = None
        idle = 0.0
        yield "retry: 2000\n\n"
        while not await request.is_disconnected():
            async with sm() as session:
                head = await session.scalar(
                    select(Project.head_version).where(Project.id == project_id)
                )
                if head is None:
                    return
                if head != last:
                    last = head
                    row = await session.get(TimelineVersion, (project_id, head))
                    summary = await session.scalar(
                        select(AgentAction.summary)
                        .where(AgentAction.project_id == project_id)
                        .where(AgentAction.version_after == head)
                        .order_by(AgentAction.id.desc())
                        .limit(1)
                    )
                    ev = TimelineHeadEvent(
                        version=head, actor=row.actor if row else "user", summary=summary
                    )
                    yield f"event: head\ndata: {ev.model_dump_json()}\n\n"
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


@router.get("/{project_id}/timeline/versions", response_model=list[VersionOut])
async def list_versions(project_id: uuid.UUID, session: Session) -> list[TimelineVersion]:
    await _project(session, project_id)
    rows = await session.scalars(
        select(TimelineVersion)
        .where(TimelineVersion.project_id == project_id)
        .order_by(TimelineVersion.version.desc())
    )
    return list(rows)


# ---------------------------------------------------------------- render


AGENT_RENDER_MAX_MS = 180_000  # longer videos: the agent asks the owner first


@router.post("/{project_id}/renders", response_model=JobOut, status_code=202,
             responses={409: {}, 422: {}})  # fmt: skip
async def create_render(
    project_id: uuid.UUID, session: Session, actor: Actor, body: RenderCreate | None = None
) -> Job:
    """Render a version to MP4 (a gpu job). The agent (owner's decision 2026-12-02,
    docs/decisions/0011): one render at a time per project, a version already rendered gives
    that render back, only videos under 3 minutes; its older renders are removed when the new
    one is done (app.jobs.handlers.render)."""
    p = await _project(session, project_id)
    version = body.version if body and body.version else p.head_version
    row = await session.get(TimelineVersion, (project_id, version))
    if row is None:
        raise HTTPException(404, f"version {version} not found")
    if actor == "agent":
        renders_ = list(await session.scalars(
            select(Job).where(Job.project_id == project_id, Job.kind == "render")
            .order_by(Job.created_at.desc())))  # fmt: skip
        if busy := next((j for j in renders_ if j.status in ("queued", "running")), None):
            raise HTTPException(
                409, f"đang có bản render chờ hoặc đang chạy ({busy.id}): đợi nó xong"
            )
        same = next((j for j in renders_ if j.status == "succeeded" and j.result
                     and j.result.get("version") == version
                     and not j.result.get("file_deleted")), None)  # fmt: skip
        if same is not None:
            return same
        length = (await _timeline_at(session, project_id, version))[1].duration_ms
        if length > AGENT_RENDER_MAX_MS:
            raise HTTPException(422, f"video dài {length // 1000} giây (trên 3 phút): hỏi chủ kênh "
                                     "trước, rồi nhờ họ bấm Xuất video")  # fmt: skip
    job = new_job(
        "render",
        {"project_id": str(project_id), "version": version, "actor": actor},
        project_id=project_id,
        max_attempts=1,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


# ---------------------------------------------------------------- narration (TTS)


@router.post("/{project_id}/narrate", response_model=JobOut, status_code=202)
async def narrate(
    project_id: uuid.UUID, session: Session, actor: Actor, body: NarrateIn | None = None
) -> Job:
    """Read captions aloud with text-to-speech (a gpu job) and put each reading on the
    "Lời đọc" track at its caption, all in one new version. The job's result lists readings
    that were too long for their place (not placed: shorten the caption text)."""
    body = body or NarrateIn()
    await _project(session, project_id)
    s = get_settings()
    if not s.tts_installed:
        raise HTTPException(422, "Chưa cài giọng đọc: chạy `cd tts; uv sync` (~5GB).")
    if body.voice_id is not None and await session.get(Voice, body.voice_id) is None:
        raise HTTPException(404, "voice not found")
    st = await ts.get_state(session, project_id)
    if not st.timeline.captions.items:
        raise HTTPException(422, "no captions to read")
    if body.caption_ids is not None:
        known = {c.id for c in st.timeline.captions.items}
        if missing := [c for c in body.caption_ids if c not in known]:
            raise HTTPException(422, f"captions not found: {missing[:5]}")
    job = new_job("narrate", {"project_id": str(project_id), **body.model_dump(), "actor": actor},
                  project_id=project_id, max_attempts=1)  # fmt: skip
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


@router.get("/{project_id}/narration", response_model=NarrationOut)
async def narration_status(project_id: uuid.UUID, session: Session) -> NarrationOut:
    """Per caption of the current version: is there a reading, is it outdated, too long?"""
    await _project(session, project_id)
    tl = (await ts.get_state(session, project_id)).timeline
    rows = {r.caption_id: r for r in await session.scalars(
        select(NarrationLine).where(NarrationLine.project_id == project_id))}  # fmt: skip
    st = nar.statuses(tl, {k: nar.Recorded(r.text, r.item_id, r.over_ms) for k, r in rows.items()})
    track = nar.narration_track(tl)
    return NarrationOut(
        track_id=track.id if track else None,
        lines=[NarrationLineOut(
            caption_id=cid, status=v,
            item_id=rows[cid].item_id if cid in rows and v == "ok" else None,
            audio_ms=rows[cid].audio_ms if cid in rows else None,
            over_ms=rows[cid].over_ms if cid in rows and v == "too_long" else 0,
        ) for cid, v in st.items()],
    )  # fmt: skip


# ---------------------------------------------------------------- automatic edits


@router.post(
    "/{project_id}/timeline/silence-cut",
    response_model=SilenceCutOut,
    responses={
        409: {"model": ConflictOut},
        422: {"model": AnalysisMissingOut | OperationErrorOut},
    },
)
async def silence_cut_route(
    project_id: uuid.UUID, body: SilenceCutIn, session: Session, actor: Actor
) -> SilenceCutOut | JSONResponse:
    """Remove pauses longer than `rule.min_silence_ms`, keeping `rule.padding_ms` next to speech.

    Uses the speech analysis of every asset in the timeline. The cut is one new version made of
    ordinary `cut_range` operations (undo reverts all of it). `dry_run` only returns the plan.
    """
    try:
        if body.dry_run:
            if await session.get(Project, project_id) is None:
                raise HTTPException(404, "project not found")
            ranges = await silence_cut.plan(session, project_id, body.base_version, body.rule)
            state = None
        else:
            ranges, st = await silence_cut.apply(
                session, project_id, body.base_version, body.rule, actor
            )
            state = _out(st)
    except ts.ProjectNotFound:
        raise HTTPException(404, "project or version not found") from None
    except ts.VersionConflict as e:
        return _conflict(e)
    except silence_cut.AnalysisMissing as e:
        out = AnalysisMissingOut(message=str(e), asset_ids=e.asset_ids)
        return JSONResponse(status_code=422, content={"detail": out.model_dump()})
    except OperationError as e:
        return JSONResponse(status_code=422, content={"detail": e.to_dict()})
    removed = sum(r.end_ms - r.start_ms for r in ranges)
    return SilenceCutOut(ranges=ranges, removed_ms=removed, state=state)


@router.post(
    "/{project_id}/timeline/filler-cut",
    response_model=SilenceCutOut,
    responses={
        409: {"model": ConflictOut},
        422: {"model": TranscriptMissingOut | OperationErrorOut},
    },
)
async def filler_cut_route(
    project_id: uuid.UUID, body: FillerCutIn, session: Session, actor: Actor
) -> SilenceCutOut | JSONResponse:
    """Remove filler words ("á»«", "á»"...) using the transcripts of the assets on the main track.

    One new version of ordinary `cut_range` operations (undo reverts all of it).
    `dry_run` only returns the plan.
    """
    try:
        if body.dry_run:
            if await session.get(Project, project_id) is None:
                raise HTTPException(404, "project not found")
            ranges = await filler_cut.plan(session, project_id, body.base_version, body.rule)
            state = None
        else:
            ranges, st = await filler_cut.apply(
                session, project_id, body.base_version, body.rule, actor
            )
            state = _out(st)
    except ts.ProjectNotFound:
        raise HTTPException(404, "project or version not found") from None
    except ts.VersionConflict as e:
        return _conflict(e)
    except filler_cut.TranscriptMissing as e:
        out = TranscriptMissingOut(message=str(e), asset_ids=e.asset_ids)
        return JSONResponse(status_code=422, content={"detail": out.model_dump()})
    except OperationError as e:
        return JSONResponse(status_code=422, content={"detail": e.to_dict()})
    removed = sum(r.end_ms - r.start_ms for r in ranges)
    return SilenceCutOut(ranges=ranges, removed_ms=removed, state=state)


# ---------------------------------------------------------------- captions


@router.post(
    "/{project_id}/timeline/captions-from-transcript",
    response_model=CaptionsFromTranscriptOut,
    responses={
        409: {"model": ConflictOut},
        422: {"model": TranscriptMissingOut | OperationErrorOut},
    },
)
async def captions_from_transcript_route(
    project_id: uuid.UUID, body: CaptionsFromTranscriptIn, session: Session, actor: Actor
) -> CaptionsFromTranscriptOut | JSONResponse:
    """Replace all captions with ones cut from the transcripts of the words on the timeline.

    One new version (`clear_captions` + `add_caption` operations; undo restores the old ones).
    """
    try:
        tl = await ts.get_version(session, project_id, body.base_version)
        if tl is None:
            raise HTTPException(404, "project or version not found")
        replaced = len(tl.captions.items)
        if body.dry_run:
            ops = await captions.plan(session, project_id, body.base_version, body.rule)
            count, state = sum(1 for o in ops if o.op == "add_caption"), None
        else:
            count, st = await captions.apply(
                session, project_id, body.base_version, body.rule, actor
            )
            state = _out(st)
    except ts.ProjectNotFound:
        raise HTTPException(404, "project or version not found") from None
    except ts.VersionConflict as e:
        return _conflict(e)
    except filler_cut.TranscriptMissing as e:
        out = TranscriptMissingOut(message=str(e), asset_ids=e.asset_ids)
        return JSONResponse(status_code=422, content={"detail": out.model_dump()})
    except OperationError as e:
        return JSONResponse(status_code=422, content={"detail": e.to_dict()})
    return CaptionsFromTranscriptOut(captions=count, replaced=replaced, state=state)


@router.get(
    "/{project_id}/captions.srt",
    response_class=PlainTextResponse,
    responses={200: {"content": {"application/x-subrip": {}}}},
)
async def captions_srt(
    project_id: uuid.UUID, session: Session, version: int | None = None
) -> PlainTextResponse:
    """Captions of a version (default: head) as an SRT file, in timeline time."""
    project = await session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, "project not found")
    v = version if version is not None else project.head_version
    try:
        text = await captions.srt(session, project_id, v)
    except ts.ProjectNotFound:
        raise HTTPException(404, "version not found") from None
    name = f"captions-v{v}.srt"
    return PlainTextResponse(
        text,
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# ---------------------------------------------------------------- shorts


@router.post("/{project_id}/shorts", response_model=ProjectOut, status_code=201)
async def create_short_route(project_id: uuid.UUID, body: ShortCreate, session: Session) -> Project:
    """New vertical project (1080x1920, fit=blur) from timeline range [start_ms, end_ms) of
    `version`: its clips and captions (restyled for vertical). Music and b-roll are not copied.
    The source project is not changed."""
    src = await _project(session, project_id)
    m, s = divmod(body.start_ms // 1000, 60)
    name = body.name or f"{src.name} - Short {m:02d}:{s:02d}"
    try:
        state = await shorts.create_short(
            session, project_id, body.version, body.start_ms, body.end_ms, name
        )
    except ts.ProjectNotFound:
        raise HTTPException(404, "version not found") from None
    except shorts.BadRange as e:
        raise HTTPException(422, str(e)) from None
    return await _project(session, state.project_id)
