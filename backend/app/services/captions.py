"""Captions from the transcript (one version) and SRT export."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.operations import OperationError
from app.operations.planners import plan_captions_from_transcript
from app.render.captions import caption_events, to_srt
from app.schemas.analysis import CaptionRule
from app.schemas.operations import Operation
from app.services import timeline_service as ts
from app.services.filler_cut import transcripts_for


async def plan(
    session: AsyncSession, project_id: uuid.UUID, version: int, rule: CaptionRule
) -> list[Operation]:
    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        raise ts.ProjectNotFound(f"{project_id} v{version}")
    with_audio = [c.asset_id for c in tl.main.clips if tl.assets[c.asset_id].has_audio]
    return plan_captions_from_transcript(tl, await transcripts_for(session, with_audio), rule)


async def apply(
    session: AsyncSession,
    project_id: uuid.UUID,
    base_version: int,
    rule: CaptionRule,
    actor: ts.Actor = "user",
) -> tuple[int, ts.TimelineState]:
    """Replace all captions with ones made from the transcripts. Returns (count, state)."""
    ops = await plan(session, project_id, base_version, rule)
    count = sum(1 for o in ops if o.op == "add_caption")
    if count == 0:
        raise OperationError("no_op", "no transcribed speech on the timeline")
    return count, await ts.apply_ops(session, project_id, base_version, ops, actor)


async def srt(session: AsyncSession, project_id: uuid.UUID, version: int) -> str:
    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        raise ts.ProjectNotFound(f"{project_id} v{version}")
    return to_srt(caption_events(tl))
