"""Scenes and frames of the timeline: what the agent looks at for a video without speech."""

import base64
import subprocess
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.agent.mcp_server import build_server
from app.config import get_settings
from app.db import get_sessionmaker
from app.main import app
from app.models import Asset, AssetAnalysis
from app.operations.planners import timeline_scenes
from app.schemas.analysis import SceneAnalysis
from app.schemas.timeline import AssetRef, Clip, MainTrack, Timeline
from app.services.frames import FrameError, source_time
from tests.media_helpers import FFMPEG, make_color_video

A, B = "ast_SCENE1", "ast_AUDIO1"
VIDEO = AssetRef(duration_ms=10_000, has_video=True, has_audio=False)
AUDIO = AssetRef(duration_ms=5_000, has_video=False, has_audio=True)


def _tl(*clips: Clip) -> Timeline:
    refs = {A: VIDEO, B: AUDIO}
    return Timeline(assets={c.asset_id: refs[c.asset_id] for c in clips},
                    main=MainTrack(clips=clips))  # fmt: skip


def test_scenes_split_clips_in_timeline_time() -> None:
    tl = _tl(Clip(id="clp_0001", asset_id=A, in_ms=2000, out_ms=8000),
             Clip(id="clp_0002", asset_id=B, in_ms=0, out_ms=1000),
             Clip(id="clp_0003", asset_id=A, in_ms=0, out_ms=3000))  # fmt: skip
    # cuts at source 1 s (before clip 1), 4 s, 4.5 s (a 0.5 s flash), 7.6 s (0.4 s before the end)
    found = {A: SceneAnalysis(cuts_ms=[1000, 4000, 4500, 7600])}
    got = [(s.start_ms, s.end_ms, s.clip_id) for s in timeline_scenes(tl, found)]
    assert got == [
        (0, 2000, "clp_0001"),  # source 2-4 s
        (2000, 6000, "clp_0001"),  # flash at 4.5 s and the 0.4 s tail are merged in
        # clip 2 has no picture: left out; clip 3 starts at 7 s, its cut at 1 s → 8 s
        (7000, 8000, "clp_0003"),
        (8000, 10_000, "clp_0003"),
    ]
    # no scene analysis: one shot per clip
    assert [(s.start_ms, s.end_ms) for s in timeline_scenes(tl, {})] == [(0, 6000), (7000, 10_000)]


def test_source_time_of_the_main_track() -> None:
    tl = _tl(Clip(id="clp_0001", asset_id=A, in_ms=2000, out_ms=4000),
             Clip(id="clp_0002", asset_id=B, in_ms=0, out_ms=1000))  # fmt: skip
    assert source_time(tl, 500) == (A, 2500, False)
    with pytest.raises(FrameError, match="audio only"):
        source_time(tl, 2500)
    with pytest.raises(FrameError, match="no clip"):
        source_time(tl, 3001)
    assert source_time(_tl(*tl.main.clips[:1]), 2000) == (A, 3999, False)  # the very end
    with pytest.raises(FrameError, match="no clip"):
        source_time(_tl(), 0)


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    t = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=t, base_url="http://t", headers={"X-Actor": "agent"}
    ) as c:
        yield c


def _rgb(jpeg: bytes) -> tuple[int, int, int]:
    """Colour of the centre pixel of a JPEG."""
    assert FFMPEG
    args = [FFMPEG, "-v", "error", "-f", "image2pipe", "-i", "-", "-vf",
            "crop=2:2:iw/2:ih/2,scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]  # fmt: skip
    out = subprocess.run(args, input=jpeg, capture_output=True, check=True).stdout
    return out[0], out[1], out[2]


@pytest.mark.db
async def test_agent_sees_scenes_and_frames(client: httpx.AsyncClient) -> None:
    s = get_settings()
    proxy = s.data_dir / "derived" / A / "proxy.mp4"
    proxy.parent.mkdir(parents=True, exist_ok=True)
    make_color_video(proxy, ["red", "blue"], seconds_each=2.0, audio=False)
    ref = {"duration_ms": 4000, "has_video": True, "has_audio": False}
    async with get_sessionmaker()() as session:
        session.add(Asset(id=A, original_name="silent.mp4", original_path="originals/x.mp4",
                          size_bytes=1, status="ready", proxy_path=f"derived/{A}/proxy.mp4",
                          probe={"ref": ref, "video_stream": 0, "audio_stream": None}))  # fmt: skip
        session.add(AssetAnalysis(asset_id=A, kind="scenes", params={}, data={"cuts_ms": [2000]}))
        await session.commit()
    pid = (await client.post("/api/projects", json={"name": "Không tiếng"})).json()["id"]
    server = build_server(client, session_id="frames")
    ins = [{"op": "insert_clip", "asset_id": A, "in_ms": 1000}]  # source 1-4 s
    res = await server.call_tool("apply_ops", {"project_id": pid, "base_version": 1, "ops": ins,
                                               "summary": "Thêm video"})  # fmt: skip
    assert not res.is_error

    sc = (await server.call_tool("get_scenes", {"project_id": pid})).structured_content
    assert sc is not None
    assert [(x["start_ms"], x["end_ms"], x["middle_ms"]) for x in sc["scenes"]] == [
        (0, 1000, 500), (1000, 3000, 2000)]  # fmt: skip
    assert sc["missing_scene_analysis"] == []

    res = await server.call_tool("get_frames", {"project_id": pid, "times_ms": [500, 2000, 9000]})
    assert not res.is_error
    kinds = [c.type for c in res.content]
    assert kinds == ["text", "image", "text", "image", "text"]  # 9 s is past the end
    imgs: list[Any] = [c for c in res.content if c.type == "image"]
    assert imgs[0].mime_type == "image/jpeg"
    red, blue = (_rgb(base64.b64decode(i.data)) for i in imgs)
    assert red[0] > 200 and red[2] < 60 and blue[2] > 200 and blue[0] < 60
    assert "no clip" in res.content[4].text
    # cached on disk under the asset's derived folder
    assert (s.data_dir / "derived" / A / "frames" / "1500_512.jpg").is_file()

    with pytest.raises(ToolError, match="at most"):
        await server.call_tool("get_frames", {"project_id": pid, "times_ms": list(range(13))})
    r = await client.get(f"/api/projects/{pid}/timeline/frame", params={"t_ms": 100, "width": 99})
    assert r.status_code == 422
    log = (await client.get("/api/agent-actions", params={"project_id": pid})).json()
    assert {x["tool"] for x in log} >= {"get_scenes", "get_frames"}


@pytest.mark.db
async def test_agent_sees_the_finished_render(client: httpx.AsyncClient) -> None:
    from tests.test_renders import _render

    pid = (await client.post("/api/projects", json={"name": "Đã render"})).json()["id"]
    server = build_server(client, session_id="render-frames")
    res = await server.call_tool("get_render_frames", {"project_id": pid, "times_ms": [500]})
    assert "no finished render" in res.content[0].text  # nothing rendered yet

    await _render(pid)  # red 0-1 s, blue 1-2 s, made at version 1
    res = await server.call_tool("get_render_frames",
                                 {"project_id": pid, "times_ms": [500, 1500, 9000]})  # fmt: skip
    assert not res.is_error
    assert [c.type for c in res.content] == ["text", "text", "image", "text", "image", "text"]
    assert "phiên bản 1" in res.content[0].text and "CŨ HƠN" not in res.content[0].text
    imgs: list[Any] = [c for c in res.content if c.type == "image"]
    red, blue = (_rgb(base64.b64decode(i.data)) for i in imgs)
    assert red[0] > 200 and red[2] < 60 and blue[2] > 200 and blue[0] < 60
    assert "2000 ms long" in res.content[5].text

    # the timeline moved on: the agent is told the render is old
    ins = [{"op": "set_output", "fit": "cover"}]
    await server.call_tool("apply_ops", {"project_id": pid, "base_version": 1, "ops": ins,
                                         "summary": "Đổi khung"})  # fmt: skip
    res = await server.call_tool("get_render_frames", {"project_id": pid, "times_ms": [0]})
    assert "CŨ HƠN timeline (phiên bản 2)" in res.content[0].text
    with pytest.raises(ToolError, match="at most"):
        await server.call_tool("get_render_frames", {"project_id": pid, "times_ms": [0] * 13})
