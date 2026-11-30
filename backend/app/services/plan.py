"""The weekly content plan (G2/G3, docs/content-planner-proposal.md, level B).

G2: the assistant fills a week of `plan_items` (Shorts from the library, ideas for the next
video, suggestions for published videos); the owner approves or rejects each line.
G3: an approved Short is built by the app alone (no LLM, CLAUDE.md §4.5), through the same REST
endpoints the editor uses (§4.2): new Short project, silence cut, captions, render, then a
draft upload with its scheduled time. Publishing stays the owner's click (CLAUDE.md §12).
"""

import uuid
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.probe import ProbeResult
from app.models import (
    Asset,
    AssetAnalysis,
    ChannelProfile,
    Job,
    PlanItem,
    Project,
    YouTubeUpload,
)

# chiến lược §3: 1 long video + 3–4 Shorts a week, Shorts spread over the week (local time)
SHORT_SLOTS = ((0, time(18, 0)), (2, time(18, 0)), (4, time(18, 0)), (6, time(10, 0)))
LONG_SLOT = (5, time(10, 0))  # Saturday morning, for the owner's long video
SHORT_MIN_MS, SHORT_MAX_MS = 5_000, 180_000  # YouTube: a Short is at most 3 minutes
MAX_SHORTS_PER_SOURCE = 3  # chiến lược §9: no series of near-identical Shorts
ACTIVE = ("proposed", "approved", "building", "rendering", "built", "published")


class PlanError(Exception):
    """A plan line the app refuses (the message is shown to the owner or the assistant)."""


# ------------------------------------------------------------------ weeks and slots


def week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def target_week(now: datetime) -> date:
    """The week to plan: next week from Friday on, else the current one."""
    local = now.astimezone()
    this = week_start(local.date())
    return this + timedelta(days=7) if local.weekday() >= 4 else this


def _at(week: date, day: int, t: time) -> datetime:
    local_tz = datetime.now().astimezone().tzinfo
    return datetime.combine(week + timedelta(days=day), t, tzinfo=local_tz)


async def free_slots(session: AsyncSession, profile_id: uuid.UUID, week: date) -> list[datetime]:
    """Short slots of the week still free (not past, not taken by a plan line or a draft)."""
    now = datetime.now(UTC)
    taken = {
        p.astimezone(UTC).replace(second=0, microsecond=0)
        for p in await session.scalars(
            select(PlanItem.publish_at).where(
                PlanItem.profile_id == profile_id,
                PlanItem.status.in_(ACTIVE),
                PlanItem.publish_at.is_not(None),
            )
        )
        if p is not None
    }
    for d in await session.scalars(select(YouTubeUpload.draft)):
        if d and d.get("publish_at"):
            taken.add(datetime.fromisoformat(d["publish_at"]).astimezone(UTC).replace(second=0))
    out = []
    for day, t in SHORT_SLOTS:
        at = _at(week, day, t)
        if at > now + timedelta(hours=2) and at.astimezone(UTC) not in taken:
            out.append(at)
    return out


# ------------------------------------------------------------------ the library (for G2)


def _duration_ms(a: Asset) -> int:
    if not a.probe:
        return 0
    return int(ProbeResult.model_validate(a.probe).ref.duration_ms)


async def library(
    session: AsyncSession, profile_id: uuid.UUID, q: str | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    """Video files of the library: length, whether there is a transcript (and its first lines,
    or the lines matching `q`), and how many Shorts are planned from it already."""
    assets = list(
        await session.scalars(
            select(Asset)
            .where(Asset.hidden_at.is_(None), Asset.status == "ready")
            .order_by(Asset.created_at.desc())
            .limit(limit)
        )
    )
    ids = [a.id for a in assets]
    tr = {
        r.asset_id: r.data
        for r in await session.scalars(
            select(AssetAnalysis).where(
                AssetAnalysis.asset_id.in_(ids or [""]), AssetAnalysis.kind == "transcript"
            )
        )
    }
    planned: dict[str, int] = {}
    for aid in await session.scalars(
        select(PlanItem.asset_id).where(
            PlanItem.profile_id == profile_id,
            PlanItem.kind == "short",
            PlanItem.status.in_(ACTIVE),
            PlanItem.asset_id.is_not(None),
        )
    ):
        if aid:
            planned[aid] = planned.get(aid, 0) + 1
    out = []
    needle = (q or "").strip().lower()
    for a in assets:
        ref = ProbeResult.model_validate(a.probe).ref if a.probe else None
        if ref is None or not ref.has_video or ref.still:
            continue
        segs = (tr.get(a.id) or {}).get("segments") or []
        lines = [
            {"start_ms": s["start_ms"], "end_ms": s["end_ms"], "text": s["text"].strip()}
            for s in segs
        ]
        if needle:
            hits = [ln for ln in lines if needle in ln["text"].lower()]
            if not hits and needle not in a.original_name.lower():
                continue
            shown = hits[:20]
        else:
            shown = lines[:3]
        out.append({
            "asset_id": a.id, "name": a.original_name, "duration_ms": ref.duration_ms,
            "vertical": bool(ref.width and ref.height and ref.height > ref.width),
            "has_transcript": a.id in tr, "lines_total": len(lines), "lines": shown,
            "shorts_planned": planned.get(a.id, 0), "added": a.created_at.date().isoformat(),
        })  # fmt: skip
    return out


# ------------------------------------------------------------------ checking a line


async def check_short(session: AsyncSession, item: PlanItem) -> None:
    """A Short line must point to a file or a project, with a sensible, new range."""
    if (item.asset_id is None) == (item.project_id is None):
        raise PlanError("Short cần đúng một nguồn: asset_id (file thư viện) hoặc project_id")
    if item.start_ms is None or item.end_ms is None:
        raise PlanError("Short cần đoạn start_ms–end_ms")
    length = item.end_ms - item.start_ms
    if not SHORT_MIN_MS <= length <= SHORT_MAX_MS:
        raise PlanError(f"Short phải dài {SHORT_MIN_MS // 1000}–{SHORT_MAX_MS // 1000} giây")
    if item.asset_id is not None:
        a = await session.get(Asset, item.asset_id)
        if a is None:
            raise PlanError("không có file này trong thư viện")
        if item.end_ms > _duration_ms(a) + 50:
            raise PlanError("đoạn vượt quá độ dài của file")
    elif await session.get(Project, item.project_id) is None:
        raise PlanError("không có project này")
    src = (
        PlanItem.asset_id == item.asset_id
        if item.asset_id is not None
        else PlanItem.project_id == item.project_id
    )
    others = list(
        await session.scalars(
            select(PlanItem).where(
                src,
                PlanItem.kind == "short",
                PlanItem.status.in_(ACTIVE),
                PlanItem.id != item.id,
            )
        )
    )
    if len(others) >= MAX_SHORTS_PER_SOURCE:
        raise PlanError(f"đã có {MAX_SHORTS_PER_SOURCE} Short từ nguồn này (tránh nội dung lặp)")
    for o in others:
        overlap = min(o.end_ms or 0, item.end_ms) - max(o.start_ms or 0, item.start_ms)
        if overlap > 0.3 * length:
            raise PlanError(f'trùng đoạn với Short "{o.title}"')


# ------------------------------------------------------------------ building (G3)


def _client() -> httpx.AsyncClient:
    """The app's own API, in process: the build uses exactly what the editor uses."""
    from app.main import app  # late: the API imports the job modules

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://app",
        headers={"X-Actor": "agent"},
        timeout=120,
    )


async def _ok(r: httpx.Response) -> Any:
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", r.text)
        except ValueError:
            detail = r.text
        raise PlanError(f"{r.request.method} {r.request.url.path}: {detail}")
    return r.json()


async def _source_project(session: AsyncSession, c: httpx.AsyncClient, item: PlanItem) -> str:
    if item.project_id is not None:
        return str(item.project_id)
    # a library file: one plain project with the whole file, shared by its Shorts
    for other in await session.scalars(
        select(PlanItem).where(PlanItem.asset_id == item.asset_id, PlanItem.id != item.id)
    ):
        pid = (other.result or {}).get("source_project_id")
        if pid and await session.get(Project, uuid.UUID(pid)) is not None:
            return str(pid)
    a = await session.get(Asset, item.asset_id)
    name = f"Nguồn · {a.original_name if a else item.asset_id}"[:200]
    body = {"name": name, "profile_id": str(item.profile_id)}
    p = await _ok(await c.post("/api/projects", json=body))
    ops = {"base_version": p["head_version"], "ops": [{"op": "insert_clip",
                                                       "asset_id": item.asset_id}]}  # fmt: skip
    await _ok(await c.post(f"/api/projects/{p['id']}/timeline/ops", json=ops))
    return str(p["id"])


async def build_short(session: AsyncSession, item: PlanItem) -> dict[str, Any]:
    """Steps 1–3 of G3: the Short project, silence cut, captions. Then the job proofreads the
    captions (plan_job) and `render_short` queues the render; `advance` does the rest."""
    notes: list[str] = []
    async with _client() as c:
        src = await _source_project(session, c, item)
        head = (await _ok(await c.get(f"/api/projects/{src}")))["head_version"]
        body = {"version": head, "start_ms": item.start_ms, "end_ms": item.end_ms,
                "name": item.title[:200] or "Short"}  # fmt: skip
        short = await _ok(await c.post(f"/api/projects/{src}/shorts", json=body))
        sid = short["id"]
        for path, what in (("silence-cut", "cắt khoảng lặng"),
                           ("captions-from-transcript", "phụ đề")):  # fmt: skip
            v = (await _ok(await c.get(f"/api/projects/{sid}/timeline")))["version"]
            r = await c.post(f"/api/projects/{sid}/timeline/{path}", json={"base_version": v})
            if r.status_code >= 400:  # e.g. no analysis or transcript yet: build without it
                notes.append(f"bỏ qua {what}")
    return {"source_project_id": src, "short_project_id": sid, "notes": notes}


async def captions_of(project_id: str) -> tuple[int, list[dict[str, str]]]:
    """(head version, [{id, text}]) of a project's captions, in timeline order."""
    async with _client() as c:
        st = await _ok(await c.get(f"/api/projects/{project_id}/timeline"))
    items = (st["timeline"].get("captions") or {}).get("items") or []
    return st["version"], [{"id": i["id"], "text": i["text"]} for i in items]


async def apply_ops(project_id: str, base_version: int, ops: list[dict[str, Any]]) -> int:
    """One new version made by the assistant (X-Actor: agent, logged like its other edits)."""
    async with _client() as c:
        st = await _ok(await c.post(f"/api/projects/{project_id}/timeline/ops",
                                    json={"base_version": base_version, "ops": ops}))  # fmt: skip
    return int(st["version"])


async def render_short(project_id: str) -> str:
    """Queue the render of the Short's head version; returns the render job id."""
    async with _client() as c:
        job = await _ok(await c.post(f"/api/projects/{project_id}/renders", json={}))
    return str(job["id"])


def _draft(base: dict[str, Any], item: PlanItem, now: datetime) -> dict[str, Any]:
    d = dict(base)
    for k in ("title", "description", "tags"):
        if item.draft and item.draft.get(k):
            d[k] = item.draft[k]
    if not d.get("title"):
        d["title"] = item.title[:100]
    if item.publish_at and item.publish_at > now + timedelta(minutes=30):
        d["publish_at"] = item.publish_at.astimezone(UTC).isoformat()
        d["privacy"] = "private"  # YouTube publishes it at publish_at
    return d


async def _own_draft(session: AsyncSession, res: dict[str, Any]) -> YouTubeUpload | None:
    """The line's upload draft, while it is still a draft (not approved or sent)."""
    if not res.get("upload_id"):
        return None
    up = await session.get(YouTubeUpload, uuid.UUID(res["upload_id"]))
    return up if up is not None and up.status == "draft" else None


async def _published_elsewhere(session: AsyncSession, res: dict[str, Any]) -> YouTubeUpload | None:
    """Another upload of the line's Short project that is already on YouTube."""
    if not res.get("short_project_id"):
        return None
    return await session.scalar(select(YouTubeUpload).where(
        YouTubeUpload.project_id == uuid.UUID(res["short_project_id"]),
        YouTubeUpload.id != uuid.UUID(res["upload_id"]),
        YouTubeUpload.status == "uploaded", YouTubeUpload.video_id.is_not(None),
    ).order_by(YouTubeUpload.created_at.desc()).limit(1))  # fmt: skip


async def advance(session: AsyncSession) -> int:
    """Move built lines forward: render done → draft upload; upload done → published.
    Cheap; called often by the cpu worker. Returns how many lines changed."""
    changed = 0
    now = datetime.now(UTC)
    rows = list(await session.scalars(
        select(PlanItem).where(PlanItem.status.in_(("rendering", "built")))))  # fmt: skip
    for item in rows:
        res = dict(item.result or {})
        if item.status == "rendering":
            job = await session.get(Job, uuid.UUID(res["render_job_id"]))
            if job is None or job.status in ("failed", "cancelled"):
                item.status, item.error = "failed", "render lỗi" + (
                    f": {job.error}" if job and job.error else "")  # fmt: skip
                changed += 1
            elif job.status == "succeeded" and (draft := await _own_draft(session, res)):
                # "Render lại" after the owner edited the Short: same draft, the new file
                draft.render_job_id = job.id
                draft.version = int((job.result or {}).get("version", draft.version))
                item.status, item.error = "built", None
                changed += 1
            elif job.status == "succeeded":
                async with _client() as c:
                    try:
                        up = await _ok(await c.post("/api/youtube/uploads", json={
                            "project_id": res["short_project_id"],
                            "render_job_id": res["render_job_id"]}))  # fmt: skip
                        d = _draft(up["draft"], item, now)
                        await _ok(await c.patch(f"/api/youtube/uploads/{up['id']}",
                                                json={"draft": d}))  # fmt: skip
                    except PlanError as e:
                        item.status, item.error = "failed", str(e)
                        changed += 1
                        continue
                res["upload_id"] = up["id"]
                item.result, item.status, item.error = res, "built", None
                changed += 1
        elif res.get("upload_id"):
            up = await session.get(YouTubeUpload, uuid.UUID(res["upload_id"]))
            if up is not None and up.status == "uploaded" and up.video_id:
                res["video_id"] = up.video_id
                item.result, item.status = res, "published"
                changed += 1
            elif (other := await _published_elsewhere(session, res)) is not None:
                # the owner edited the Short, rendered again and published from a new draft:
                # the plan's draft of the older render is superseded (it only lived in the app)
                if up is not None and up.status == "draft":
                    await session.delete(up)
                res.update(upload_id=str(other.id), video_id=other.video_id,
                           render_job_id=str(other.render_job_id))  # fmt: skip
                item.result, item.status = res, "published"
                changed += 1
    if changed:
        await session.commit()
    return changed


async def profile_prompt_week(
    session: AsyncSession, profile: ChannelProfile, week: date
) -> dict[str, Any]:
    """What the planning job tells the assistant about the week (computed by the app)."""
    slots = await free_slots(session, profile.id, week)
    lines = list(await session.scalars(
        select(PlanItem).where(PlanItem.profile_id == profile.id, PlanItem.week_start == week,
                               PlanItem.status != "rejected")))  # fmt: skip
    return {
        "week_start": week.isoformat(),
        "free_short_slots": [s.isoformat() for s in slots],
        "long_video_slot": _at(week, *LONG_SLOT).isoformat(),
        "already_planned": [{"kind": i.kind, "title": i.title, "status": i.status} for i in lines],
    }
