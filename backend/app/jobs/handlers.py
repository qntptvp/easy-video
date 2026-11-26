"""Job handlers. Each must be safe to run again after a crash (write .part, then rename)."""

import os
import shutil
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.analysis.probe import ProbeError, ProbeResult, probe_file
from app.analysis.proxy import build_proxy_args
from app.config import Settings
from app.media.ffmpeg import CancelFn, FFmpegError, ProgressFn, run_ffmpeg
from app.models import Asset
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.services.timeline_service import get_version


class PermanentJobError(Exception):
    """Retrying will not help (bad input). The job fails immediately."""


@dataclass
class JobContext:
    job_id: uuid.UUID
    kind: str
    payload: dict[str, Any]
    attempt: int
    settings: Settings
    sessionmaker: async_sessionmaker[AsyncSession]
    progress: Callable[[float, str | None], Awaitable[None]]
    is_cancelled: CancelFn

    def progress_fn(self, lo: float, hi: float, message: str) -> ProgressFn:
        async def _p(p: float) -> None:
            await self.progress(lo + (hi - lo) * p, message)

        return _p


def rel_to_data(settings: Settings, path: Path) -> str:
    return path.relative_to(settings.data_dir).as_posix()


def from_data(settings: Settings, rel: str) -> Path:
    return settings.data_dir.joinpath(*rel.split("/"))


# ------------------------------------------------------------------ ingest_asset


async def ingest_asset(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    asset_id: str = ctx.payload["asset_id"]
    async with ctx.sessionmaker() as session:
        asset = await session.get(Asset, asset_id)
        if asset is None:
            raise PermanentJobError(f"asset {asset_id} not found")
        src = from_data(s, asset.original_path)
    if not src.is_file():
        raise PermanentJobError(f"original file missing: {src}")

    await ctx.progress(0.02, "probing")
    try:
        probe = await probe_file(s.ffprobe_bin, src)
    except (ProbeError, FFmpegError) as e:  # unreadable file: retrying won't help
        raise PermanentJobError(str(e)) from e

    out_dir = s.derived_dir / asset_id
    out_dir.mkdir(parents=True, exist_ok=True)
    proxy = out_dir / "proxy.mp4"
    part = out_dir / "proxy.part.mp4"
    await run_ffmpeg(
        s.ffmpeg_bin,
        build_proxy_args(src, part, probe, s.proxy_height),
        total_ms=probe.ref.duration_ms,
        on_progress=ctx.progress_fn(0.05, 0.98, "creating preview proxy"),
        should_cancel=ctx.is_cancelled,
    )
    os.replace(part, proxy)

    async with ctx.sessionmaker() as session:
        asset = await session.get(Asset, asset_id)
        if asset is None:
            raise PermanentJobError(f"asset {asset_id} was deleted during ingest")
        asset.probe = probe.model_dump(mode="json")
        asset.proxy_path = rel_to_data(s, proxy)
        asset.status = "ready"
        asset.error = None
        await session.commit()
    return {"asset_id": asset_id, "duration_ms": probe.ref.duration_ms}


async def ingest_asset_failed(ctx: JobContext, error: str) -> None:
    async with ctx.sessionmaker() as session:
        asset = await session.get(Asset, ctx.payload["asset_id"])
        if asset is not None:
            asset.status = "failed"
            asset.error = error[-2000:]
            await session.commit()


# ------------------------------------------------------------------ render


async def render(ctx: JobContext) -> dict[str, Any]:
    s = ctx.settings
    project_id = uuid.UUID(ctx.payload["project_id"])
    version = int(ctx.payload["version"])
    async with ctx.sessionmaker() as session:
        tl = await get_version(session, project_id, version)
        if tl is None:
            raise PermanentJobError(f"project {project_id} has no version {version}")
        if not tl.main.clips:
            raise PermanentJobError("timeline is empty — nothing to render")
        rows = (await session.scalars(select(Asset).where(Asset.id.in_(list(tl.assets))))).all()
    sources: dict[str, RenderSource] = {}
    for a in rows:
        path = from_data(s, a.original_path)
        if not path.is_file() or not a.probe:
            raise PermanentJobError(f"source for asset {a.id} is missing")
        p = ProbeResult.model_validate(a.probe)
        sources[a.id] = RenderSource(path, p.video_stream, p.audio_stream)
    missing = set(tl.assets) - set(sources)
    if missing:
        raise PermanentJobError(f"assets missing from library: {sorted(missing)}")

    out = s.renders_dir / str(project_id) / f"{ctx.job_id}.mp4"
    await ctx.progress(0.0, "rendering")
    outcome = await render_timeline(
        tl,
        sources,
        out,
        s.tmp_dir / "render",
        ffmpeg_bin=s.ffmpeg_bin,
        encoder_pref=s.render_encoder,
        on_progress=ctx.progress_fn(0.0, 0.99, "rendering"),
        should_cancel=ctx.is_cancelled,
    )
    return {
        "output_path": rel_to_data(s, out),
        "version": version,
        "encoder": outcome.encoder,
        "fallback_reason": outcome.fallback_reason,
        "duration_ms": outcome.duration_ms,
        "frames": outcome.frames,
        "chunks": outcome.chunks,
        "size_bytes": out.stat().st_size,
    }


# ------------------------------------------------------------------ registry


@dataclass(frozen=True)
class Handler:
    run: Callable[[JobContext], Awaitable[dict[str, Any]]]
    on_final_failure: Callable[[JobContext, str], Awaitable[None]] | None = None


HANDLERS: dict[str, Handler] = {
    "ingest_asset": Handler(ingest_asset, ingest_asset_failed),
    "render": Handler(render),
}


def clean_tmp(settings: Settings) -> None:
    shutil.rmtree(settings.tmp_dir, ignore_errors=True)
