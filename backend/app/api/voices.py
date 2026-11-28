"""Voices for text-to-speech (docs/narration-proposal.md N2b) and whether TTS is installed."""

import asyncio
import subprocess
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import get_session
from app.jobs.handlers import from_data, rel_to_data
from app.models import Asset, AssetAnalysis, Project, Voice
from app.operations import random_id
from app.schemas.analysis import TranscriptAnalysis
from app.schemas.api import TTSStatusOut, VoiceCreate, VoiceOut
from app.services import timeline_service as ts

router = APIRouter(tags=["voices"])
Session = Annotated[AsyncSession, Depends(get_session)]

MIN_SAMPLE_MS, MAX_SAMPLE_MS = 3000, 15000


@router.get("/api/tts/status", response_model=TTSStatusOut)
async def tts_status() -> TTSStatusOut:
    s = get_settings()
    return TTSStatusOut(
        installed=s.tts_installed, model=s.tts_model, steps=s.tts_steps,
        hint=None if s.tts_installed else "Chưa cài giọng đọc: chạy `cd tts; uv sync` (~5GB).",
    )  # fmt: skip


@router.get("/api/voices", response_model=list[VoiceOut])
async def list_voices(session: Session) -> list[Voice]:
    return list(await session.scalars(select(Voice).order_by(Voice.created_at)))


async def _source_range(session: AsyncSession, body: VoiceCreate) -> tuple[str, int, int]:
    """(asset id, source start, source end) of the sample."""
    if (body.project_id is None) == (body.asset_id is None):
        raise HTTPException(422, "give either project_id (timeline range) or asset_id")
    if body.asset_id is not None:
        return body.asset_id, body.start_ms, body.end_ms
    assert body.project_id is not None
    if await session.get(Project, body.project_id) is None:
        raise HTTPException(404, "project not found")
    tl = (await ts.get_state(session, body.project_id)).timeline
    for p in tl.placed():
        if p.start_ms <= body.start_ms < p.end_ms:
            if body.end_ms > p.end_ms:
                raise HTTPException(422, "the sample must lie inside one clip")
            off = p.clip.in_ms - p.start_ms
            return p.clip.asset_id, body.start_ms + off, body.end_ms + off
    raise HTTPException(422, f"no clip at {body.start_ms} ms")


EDGE_MS = 100  # a word may stick out this much at either end and still count as said


def _said(tr: TranscriptAnalysis, start: int, end: int) -> str:
    """Words WHOLLY inside the sample: a half-cut word at an edge would not match the audio."""
    words = [w.text.strip() for seg in tr.segments for w in seg.words
             if w.start_ms >= start - EDGE_MS and w.end_ms <= end + EDGE_MS
             and w.text.strip()]  # fmt: skip
    return " ".join(words)


def _extract(ffmpeg: str, src: str, dst: str, start_ms: int, dur_ms: int) -> None:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start_ms / 1000:.3f}",
           "-t", f"{dur_ms / 1000:.3f}", "-i", src, "-vn", "-ac", "1", "-ar", "24000",
           dst]  # fmt: skip
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
    if r.returncode != 0:
        raise HTTPException(500, f"ffmpeg failed: {r.stderr.strip()[-300:]}")


@router.post("/api/voices", response_model=VoiceOut, status_code=201)
async def create_voice(body: VoiceCreate, session: Session) -> Voice:
    """Cut a voice sample (mono WAV) from a range of speech. Use only your own voice, or a voice
    whose owner agreed."""
    dur = body.end_ms - body.start_ms
    if not MIN_SAMPLE_MS <= dur <= MAX_SAMPLE_MS:
        raise HTTPException(422, f"a sample is 3-15 s long (this one: {dur / 1000:.1f} s)")
    asset_id, start, end = await _source_range(session, body)
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.status != "ready" or not asset.probe:
        raise HTTPException(404, "asset not found or not ready")
    if not asset.probe["ref"]["has_audio"]:
        raise HTTPException(422, "that clip has no sound")
    text = (body.sample_text or "").strip()
    if not text:
        row = await session.get(AssetAnalysis, (asset_id, "transcript"))
        if row is not None:
            text = _said(TranscriptAnalysis.model_validate(row.data), start, end)
    if not text:
        raise HTTPException(422, "no transcript for that range: type what is said (sample_text)")
    s = get_settings()
    vid = random_id("voi")
    s.voices_dir.mkdir(parents=True, exist_ok=True)
    dst = s.voices_dir / f"{vid}.wav"
    src = from_data(s, asset.original_path)
    await asyncio.to_thread(_extract, s.ffmpeg_bin, str(src), str(dst), start, dur)
    voice = Voice(id=vid, name=body.name.strip(), sample_path=rel_to_data(s, dst),
                  sample_text=text, duration_ms=dur)  # fmt: skip
    session.add(voice)
    await session.commit()
    await session.refresh(voice)
    return voice


@router.get(
    "/api/voices/{voice_id}/sample",
    response_class=FileResponse,
    responses={200: {"content": {"audio/wav": {}}}},
)
async def voice_sample(voice_id: str, session: Session) -> FileResponse:
    """The voice's sample (WAV), to listen to it."""
    v = await session.get(Voice, voice_id)
    if v is None:
        raise HTTPException(404, "voice not found")
    path = from_data(get_settings(), v.sample_path)
    if not path.is_file():
        raise HTTPException(404, "sample file missing")
    return FileResponse(path, media_type="audio/wav")


@router.delete("/api/voices/{voice_id}", status_code=204)
async def delete_voice(voice_id: str, session: Session) -> None:
    """Delete a voice and its sample. Readings already made with it stay."""
    v = await session.get(Voice, voice_id)
    if v is None:
        raise HTTPException(404, "voice not found")
    path = from_data(get_settings(), v.sample_path)
    await session.delete(v)
    await session.commit()
    path.unlink(missing_ok=True)
