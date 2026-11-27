"""Text templates for new text elements (the same list for the UI and the agent)."""

from fastapi import APIRouter

from app.schemas.timeline import TITLE_FONTS
from app.schemas.title_presets import TITLE_PRESETS, TitlePreset

router = APIRouter(prefix="/api/title-presets", tags=["titles"])


@router.get("", response_model=list[TitlePreset])
async def list_title_presets() -> list[TitlePreset]:
    return list(TITLE_PRESETS)


@router.get("/fonts", response_model=list[str])
async def list_title_fonts() -> list[str]:
    """Fonts a text element may use (installed with Windows, complete for Vietnamese)."""
    return list(TITLE_FONTS)
