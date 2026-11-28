"""Make a vertical short from a range of a project: a NEW project built with ordinary ops."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Project
from app.operations.planners import plan_short
from app.schemas.timeline import OutputSettings
from app.services import timeline_service as ts

SHORT_OUTPUT = {"width": 1080, "height": 1920, "fit": "blur"}  # fps: kept from the source


class BadRange(Exception):
    pass


async def create_short(
    session: AsyncSession,
    project_id: uuid.UUID,
    version: int,
    start_ms: int,
    end_ms: int,
    name: str,
) -> ts.TimelineState:
    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        raise ts.ProjectNotFound(f"{project_id} v{version}")
    try:
        ops = plan_short(tl, start_ms, end_ms)
    except ValueError as e:
        raise BadRange(str(e)) from e
    output = OutputSettings.model_validate({**SHORT_OUTPUT, "fps": tl.output.fps})
    source = await session.get(Project, project_id)  # the Short belongs to the same channel
    state = await ts.create_project(session, name, output, source.profile_id if source else None)
    return await ts.apply_ops(session, state.project_id, 1, ops)
