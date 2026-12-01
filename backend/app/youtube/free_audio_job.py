"""Job `fetch_free_audio` (E5f): download one file from Openverse / Freesound into the library.

The licence is checked again against the catalogue (app.services.free_audio.details); the
file becomes a normal asset with `source` (provider, title, creator, licence, credit line),
then the usual ingest job probes it. Fetching the same file twice gives back the first asset.
"""

import os
from typing import Any

from sqlalchemy import select

from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError, rel_to_data
from app.jobs.queue import KIND_QUEUE, new_job
from app.models import Asset
from app.operations.context import random_id
from app.services import free_audio

KIND_QUEUE["fetch_free_audio"] = "cpu"


async def run_fetch(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    provider, item_id = ctx.payload["provider"], str(ctx.payload["id"])
    async with ctx.sessionmaker() as session:
        same = await session.scalar(
            select(Asset).where(
                Asset.source["provider"].astext == provider, Asset.source["id"].astext == item_id
            )
        )
        if same is not None:
            return {
                "asset_id": same.id,
                "reused": True,
                "credit": (same.source or {}).get("credit"),
            }
    try:
        hit, url = await free_audio.details(s, provider, item_id)
    except free_audio.FreeAudioError as e:
        raise PermanentJobError(str(e)) from e
    await ctx.progress(0.2, "downloading")
    ext = os.path.splitext(url.split("?")[0])[1].lower()
    ext = ext if ext in (".mp3", ".ogg", ".wav", ".flac", ".m4a", ".opus") else ".mp3"
    asset_id = random_id("ast")
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    dest = s.originals_dir / f"{asset_id}{ext}"
    part = dest.with_name(dest.name + ".part")
    try:
        size = await free_audio.download(url, part)
        os.replace(part, dest)
    except free_audio.FreeAudioError as e:
        part.unlink(missing_ok=True)
        raise PermanentJobError(str(e)) from e
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    name = f"{hit.title} — {hit.creator}"[:180] if hit.creator else hit.title[:180]
    async with ctx.sessionmaker() as session:
        session.add(Asset(
            id=asset_id, original_name=f"{name}{ext}", status="pending",
            original_path=rel_to_data(s, dest), size_bytes=size,
            source=free_audio.source_record(hit),
        ))  # fmt: skip
        await session.flush()
        session.add(new_job("ingest_asset", {"asset_id": asset_id}, asset_id=asset_id))
        await session.commit()
    return {"asset_id": asset_id, "reused": False, "credit": free_audio.credit_line(hit)}


HANDLERS["fetch_free_audio"] = Handler(run_fetch)
