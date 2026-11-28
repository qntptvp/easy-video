"""Log of the agent's tool calls (CLAUDE.md §4.7). Written by the agent's MCP server."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.models import AgentAction
from app.schemas.api import AgentActionIn, AgentActionOut

router = APIRouter(prefix="/api/agent-actions", tags=["agent"])
Session = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=AgentActionOut, status_code=201)
async def log_action(body: AgentActionIn, session: Session) -> AgentAction:
    row = AgentAction(**body.model_dump())
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


@router.get("", response_model=list[AgentActionOut])
async def list_actions(
    session: Session,
    project_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AgentAction]:
    """Most recent first."""
    q = select(AgentAction).order_by(AgentAction.id.desc()).limit(limit)
    if project_id is not None:
        q = q.where(AgentAction.project_id == project_id)
    return list(await session.scalars(q))
