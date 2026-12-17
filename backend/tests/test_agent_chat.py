"""The assistant chat: stream-json → chat events, the claude binary, and the SSE endpoint."""

import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent import chat
from app.main import app

ORIGIN = "http://localhost:3000"
H = {"X-EasyVideo": "chat", "Origin": ORIGIN}


def test_simplify_stream_json_events() -> None:
    init = {"type": "system", "subtype": "init", "session_id": "abc-1",
            "mcp_servers": [{"name": "easyvideo", "status": "connected"}]}  # fmt: skip
    assert chat.simplify(init) == [{"type": "session", "session_id": "abc-1"}]
    failed = {**init, "mcp_servers": [{"name": "easyvideo", "status": "failed"}]}
    assert chat.simplify(failed)[1]["type"] == "error"
    tool = {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Mình cắt nhé."},
        {"type": "tool_use", "id": "t1", "name": "mcp__easyvideo__apply_ops",
         "input": {"project_id": "p", "ops": [1, 2], "summary": "Cắt 2 đoạn"}},
        {"type": "tool_use", "id": "t2", "name": "mcp__easyvideo__get_timeline",
         "input": {"project_id": "p"}},
    ]}}  # fmt: skip
    assert chat.simplify(tool) == [
        {"type": "text", "text": "Mình cắt nhé."},
        {"type": "tool", "id": "t1", "name": "apply_ops", "detail": "Cắt 2 đoạn"},
        {"type": "tool", "id": "t2", "name": "get_timeline", "detail": '{"project_id": "p"}'},
    ]
    res = {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "is_error": True,
         "content": [{"type": "text", "text": "x" * 500}]}]}}  # fmt: skip
    (r,) = chat.simplify(res)
    assert r["ok"] is False and len(r["detail"]) == 200 and r["detail"].endswith("…")
    done = {"type": "result", "session_id": "abc-1", "is_error": False, "result": "Xong",
            "num_turns": 3}  # fmt: skip
    assert chat.simplify(done) == [{"type": "done", "session_id": "abc-1", "is_error": False,
                                    "result": "Xong", "turns": 3}]  # fmt: skip
    assert chat.simplify({"type": "rate_limit_event"}) == []


def test_cmd_shim_resolves_to_the_exe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shim = tmp_path / "claude.cmd"
    shim.write_text("@echo off", "utf-8")
    monkeypatch.setenv("CLAUDE_BIN", str(shim))
    with pytest.raises(chat.ChatUnavailable):
        chat.claude_binary()
    exe = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    assert chat.claude_binary() == str(exe)
    cmd = chat.command(tmp_path, "abc-1")
    assert cmd[0] == str(exe) and "--tools=" in cmd and cmd[-2:] == ["--resume", "abc-1"]
    assert cmd[cmd.index("--model") + 1] == "sonnet" and cmd[cmd.index("--effort") + 1] == "medium"
    with pytest.raises(ValueError):
        chat.command(tmp_path, None, "opus; rm", "low")
    assert "-p" in cmd  # the message goes on stdin, never on the command line
    # web lookups and the owner's disk only where the owner watches (the chat); jobs: denied
    denied = cmd[cmd.index("--disallowedTools") + 1].split(",")
    assert denied == ["WebSearch", "WebFetch", "mcp__easyvideo__browse_files",
                      "mcp__easyvideo__import_file"]  # fmt: skip
    web = chat.command(tmp_path, None, web=True)
    assert "--tools=WebSearch,WebFetch" in web and "--disallowedTools" not in web
    assert web[web.index("--allowedTools") + 1] == "mcp__easyvideo,WebSearch,WebFetch"


class FakeRun:
    last: "FakeRun | None" = None

    def __init__(self, message: str, resume: str | None, api_url: str, model: str = "sonnet",
                 effort: str = "medium", role_extra: str = "",
                 role_key: str = "default", web: bool = False) -> None:  # fmt: skip
        self.message, self.resume, self.stopped = message, resume, False
        self.web = web
        self.model, self.effort = model, effort
        self.role_extra, self.role_key = role_extra, role_key
        FakeRun.last = self

    def events(self) -> Iterator[dict[str, Any]]:
        yield {"type": "session", "session_id": "abc-1"}
        yield {"type": "text", "text": "Chào bạn"}
        yield {"type": "done", "session_id": "abc-1", "is_error": False, "result": "Chào bạn",
               "turns": 1}  # fmt: skip

    def stop(self) -> None:
        self.stopped = True


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


LOGGED_IN = {"installed": True, "logged_in": True, "plan": "max_5x", "expires_at": None,
             "error": None}  # fmt: skip


def test_auth_status_keeps_no_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("CLAUDE_BIN", str(exe))
    raw = {"loggedIn": True, "authMethod": "claude.ai", "email": "x@y.z", "planTier": "max_5x",
           "loginExpiresAt": "2026-12-23T16:37:10Z", "orgId": "o"}  # fmt: skip

    class R:
        stdout = json.dumps(raw).encode()

    monkeypatch.setattr(chat.subprocess, "run", lambda *a, **k: R())
    st = chat.auth_status(max_age_s=0)
    assert st == {"installed": True, "logged_in": True, "plan": "max_5x",
                  "expires_at": "2026-12-23T16:37:10Z", "error": None}  # fmt: skip
    monkeypatch.delenv("CLAUDE_BIN")
    monkeypatch.setattr(chat.shutil, "which", lambda *_: None)
    assert chat.auth_status(max_age_s=0)["installed"] is False


@pytest.mark.db
async def test_chat_endpoint_streams_and_guards(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(chat, "Run", FakeRun)
    monkeypatch.setattr(chat, "auth_status", lambda *a, **k: LOGGED_IN)
    body = {"message": "chào"}
    url = "/api/agent/chat"
    no_header = await client.post(url, json=body, headers={"Origin": ORIGIN})
    assert no_header.status_code == 403
    bad = {**H, "Origin": "https://evil.example"}
    assert (await client.post(url, json=body, headers=bad)).status_code == 403

    pid = (await client.post("/api/projects", json={"name": "Kinmedai"})).json()["id"]
    msg = {"message": "a & b", "session_id": "abc-1", "project_id": pid, "model": "haiku",
           "effort": "low"}  # fmt: skip
    r = await client.post(url, headers=H, json=msg)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(ln[6:]) for ln in r.text.splitlines() if ln.startswith("data: ")]
    assert [e["type"] for e in events] == ["run", "session", "text", "done"]
    run = FakeRun.last
    assert run is not None and not run.stopped and run.resume == "abc-1"
    # the page came back: the rest of the answer from the events it had already seen
    rid = events[0]["run_id"]
    assert (await client.get(f"{url}/runs/{rid}?after=1")).status_code == 403  # no header
    r = await client.get(f"{url}/runs/{rid}?after=1", headers=H)
    again = [json.loads(ln[6:]) for ln in r.text.splitlines() if ln.startswith("data: ")]
    assert again == events[2:]
    assert (await client.post(f"{url}/runs/{rid}/stop")).status_code == 403
    assert (await client.post(f"{url}/runs/{rid}/stop", headers=H)).status_code == 204
    assert run.stopped  # only the Stop button stops it
    assert (await client.get(f"{url}/runs/nope", headers=H)).status_code == 404
    assert (run.model, run.effort) == ("haiku", "low")
    assert run.web  # the chat may look things up on the web
    assert "Hồ sơ kênh" in run.role_extra and run.role_key  # the project's profile (P2)
    assert run.message.startswith('[Editor đang mở project "Kinmedai"')
    assert run.message.endswith("a & b")

    bad_session = {"message": "x", "session_id": "../etc"}
    assert (await client.post(url, headers=H, json=bad_session)).status_code == 422
    bad_model = {"message": "x", "model": "gpt"}
    assert (await client.post(url, headers=H, json=bad_model)).status_code == 422

    def unavailable(*a: Any) -> None:
        raise chat.ChatUnavailable("không tìm thấy Claude Code")

    monkeypatch.setattr(chat, "Run", unavailable)
    r = await client.post(url, headers=H, json=body)
    assert r.status_code == 503 and "Claude Code" in r.json()["detail"]

    monkeypatch.setattr(chat, "auth_status", lambda *a, **k: {**LOGGED_IN, "logged_in": False})
    r = await client.post(url, headers=H, json=body)
    assert r.status_code == 503 and "đăng nhập" in r.json()["detail"]
    opened: list[bool] = []
    monkeypatch.setattr(chat, "open_login_window", lambda: opened.append(True))
    assert (await client.post("/api/agent/login", headers={"Origin": ORIGIN})).status_code == 403
    r = await client.post("/api/agent/login", headers={**H, "X-EasyVideo": "login"})
    assert r.status_code == 202 and opened == [True]
