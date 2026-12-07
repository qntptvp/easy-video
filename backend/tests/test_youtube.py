"""YouTube (Y1–Y3): client file, token storage, drafts, approval, the upload job. No network:
every call to Google is replaced."""

import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app.agent.mcp_server import build_server
from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.models import Job
from app.schemas.api import UploadDraft
from app.youtube import auth, client, secure
from app.youtube.upload import resource

H = {"X-EasyVideo": "youtube", "Origin": "http://localhost:3000"}
CLIENT = {"installed": {"client_id": "123.apps.googleusercontent.com", "client_secret": "s3cret",
                        "project_id": "easy-video-1",
                        "redirect_uris": ["http://localhost"]}}  # fmt: skip


def test_resource_is_always_explicit_about_privacy() -> None:
    r = resource(UploadDraft(title=" Cá ", made_for_kids=False))
    assert r["status"] == {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                           "containsSyntheticMedia": False}  # fmt: skip
    assert r["snippet"]["title"] == "Cá" and r["snippet"]["defaultLanguage"] == "vi"
    when = datetime(2027, 1, 2, 3, 4, tzinfo=UTC)
    r = resource(UploadDraft(title="x", made_for_kids=False, publish_at=when, synthetic_media=True))
    assert r["status"]["privacyStatus"] == "private"
    assert r["status"]["publishAt"] == "2027-01-02T03:04:00Z"
    assert r["status"]["containsSyntheticMedia"] is True


def test_token_is_stored_encrypted_and_refreshed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = get_settings()
    auth.save_client(s, json.dumps(CLIENT).encode())
    with pytest.raises(auth.YouTubeAuthError):
        auth.save_client(s, json.dumps({"web": CLIENT["installed"]}).encode())
    a = auth.Account(s, uuid.uuid4())  # one profile's connection
    auth._store_refresh_token(a, {"refresh_token": "rt-very-secret", "scope": auth.SCOPE})
    raw = auth.token_path(a).read_bytes()
    assert b"rt-very-secret" not in raw  # DPAPI on Windows
    assert (
        json.loads(secure.read_secret(auth.token_path(a)) or b"{}")["refresh_token"]
        == "rt-very-secret"
    )
    calls: list[dict[str, Any]] = []

    def post(url: str, data: dict[str, Any], timeout: float) -> httpx.Response:
        calls.append(data)
        return httpx.Response(200, json={"access_token": "at-1", "expires_in": 3600})

    monkeypatch.setattr(auth.httpx, "post", post)
    assert auth.access_token(a) == "at-1" and auth.access_token(a) == "at-1"  # cached
    assert len(calls) == 1 and calls[0]["grant_type"] == "refresh_token"
    # a new sign-in in another process (the API) rewrites token.bin: the cache is dropped
    import os

    st = auth.token_path(a).stat()
    os.utime(auth.token_path(a), (st.st_atime, st.st_mtime + 5))
    assert auth.access_token(a) == "at-1" and len(calls) == 2
    other = auth.Account(get_settings(), uuid.uuid4())
    assert not auth.connected(other)  # each profile has its own token
    auth.disconnect(a)
    assert not auth.connected(a)
    assert calls[-1] == {"token": "rt-very-secret"}  # revoked at Google


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


class FakeYouTube:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.captions: list[str] = []
        self.thumbs: list[int] = []

    async def start_upload(self, s: Any, res: dict[str, Any], size: int) -> str:
        self.sent.append(res)
        return "https://upload.example/session/1"

    async def uploaded_bytes(self, s: Any, session: str, size: int) -> int:
        return 0

    async def send_file(self, s: Any, session: str, path: Path, start: int = 0,
                        **kw: Any) -> dict[str, Any]:  # fmt: skip
        assert path.is_file()
        return {"id": "vid_123"}

    async def insert_caption(self, s: Any, vid: str, srt: bytes, lang: str, name: str) -> str:
        self.captions.append(srt.decode())
        return "cap1"

    async def set_thumbnail(self, s: Any, vid: str, jpeg: bytes) -> None:
        self.thumbs.append(len(jpeg))


@pytest.fixture
def fake_yt(monkeypatch: pytest.MonkeyPatch) -> FakeYouTube:
    f = FakeYouTube()
    for name in ("start_upload", "uploaded_bytes", "send_file", "insert_caption", "set_thumbnail"):
        monkeypatch.setattr(client, name, getattr(f, name))
    monkeypatch.setattr(auth, "connected", lambda s: True)
    return f


async def _render(pid: str) -> str:
    """A finished render job of the project with a real (tiny) MP4."""
    from tests.media_helpers import make_color_video

    s = get_settings()
    s.renders_dir.mkdir(parents=True, exist_ok=True)
    out = make_color_video(s.renders_dir / f"{uuid.uuid4().hex}.mp4", ["red", "blue"])
    job = Job(id=uuid.uuid4(), kind="render", queue="gpu", status="succeeded",
              project_id=uuid.UUID(pid), payload={}, attempts=1, max_attempts=1,
              result={"output_path": f"renders/{out.name}", "version": 1,
                      "duration_ms": 2000})  # fmt: skip
    async with get_sessionmaker()() as session:
        session.add(job)
        await session.commit()
    return str(job.id)


@pytest.mark.db
async def test_draft_approval_and_upload_job(http: httpx.AsyncClient, fake_yt: FakeYouTube) -> None:
    pid = (await http.post("/api/projects", json={"name": "Cá Kinmedai"})).json()["id"]
    rid = await _render(pid)
    other = (await http.post("/api/projects", json={"name": "khác"})).json()["id"]
    bad = await http.post("/api/youtube/uploads", json={"project_id": other, "render_job_id": rid})
    assert bad.status_code == 422  # a render of another project

    r = await http.post("/api/youtube/uploads", json={"project_id": pid, "render_job_id": rid})
    assert r.status_code == 201, r.text
    up = r.json()
    assert up["status"] == "draft" and up["draft"]["title"] == "Cá Kinmedai"
    assert up["draft"]["privacy"] == "private"
    assert "chọn video có dành cho trẻ em hay không" in up["problems"]

    # publishing needs the app's own click, and a complete draft
    url = f"/api/youtube/uploads/{up['id']}"
    assert (await http.post(f"{url}/publish", json={"confirm": True})).status_code == 403
    assert (await http.post(f"{url}/publish", json={"confirm": True}, headers=H)).status_code == 422
    draft = {**up["draft"], "made_for_kids": False, "thumbnail_ms": 500,
             "description": "00:00 Mở đầu", "tags": ["kinmedai", "sashimi"]}  # fmt: skip
    assert (await http.patch(url, json={"draft": {**draft, "title": "a<b"}})).status_code == 422
    r = await http.patch(url, json={"draft": draft})
    assert r.status_code == 200 and r.json()["problems"] == []
    assert (
        await http.post(f"{url}/publish", json={"confirm": False}, headers=H)
    ).status_code == 422
    r = await http.post(f"{url}/publish", json={"confirm": True}, headers=H)
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert (await http.patch(url, json={"draft": draft})).status_code == 409  # approved: frozen

    await run_worker("cpu", once=True)
    done = (await http.get("/api/youtube/uploads", params={"project_id": pid})).json()[0]
    assert done["status"] == "uploaded" and done["video_id"] == "vid_123", done
    sent = fake_yt.sent[0]
    assert sent["snippet"]["tags"] == ["kinmedai", "sashimi"]
    assert sent["status"]["privacyStatus"] == "private"
    assert fake_yt.thumbs and fake_yt.thumbs[0] > 0
    assert fake_yt.captions == []  # the project has no captions: nothing to upload
    assert (await http.delete(url)).status_code == 409  # sent: never deleted from the app


@pytest.mark.db
async def test_assistant_only_drafts(http: httpx.AsyncClient, fake_yt: FakeYouTube) -> None:
    pid = (await http.post("/api/projects", json={"name": "Short 1"})).json()["id"]
    agent = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://t", headers={"X-Actor": "agent"}
    )  # like the real MCP server
    server = build_server(agent, session_id="yt")
    names = {t.name for t in await server.list_tools()}
    assert "prepare_upload" in names
    assert not {n for n in names if "publish" in n or n.startswith("upload")}  # no way to send
    with pytest.raises(ToolError, match="render"):  # no render yet
        await server.call_tool("prepare_upload", {"project_id": pid, "title": "x",
                                                  "description": "y", "summary": "s"})  # fmt: skip
    rid = await _render(pid)
    args = {"project_id": pid, "title": "Kinmedai sashimi", "description": "00:00 Mở đầu",
            "tags": ["cá"], "summary": "Điền tiêu đề"}  # fmt: skip
    res = await server.call_tool("prepare_upload", args)
    assert not res.is_error, res.content
    ups = (await http.get("/api/youtube/uploads", params={"project_id": pid})).json()
    assert len(ups) == 1 and ups[0]["render_job_id"] == rid and ups[0]["drafted_by"] == "agent"
    assert ups[0]["status"] == "draft" and ups[0]["draft"]["title"] == "Kinmedai sashimi"
    await server.call_tool("prepare_upload", {**args, "title": "Lần 2"})  # updates the same draft
    ups = (await http.get("/api/youtube/uploads", params={"project_id": pid})).json()
    assert len(ups) == 1 and ups[0]["draft"]["title"] == "Lần 2"


def test_schedule_must_be_future() -> None:
    from app.schemas.api import upload_problems

    past = UploadDraft(title="x", made_for_kids=False, publish_at=datetime.now(UTC) - timedelta(1))
    assert upload_problems(past, datetime.now(UTC)) == ["giờ hẹn phải ở tương lai"]


@pytest.mark.db
async def test_thumbnail_needs_a_verified_channel_then_can_be_set_again(
    http: httpx.AsyncClient, fake_yt: FakeYouTube, monkeypatch: pytest.MonkeyPatch
) -> None:
    allowed = {"ok": False}

    async def thumb(s: Any, vid: str, jpeg: bytes) -> None:
        if not allowed["ok"]:
            msg = "The authenticated user doesn't have permissions to set custom thumbnails."
            raise client.YouTubeApiError(403, "forbidden", msg)
        fake_yt.thumbs.append(len(jpeg))

    monkeypatch.setattr(client, "set_thumbnail", thumb)
    pid = (await http.post("/api/projects", json={"name": "Thumb"})).json()["id"]
    rid = await _render(pid)
    up = (await http.post("/api/youtube/uploads", json={"project_id": pid,
                                                         "render_job_id": rid})).json()  # fmt: skip
    url = f"/api/youtube/uploads/{up['id']}"
    await http.patch(url, json={"draft": {**up["draft"], "made_for_kids": False,
                                          "thumbnail_ms": 500}})  # fmt: skip
    await http.post(f"{url}/publish", json={"confirm": True}, headers=H)
    await run_worker("cpu", once=True)
    done = (await http.get("/api/youtube/uploads", params={"project_id": pid})).json()[0]
    assert done["status"] == "uploaded"  # the video stays; only the thumbnail failed
    assert len(done["warnings"]) == 1 and "youtube.com/verify" in done["warnings"][0]

    body = {"at_ms": 1500}
    assert (await http.post(f"{url}/thumbnail", json=body)).status_code == 403  # app's own click
    r = await http.post(f"{url}/thumbnail", json=body, headers=H)
    assert r.status_code == 422 and "Xác minh" in r.json()["detail"]
    allowed["ok"] = True  # the owner verified the channel
    r = await http.post(f"{url}/thumbnail", json=body, headers=H)
    assert r.status_code == 200 and r.json()["warnings"] == [] and fake_yt.thumbs


@pytest.mark.db
async def test_ai_content_declaration_starts_at_no_and_only_the_owner_sets_it(
    http: httpx.AsyncClient, fake_yt: FakeYouTube
) -> None:
    pid = (await http.post("/api/projects", json={"name": "Tự quay"})).json()["id"]
    prof = (await http.get("/api/profiles")).json()[0]
    defaults = {"privacy": "private", "category_id": "26", "tags": [], "made_for_kids": False,
                "synthetic_media": True}  # fmt: skip
    await http.patch(f"/api/profiles/{prof['id']}", json={"youtube_defaults": defaults})
    rid = await _render(pid)
    r = await http.post("/api/youtube/uploads", json={"project_id": pid, "render_job_id": rid})
    up = r.json()
    assert up["draft"]["synthetic_media"] is False  # never a default
    agent = {"X-Actor": "agent"}
    d = {**up["draft"], "synthetic_media": True}
    r = await http.patch(f"/api/youtube/uploads/{up['id']}", json={"draft": d}, headers=agent)
    assert r.json()["draft"]["synthetic_media"] is False  # the assistant cannot turn it on
    r = await http.patch(f"/api/youtube/uploads/{up['id']}", json={"draft": d})
    assert r.json()["draft"]["synthetic_media"] is True  # the owner can
    d = {**r.json()["draft"], "title": "Tiêu đề trợ lý"}
    d["synthetic_media"] = False
    r = await http.patch(f"/api/youtube/uploads/{up['id']}", json={"draft": d}, headers=agent)
    assert r.json()["draft"]["synthetic_media"] is True  # nor turn it off
