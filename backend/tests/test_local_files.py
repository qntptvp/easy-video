"""Decision 0018: the assistant browses allowed folders and copies media files into the library."""

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent.mcp_server import build_server
from app.config import get_settings
from app.db import get_sessionmaker
from app.jobs.worker import run_worker
from app.main import app
from app.models import Asset
from app.services import local_files


@pytest.fixture
def disk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An allowed folder with a video, a note and a sub-folder."""
    root = tmp_path / "disk"
    (root / "Cá ngừ").mkdir(parents=True)
    (root / "Cá ngừ" / "xẻ cá.MP4").write_bytes(b"fake video bytes")
    (root / "ghi chú.txt").write_text("bí mật", encoding="utf-8")
    (root / "$RECYCLE.BIN").mkdir()
    monkeypatch.setattr(get_settings(), "import_roots", str(root))
    return root


def test_only_media_inside_the_allowed_folders(disk: Path, tmp_path: Path) -> None:
    s = get_settings()
    video = disk / "Cá ngừ" / "xẻ cá.MP4"
    assert local_files.check(s, str(video), want_dir=False) == video.resolve()
    outside = tmp_path / "khác.mp4"
    outside.write_bytes(b"x")
    for bad, why in [
        (str(outside), "ngoài các thư mục"),
        (str(disk / "ghi chú.txt"), "không phải file video"),
        (str(disk / "nope.mp4"), "không tìm thấy"),
        (str(disk / "Cá ngừ" / ".." / ".." / "khác.mp4"), "ngoài các thư mục"),
    ]:
        with pytest.raises(local_files.LocalFileError, match=why):
            local_files.check(s, bad, want_dir=False)
    where, entries, _ = local_files.list_dir(s, str(disk))
    assert where == str(disk.resolve())
    assert [(e.name, e.is_dir) for e in entries] == [("Cá ngừ", True)]  # no note, no recycle bin
    _, inner, _ = local_files.list_dir(s, str(disk / "Cá ngừ"))
    assert [(e.name, e.kind) for e in inner] == [("xẻ cá.MP4", "video")]


def test_nothing_allowed_by_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(get_settings(), "import_roots", "")
    with pytest.raises(local_files.LocalFileError, match="IMPORT_ROOTS"):
        local_files.check(get_settings(), str(tmp_path), want_dir=True)


def test_the_app_data_folder_is_never_offered(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "import_roots", str(s.data_dir.parent))
    with pytest.raises(local_files.LocalFileError, match="dữ liệu của app"):
        local_files.check(s, str(s.data_dir), want_dir=True)


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    t = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=t, base_url="http://t") as c:
        yield c


async def _call(server: Any, tool: str, **args: Any) -> Any:
    res = await server.call_tool(tool, args)
    assert not res.is_error, res.content
    if res.structured_content is not None:
        sc = res.structured_content
        return sc.get("result", sc) if set(sc) == {"result"} else sc
    return json.loads(res.content[0].text)


@pytest.mark.db
async def test_import_copies_once_and_leaves_the_original(
    http: httpx.AsyncClient, disk: Path
) -> None:
    video = disk / "Cá ngừ" / "xẻ cá.MP4"
    r = await http.post("/api/local-files/import", json={"path": str(video)})
    assert r.status_code == 202 and r.json()["job"]["kind"] == "import_local"
    await run_worker("cpu", once=True)
    job = (await http.get(f"/api/jobs/{r.json()['job']['id']}")).json()
    assert job["status"] == "succeeded", job
    aid = job["result"]["asset_id"]
    async with get_sessionmaker()() as s:
        a = await s.get(Asset, aid)
        assert a is not None and a.original_name == "xẻ cá.MP4" and a.status == "pending"
        assert a.source is not None and a.source["provider"] == "local"
        copy = get_settings().data_dir / a.original_path
    assert copy.read_bytes() == video.read_bytes() == b"fake video bytes"  # original untouched

    again = await http.post("/api/local-files/import", json={"path": str(video)})
    assert again.json() == {"asset_id": aid, "job": None}  # no second copy
    listing = (await http.get("/api/local-files", params={"path": str(video.parent)})).json()
    assert listing["entries"][0]["asset_id"] == aid
    bad = await http.post("/api/local-files/import", json={"path": str(disk / "ghi chú.txt")})
    assert bad.status_code == 422


@pytest.mark.db
async def test_assistant_tools_browse_import_and_start_a_project(
    http: httpx.AsyncClient, disk: Path
) -> None:
    server = build_server(http, session_id="t")
    names = {t.name for t in await server.list_tools()}
    assert {"browse_files", "import_file", "get_file_status", "create_project",
            "refresh_channel_stats"} <= names  # fmt: skip
    top = await _call(server, "browse_files")
    assert top["entries"] == [{"folder": str(disk.resolve()), "path": str(disk.resolve())}]
    inner = await _call(server, "browse_files", path=str(disk / "Cá ngừ"))
    assert inner["entries"][0]["file"] == "xẻ cá.MP4" and inner["entries"][0]["asset_id"] is None

    p = await _call(server, "create_project", name="Short mới", summary="Tạo project",
                    vertical=True)  # fmt: skip
    st = (await http.get(f"/api/projects/{p['project_id']}/timeline")).json()
    assert (st["timeline"]["output"]["width"], st["timeline"]["output"]["height"]) == (1080, 1920)
