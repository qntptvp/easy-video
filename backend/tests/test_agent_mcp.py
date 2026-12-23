"""The agent's MCP server against the real API (test DB): tools, versions by actor, the log."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.agent.mcp_server import build_server
from app.db import get_sessionmaker
from app.main import app
from app.models import Asset, AssetAnalysis
from app.operations.planners import timeline_transcript
from app.schemas.analysis import TranscriptAnalysis, TranscriptSegment, TranscriptWord
from app.schemas.timeline import AssetRef, Clip, MainTrack, Timeline

A = "ast_AGENT1"
WORDS = [(1000, 1300, "Xin", 0.9), (1400, 1700, "chào", 0.3), (5000, 5400, "cá", 0.9),
         (5500, 5900, "trích", 0.9)]  # fmt: skip


def _tr() -> TranscriptAnalysis:
    def seg(ws: list[tuple[int, int, str, float]]) -> TranscriptSegment:
        return TranscriptSegment(
            start_ms=ws[0][0], end_ms=ws[-1][1], text=" ".join(w[2] for w in ws),
            words=[TranscriptWord(start_ms=s, end_ms=e, text=" " + t, prob=p) for s, e, t, p in ws],
        )  # fmt: skip

    segments = [seg(WORDS[:2]), seg(WORDS[2:])]
    return TranscriptAnalysis(duration_ms=10_000, language="vi", segments=segments)


def test_timeline_transcript_is_in_timeline_time() -> None:
    ref = AssetRef(duration_ms=10_000, has_video=True, has_audio=True)
    clips = (Clip(id="clp_0001", asset_id=A, in_ms=4000, out_ms=10_000),
             Clip(id="clp_0002", asset_id=A, in_ms=0, out_ms=2000))  # fmt: skip
    tl = Timeline(assets={A: ref}, main=MainTrack(clips=clips))
    lines = timeline_transcript(tl, {A: _tr()})
    # "cá trích" is 5.0 s into the source, clip 1 starts at source 4.0 s → timeline 1.0 s;
    # "Xin chào" comes after clip 1 (6 s long)
    assert [(ln.start_ms, ln.end_ms, ln.text, ln.clip_id) for ln in lines] == [
        (1000, 1900, "cá trích", "clp_0001"),
        (7000, 7700, "Xin chào", "clp_0002"),
    ]
    assert lines[1].unsure == ["chào"]


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    t = httpx.ASGITransport(app=app)
    headers = {"X-Actor": "agent"}
    async with httpx.AsyncClient(transport=t, base_url="http://t", headers=headers) as c:
        yield c


async def _call(server: Any, tool: str, **args: Any) -> Any:
    res = await server.call_tool(tool, args)
    assert not res.is_error, res.content
    if res.structured_content is not None:
        sc = res.structured_content
        return sc.get("result", sc) if set(sc) == {"result"} else sc
    return json.loads(res.content[0].text)


@pytest.mark.db
async def test_agent_tools_edit_through_the_api_and_are_logged(client: httpx.AsyncClient) -> None:
    ref = {"duration_ms": 10_000, "has_video": True, "has_audio": True}
    tr = _tr().model_dump(mode="json")
    async with get_sessionmaker()() as session:
        session.add(Asset(id=A, original_name="kinmedai.mp4", original_path="originals/x.mp4",
                          size_bytes=1, status="ready",
                          probe={"ref": ref, "video_stream": 0, "audio_stream": 1}))  # fmt: skip
        session.add(AssetAnalysis(asset_id=A, kind="transcript", params={}, data=tr))
        await session.commit()
    pid = (await client.post("/api/projects", json={"name": "Kinmedai"})).json()["id"]
    server = build_server(client, session_id="test-session")

    assert {t.name for t in await server.list_tools()} >= {
        "list_projects", "get_timeline", "get_transcript", "apply_ops", "undo", "create_short",
        "auto_cut_silence", "captions_from_transcript", "add_glossary_lines",
    }  # fmt: skip
    names = {t.name for t in await server.list_tools()}
    assert not names & {"render", "upload", "delete_asset", "set_timeline"}  # never exposed

    projects = await _call(server, "list_projects")
    assert projects[0]["id"] == pid
    v1 = await _call(server, "get_timeline", project_id=pid)
    assert v1["version"] == 1 and v1["main"] == []

    ins = [{"op": "insert_clip", "asset_id": A}]
    r = await _call(server, "apply_ops", project_id=pid, base_version=1, ops=ins,
                    summary="Thêm video")  # fmt: skip
    assert r == {"version": 2, "duration_ms": 10_000, "duration_change_ms": 10_000}
    tl = await _call(server, "get_timeline", project_id=pid)
    assert tl["main"][0]["asset"] == "kinmedai.mp4"

    tr_out = await _call(server, "get_transcript", project_id=pid, query="trích")
    assert [ln["text"] for ln in tr_out["lines"]] == ["cá trích"]
    assert tr_out["lines"][0]["at"] == "00:05.0–00:05.9"

    # a bad op is refused with the API's message, nothing changes
    with pytest.raises(ToolError):
        await server.call_tool("apply_ops", {"project_id": pid, "base_version": 2,
                               "ops": [{"op": "cut_range", "start_ms": 5, "end_ms": 1}],
                               "summary": "x"})  # fmt: skip
    # a stale base_version is a conflict that tells the model to re-read
    with pytest.raises(ToolError, match="get_timeline"):
        await server.call_tool("apply_ops", {"project_id": pid, "base_version": 1, "ops": ins,
                               "summary": "x"})  # fmt: skip

    cut = [{"op": "cut_range", "start_ms": 4900, "end_ms": 6000}]
    r = await _call(server, "apply_ops", project_id=pid, base_version=2, ops=cut,
                    summary="Bỏ đoạn nói về cá trích")  # fmt: skip
    assert r["version"] == 3 and r["duration_change_ms"] == -1100
    assert (await _call(server, "get_transcript", project_id=pid, query="trích"))["lines"] == []

    versions = (await client.get(f"/api/projects/{pid}/timeline/versions")).json()
    assert [v["actor"] for v in versions[:2]] == ["agent", "agent"]

    u = await _call(server, "undo", project_id=pid)
    assert u["version"] == 2 and u["can_redo"]

    short = await _call(server, "create_short", project_id=pid, start_ms=0, end_ms=3000)
    assert short["new_project_id"] != pid and short["from_version"] == 2

    help_all = await _call(server, "operation_help")
    assert "cut_range" in help_all
    assert "start_ms" in json.dumps(await _call(server, "operation_help", op="cut_range"))

    await _call(server, "add_glossary_lines", lines=["cá chích => cá trích"], summary="Sửa từ")
    assert ["cá chích", "cá trích"] in (await _call(server, "get_glossary"))["fixes"]

    log = (await client.get("/api/agent-actions", params={"project_id": pid})).json()
    by_tool = [a["tool"] for a in reversed(log)]
    assert by_tool[:3] == ["get_timeline", "apply_ops", "get_timeline"]
    applied = [a for a in log if a["tool"] == "apply_ops"]
    assert [a["ok"] for a in applied] == [True, False, False, True][::-1]
    last = applied[0]
    assert (last["version_before"], last["version_after"]) == (2, 3)
    assert last["summary"] == "Bỏ đoạn nói về cá trích" and last["session_id"] == "test-session"
    assert last["params"]["ops"] == cut


@pytest.mark.db
async def test_edits_from_the_editor_stay_user(client: httpx.AsyncClient) -> None:
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    body = {"base_version": 1, "ops": [{"op": "set_output", "width": 1280, "height": 720}]}
    url = f"/api/projects/{pid}/timeline/ops"
    r = await client.post(url, json=body, headers={"X-Actor": "user"})
    assert r.status_code == 200
    versions = (await client.get(f"/api/projects/{pid}/timeline/versions")).json()
    assert versions[0]["actor"] == "user"
    bad = await client.post(f"/api/projects/{pid}/timeline/ops", json={**body, "base_version": 2},
                            headers={"X-Actor": "admin"})  # fmt: skip
    assert bad.status_code == 422


async def test_get_narration_waits_for_job_completion(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import app.agent.mcp_server as mcp_server

    polls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal polls
        if req.url.path == "/api/agent-actions":
            return httpx.Response(201, json={"id": "act_1"})
        if req.url.path == "/api/jobs/job_1":
            polls += 1
            st = "running" if polls < 3 else "succeeded"
            return httpx.Response(
                200,
                json={"id": "job_1", "status": st, "progress": 1.0 if polls >= 3 else 0.5,
                      "message": "done", "error": None, "result": {"placed": 2}},
            )  # fmt: skip
        if req.url.path == "/api/projects/p1/narration":
            return httpx.Response(200, json={"lines": [{"caption_id": "c1", "status": "ok"}]})
        raise AssertionError(f"unexpected {req.method} {req.url.path}")

    async def fast_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", fast_sleep)
    monkeypatch.setattr(mcp_server, "NARRATE_WAIT_S", 10)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://t") as c:
        server = build_server(c, session_id="test-narr")
        out = await _call(server, "get_narration", project_id="p1", job_id="job_1")
    assert polls == 3
    assert out["counts"] == {"ok": 1} and out["job"]["status"] == "succeeded"
