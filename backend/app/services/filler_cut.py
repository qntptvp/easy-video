"""Automatic filler-word cut: plan from transcripts, apply as ONE ordinary version."""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AssetAnalysis
from app.operations import OperationError
from app.operations.planners import plan_filler_cuts
from app.schemas.analysis import FillerRule, TranscriptAnalysis
from app.schemas.operations import CutRange
from app.services import timeline_service as ts


class TranscriptMissing(Exception):
    def __init__(self, asset_ids: list[str]) -> None:
        super().__init__(f"no transcript yet for assets: {', '.join(asset_ids)}")
        self.asset_ids = asset_ids


async def transcripts_for(
    session: AsyncSession, asset_ids: Iterable[str]
) -> dict[str, TranscriptAnalysis]:
    """Transcripts of the given assets. Raises TranscriptMissing for assets that have speech
    (per VAD) but no transcript yet; assets without speech are simply left out."""
    ids = sorted(set(asset_ids))
    rows = list(
        await session.scalars(
            select(AssetAnalysis).where(
                AssetAnalysis.asset_id.in_(ids), AssetAnalysis.kind.in_(("transcript", "speech"))
            )
        )
    )
    found = {
        r.asset_id: TranscriptAnalysis.model_validate(r.data)
        for r in rows
        if r.kind == "transcript"
    }
    speechless = {r.asset_id for r in rows if r.kind == "speech" and not r.data.get("segments")}
    missing = [a for a in ids if a not in found and a not in speechless]
    if missing:
        raise TranscriptMissing(missing)
    return found


async def plan(
    session: AsyncSession, project_id: uuid.UUID, version: int, rule: FillerRule
) -> list[CutRange]:
    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        raise ts.ProjectNotFound(f"{project_id} v{version}")
    with_audio = [c.asset_id for c in tl.main.clips if tl.assets[c.asset_id].has_audio]
    return plan_filler_cuts(tl, await transcripts_for(session, with_audio), rule)


async def apply(
    session: AsyncSession,
    project_id: uuid.UUID,
    base_version: int,
    rule: FillerRule,
    actor: ts.Actor = "user",
) -> tuple[list[CutRange], ts.TimelineState]:
    ranges = await plan(session, project_id, base_version, rule)
    if not ranges:
        raise OperationError("no_op", "no filler word found on the timeline")
    state = await ts.apply_ops(session, project_id, base_version, ranges, actor)
    return ranges, state
