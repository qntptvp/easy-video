"""Credits for fetched files used in a video (E5f): CC BY asks for them, CC0 does not but a
line is kind. Added to the YouTube description when the video is uploaded."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Asset
from app.services import timeline_service as ts

HEADER = "Âm thanh:"


async def credit_lines(session: AsyncSession, project_id: uuid.UUID, version: int) -> list[str]:
    """One line per fetched file the version uses (main clips and every track), CC BY first."""
    tl = await ts.get_version(session, project_id, version)
    if tl is None:
        return []
    ids = {c.asset_id for c in tl.main.clips} | {i.asset_id for t in tl.tracks for i in t.items}
    rows = list(await session.scalars(select(Asset).where(Asset.id.in_(ids))))
    with_source = [a.source for a in rows if a.source and a.source.get("credit")]
    with_source.sort(key=lambda src: (src.get("license") != "by", src.get("credit", "")))
    return [f"- {src['credit']}" for src in with_source]


def with_credits(description: str, lines: list[str], limit: int = 5000) -> str:
    """The description plus the credit block (once; within YouTube's length limit)."""
    if not lines or HEADER in description:
        return description
    block = "\n".join([HEADER, *lines])
    sep = "\n\n" if description.strip() else ""
    out = f"{description.rstrip()}{sep}{block}"
    return out if len(out) <= limit else description
