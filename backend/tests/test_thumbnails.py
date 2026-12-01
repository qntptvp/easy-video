"""E5e: YouTube thumbnails from a frame of the original file and big text."""

import io
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.main import app
from app.schemas.api import ThumbnailText, UploadDraft
from app.services.thumbnails import compose, to_ass
from tests.media_helpers import FFMPEG, FFPROBE, make_color_video
from tests.test_api import upload_ready_asset

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")


def _size(jpeg: bytes) -> tuple[int, int]:
    """Width and height from a JPEG's SOF marker."""
    b = io.BytesIO(jpeg)
    assert b.read(2) == b"\xff\xd8"
    while True:
        marker, length = b.read(2), int.from_bytes(b.read(2), "big")
        if marker[1] in (0xC0, 0xC1, 0xC2):
            b.read(1)
            h, w = int.from_bytes(b.read(2), "big"), int.from_bytes(b.read(2), "big")
            return w, h
        b.read(length - 2)


def test_ass_for_each_look_and_place() -> None:
    tt = ThumbnailText(text="Mắt to {thế}", subtitle="cá Kinmedai", look="red_banner",
                       position="right")  # fmt: skip
    ass = to_ass(tt, 1280, 720)
    style = next(ln for ln in ass.splitlines() if ln.startswith("Style: T"))
    assert ",&H003D26D7," in style  # the red banner box (BGR)
    assert style.split(",")[15] == "3" and style.split(",")[18] == "6"  # box, right-middle
    assert "Mắt to (thế)\\N{\\fs" in ass  # braces cannot break the ASS tags
    assert UploadDraft(thumbnail_ms=1000, thumbnail_text=tt).thumbnail_text == tt


@pytest.mark.ffmpeg
@needs_ffmpeg
def test_compose_fills_the_frame_with_text(tmp_path: Path) -> None:
    src = make_color_video(tmp_path / "a.mp4", ["blue", "red"])
    plain = compose(FFMPEG or "ffmpeg", src, 1500, False, 1280, 720, None)
    with_text = compose(FFMPEG or "ffmpeg", src, 1500, False, 1280, 720,
                        ThumbnailText(text="Ngon quá", look="yellow"))  # fmt: skip
    assert _size(plain) == _size(with_text) == (1280, 720)
    assert plain != with_text
    assert _size(compose(FFMPEG or "ffmpeg", src, 0, False, 720, 1280, None)) == (720, 1280)


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
@needs_ffmpeg
async def test_preview_endpoint(http: httpx.AsyncClient, tmp_path: Path) -> None:
    aid = await upload_ready_asset(http, make_color_video(tmp_path / "a.mp4", ["green", "red"]))
    p = (await http.post("/api/projects", json={"name": "Ảnh bìa"})).json()
    ops = {"base_version": p["head_version"], "ops": [{"op": "insert_clip", "asset_id": aid}]}
    await http.post(f"/api/projects/{p['id']}/timeline/ops", json=ops)
    url = f"/api/projects/{p['id']}/thumbnail-preview"
    r = await http.post(url, json={"at_ms": 500, "text": {"text": "Cá mặt quỷ"}})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert _size(r.content) == (1280, 720)
    empty = (await http.post("/api/projects", json={"name": "Trống"})).json()
    r = await http.post(f"/api/projects/{empty['id']}/thumbnail-preview", json={"at_ms": 0})
    assert r.status_code == 422
