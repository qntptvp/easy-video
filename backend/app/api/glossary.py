"""Glossary of a channel profile: GET / PUT its plain text (decision 0009, channel profiles).

`profile_id` omitted: the default profile (the editor passes the open project's profile).
"""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.glossary import Glossary, parse_glossary
from app.config import get_settings
from app.db import get_session
from app.services import profiles

router = APIRouter(prefix="/api/glossary", tags=["glossary"])
Session = Annotated[AsyncSession, Depends(get_session)]

MAX_CHARS = 20_000


class GlossaryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=MAX_CHARS)


class GlossaryOut(BaseModel):
    profile_id: uuid.UUID
    text: str
    saved: bool = Field(description="False: not saved yet, `text` is a suggestion")
    terms: list[str]
    fixes: list[tuple[str, str]]
    errors: list[str]
    hotwords_chars: int = Field(description="Very long glossaries are cut by Whisper (~220 tokens)")


def _out(pid: uuid.UUID, text: str, saved: bool, g: Glossary) -> GlossaryOut:
    return GlossaryOut(
        profile_id=pid, text=text, saved=saved, terms=list(g.terms),
        fixes=[(w, r) for w, r in g.fix_rules()], errors=list(g.errors),
        hotwords_chars=len(g.hotwords or ""),
    )  # fmt: skip


@router.get("", response_model=GlossaryOut)
async def get_glossary(session: Session, profile_id: uuid.UUID | None = None) -> GlossaryOut:
    p = await profiles.get(session, get_settings(), profile_id)
    text, saved = profiles.glossary_text(p)
    return _out(p.id, text, saved, parse_glossary(text))


@router.put("", response_model=GlossaryOut, responses={422: {"model": GlossaryOut}})
async def put_glossary(
    body: GlossaryIn, session: Session, profile_id: uuid.UUID | None = None
) -> GlossaryOut | JSONResponse:
    """Save the glossary. Refused (422, nothing written) when a line is invalid.
    Applies to transcriptions run from now on (re-transcribe to update old ones)."""
    p = await profiles.get(session, get_settings(), profile_id)
    g = parse_glossary(body.text)
    if g.errors:
        return JSONResponse(status_code=422, content=_out(p.id, body.text, False, g)
                            .model_dump(mode="json"))  # fmt: skip
    p.glossary_text = body.text
    await session.commit()
    return _out(p.id, body.text, True, g)
