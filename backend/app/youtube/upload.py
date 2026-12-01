"""Job `youtube_upload`: send one APPROVED upload to YouTube (docs/youtube-proposal.md §4.4).

Only uploads the user approved reach this job (status queued, `approved` set by the publish
endpoint). Safe to run again: the resumable session URL is stored, so a restart asks YouTube how
far it got and continues; a video already created is not created twice.
Captions and thumbnail are best effort: a failure there is a warning, the video stays.
"""

import asyncio
import subprocess
import uuid
from datetime import UTC, datetime
from typing import Any

from app.config import Settings
from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError, from_data
from app.models import Job, YouTubeUpload
from app.schemas.api import UploadDraft, upload_problems
from app.services import captions, credits, profiles, thumbnails
from app.youtube import auth, client


def resource(d: UploadDraft, language: str = "vi") -> dict[str, Any]:
    """The videos.insert body. Privacy is always explicit: YouTube's default would be public."""
    status: dict[str, Any] = {
        "privacyStatus": "private" if d.publish_at else d.privacy,
        "selfDeclaredMadeForKids": bool(d.made_for_kids),
        "containsSyntheticMedia": d.synthetic_media,
    }
    if d.publish_at:
        status["publishAt"] = d.publish_at.isoformat().replace("+00:00", "Z")
    return {
        "snippet": {"title": d.title.strip(), "description": d.description,
                    "tags": d.tags, "categoryId": d.category_id,
                    "defaultLanguage": language, "defaultAudioLanguage": language},
        "status": status,
    }  # fmt: skip


VERIFY_URL = "https://www.youtube.com/verify"


def thumbnail_problem(e: Exception) -> str:
    """A thumbnail failure in words the owner can act on."""
    if isinstance(e, client.YouTubeApiError) and e.status == 403:
        return ("ảnh thu nhỏ: kênh chưa được dùng ảnh thu nhỏ tự chọn. Xác minh số điện thoại "
                f"tại {VERIFY_URL} (YouTube có thể mất tới 24 giờ), rồi bấm \"Đặt ảnh thu nhỏ\" "
                "ở trang YouTube.")  # fmt: skip
    return f"ảnh thu nhỏ: {e}"


def _frame(s: Settings, video: str, at_ms: int) -> bytes:
    """A JPEG of the render at at_ms, 1280 px wide (YouTube thumbnails: under 2 MB)."""
    r = subprocess.run(
        [s.ffmpeg_bin, "-hide_banner", "-loglevel", "error", "-ss", f"{at_ms / 1000:.3f}",
         "-i", video, "-frames:v", "1", "-vf", "scale=1280:-2", "-q:v", "3",
         "-f", "image2", "-c:v", "mjpeg", "-"],
        capture_output=True, timeout=60, check=False,
    )  # fmt: skip
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError(r.stderr.decode(errors="replace")[-300:] or "ffmpeg failed")
    return r.stdout


async def run_upload(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    uid = uuid.UUID(ctx.payload["upload_id"])
    async with ctx.sessionmaker() as session:
        up = await session.get(YouTubeUpload, uid)
        if up is None or up.approved is None:
            raise PermanentJobError("upload not found or not approved")
        if up.video_id and up.status == "uploaded":
            return {"video_id": up.video_id, "already": True}
        render = await session.get(Job, up.render_job_id)
        if render is None or render.status != "succeeded" or not render.result:
            raise PermanentJobError("the render of this upload is gone")
        path = from_data(s, render.result["output_path"])
        draft = UploadDraft.model_validate(up.approved)
        session_url, video_id = up.session_url, up.video_id
        up.status, up.error = "uploading", None
        project_id, version = up.project_id, up.version
        await session.commit()
        profile = await profiles.for_project(session, s, project_id)
        language = profile.language or "vi"
        # E5f: credits of fetched music / sounds the video uses (CC BY asks for them)
        lines = await credits.credit_lines(session, project_id, version)
        draft = draft.model_copy(
            update={"description": credits.with_credits(draft.description, lines)}
        )
    acct = auth.Account(s, profile.id)
    if not path.is_file():
        raise PermanentJobError(f"render file missing: {path.name}")
    if problems := upload_problems(draft, datetime.now(UTC)):
        raise PermanentJobError("; ".join(problems))
    if not auth.connected(acct):
        raise PermanentJobError(f'hồ sơ "{profile.name}" chưa kết nối kênh YouTube')

    size = path.stat().st_size
    progress = ctx.progress_fn(0.02, 0.95, "uploading to YouTube")
    try:
        video: dict[str, Any] | None = None
        start = 0
        if session_url:
            got = await client.uploaded_bytes(acct, session_url, size)
            if isinstance(got, dict):
                video = got
            else:
                start = got
        if video is None and video_id is None:
            if not session_url:
                session_url = await client.start_upload(acct, resource(draft, language), size)
                async with ctx.sessionmaker() as session:
                    row = await session.get(YouTubeUpload, uid)
                    assert row is not None
                    row.session_url = session_url
                    await session.commit()
            video = await client.send_file(acct, session_url, path, start, on_progress=progress,
                                           should_cancel=ctx.is_cancelled)  # fmt: skip
        video_id = video_id or (video or {}).get("id")
    except client.UploadCancelled:
        raise
    except auth.YouTubeAuthError as e:
        raise PermanentJobError(str(e)) from e
    except client.YouTubeApiError as e:
        if e.status in (400, 401, 403):  # quota, policy, bad metadata: retrying will not help
            raise PermanentJobError(str(e)) from e
        raise
    if not video_id:
        raise RuntimeError("YouTube did not return a video id")
    async with ctx.sessionmaker() as session:
        row = await session.get(YouTubeUpload, uid)
        assert row is not None
        row.video_id, row.session_url = video_id, None
        await session.commit()

    warnings: list[str] = []
    if draft.captions:
        await ctx.progress(0.96, "uploading captions")
        async with ctx.sessionmaker() as session:
            srt = await captions.srt(session, project_id, version)
        if srt.strip():
            try:
                await client.insert_caption(acct, video_id, srt.encode("utf-8"), language, "")
            except client.YouTubeApiError as e:
                warnings.append(f"phụ đề: {e}")
    if draft.thumbnail_ms is not None:
        await ctx.progress(0.98, "setting the thumbnail")
        try:
            if draft.thumbnail_text is not None:  # E5e: frame + big words
                async with ctx.sessionmaker() as session:
                    jpeg = await thumbnails.thumbnail_jpeg(
                        session, s, project_id, version, draft.thumbnail_ms, draft.thumbnail_text
                    )
            else:
                jpeg = await asyncio.to_thread(_frame, s, str(path), draft.thumbnail_ms)
            await client.set_thumbnail(acct, video_id, jpeg)
        except (RuntimeError, thumbnails.ThumbnailError, client.YouTubeApiError) as e:
            warnings.append(thumbnail_problem(e))

    async with ctx.sessionmaker() as session:
        row = await session.get(YouTubeUpload, uid)
        assert row is not None
        row.status, row.warnings, row.error = "uploaded", warnings, None
        await session.commit()
    return {"video_id": video_id, "url": f"https://youtu.be/{video_id}", "warnings": warnings}


async def upload_failed(ctx: JobContext, error: str) -> None:
    async with ctx.sessionmaker() as session:
        row = await session.get(YouTubeUpload, uuid.UUID(ctx.payload["upload_id"]))
        if row is not None:
            row.status, row.error = "failed", error[-2000:]
            await session.commit()


# registered here (this module imports app.jobs.handlers, not the other way round);
# app.jobs.worker imports this module so the worker knows the kind
HANDLERS["youtube_upload"] = Handler(run_upload, upload_failed)
