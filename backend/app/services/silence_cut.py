"""Automatic silence cut: plan from speech analysis, apply as ONE ordinary version."""

import uuid
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AssetAnalysis
from app.operations import OperationError
from app.operations.planners import plan_silence_cuts, speech_with_words
from app.schemas.analysis import SilenceRule, SpeechAnalysis, TranscriptAnalysis
from app.schemas.operations import CutRange
from app.services import timeline_service as ts


class AnalysisMissing(Exception):
    def __init__(self, asset_ids: list[str]) -> None:
        super().__init__(f"no speech analysis yet for assets: {', '.join(asset_ids)}")
        self.asset_ids = asset_ids


async def speech_for(
    session: AsyncSession, asset_ids: Iterable[str]
) -> dict[str, list[tuple[int, int]]]:
    ids = sorted(set(asset_ids))
    rows = await session.scalars(
        select(AssetAnalysis).where(AssetAnalysis.asset_id.in_(ids), AssetAnalysis.kind == "speech")
    )
    found = {r.asset_id: SpeechAnalysis.model_validate(r.data).segments for r in rows}
    missing = [a for a in ids if a not in found]
    if missing:
        raise AnalysisMissing(missing)
    return found


async def plan(
    session: AsyncSession, project_id: uuid.UUID, version: int, rule: SilenceRule
) -> list[CutRange]:
    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        raise ts.ProjectNotFound(f"{project_id} v{version}")
    on_main = {c.asset_id for c in tl.main.clips}  # music on audio tracks needs no analysis
    with_audio = [a for a in on_main if tl.assets[a].has_audio]
    speech = await speech_for(session, with_audio)
    # widen VAD speech with transcript word timings where a transcript exists (no cut into words)
    rows = await session.scalars(
        select(AssetAnalysis).where(
            AssetAnalysis.asset_id.in_(sorted(set(with_audio))), AssetAnalysis.kind == "transcript"
        )
    )
    for r in rows:
        tr = TranscriptAnalysis.model_validate(r.data)
        speech[r.asset_id] = list(speech_with_words(speech[r.asset_id], tr))
    return plan_silence_cuts(tl, speech, rule)


async def apply(
    session: AsyncSession,
    project_id: uuid.UUID,
    base_version: int,
    rule: SilenceRule,
    actor: ts.Actor = "user",
) -> tuple[list[CutRange], ts.TimelineState]:
    ranges = await plan(session, project_id, base_version, rule)
    if not ranges:
        raise OperationError("no_op", "no pause is long enough to cut with this rule")
    state = await ts.apply_ops(session, project_id, base_version, ranges, actor)
    return ranges, state
