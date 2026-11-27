"""Channel glossary: GET / PUT the plain-text file (decision 0009)."""

import os

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.analysis.glossary import DEFAULT_GLOSSARY, Glossary, parse_glossary
from app.config import get_settings

router = APIRouter(prefix="/api/glossary", tags=["glossary"])

MAX_CHARS = 20_000


class GlossaryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=MAX_CHARS)


class GlossaryOut(BaseModel):
    text: str
    saved: bool = Field(description="False: not saved yet, `text` is a suggestion")
    terms: list[str]
    fixes: list[tuple[str, str]]
    errors: list[str]
    hotwords_chars: int = Field(description="Very long glossaries are cut by Whisper (~220 tokens)")


def _out(text: str, saved: bool, g: Glossary) -> GlossaryOut:
    return GlossaryOut(
        text=text, saved=saved, terms=list(g.terms), fixes=[(w, r) for w, r in g.fix_rules()],
        errors=list(g.errors), hotwords_chars=len(g.hotwords or ""),
    )  # fmt: skip


@router.get("", response_model=GlossaryOut)
async def get_glossary() -> GlossaryOut:
    path = get_settings().glossary_path
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        return _out(text, True, parse_glossary(text))
    return _out(DEFAULT_GLOSSARY, False, parse_glossary(DEFAULT_GLOSSARY))


@router.put("", response_model=GlossaryOut, responses={422: {"model": GlossaryOut}})
async def put_glossary(body: GlossaryIn) -> GlossaryOut | JSONResponse:
    """Save the glossary. Refused (422, nothing written) when a line is invalid.
    Applies to transcriptions run from now on (re-transcribe to update old ones)."""
    g = parse_glossary(body.text)
    if g.errors:
        return JSONResponse(status_code=422, content=_out(body.text, False, g).model_dump())
    path = get_settings().glossary_path
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(body.text, encoding="utf-8")
    os.replace(part, path)
    return _out(body.text, True, g)
