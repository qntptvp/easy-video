"""Versioned timeline editing. The ONE entry point for changing a project's timeline.

REST handlers call this today; agent tools (phase 3) will call the same functions.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Asset, Project, TimelineVersion
from app.operations import OpContext, apply_operations
from app.schemas.operations import AddItem, InsertClip, Operation
from app.schemas.timeline import AssetRef, OutputSettings, Timeline, empty_timeline
from app.services.migrations import load_timeline

Actor = Literal["user", "agent", "system"]


class ProjectNotFound(Exception):
    pass


class VersionConflict(Exception):
    def __init__(self, base_version: int, head_version: int) -> None:
        super().__init__(f"base_version {base_version} is not head {head_version}")
        self.base_version = base_version
        self.head_version = head_version


class NothingToUndo(Exception):
    pass


@dataclass(frozen=True)
class TimelineState:
    project_id: uuid.UUID
    version: int
    timeline: Timeline
    can_undo: bool
    can_redo: bool


async def _lock_project(session: AsyncSession, project_id: uuid.UUID) -> Project:
    project = await session.scalar(
        select(Project).where(Project.id == project_id).with_for_update()
    )
    if project is None:
        raise ProjectNotFound(str(project_id))
    return project


async def _get_version(
    session: AsyncSession, project_id: uuid.UUID, version: int
) -> TimelineVersion:
    row = await session.get(TimelineVersion, (project_id, version))
    if row is None:  # pragma: no cover - FK guarantees this
        raise RuntimeError(f"missing version {version} of project {project_id}")
    return row


async def _latest_child(session: AsyncSession, project_id: uuid.UUID, version: int) -> int | None:
    v: int | None = await session.scalar(
        select(func.max(TimelineVersion.version)).where(
            TimelineVersion.project_id == project_id,
            TimelineVersion.parent_version == version,
        )
    )
    return v


async def _state(session: AsyncSession, project: Project) -> TimelineState:
    row = await _get_version(session, project.id, project.head_version)
    return TimelineState(
        project_id=project.id,
        version=project.head_version,
        timeline=load_timeline(row.timeline),
        can_undo=row.parent_version is not None,
        can_redo=await _latest_child(session, project.id, project.head_version) is not None,
    )


async def create_project(
    session: AsyncSession,
    name: str,
    output: OutputSettings | None = None,
    profile_id: uuid.UUID | None = None,
) -> TimelineState:
    project = Project(id=uuid.uuid4(), name=name, head_version=1, profile_id=profile_id)
    session.add(project)
    await session.flush()
    session.add(
        TimelineVersion(
            project_id=project.id,
            version=1,
            parent_version=None,
            timeline=empty_timeline(output).model_dump(mode="json"),
            ops=[],
            actor="system",
        )
    )
    await session.commit()
    return TimelineState(project.id, 1, empty_timeline(output), can_undo=False, can_redo=False)


async def get_state(session: AsyncSession, project_id: uuid.UUID) -> TimelineState:
    project = await session.get(Project, project_id)
    if project is None:
        raise ProjectNotFound(str(project_id))
    return await _state(session, project)


async def get_version(
    session: AsyncSession, project_id: uuid.UUID, version: int
) -> Timeline | None:
    row = await session.get(TimelineVersion, (project_id, version))
    return None if row is None else load_timeline(row.timeline)


async def _ready_assets(session: AsyncSession, ops: Sequence[Operation]) -> dict[str, AssetRef]:
    ids = {op.asset_id for op in ops if isinstance(op, InsertClip | AddItem)}
    if not ids:
        return {}
    rows = await session.scalars(select(Asset).where(Asset.id.in_(ids), Asset.status == "ready"))
    return {a.id: AssetRef.model_validate(a.probe["ref"]) for a in rows if a.probe}


async def apply_ops(
    session: AsyncSession,
    project_id: uuid.UUID,
    base_version: int,
    ops: Sequence[Operation],
    actor: Actor = "user",
) -> TimelineState:
    """Apply ops atomically on top of base_version → one new version, which becomes head.

    Raises ProjectNotFound, VersionConflict or OperationError. Nothing is written on error.
    """
    project = await _lock_project(session, project_id)
    if base_version != project.head_version:
        head_version = project.head_version
        await session.rollback()
        raise VersionConflict(base_version, head_version)
    head = await _get_version(session, project_id, project.head_version)
    ctx = OpContext(assets=await _ready_assets(session, ops))
    try:
        new_tl = apply_operations(load_timeline(head.timeline), ops, ctx)
    except Exception:
        await session.rollback()
        raise

    max_v: int = (
        await session.scalar(
            select(func.max(TimelineVersion.version)).where(
                TimelineVersion.project_id == project_id
            )
        )
        or 0
    )
    new_version = max_v + 1
    ops_json: list[Any] = [op.model_dump(mode="json") for op in ops]
    session.add(
        TimelineVersion(
            project_id=project_id,
            version=new_version,
            parent_version=project.head_version,
            timeline=new_tl.model_dump(mode="json"),
            ops=ops_json,
            actor=actor,
        )
    )
    project.head_version = new_version
    await session.commit()
    return TimelineState(project_id, new_version, new_tl, can_undo=True, can_redo=False)


async def undo(
    session: AsyncSession, project_id: uuid.UUID, base_version: int | None = None
) -> TimelineState:
    project = await _lock_project(session, project_id)
    if base_version is not None and base_version != project.head_version:
        head_version = project.head_version
        await session.rollback()
        raise VersionConflict(base_version, head_version)
    head = await _get_version(session, project_id, project.head_version)
    if head.parent_version is None:
        await session.rollback()
        raise NothingToUndo("nothing to undo")
    project.head_version = head.parent_version
    await session.commit()
    return await _state(session, project)


async def redo(
    session: AsyncSession, project_id: uuid.UUID, base_version: int | None = None
) -> TimelineState:
    project = await _lock_project(session, project_id)
    if base_version is not None and base_version != project.head_version:
        head_version = project.head_version
        await session.rollback()
        raise VersionConflict(base_version, head_version)
    child = await _latest_child(session, project_id, project.head_version)
    if child is None:
        await session.rollback()
        raise NothingToUndo("nothing to redo")
    project.head_version = child
    await session.commit()
    return await _state(session, project)
