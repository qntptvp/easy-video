"""Job `import_local` (decision 0018): copy one media file from the owner's disk into the library.

The path was checked by the API (app.services.local_files) and is checked again here. The copy
goes to data/originals; the original is only read. Then the usual ingest job probes it, makes
the preview, and analysis and transcription follow. The same file (path, size, time) imported
again gives back the first asset.
"""

import asyncio
import os
import shutil
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.jobs.handlers import HANDLERS, Handler, JobContext, PermanentJobError, rel_to_data
from app.jobs.queue import KIND_QUEUE, new_job
from app.models import Asset
from app.operations.context import random_id
from app.services import local_files

KIND_QUEUE["import_local"] = "cpu"


async def find_same(session: Any, rec: dict[str, Any]) -> Asset | None:
    """An asset imported earlier from this very file (unchanged since)."""
    rows = await session.scalars(
        select(Asset).where(
            Asset.source["provider"].astext == "local", Asset.source["path"].astext == rec["path"]
        )
    )
    for a in rows:
        src = a.source or {}
        if src.get("size") == rec["size"] and src.get("mtime") == rec["mtime"]:
            return a  # type: ignore[no-any-return]
    return None


async def run_import(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    try:
        src = local_files.check(s, ctx.payload["path"], want_dir=False)
    except local_files.LocalFileError as e:
        raise PermanentJobError(str(e)) from e
    rec = local_files.source_record(src)
    async with ctx.sessionmaker() as session:
        same = await find_same(session, rec)
        if same is not None:
            if same.hidden_at is not None:  # removed from the library earlier: back in
                same.hidden_at = None
                await session.commit()
            return {"asset_id": same.id, "reused": True}

    await ctx.progress(0.05, "copying")
    asset_id = random_id("ast")
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    ext = src.suffix.lower()
    dest = s.originals_dir / f"{asset_id}{ext}"
    part = dest.with_name(dest.name + ".part")
    try:
        await asyncio.to_thread(shutil.copyfile, src, part)
        os.replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    async with ctx.sessionmaker() as session:
        session.add(Asset(
            id=asset_id, original_name=src.name[:500], status="pending",
            original_path=rel_to_data(s, dest), size_bytes=Path(dest).stat().st_size,
            source=rec,
        ))  # fmt: skip
        await session.flush()
        session.add(new_job("ingest_asset", {"asset_id": asset_id}, asset_id=asset_id))
        await session.commit()
    return {"asset_id": asset_id, "reused": False}


HANDLERS["import_local"] = Handler(run_import)
