"""POST /api/agent/chat: one message to the assistant, answered as Server-Sent Events.

Runs the user's Claude Code (app.agent.chat) for the length of the request: it is a chat, the
user waits for the answer, so it is not a queued job. A local page of another site cannot start
it: the request must come from an allowed origin (CORS_ORIGINS) and carry a custom header, which
a cross-site form cannot send without a CORS preflight that the API refuses.
"""

import asyncio
import contextlib
import json
import os
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import chat
from app.config import get_settings
from app.db import get_session
from app.models import Project
from app.schemas.api import AgentChatEvent, AgentChatIn

router = APIRouter(prefix="/api/agent", tags=["agent"])
Session = Annotated[AsyncSession, Depends(get_session)]
API_URL = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")


def _check_origin(request: Request, x_easyvideo: str | None) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().cors_origin_list:
        raise HTTPException(403, "origin not allowed")
    if x_easyvideo != "chat":
        raise HTTPException(403, "missing X-EasyVideo header")


@router.post(
    "/chat",
    response_class=StreamingResponse,
    responses={200: {"model": AgentChatEvent, "content": {"text/event-stream": {}}}},
)
async def agent_chat(
    body: AgentChatIn,
    request: Request,
    session: Session,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """Send a message; the answer streams as `data: <AgentChatEvent JSON>` lines. Pass the
    `session_id` of the first answer back to continue the same conversation. With
    `project_id`, the assistant is told which project is open in the editor."""
    _check_origin(request, x_easyvideo)
    message = body.message.strip()
    if body.project_id is not None:
        p = await session.get(Project, body.project_id)
        if p is None:
            raise HTTPException(404, "project not found")
        message = f'[Editor đang mở project "{p.name}" (id {p.id}).]\n\n{message}'
    try:
        run = await asyncio.to_thread(
            chat.Run, message, body.session_id, API_URL, body.model, body.effort
        )
    except (chat.ChatUnavailable, OSError) as e:
        raise HTTPException(503, str(e)) from e

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    def pump() -> None:
        try:
            for ev in run.events():
                loop.call_soon_threadsafe(queue.put_nowait, ev)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    async def stream() -> AsyncIterator[str]:
        task = loop.run_in_executor(None, pump)
        try:
            while (ev := await queue.get()) is not None:
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:  # also when the browser goes away: stop Claude Code
            run.stop()
            with contextlib.suppress(Exception):
                await task

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})  # fmt: skip
