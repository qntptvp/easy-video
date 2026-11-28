"""The "Hệ thống" panel: worker heartbeats, status and log tails."""

import json
import time
from collections.abc import AsyncIterator

import httpx
import pytest

from app.config import get_settings
from app.main import app
from app.services import system


def test_heartbeats_tell_alive_from_stopped() -> None:
    s = get_settings()
    system.write_heartbeat(s, "gpu", {"id": "j1", "kind": "narrate"})
    old = system.run_dir(s) / "worker-cpu.json"
    old.write_text(json.dumps({"queue": "cpu", "pid": 1, "at": time.time() - 60}), "utf-8")
    try:
        by_q = {w["queue"]: w for w in system.workers(s)}
        assert by_q["gpu"]["alive"] and by_q["gpu"]["job"] == {"id": "j1", "kind": "narrate"}
        assert not by_q["cpu"]["alive"] and by_q["cpu"]["job"] is None
        assert by_q["cpu"]["seen_s_ago"] >= 59
    finally:
        for q in ("cpu", "gpu"):
            (system.run_dir(s) / f"worker-{q}.json").unlink(missing_ok=True)
    assert [w["alive"] for w in system.workers(s)] == [False, False]


def test_tail(tmp_path) -> None:  # type: ignore[no-untyped-def]
    f = tmp_path / "x.log"
    f.write_text("".join(f"line {i}\n" for i in range(100)), "utf-8")
    assert system.tail(f, 3) == ["line 97", "line 98", "line 99"]
    assert system.tail(tmp_path / "missing.log", 3) == []


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
async def test_status_and_logs(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent import chat

    out = {"installed": True, "logged_in": False, "plan": None, "expires_at": None, "error": None}
    monkeypatch.setattr(chat, "auth_status", lambda *a, **k: out)
    s = get_settings()
    st = (await client.get("/api/system")).json()
    assert st["db_ok"] is True and st["queued"] == {"cpu": 0, "gpu": 0}
    assert [w["queue"] for w in st["workers"]] == ["cpu", "gpu"]
    assert st["disk_free_gb"] > 0
    assert st["claude"] == {"installed": True, "logged_in": False, "plan": None,
                            "expires_at": None, "error": None}  # fmt: skip
    assert (await client.get("/api/system/logs/api")).status_code == 404
    assert (await client.get("/api/system/logs/secrets")).status_code == 422  # only known names
    system.logs_dir(s).mkdir(parents=True, exist_ok=True)
    (system.logs_dir(s) / "api.log").write_text("a\nb\nc\n", "utf-8")
    try:
        r = (await client.get("/api/system/logs/api", params={"lines": 10})).json()
        assert r["lines"] == ["a", "b", "c"]
        assert "api" in (await client.get("/api/system")).json()["logs"]
    finally:
        (system.logs_dir(s) / "api.log").unlink()
