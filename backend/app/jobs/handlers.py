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

from app.analysis.glossary import Glossary, parse_glossary
from app.analysis.probe import ProbeError, ProbeResult, probe_file
from app.analysis.proxy import build_proxy_args
from app.analysis.scenes import detect_scenes
from app.analysis.speech import detect_speech
from app.analysis.thumbnails import make_thumbnails
from app.analysis.transcribe import (
    TranscriptionUnavailable,
    decode_audio,
    load_model,
    resolve_runtime,
    run_transcription,
)
from app.config import Settings
from app.jobs.queue import new_job
from app.media.ffmpeg import CancelFn, FFmpegError, ProgressFn, run_ffmpeg
from app.models import Asset, AssetAnalysis, Job
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.analysis import (
    SceneParams,
    SpeechAnalysis,
    SpeechParams,
    ThumbnailParams,
    TranscriptAnalysis,
    TranscriptParams,
)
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
    if probe.ref.still:
        # preview of a still: a PNG (keeps transparency for logos), plus the library poster
        proxy = out_dir / "proxy.png"
        part = out_dir / "proxy.part.png"
        h = min(probe.ref.height or s.proxy_height, s.proxy_height * 2)
        await run_ffmpeg(s.ffmpeg_bin, ["-i", str(src), "-frames:v", "1", "-vf", f"scale=-2:{h}",
                                        "-f", "image2", "-c:v", "png", str(part)])  # fmt: skip
        os.replace(part, proxy)
        poster_part = out_dir / "poster.part.jpg"
        await run_ffmpeg(s.ffmpeg_bin, ["-i", str(src), "-frames:v", "1", "-vf",
                                        "scale=-2:360,format=yuvj420p", "-f", "image2",
                                        str(poster_part)])  # fmt: skip
        os.replace(poster_part, out_dir / "poster.jpg")
    else:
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
        # phase 2: local analysis (speech/silence, scene changes) runs as its own cpu job;
        # a still image has nothing to analyse
        if not probe.ref.still:
            session.add(new_job("analyze_asset", {"asset_id": asset_id}, asset_id=asset_id))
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
        speech_by_asset: dict[str, list[tuple[int, int]]] = {}
        if any(t.ducking for t in tl.tracks):
            for an in await session.scalars(
                select(AssetAnalysis).where(
                    AssetAnalysis.asset_id.in_(list(tl.assets)), AssetAnalysis.kind == "speech"
                )
            ):
                speech_by_asset[an.asset_id] = SpeechAnalysis.model_validate(an.data).segments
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
        speech_by_asset=speech_by_asset,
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
        # captions of this version (the SRT to upload with this file; 0 = none)
        "captions": len(tl.captions.items),
        "captions_burnt": bool(tl.captions.items) and not tl.captions.muted,
    }


# ------------------------------------------------------------------ analyze_asset


async def analyze_asset(ctx: JobContext) -> dict[str, Any]:
    """Speech segments (Silero VAD) and scene changes for one asset. Re-running replaces them."""
    s = ctx.settings
    asset_id: str = ctx.payload["asset_id"]
    async with ctx.sessionmaker() as session:
        asset = await session.get(Asset, asset_id)
        if asset is None or asset.status != "ready" or not asset.probe:
            raise PermanentJobError(f"asset {asset_id} is not ready")
        probe = ProbeResult.model_validate(asset.probe)
        src = from_data(s, asset.original_path)
        proxy = from_data(s, asset.proxy_path) if asset.proxy_path else None

    results: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    if probe.video_stream is not None:
        await ctx.progress(0.01, "extracting thumbnails")
        tp = ThumbnailParams()
        frames_src = proxy if proxy is not None and proxy.is_file() else src
        sheet = await make_thumbnails(
            s.ffmpeg_bin, frames_src, s.derived_dir / asset_id, probe.ref.duration_ms,
            probe.ref.width, probe.ref.height, tp, should_cancel=ctx.is_cancelled,
        )  # fmt: skip
        results["thumbnails"] = (tp.model_dump(), sheet.model_dump(mode="json"))
    if probe.audio_stream is not None:
        sp = SpeechParams()
        speech = await detect_speech(
            s.ffmpeg_bin, src, probe.audio_stream, probe.ref.duration_ms,
            s.tmp_dir / "analyze" / str(ctx.job_id), sp,
            on_progress=ctx.progress_fn(0.05, 0.8, "detecting speech"),
            should_cancel=ctx.is_cancelled,
        )  # fmt: skip
        results["speech"] = (sp.model_dump(), speech.model_dump(mode="json"))
    if probe.video_stream is not None:
        await ctx.progress(0.85, "detecting scene changes")
        scp = SceneParams()
        if proxy is not None and proxy.is_file():
            scenes = await detect_scenes(s.ffmpeg_bin, proxy, 0, scp)  # proxy: video is stream 0
        else:
            scenes = await detect_scenes(s.ffmpeg_bin, src, probe.video_stream, scp)
        results["scenes"] = (scp.model_dump(), scenes.model_dump(mode="json"))

    async with ctx.sessionmaker() as session:
        if await session.get(Asset, asset_id) is None:
            raise PermanentJobError(f"asset {asset_id} was deleted during analysis")
        for kind, (params, data) in results.items():
            await save_analysis(session, asset_id, kind, params, data)
        has_speech = "speech" in results and bool(results["speech"][1]["segments"])
        if s.transcribe_auto and has_speech and await needs_transcript(session, asset_id):
            # low priority (8 > default 5): a render the user asked for runs first on the gpu
            session.add(
                new_job("transcribe_asset", {"asset_id": asset_id}, asset_id=asset_id, priority=8)
            )
        await session.commit()
    return {
        "asset_id": asset_id,
        "speech_segments": len(results["speech"][1]["segments"]) if "speech" in results else None,
        "scene_cuts": len(results["scenes"][1]["cuts_ms"]) if "scenes" in results else None,
        "thumbnails": results["thumbnails"][1]["count"] if "thumbnails" in results else None,
    }


async def save_analysis(
    session: AsyncSession, asset_id: str, kind: str, params: dict[str, Any], data: dict[str, Any]
) -> None:
    row = await session.get(AssetAnalysis, (asset_id, kind))
    if row is None:
        session.add(AssetAnalysis(asset_id=asset_id, kind=kind, params=params, data=data))
    else:
        row.params, row.data = params, data


ACTIVE = ("queued", "running", "waiting_quota")


async def needs_transcript(session: AsyncSession, asset_id: str) -> bool:
    """No transcript yet and none on the way (re-running analysis must not re-transcribe)."""
    if await session.get(AssetAnalysis, (asset_id, "transcript")) is not None:
        return False
    active = await session.scalar(
        select(Job.id).where(
            Job.kind == "transcribe_asset", Job.asset_id == asset_id, Job.status.in_(ACTIVE)
        )
    )
    return active is None


# ------------------------------------------------------------------ transcribe_asset


def load_glossary(s: Settings) -> Glossary:
    """The channel glossary (DATA_DIR/glossary.txt); empty if not saved yet."""
    path = s.glossary_path
    if not path.is_file():
        return Glossary()
    return parse_glossary(path.read_text(encoding="utf-8"))


async def transcribe_asset(ctx: JobContext) -> dict[str, Any]:
    """Speech-to-text (faster-whisper) of one asset. Re-running replaces the transcript.

    payload: asset_id, language? (overrides WHISPER_LANGUAGE; absent = use the setting).
    """
    s = ctx.settings
    asset_id: str = ctx.payload["asset_id"]
    language: str | None = ctx.payload.get("language", s.whisper_language) or None
    async with ctx.sessionmaker() as session:
        asset = await session.get(Asset, asset_id)
        if asset is None or asset.status != "ready" or not asset.probe:
            raise PermanentJobError(f"asset {asset_id} is not ready")
        probe = ProbeResult.model_validate(asset.probe)
        src = from_data(s, asset.original_path)
        speech_row = await session.get(AssetAnalysis, (asset_id, "speech"))
    if probe.audio_stream is None:
        raise PermanentJobError(f"asset {asset_id} has no audio")
    duration = probe.ref.duration_ms
    try:
        rt = resolve_runtime(
            s.whisper_device, s.whisper_model, s.whisper_cpu_model, s.whisper_compute_type
        )
    except TranscriptionUnavailable as e:
        raise PermanentJobError(str(e)) from e
    gl = load_glossary(s)
    params = TranscriptParams(
        model=rt.model, device=rt.device, compute_type=rt.compute_type,
        language=language, beam_size=s.whisper_beam_size,
        hotwords=gl.hotwords, fixes=[(w, r) for w, r in gl.fix_rules()],
    )  # fmt: skip

    no_speech = (
        speech_row is not None and not SpeechAnalysis.model_validate(speech_row.data).segments
    )
    if no_speech:  # VAD found nothing: don't load the model at all
        result = TranscriptAnalysis(duration_ms=duration, language=None, segments=[])
    else:
        work = s.tmp_dir / "transcribe" / str(ctx.job_id)
        audio = await decode_audio(
            s.ffmpeg_bin, src, probe.audio_stream, duration, work,
            on_progress=ctx.progress_fn(0.0, 0.04, "decoding audio"),
            should_cancel=ctx.is_cancelled,
        )  # fmt: skip
        await ctx.progress(0.05, f"loading {rt.model} on {rt.device} (first run downloads it)")
        model = await load_model(rt, s.models_dir)
        result = await run_transcription(
            model, audio, params, duration,
            on_progress=ctx.progress_fn(0.1, 0.99, f"transcribing ({rt.model}, {rt.device})"),
            should_cancel=ctx.is_cancelled,
        )  # fmt: skip

    async with ctx.sessionmaker() as session:
        if await session.get(Asset, asset_id) is None:
            raise PermanentJobError(f"asset {asset_id} was deleted during transcription")
        await save_analysis(
            session, asset_id, "transcript", params.model_dump(), result.model_dump(mode="json")
        )
        await session.commit()
    return {
        "asset_id": asset_id,
        "model": rt.model,
        "device": rt.device,
        "language": result.language,
        "segments": len(result.segments),
        "words": sum(len(x.words) for x in result.segments),
        "skipped_no_speech": no_speech,
    }


# ------------------------------------------------------------------ registry


@dataclass(frozen=True)
class Handler:
    run: Callable[[JobContext], Awaitable[dict[str, Any]]]
    on_final_failure: Callable[[JobContext, str], Awaitable[None]] | None = None


HANDLERS: dict[str, Handler] = {
    "ingest_asset": Handler(ingest_asset, ingest_asset_failed),
    "analyze_asset": Handler(analyze_asset),
    "render": Handler(render),
    "transcribe_asset": Handler(transcribe_asset),
}


def clean_tmp(settings: Settings) -> None:
    shutil.rmtree(settings.tmp_dir, ignore_errors=True)
