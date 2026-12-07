"""YouTube: connect the channel (Y1), drafts and approved uploads (Y2). docs/youtube-proposal.md.

Every call that sends something to YouTube needs the user's click in the app: an allowed Origin
and the X-EasyVideo header (a cross-site page cannot send it without a refused preflight).
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.actor import Actor
from app.config import get_settings
from app.db import get_session
from app.jobs.handlers import from_data
from app.jobs.queue import new_job
from app.models import (
    ChannelProfile,
    Job,
    Project,
    YouTubeChannelStats,
    YouTubeComment,
    YouTubeUpload,
    YouTubeVideo,
)
from app.schemas.api import (
    ChannelStatsOut,
    CommentOut,
    CommentQueueIn,
    CommentReplyIn,
    CommentSettingsIn,
    CommentsOut,
    JobOut,
    ThumbnailIn,
    ThumbnailText,
    UploadCreate,
    UploadDraft,
    UploadOut,
    UploadPublish,
    UploadUpdate,
    VideoStatsOut,
    YouTubeAlertOut,
    YouTubeStatusOut,
    upload_problems,
)
from app.services import profiles, thumbnails
from app.youtube import auth, client, comments, stats, upload

router = APIRouter(prefix="/api/youtube", tags=["youtube"])
Session = Annotated[AsyncSession, Depends(get_session)]


def require_user_click(request: Request, x_easyvideo: str | None) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().cors_origin_list:
        raise HTTPException(403, "origin not allowed")
    if x_easyvideo != "youtube":
        raise HTTPException(403, "missing X-EasyVideo: youtube header")


ProfileQ = Annotated[uuid.UUID | None, Query(description="channel profile (default if empty)")]


async def _account(session: AsyncSession, profile_id: uuid.UUID | None) -> auth.Account:
    if profile_id is not None and await session.get(ChannelProfile, profile_id) is None:
        raise HTTPException(404, "profile not found")
    p = await profiles.get(session, get_settings(), profile_id)
    return auth.Account(get_settings(), p.id)


def _channel_file(a: auth.Account) -> Path:
    return a.dir / "channel.json"


async def _channel(a: auth.Account, refresh: bool = False) -> dict[str, str] | None:
    """The profile's connected channel, cached in data/youtube/<profile>/channel.json."""
    f = _channel_file(a)
    if not refresh and f.is_file():
        cached: dict[str, str] = json.loads(f.read_text("utf-8"))
        return cached
    if not auth.connected(a):
        return None
    ch = await client.my_channel(a)
    if ch:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(ch, ensure_ascii=False), "utf-8")
    return ch


def _after_login(a: auth.Account) -> None:
    """Runs in the login thread once Google gave the token: read the channel and refuse one
    that another profile already has (one channel per profile, P5)."""
    ch = asyncio.run(client.my_channel(a))
    if not ch:
        raise auth.YouTubeAuthError("tài khoản này chưa có kênh YouTube")
    for other in auth.ydir(a.settings).glob("*/channel.json"):
        if other.parent == a.dir:
            continue
        try:
            if json.loads(other.read_text("utf-8")).get("id") == ch["id"]:
                raise auth.YouTubeAuthError(
                    f'kênh "{ch.get("title")}" đã gắn với một hồ sơ khác; mỗi hồ sơ một kênh'
                )
        except (OSError, ValueError):
            continue
    _channel_file(a).write_text(json.dumps(ch, ensure_ascii=False), "utf-8")


@router.get("/status", response_model=YouTubeStatusOut)
async def youtube_status(
    session: Session,
    profile_id: ProfileQ = None,
    refresh: bool = False,
    project_id: uuid.UUID | None = None,
) -> YouTubeStatusOut:
    """refresh=true reads the channel again (e.g. after verifying it): 1 quota unit.
    project_id instead of profile_id: the channel that project would be published to."""
    if profile_id is None and project_id is not None:
        profile_id = (await profiles.for_project(session, get_settings(), project_id)).id
    acct = await _account(session, profile_id)
    s = get_settings()
    try:
        c = auth.load_client(s)
        client_error = None
    except auth.YouTubeAuthError as e:
        c, client_error = None, str(e)
    login = auth.login_state(acct.profile_id)
    channel, error = None, client_error
    expired = auth.expired_at(acct)
    if auth.connected(acct):
        try:
            channel = await _channel(acct, refresh)
        except (auth.YouTubeAuthError, client.YouTubeApiError) as e:
            error = str(e)
            expired = auth.expired_at(acct)
    if expired is not None:  # keep the channel it belongs to (cached), so the link stays
        channel = await _channel(acct, False)
    # keep the profile's channel id in step with the token (set after login, cleared after
    # disconnect); a unique column, so two profiles can never hold the same channel
    prof = await session.get(ChannelProfile, acct.profile_id)
    want = channel["id"] if channel else None
    if prof is not None and prof.youtube_channel_id != want:
        prof.youtube_channel_id = want
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            error = "kênh này đã gắn với một hồ sơ khác"
    return YouTubeStatusOut(
        profile_id=acct.profile_id,
        has_client=c is not None,
        analytics=auth.has_scope(acct, auth.SCOPE_ANALYTICS) if auth.connected(acct) else False,
        project_id=c.project_id if c else None,
        connected=auth.connected(acct),
        channel_id=channel["id"] if channel else None,
        channel_title=channel["title"] if channel else None,
        verified=(channel.get("long_uploads") == "allowed")
        if channel and channel.get("long_uploads")
        else None,
        login_pending=bool(login and not login.done),
        login_error=login.error if login else None,
        error=error,
        expired_at=expired,
    )


@router.post("/client", response_model=YouTubeStatusOut)
async def upload_client(
    request: Request,
    session: Session,
    profile_id: ProfileQ = None,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> YouTubeStatusOut:
    """Store the OAuth client file (client_secret_….json of a 'Desktop app' client); shared by
    every profile."""
    require_user_click(request, x_easyvideo)
    raw = await request.body()
    if len(raw) > 20_000:
        raise HTTPException(413, "file too large for a client secret")
    try:
        auth.save_client(get_settings(), raw)
    except auth.YouTubeAuthError as e:
        raise HTTPException(422, str(e)) from e
    return await youtube_status(session, profile_id)


@router.post("/login")
async def login(
    request: Request,
    session: Session,
    profile_id: ProfileQ = None,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> dict[str, str]:
    """Start signing in the profile's channel: open the returned Google URL; the app catches the
    redirect itself."""
    require_user_click(request, x_easyvideo)
    acct = await _account(session, profile_id)
    _channel_file(acct).unlink(missing_ok=True)
    try:
        st = await asyncio.to_thread(auth.start_login, acct, _after_login)
    except auth.YouTubeAuthError as e:
        raise HTTPException(422, str(e)) from e
    return {"url": st.url}


@router.post("/disconnect", response_model=YouTubeStatusOut)
async def disconnect(
    request: Request,
    session: Session,
    profile_id: ProfileQ = None,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> YouTubeStatusOut:
    require_user_click(request, x_easyvideo)
    acct = await _account(session, profile_id)
    await asyncio.to_thread(auth.disconnect, acct)
    return await youtube_status(session, acct.profile_id)


# ------------------------------------------------------------------ uploads (Y2)


async def _out(session: AsyncSession, up: YouTubeUpload) -> UploadOut:
    render = await session.get(Job, up.render_job_id)
    o = UploadOut.model_validate(up)
    o.problems = (
        upload_problems(o.draft, datetime.now(UTC)) if up.status in ("draft", "failed") else []
    )
    o.render_duration_ms = (render.result or {}).get("duration_ms") if render else None
    return o


async def _default_draft(session: AsyncSession, project: Project) -> UploadDraft:
    """A new draft: the project's name, the profile's publishing defaults."""
    p = await profiles.for_project(session, get_settings(), project.id)
    # the AI-content declaration is never a default: the owner ticks it per video
    d = {k: v for k, v in (p.youtube_defaults or {}).items()
         if k in UploadDraft.model_fields and k != "synthetic_media"}  # fmt: skip
    return UploadDraft.model_validate(
        {**d, "title": project.name[:100].replace("<", "").replace(">", "")}
    )


@router.get("/uploads", response_model=list[UploadOut])
async def list_uploads(session: Session, project_id: uuid.UUID | None = None) -> list[UploadOut]:
    q = select(YouTubeUpload).order_by(YouTubeUpload.created_at.desc()).limit(200)
    if project_id is not None:
        q = q.where(YouTubeUpload.project_id == project_id)
    return [await _out(session, u) for u in await session.scalars(q)]


@router.post("/uploads", response_model=UploadOut, status_code=201)
async def create_upload(body: UploadCreate, session: Session, actor: Actor) -> UploadOut:
    """A draft for one finished render (nothing is sent; see /publish)."""
    project = await session.get(Project, body.project_id)
    render = await session.get(Job, body.render_job_id)
    if project is None:
        raise HTTPException(404, "project not found")
    if (render is None or render.kind != "render" or render.status != "succeeded"
            or render.project_id != project.id or not render.result):  # fmt: skip
        raise HTTPException(422, "pick a finished render of this project")
    if render.result.get("file_deleted"):
        raise HTTPException(422, "File của bản render này đã xoá: render lại phiên bản đó.")
    draft = body.draft or await _default_draft(session, project)
    # a new draft always starts with "no" (owner's rule, 2026-12-07): only the owner, in the
    # upload dialog, turns the AI-content declaration on
    draft = draft.model_copy(update={"synthetic_media": False})
    up = YouTubeUpload(project_id=project.id, render_job_id=render.id,
                       version=int(render.result["version"]), status="draft",
                       draft=draft.model_dump(mode="json"),
                       drafted_by=actor, warnings=[])  # fmt: skip
    session.add(up)
    await session.commit()
    await session.refresh(up)
    return await _out(session, up)


async def _editable(session: AsyncSession, upload_id: uuid.UUID) -> YouTubeUpload:
    up = await session.get(YouTubeUpload, upload_id)
    if up is None:
        raise HTTPException(404, "upload not found")
    if up.status not in ("draft", "failed") or up.video_id:
        raise HTTPException(409, "already sent to YouTube: change it in YouTube Studio")
    return up


@router.patch("/uploads/{upload_id}", response_model=UploadOut)
async def update_upload(
    upload_id: uuid.UUID, body: UploadUpdate, session: Session, actor: Actor
) -> UploadOut:
    up = await _editable(session, upload_id)
    draft = body.draft
    if actor == "agent":  # the assistant never changes the AI-content declaration
        keep = bool((up.draft or {}).get("synthetic_media", False))
        draft = draft.model_copy(update={"synthetic_media": keep})
    up.draft, up.drafted_by = draft.model_dump(mode="json"), actor
    await session.commit()
    await session.refresh(up)
    return await _out(session, up)


@router.delete("/uploads/{upload_id}", status_code=204)
async def delete_draft(upload_id: uuid.UUID, session: Session) -> None:
    """Discard a draft (only in the app; never deletes anything on YouTube)."""
    up = await _editable(session, upload_id)
    await session.delete(up)
    await session.commit()


async def approve_and_queue(session: AsyncSession, up: YouTubeUpload) -> None:
    """The owner approved this draft: check it and queue the upload (caller commits). Only
    called from routes that require the app's own click (X-EasyVideo header)."""
    draft = UploadDraft.model_validate(up.draft)
    if problems := upload_problems(draft, datetime.now(UTC)):
        raise HTTPException(422, "; ".join(problems))
    prof = await profiles.for_project(session, get_settings(), up.project_id)
    if not auth.connected(auth.Account(get_settings(), prof.id)):
        raise HTTPException(422, f'hồ sơ "{prof.name}" chưa kết nối kênh YouTube')
    job = new_job("youtube_upload", {"upload_id": str(up.id)}, project_id=up.project_id,
                  max_attempts=3)  # fmt: skip
    session.add(job)
    up.approved, up.approved_at = draft.model_dump(mode="json"), datetime.now(UTC)
    up.status, up.job_id, up.error = "queued", job.id, None


@router.post("/uploads/{upload_id}/publish", response_model=UploadOut, status_code=202)
async def publish_upload(
    upload_id: uuid.UUID,
    body: UploadPublish,
    request: Request,
    session: Session,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> UploadOut:
    """Send the draft to YouTube: the user's approval (proposal §2). Only from the app's own
    page (X-EasyVideo header); the assistant has no tool that reaches this."""
    require_user_click(request, x_easyvideo)
    up = await _editable(session, upload_id)
    await approve_and_queue(session, up)
    await session.commit()
    await session.refresh(up)
    return await _out(session, up)


# ------------------------------------------------------------------ comments (Y4)


async def _comment(session: AsyncSession, comment_id: str) -> YouTubeComment:
    c = await session.get(YouTubeComment, comment_id)
    if c is None:
        raise HTTPException(404, "comment not found")
    return c


@router.get("/comments", response_model=CommentsOut)
async def list_comments(
    session: Session,
    status: str | None = None,
    limit: Annotated[int, Query(le=500)] = 200,
    profile_id: ProfileQ = None,
) -> CommentsOut:
    """The comments of one profile's channel (the default profile when none is given)."""
    acct = await _account(session, profile_id)
    prof = await profiles.get(session, get_settings(), acct.profile_id)
    q = (
        select(YouTubeComment)
        .where(YouTubeComment.profile_id == prof.id)
        .order_by(YouTubeComment.published_at.desc())
        .limit(limit)
    )
    if status:
        q = q.where(YouTubeComment.status.in_(status.split(",")))
    return CommentsOut(
        profile_id=prof.id,
        auto_reply=prof.auto_reply,
        auto_today=await comments.auto_replies_today(session, datetime.now(UTC), prof.id),
        daily_cap=comments.DAILY_CAP, max_age_days=comments.MAX_AGE_DAYS,
        comments=[CommentOut.model_validate(c) for c in await session.scalars(q)],
    )  # fmt: skip


@router.put("/comments/settings", response_model=CommentsOut)
async def comment_settings(
    body: CommentSettingsIn,
    request: Request,
    session: Session,
    profile_id: ProfileQ = None,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> CommentsOut:
    """The "Tự trả lời" switch of one profile: only the owner turns it on, from the app."""
    require_user_click(request, x_easyvideo)
    acct = await _account(session, profile_id)
    prof = await profiles.get(session, get_settings(), acct.profile_id)
    prof.auto_reply = body.auto_reply
    await session.commit()
    return await list_comments(session, None, 1, prof.id)


@router.post("/comments/sync", response_model=JobOut, status_code=202)
async def sync_comments(
    request: Request,
    session: Session,
    assistant: bool = False,
    profile_id: ProfileQ = None,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> Job:
    """Fetch new comments (and, with assistant=true and the switch on, let the assistant
    handle them by the rules)."""
    require_user_click(request, x_easyvideo)
    acct = await _account(session, profile_id)
    if not auth.connected(acct):
        raise HTTPException(422, "hồ sơ này chưa kết nối kênh YouTube")
    payload = {"assistant": assistant, "profile_id": str(acct.profile_id)}
    job = new_job("youtube_comments", payload, max_attempts=1)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job


@router.patch("/comments/{comment_id}", response_model=CommentOut)
async def edit_draft(comment_id: str, body: CommentQueueIn, session: Session) -> YouTubeComment:
    c = await _comment(session, comment_id)
    c.draft_reply, c.reason = body.draft, body.reason
    await session.commit()
    return c


@router.post("/comments/{comment_id}/reply", response_model=CommentOut)
async def owner_reply(
    comment_id: str,
    body: CommentReplyIn,
    request: Request,
    session: Session,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> YouTubeComment:
    """The owner sends a reply (often the assistant's draft, edited)."""
    require_user_click(request, x_easyvideo)
    c = await _comment(session, comment_id)
    try:
        return await comments.send(get_settings(), session, c, body.text, "user", body.evidence)
    except comments.ReplyRefused as e:
        raise HTTPException(422, str(e)) from e
    except (auth.YouTubeAuthError, client.YouTubeApiError) as e:
        raise HTTPException(502, str(e)) from e


@router.post("/comments/{comment_id}/skip", response_model=CommentOut)
async def skip_comment(comment_id: str, session: Session) -> YouTubeComment:
    """Leave it unanswered (only in the app)."""
    c = await _comment(session, comment_id)
    if c.status in ("new", "queued"):
        c.status = "skipped"
        await session.commit()
    return c


@router.post("/comments/{comment_id}/agent-reply", response_model=CommentOut)
async def agent_reply(
    comment_id: str, body: CommentReplyIn, session: Session, actor: Actor
) -> YouTubeComment:
    """The assistant's automatic reply: every limit of the rules §5 applies (switch, daily cap,
    age, one per thread, no links/phones/e-mails); refused → it goes to the owner's queue."""
    c = await _comment(session, comment_id)
    if actor != "agent":
        raise HTTPException(403, "only for the assistant; the owner uses /reply")
    try:
        return await comments.send(get_settings(), session, c, body.text, "agent", body.evidence)
    except comments.ReplyRefused as e:
        c.status, c.draft_reply = "queued", body.text
        c.reason = f"app không cho tự gửi: {e}"
        await session.commit()
        raise HTTPException(422, f"không tự gửi: {e} (đã chuyển sang hàng chờ)") from e
    except (auth.YouTubeAuthError, client.YouTubeApiError) as e:
        raise HTTPException(502, str(e)) from e


@router.post("/comments/{comment_id}/queue", response_model=CommentOut)
async def queue_for_owner(
    comment_id: str, body: CommentQueueIn, session: Session
) -> YouTubeComment:
    """Leave the comment to the owner, with a draft and why."""
    c = await _comment(session, comment_id)
    if c.status in ("new", "queued"):
        c.status, c.draft_reply, c.reason = "queued", body.draft or None, body.reason
        await session.commit()
    return c


@router.get("/videos/{video_id}/context")
async def video_context(
    video_id: str, session: Session, profile_id: ProfileQ = None
) -> dict[str, Any]:
    """What the video says (title, description, spoken lines with times). `profile_id`: whose
    channel to ask (default: the profile its comments belong to, else the default one)."""
    if profile_id is None:
        profile_id = await session.scalar(
            select(YouTubeComment.profile_id).where(YouTubeComment.video_id == video_id).limit(1)
        )
    acct = await _account(session, profile_id)
    try:
        return await comments.video_context(acct, session, video_id)
    except (auth.YouTubeAuthError, client.YouTubeApiError) as e:
        raise HTTPException(502, str(e)) from e


@router.post("/uploads/{upload_id}/thumbnail", response_model=UploadOut)
async def set_upload_thumbnail(
    upload_id: uuid.UUID,
    body: ThumbnailIn,
    request: Request,
    session: Session,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> UploadOut:
    """Set (or set again) the thumbnail of an uploaded video from a frame of its render."""
    require_user_click(request, x_easyvideo)
    up = await session.get(YouTubeUpload, upload_id)
    if up is None or not up.video_id:
        raise HTTPException(404, "no uploaded video for this draft")
    render = await session.get(Job, up.render_job_id)
    if render is None or not render.result:
        raise HTTPException(404, "the render of this upload is gone")
    s = get_settings()
    path = from_data(s, render.result["output_path"])
    if not path.is_file():
        raise HTTPException(
            404, f"File render đã xoá: render lại phiên bản {up.version} để chọn ảnh."
        )
    text = (up.draft or {}).get("thumbnail_text")
    try:
        if text:  # E5e: frame + big words
            jpeg = await thumbnails.thumbnail_jpeg(
                session,
                s,
                up.project_id,
                up.version,
                body.at_ms,
                ThumbnailText.model_validate(text),
            )
        else:
            jpeg = await asyncio.to_thread(upload._frame, s, str(path), body.at_ms)
        prof = await profiles.for_project(session, s, up.project_id)
        await client.set_thumbnail(auth.Account(s, prof.id), up.video_id, jpeg)
    except (
        RuntimeError, thumbnails.ThumbnailError, client.YouTubeApiError, auth.YouTubeAuthError
    ) as e:  # fmt: skip
        raise HTTPException(422, upload.thumbnail_problem(e)) from e
    up.warnings = [w for w in up.warnings if not w.startswith("ảnh thu nhỏ")]
    await session.commit()
    await session.refresh(up)
    return await _out(session, up)


# ------------------------------------------------------------------ channel numbers (G1)


@router.get("/alerts", response_model=list[YouTubeAlertOut])
async def youtube_alerts(session: Session) -> list[YouTubeAlertOut]:
    """Profiles whose YouTube login ran out (the side menu shows a mark until a login)."""
    s = get_settings()
    out = []
    for prof in await session.scalars(select(ChannelProfile).order_by(ChannelProfile.name)):
        since = auth.expired_at(auth.Account(s, prof.id))
        if since is not None:
            out.append(YouTubeAlertOut(profile_id=prof.id, profile_name=prof.name,
                                       expired_at=since, message=auth.EXPIRED_MSG))  # fmt: skip
    return out


@router.get("/stats", response_model=ChannelStatsOut)
async def channel_stats(session: Session, profile_id: ProfileQ = None) -> ChannelStatsOut:
    """The stored numbers of a profile's channel (refreshed daily by the cpu worker)."""
    acct = await _account(session, profile_id)
    ch = await session.get(YouTubeChannelStats, acct.profile_id)
    vids = await session.scalars(
        select(YouTubeVideo)
        .where(YouTubeVideo.profile_id == acct.profile_id)
        .order_by(YouTubeVideo.published_at.desc().nulls_last())
    )
    days = ch.days if ch else []
    totals = {k: float(sum(d.get(k, 0) for d in days))
              for k in ("views", "minutes", "subs_gained", "subs_lost")}  # fmt: skip
    return ChannelStatsOut(
        profile_id=acct.profile_id,
        fetched_at=ch.fetched_at if ch else None,
        analytics_ok=ch.analytics_ok if ch else False,
        error=ch.error if ch else None,
        period_days=stats.PERIOD_DAYS,
        totals=totals,
        days=days,
        traffic=ch.traffic if ch else [],
        videos=[VideoStatsOut.model_validate(v) for v in vids],
        channel=ch.channel if ch else None,
        login_expired_at=auth.expired_at(acct),
    )


@router.post("/stats/sync", response_model=JobOut, status_code=202)
async def sync_stats(session: Session, profile_id: ProfileQ = None) -> Job:
    """Read the numbers again now (read only on YouTube, a few quota units)."""
    acct = await _account(session, profile_id)
    if not auth.connected(acct):
        raise HTTPException(422, auth.not_connected_reason(acct))
    job = new_job("youtube_stats", {"profile_id": str(acct.profile_id)}, max_attempts=2)
    session.add(job)
    await session.commit()
    await session.refresh(job)
    return job
