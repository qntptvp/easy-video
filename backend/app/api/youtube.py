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
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.actor import Actor
from app.config import get_settings
from app.db import get_session
from app.jobs.handlers import from_data
from app.jobs.queue import new_job
from app.models import Job, Project, YouTubeComment, YouTubeUpload
from app.schemas.api import (
    CommentOut,
    CommentQueueIn,
    CommentReplyIn,
    CommentSettingsIn,
    CommentsOut,
    JobOut,
    ThumbnailIn,
    UploadCreate,
    UploadDraft,
    UploadOut,
    UploadPublish,
    UploadUpdate,
    YouTubeStatusOut,
    upload_problems,
)
from app.youtube import auth, client, comments, upload

router = APIRouter(prefix="/api/youtube", tags=["youtube"])
Session = Annotated[AsyncSession, Depends(get_session)]


def require_user_click(request: Request, x_easyvideo: str | None) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().cors_origin_list:
        raise HTTPException(403, "origin not allowed")
    if x_easyvideo != "youtube":
        raise HTTPException(403, "missing X-EasyVideo: youtube header")


def _channel_file() -> Path:
    return auth.ydir(get_settings()) / "channel.json"


async def _channel(refresh: bool = False) -> dict[str, str] | None:
    """The connected channel, cached in data/youtube/channel.json (not a secret)."""
    s = get_settings()
    f = _channel_file()
    if not refresh and f.is_file():
        cached: dict[str, str] = json.loads(f.read_text("utf-8"))
        return cached
    if not auth.connected(s):
        return None
    ch = await client.my_channel(s)
    if ch:
        f.write_text(json.dumps(ch, ensure_ascii=False), "utf-8")
    return ch


@router.get("/status", response_model=YouTubeStatusOut)
async def youtube_status(refresh: bool = False) -> YouTubeStatusOut:
    """refresh=true reads the channel again (e.g. after verifying it): 1 quota unit."""
    s = get_settings()
    try:
        c = auth.load_client(s)
        client_error = None
    except auth.YouTubeAuthError as e:
        c, client_error = None, str(e)
    login = auth.login_state()
    channel, error = None, client_error
    if auth.connected(s):
        try:
            channel = await _channel(refresh)
        except (auth.YouTubeAuthError, client.YouTubeApiError) as e:
            error = str(e)
    return YouTubeStatusOut(
        has_client=c is not None,
        project_id=c.project_id if c else None,
        connected=auth.connected(s),
        channel_id=channel["id"] if channel else None,
        channel_title=channel["title"] if channel else None,
        verified=(channel.get("long_uploads") == "allowed")
        if channel and channel.get("long_uploads")
        else None,
        login_pending=bool(login and not login.done),
        login_error=login.error if login else None,
        error=error,
    )


@router.post("/client", response_model=YouTubeStatusOut)
async def upload_client(
    request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> YouTubeStatusOut:
    """Store the OAuth client file (client_secret_….json of a 'Desktop app' client)."""
    require_user_click(request, x_easyvideo)
    raw = await request.body()
    if len(raw) > 20_000:
        raise HTTPException(413, "file too large for a client secret")
    try:
        auth.save_client(get_settings(), raw)
    except auth.YouTubeAuthError as e:
        raise HTTPException(422, str(e)) from e
    return await youtube_status()


@router.post("/login")
async def login(
    request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> dict[str, str]:
    """Start signing in: open the returned Google URL; the app catches the redirect itself."""
    require_user_click(request, x_easyvideo)
    _channel_file().unlink(missing_ok=True)
    try:
        st = await asyncio.to_thread(auth.start_login, get_settings())
    except auth.YouTubeAuthError as e:
        raise HTTPException(422, str(e)) from e
    return {"url": st.url}


@router.post("/disconnect", response_model=YouTubeStatusOut)
async def disconnect(
    request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> YouTubeStatusOut:
    require_user_click(request, x_easyvideo)
    await asyncio.to_thread(auth.disconnect, get_settings())
    _channel_file().unlink(missing_ok=True)
    return await youtube_status()


# ------------------------------------------------------------------ uploads (Y2)


async def _out(session: AsyncSession, up: YouTubeUpload) -> UploadOut:
    render = await session.get(Job, up.render_job_id)
    o = UploadOut.model_validate(up)
    o.problems = (
        upload_problems(o.draft, datetime.now(UTC)) if up.status in ("draft", "failed") else []
    )
    o.render_duration_ms = (render.result or {}).get("duration_ms") if render else None
    return o


def _default_draft(project: Project) -> UploadDraft:
    return UploadDraft(title=project.name[:100].replace("<", "").replace(">", ""))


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
    up = YouTubeUpload(project_id=project.id, render_job_id=render.id,
                       version=int(render.result["version"]), status="draft",
                       draft=(body.draft or _default_draft(project)).model_dump(mode="json"),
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
    up.draft, up.drafted_by = body.draft.model_dump(mode="json"), actor
    await session.commit()
    await session.refresh(up)
    return await _out(session, up)


@router.delete("/uploads/{upload_id}", status_code=204)
async def delete_draft(upload_id: uuid.UUID, session: Session) -> None:
    """Discard a draft (only in the app; never deletes anything on YouTube)."""
    up = await _editable(session, upload_id)
    await session.delete(up)
    await session.commit()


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
    draft = UploadDraft.model_validate(up.draft)
    if problems := upload_problems(draft, datetime.now(UTC)):
        raise HTTPException(422, "; ".join(problems))
    if not auth.connected(get_settings()):
        raise HTTPException(422, "chưa kết nối YouTube")
    job = new_job("youtube_upload", {"upload_id": str(up.id)}, project_id=up.project_id,
                  max_attempts=3)  # fmt: skip
    session.add(job)
    up.approved, up.approved_at = draft.model_dump(mode="json"), datetime.now(UTC)
    up.status, up.job_id, up.error = "queued", job.id, None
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
    session: Session, status: str | None = None, limit: Annotated[int, Query(le=500)] = 200
) -> CommentsOut:
    q = select(YouTubeComment).order_by(YouTubeComment.published_at.desc()).limit(limit)
    if status:
        q = q.where(YouTubeComment.status.in_(status.split(",")))
    s = get_settings()
    return CommentsOut(
        auto_reply=comments.auto_reply_on(s),
        auto_today=await comments.auto_replies_today(session, datetime.now(UTC)),
        daily_cap=comments.DAILY_CAP, max_age_days=comments.MAX_AGE_DAYS,
        comments=[CommentOut.model_validate(c) for c in await session.scalars(q)],
    )  # fmt: skip


@router.put("/comments/settings", response_model=CommentsOut)
async def comment_settings(
    body: CommentSettingsIn,
    request: Request,
    session: Session,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> CommentsOut:
    """The "Tự trả lời" switch: only the owner turns it on, from the app."""
    require_user_click(request, x_easyvideo)
    comments.set_auto_reply(get_settings(), body.auto_reply)
    return await list_comments(session, None, 1)


@router.post("/comments/sync", response_model=JobOut, status_code=202)
async def sync_comments(
    request: Request,
    session: Session,
    assistant: bool = False,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> Job:
    """Fetch new comments (and, with assistant=true and the switch on, let the assistant
    handle them by the rules)."""
    require_user_click(request, x_easyvideo)
    if not auth.connected(get_settings()):
        raise HTTPException(422, "chưa kết nối YouTube")
    job = new_job("youtube_comments", {"assistant": assistant}, max_attempts=1)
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
async def video_context(video_id: str, session: Session) -> dict[str, Any]:
    """What the video says (title, description, spoken lines with times)."""
    try:
        return await comments.video_context(get_settings(), session, video_id)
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
        raise HTTPException(404, "render file missing")
    try:
        jpeg = await asyncio.to_thread(upload._frame, s, str(path), body.at_ms)
        await client.set_thumbnail(s, up.video_id, jpeg)
    except (RuntimeError, client.YouTubeApiError, auth.YouTubeAuthError) as e:
        raise HTTPException(422, upload.thumbnail_problem(e)) from e
    up.warnings = [w for w in up.warnings if not w.startswith("ảnh thu nhỏ")]
    await session.commit()
    await session.refresh(up)
    return await _out(session, up)
