"""Maintenance commands.  uv run python -m app.cli <command>

export-openapi [PATH]   write the OpenAPI schema (default: ../frontend/openapi.json)
clean [--renders] [--models]
                        delete intermediate files (data/tmp, data/derived) and re-queue
                        proxy generation; --renders also deletes rendered MP4s,
                        --models the downloaded Whisper and TTS models (data/models).
                        Original media in data/originals is never touched.
analyze-missing         queue local analysis (speech/scenes) for ready assets that have
                        none yet (e.g. imported before phase 2), and transcription for
                        assets with speech but no transcript
"""

import argparse
import asyncio
import json
import shutil
from pathlib import Path

from sqlalchemy import select

from app.config import REPO_ROOT, get_settings


def export_openapi(path: Path) -> None:
    from app.main import app

    path.write_text(
        json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {path}")


async def clean(renders: bool, models: bool = False) -> None:
    from app.db import get_sessionmaker
    from app.jobs.queue import new_job
    from app.models import Asset

    s = get_settings()
    targets = [s.tmp_dir, s.derived_dir] + ([s.renders_dir] if renders else [])
    targets += [s.models_dir] if models else []
    for d in targets:
        if d.exists():
            shutil.rmtree(d)
            print(f"deleted {d}")
    async with get_sessionmaker()() as session:
        assets = list(await session.scalars(select(Asset).where(Asset.proxy_path.is_not(None))))
        for a in assets:
            a.proxy_path = None
            a.status = "pending"
            session.add(new_job("ingest_asset", {"asset_id": a.id}, asset_id=a.id))
        await session.commit()
        if renders:
            from app.services.renders import mark_missing

            await mark_missing(session, s)
    print(f"re-queued proxy generation for {len(assets)} asset(s); run the cpu worker")


async def analyze_missing() -> None:
    from app.db import get_sessionmaker
    from app.jobs.handlers import needs_transcript
    from app.jobs.queue import new_job
    from app.models import Asset, AssetAnalysis

    async with get_sessionmaker()() as session:
        ready = list(await session.scalars(select(Asset).where(Asset.status == "ready")))
        have: dict[str, set[str]] = {}
        for row in await session.scalars(select(AssetAnalysis)):
            have.setdefault(row.asset_id, set()).add(row.kind)
        assets = []
        for a in ready:
            probe = a.probe or {}
            expected = {"thumbnails", "scenes"} if probe.get("video_stream") is not None else set()
            if probe.get("audio_stream") is not None:
                expected.add("speech")
            if not expected <= have.get(a.id, set()):
                assets.append(a)
        for a in assets:
            session.add(new_job("analyze_asset", {"asset_id": a.id}, asset_id=a.id))
        # already analysed, speech found, no transcript (analysis queued above chains its own)
        queued = {a.id for a in assets}
        to_transcribe = []
        speech = await session.scalars(select(AssetAnalysis).where(AssetAnalysis.kind == "speech"))
        for row in list(speech):
            if (
                row.asset_id not in queued
                and row.data.get("segments")
                and await needs_transcript(session, row.asset_id)
            ):
                to_transcribe.append(row.asset_id)
        for aid in to_transcribe:
            session.add(new_job("transcribe_asset", {"asset_id": aid}, asset_id=aid, priority=8))
        await session.commit()
    print(f"queued analysis for {len(assets)} asset(s); run the cpu worker")
    print(f"queued transcription for {len(to_transcribe)} asset(s); run the gpu worker")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_api = sub.add_parser("export-openapi")
    p_api.add_argument("path", nargs="?", default=str(REPO_ROOT / "frontend" / "openapi.json"))
    p_clean = sub.add_parser("clean")
    p_clean.add_argument("--renders", action="store_true")
    p_clean.add_argument("--models", action="store_true")
    sub.add_parser("analyze-missing")
    args = parser.parse_args()
    if args.cmd == "export-openapi":
        export_openapi(Path(args.path))
    elif args.cmd == "clean":
        asyncio.run(clean(args.renders, args.models))
    elif args.cmd == "analyze-missing":
        asyncio.run(analyze_missing())


if __name__ == "__main__":
    main()
