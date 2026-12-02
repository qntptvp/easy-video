"""Job handlers. Each must be safe to run again after a crash (write .part, then rename)."""

import os
import shutil
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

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
    unload_models,
)
from app.config import Settings
from app.jobs.queue import new_job
from app.media import tts
from app.media.ffmpeg import CancelFn, FFmpegError, ProgressFn, run_ffmpeg
from app.models import Asset, AssetAnalysis, ChannelProfile, Job, NarrationLine, Voice
from app.operations import random_id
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
from app.services import narration as nar
from app.services import profiles
from app.services import timeline_service as ts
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


async def _drop_older_agent_renders(ctx: JobContext, project_id: uuid.UUID) -> int:
    """The agent's own earlier renders of this project go once its new one is done, unless a
    YouTube draft or a planned Short still needs them; the owner's renders are never touched."""
    from app.services import renders  # imports this module

    n = 0
    async with ctx.sessionmaker() as session:
        old = await session.scalars(select(Job).where(
            Job.project_id == project_id, Job.kind == "render", Job.status == "succeeded",
            Job.id != ctx.job_id))  # fmt: skip
        for job in list(old):
            if (job.payload or {}).get("actor") != "agent" or (job.result or {}).get(
                "file_deleted"
            ):
                continue
            try:
                await renders.delete_output(session, ctx.settings, job)
                n += 1
            except (renders.RenderInUse, LookupError):
                continue
    return n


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
    removed = (
        await _drop_older_agent_renders(ctx, project_id)
        if ctx.payload.get("actor") == "agent"
        else 0
    )
    return {
        "output_path": rel_to_data(s, out),
        "version": version,
        "older_agent_renders_removed": removed,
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


async def load_profile(
    ctx: JobContext, *, project_id: uuid.UUID | None = None, profile_id: str | None = None
) -> ChannelProfile:
    """The channel profile a job works for (its glossary, language…): the given one, the
    project's, or the default."""
    async with ctx.sessionmaker() as session:
        if profile_id:
            return await profiles.get(session, ctx.settings, uuid.UUID(profile_id))
        return await profiles.for_project(session, ctx.settings, project_id)


async def transcribe_asset(ctx: JobContext) -> dict[str, Any]:
    """Speech-to-text (faster-whisper) of one asset. Re-running replaces the transcript.

    payload: asset_id, language? (forced; absent = the profile's language when a project or
    profile is given, else WHISPER_LANGUAGE), project_id? / profile_id? (whose glossary).
    """
    s = ctx.settings
    asset_id: str = ctx.payload["asset_id"]
    pid = ctx.payload.get("project_id")
    profile = await load_profile(ctx, project_id=uuid.UUID(pid) if pid else None,
                                 profile_id=ctx.payload.get("profile_id"))  # fmt: skip
    if "language" in ctx.payload:
        language: str | None = ctx.payload["language"] or None
    elif pid or ctx.payload.get("profile_id"):
        language = profile.language or None
    else:
        language = s.whisper_language or None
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
    gl = profiles.glossary(profile)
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


# ------------------------------------------------------------------ narrate


async def register_audio(
    s: Settings, session: AsyncSession, asset_id: str, wav: Path, name: str
) -> int:
    """Make a generated WAV an ordinary (hidden) asset: original + preview proxy. Returns its
    length in ms. Idempotent: an existing ready asset is reused."""
    existing = await session.get(Asset, asset_id)
    if existing is not None and existing.status == "ready" and existing.probe:
        return int(existing.probe["ref"]["duration_ms"])
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    dst = s.originals_dir / f"{asset_id}.wav"
    os.replace(wav, dst)
    probe = await probe_file(s.ffprobe_bin, dst)
    out_dir = s.derived_dir / asset_id
    out_dir.mkdir(parents=True, exist_ok=True)
    part, proxy = out_dir / "proxy.part.mp4", out_dir / "proxy.mp4"
    await run_ffmpeg(s.ffmpeg_bin, build_proxy_args(dst, part, probe, s.proxy_height))
    os.replace(part, proxy)
    if existing is None:
        existing = Asset(id=asset_id, original_name=name[:200], original_path="",
                         size_bytes=0, status="ready")  # fmt: skip
        session.add(existing)
    existing.original_path = rel_to_data(s, dst)
    existing.size_bytes = dst.stat().st_size
    existing.probe = probe.model_dump(mode="json")
    existing.proxy_path = rel_to_data(s, proxy)
    existing.status = "ready"
    existing.hidden_at = existing.hidden_at or datetime.now(UTC)  # generated: not in the library
    await session.flush()
    return probe.ref.duration_ms


async def narrate(ctx: JobContext) -> dict[str, Any]:
    """Read captions aloud (TTS) and place them on the "Lời đọc" track, in one new version.

    payload: project_id, voice_id (None = the model's own voice), caption_ids (None = all),
    only_stale (only captions never read or edited since), steps (None = TTS_STEPS), actor.
    """
    s = ctx.settings
    pid = uuid.UUID(ctx.payload["project_id"])
    voice_id: str | None = ctx.payload.get("voice_id")
    steps = int(ctx.payload.get("steps") or s.tts_steps)
    actor = ctx.payload.get("actor", "user")
    profile = await load_profile(ctx, project_id=pid)
    gl = profiles.glossary(profile)
    async with ctx.sessionmaker() as session:
        st = await ts.get_state(session, pid)
        rows = {
            r.caption_id: nar.Recorded(r.text, r.item_id, r.over_ms)
            for r in await session.scalars(
                select(NarrationLine).where(NarrationLine.project_id == pid)
            )
        }
        voice_row = await session.get(Voice, voice_id) if voice_id else None
    if voice_id and voice_row is None:
        raise PermanentJobError(f"voice {voice_id} not found")
    voice = (from_data(s, voice_row.sample_path), voice_row.sample_text) if voice_row else None
    voice_tag = f"{voice_id}:{voice_row.sample_path}" if voice_row else "auto"

    ids: list[str] | None = ctx.payload.get("caption_ids")
    if ids is None and ctx.payload.get("only_stale"):
        ids = [c for c, v in nar.statuses(st.timeline, rows).items() if v != "ok"]
    known = {c.id for c in st.timeline.captions.items}
    if ids is not None and (missing := [c for c in ids if c not in known]):
        raise PermanentJobError(f"captions not found: {missing[:5]}")
    replaced = [r.item_id for k, r in rows.items() if r.item_id and (ids is None or k in ids)]
    lines = nar.lines_for(st.timeline, ids, gl.say, replaced)
    if not lines:
        return {"version": st.version, "read": 0, "placed": 0, "squeezed": 0, "too_long": [],
                "skipped": []}  # fmt: skip

    work = s.tmp_dir / "narrate" / str(ctx.job_id)
    audio: dict[str, tuple[str, int]] = {}  # caption id → (asset id, ms)

    def key(ln: nar.Line, forced: int | None = None) -> str:
        return nar.audio_key(s.tts_model, voice_tag, steps, ln.speak, forced)

    async def produce(todo: list[tuple[nar.Line, str, int | None]], lo: float, hi: float) -> None:
        """Read (line, key, forced ms) aloud, unless that audio already exists."""
        need: list[tuple[nar.Line, tts.TTSItem]] = []
        async with ctx.sessionmaker() as session:
            for ln, k, forced in todo:
                a = await session.get(Asset, nar.asset_id_for(k))
                if a is not None and a.status == "ready" and a.probe:
                    audio[ln.caption_id] = (a.id, int(a.probe["ref"]["duration_ms"]))
                else:
                    need.append((ln, tts.TTSItem(k, ln.speak, work / f"{k[:24]}.wav", forced)))
        if not need:
            return
        if unload_models():
            await ctx.progress(lo, "freed the Whisper model for TTS")
        await ctx.progress(lo, f"reading {len(need)} lines aloud (loading the voice model)")
        try:
            await tts.synthesize(s, [it for _, it in need], voice=voice, work=work, steps=steps,
                                 language=profile.language,
                                 on_progress=ctx.progress_fn(lo, hi, "reading aloud"),
                                 should_cancel=ctx.is_cancelled)  # fmt: skip
        except tts.TTSUnavailable as e:
            raise PermanentJobError(str(e)) from e
        async with ctx.sessionmaker() as session:
            for ln, it in need:
                aid = nar.asset_id_for(it.key)
                ms = await register_audio(s, session, aid, it.out, f"Lời đọc: {ln.text}")
                audio[ln.caption_id] = (aid, ms)
            await session.commit()

    await produce([(ln, key(ln), None) for ln in lines], 0.0, 0.75)
    squeeze = {ln.caption_id for ln in lines
               if nar.fit(audio[ln.caption_id][1], ln.room_ms) == "force"}  # fmt: skip
    await produce([(ln, key(ln, nar.forced_ms(ln.room_ms)), nar.forced_ms(ln.room_ms))
                   for ln in lines if ln.caption_id in squeeze], 0.75, 0.95)  # fmt: skip

    # place them on the CURRENT head (the user may have edited while the voice was reading)
    await ctx.progress(0.96, "placing the readings on the timeline")
    wanted = {ln.caption_id: ln for ln in lines}
    for _attempt in range(3):
        async with ctx.sessionmaker() as session:
            st = await ts.get_state(session, pid)
            cur_lines = nar.lines_for(st.timeline, list(wanted), gl.say, replaced)
            now = {ln.caption_id: ln for ln in cur_lines}
            placements: list[nar.Placement] = []
            too_long: list[tuple[nar.Line, int]] = []
            skipped: list[str] = []
            for cid, ln in wanted.items():
                cur = now.get(cid)
                if cur is None or cur.text != ln.text:
                    skipped.append(cid)  # deleted or edited meanwhile: read it next time
                    continue
                aid, ms = audio[cid]
                if ms > cur.room_ms:
                    too_long.append((cur, ms - cur.room_ms))
                    continue
                placements.append(nar.Placement(cur, aid, ms, random_id("itm")))
            ops = nar.build_ops(st.timeline, placements, replaced, random_id("trk"))
            try:
                new_version = (
                    (await ts.apply_ops(session, pid, st.version, ops, actor)).version
                    if ops else st.version
                )  # fmt: skip
            except ts.VersionConflict:
                continue
            for p in placements:
                await session.merge(NarrationLine(
                    project_id=pid, caption_id=p.line.caption_id, text=p.line.text,
                    item_id=p.item_id, asset_id=p.asset_id, voice_id=voice_id,
                    audio_ms=p.audio_ms, over_ms=0))  # fmt: skip
            for ln, over in too_long:
                aid, ms = audio[ln.caption_id]
                await session.merge(NarrationLine(
                    project_id=pid, caption_id=ln.caption_id, text=ln.text, item_id=None,
                    asset_id=aid, voice_id=voice_id, audio_ms=ms, over_ms=over))  # fmt: skip
            await session.commit()
            break
    else:
        raise RuntimeError("the timeline kept changing while placing the readings; try again")
    shutil.rmtree(work, ignore_errors=True)
    return {
        "version": new_version,
        "read": len(lines),
        "placed": len(placements),
        "squeezed": len([p for p in placements if p.line.caption_id in squeeze]),
        "too_long": [{"caption_id": ln.caption_id, "text": ln.text, "over_ms": o}
                     for ln, o in too_long],
        "skipped": skipped,
    }  # fmt: skip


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
    "narrate": Handler(narrate),
}


def clean_tmp(settings: Settings) -> None:
    shutil.rmtree(settings.tmp_dir, ignore_errors=True)
