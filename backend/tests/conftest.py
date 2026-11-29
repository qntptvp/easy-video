"""Test setup.

DB tests need TEST_DATABASE_URL (env or repo-root .env) pointing at an EMPTY
database that may be wiped. They are skipped when it is not set.
"""

import os
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from dotenv import dotenv_values

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DB = os.environ.get("TEST_DATABASE_URL") or dotenv_values(REPO_ROOT / ".env").get(
    "TEST_DATABASE_URL"
)
TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="easyvideo-test-data-"))

_REAL_DB = os.environ.get("DATABASE_URL") or dotenv_values(REPO_ROOT / ".env").get("DATABASE_URL")
if TEST_DB and TEST_DB == _REAL_DB:
    raise pytest.UsageError("TEST_DATABASE_URL equals DATABASE_URL — tests would wipe the real DB")

# Must happen before app.config.get_settings() is first called.
if TEST_DB:
    os.environ["DATABASE_URL"] = TEST_DB
os.environ["DATA_DIR"] = str(TEST_DATA_DIR)
os.environ["RENDER_ENCODER"] = "x264"
os.environ["PROXY_HEIGHT"] = "144"
os.environ["WHISPER_LANGUAGE"] = ""  # tests expect auto-detect, whatever .env says


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if TEST_DB:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set")
    for item in items:
        if "db" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
async def _schema() -> AsyncIterator[None]:
    from sqlalchemy import text

    from app.db import get_engine
    from app.models import Base

    engine = get_engine()
    async with engine.begin() as conn:
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield
    await engine.dispose()


@pytest.fixture
async def db(_schema: None) -> AsyncIterator[None]:
    from sqlalchemy import text

    from app.db import get_engine

    async with get_engine().begin() as conn:
        tables = (
            "jobs, timeline_versions, plan_items, projects, assets, youtube_comments, "
            "channel_profiles"
        )
        await conn.execute(text(f"TRUNCATE {tables} CASCADE"))
    yield
