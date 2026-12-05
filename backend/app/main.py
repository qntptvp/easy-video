"""FastAPI app.  Run:  uv run uvicorn app.main:app --host 127.0.0.1 --port 8000"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.routing import APIRoute

from app.api import (
    agent,
    agent_chat,
    assets,
    free_audio,
    glossary,
    jobs,
    local_files,
    plan,
    profiles,
    projects,
    system,
    title_presets,
    voices,
    youtube,
)
from app.config import get_settings


def _operation_id(route: APIRoute) -> str:
    return route.name


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="easy-video API",
        version="0.1.0",
        generate_unique_id_function=_operation_id,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Range", "Accept-Ranges", "Content-Length"],
    )
    app.include_router(projects.router)
    app.include_router(profiles.router)
    app.include_router(assets.router)
    app.include_router(free_audio.router)
    app.include_router(local_files.router)
    app.include_router(jobs.router)
    app.include_router(glossary.router)
    app.include_router(title_presets.router)
    app.include_router(agent.router)
    app.include_router(agent_chat.router)
    app.include_router(voices.router)
    app.include_router(system.router)
    app.include_router(youtube.router)
    app.include_router(plan.router)

    @app.get("/api/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
