"""POST /api/agent/chat: one message to the assistant, answered as Server-Sent Events.

Runs the user's Claude Code (app.agent.chat), or the OpenAI-compatible API the owner set up
(app.agent.openai_chat, decision 0020). It is a chat, not a queued job, but the answer is not
tied to the request: it runs on in `app.agent.chat_runs` when the page goes away, and the page
picks it up again with GET /api/agent/chat/runs/{id}; only the Stop button stops it. A local
page of another site cannot start it: the request must come from an allowed origin
(CORS_ORIGINS) and carry a custom header, which a cross-site form cannot send without a CORS
preflight that the API refuses.
"""

import asyncio
import json
import os
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import chat, chat_runs, openai_chat
from app.config import get_settings
from app.db import get_session
from app.models import Project
from app.schemas.api import (
    AgentChatEvent,
    AgentChatIn,
    AgentLLMIn,
    AgentLLMModelsOut,
    AgentLLMOut,
    AgentLLMTestOut,
)
from app.services import profiles

router = APIRouter(prefix="/api/agent", tags=["agent"])
Session = Annotated[AsyncSession, Depends(get_session)]
API_URL = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")


def _check_origin(request: Request, x_easyvideo: str | None) -> None:
    origin = request.headers.get("origin")
    if origin is not None and origin not in get_settings().cors_origin_list:
        raise HTTPException(403, "origin not allowed")
    if x_easyvideo not in ("chat", "login", "settings"):
        raise HTTPException(403, "missing X-EasyVideo header")


@router.post("/login", status_code=202)
async def claude_login(
    request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> dict[str, str]:
    """Open a window running `claude auth login` (sign in in the browser it opens)."""
    _check_origin(request, x_easyvideo)
    try:
        await asyncio.to_thread(chat.open_login_window)
    except (chat.ChatUnavailable, OSError) as e:
        raise HTTPException(503, str(e)) from e
    return {"status": "opened"}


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
    if body.model != "api":
        auth = await asyncio.to_thread(chat.auth_status)
        if not auth["installed"]:
            raise HTTPException(503, auth["error"] or "không tìm thấy Claude Code")
        if not auth["logged_in"]:
            raise HTTPException(
                503, "Claude Code chưa đăng nhập: vào trang Hệ thống, bấm 'Đăng nhập Claude Code'."
            )
    message = body.message.strip()
    if body.project_id is not None:
        p = await session.get(Project, body.project_id)
        if p is None:
            raise HTTPException(404, "project not found")
        message = f'[Editor đang mở project "{p.name}" (id {p.id}).]\n\n{message}'
    profile = await profiles.for_project(session, get_settings(), body.project_id)
    run: chat.Run | openai_chat.Run
    try:
        if body.model == "api":  # no web tools there: the API has none of Claude Code's
            run = await asyncio.to_thread(
                openai_chat.Run, message, body.session_id, API_URL, profiles.prompt(profile),
                body.api_model,
            )  # fmt: skip
        else:
            run = await asyncio.to_thread(
                chat.Run, message, body.session_id, API_URL, body.model, body.effort,
                profiles.prompt(profile), str(profile.id), True,  # web: the owner watches
            )  # fmt: skip
    except (chat.ChatUnavailable, OSError) as e:
        raise HTTPException(503, str(e)) from e

    r = chat_runs.start(run)
    return _sse(r, 0, {"type": "run", "run_id": r.id})


def _sse(
    r: chat_runs.ChatRun, after: int, first: dict[str, Any] | None = None
) -> StreamingResponse:
    async def stream() -> AsyncIterator[str]:
        if first:
            yield f"data: {json.dumps(first, ensure_ascii=False)}\n\n"
        # the browser going away ends this stream only, not the run
        async for ev in r.follow(after):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache"})  # fmt: skip


def _run(run_id: str) -> chat_runs.ChatRun:
    r = chat_runs.get(run_id)
    if r is None:
        raise HTTPException(404, "không còn lượt trả lời này (app đã khởi động lại?)")
    return r


@router.get(
    "/chat/runs/{run_id}",
    response_class=StreamingResponse,
    responses={200: {"model": AgentChatEvent, "content": {"text/event-stream": {}}}},
)
async def follow_chat(
    run_id: str,
    request: Request,
    after: Annotated[int, Query(ge=0)] = 0,
    x_easyvideo: Annotated[str | None, Header()] = None,
) -> StreamingResponse:
    """The answer of a run from event `after` on (the page came back): same stream as POST."""
    _check_origin(request, x_easyvideo)
    return _sse(_run(run_id), after)


@router.post("/chat/runs/{run_id}/stop", status_code=204)
async def stop_chat(
    run_id: str, request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> None:
    """The Stop button: end the assistant's answer."""
    _check_origin(request, x_easyvideo)
    await asyncio.to_thread(_run(run_id).stop)


# ---------------------------------------------------------------- OpenAI-compatible API (0020)


def _llm_out() -> AgentLLMOut:
    cfg = openai_chat.load_config()
    if cfg is None:
        return AgentLLMOut(configured=False)
    return AgentLLMOut(configured=True, base_url=cfg.base_url, model=cfg.model,
                       format=cfg.format, has_key=openai_chat.api_key() is not None)  # fmt: skip


@router.get("/llm")
async def get_llm() -> AgentLLMOut:
    """The OpenAI or Anthropic-compatible API the chat may use instead of Claude Code."""
    return await asyncio.to_thread(_llm_out)


@router.put("/llm")
async def put_llm(
    body: AgentLLMIn, request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> AgentLLMOut:
    """Save the address, model and key (the key encrypted for this Windows user). The key
    goes to that address on every message: only the owner's page may set it (header)."""
    _check_origin(request, x_easyvideo)
    try:
        await asyncio.to_thread(
            openai_chat.save_config, body.base_url, body.model, body.api_key, body.format
        )
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    return await asyncio.to_thread(_llm_out)


@router.delete("/llm", status_code=204)
async def delete_llm(request: Request, x_easyvideo: Annotated[str | None, Header()] = None) -> None:
    _check_origin(request, x_easyvideo)
    await asyncio.to_thread(openai_chat.delete_config)


@router.post("/llm/test")
async def test_llm(
    request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> AgentLLMTestOut:
    """Ask the saved API one tiny question (no tools): does it answer, and how fast."""
    _check_origin(request, x_easyvideo)
    cfg = openai_chat.load_config()
    if cfg is None:
        raise HTTPException(409, "chưa cài đặt API")
    try:
        sec, reply = await openai_chat.test_connection(cfg, openai_chat.api_key())
    except openai_chat.LLMError as e:
        return AgentLLMTestOut(ok=False, error=str(e))
    return AgentLLMTestOut(ok=True, seconds=round(sec, 1), reply=reply)


@router.get("/llm/models")
async def llm_models(
    request: Request, x_easyvideo: Annotated[str | None, Header()] = None
) -> AgentLLMModelsOut:
    """The models the saved API offers, to pick one in the chat (the key goes with the call)."""
    _check_origin(request, x_easyvideo)
    cfg = openai_chat.load_config()
    if cfg is None:
        raise HTTPException(409, "chưa cài đặt API")
    try:
        return AgentLLMModelsOut(models=await openai_chat.list_models(cfg, openai_chat.api_key()))
    except openai_chat.LLMError as e:
        return AgentLLMModelsOut(error=str(e))
