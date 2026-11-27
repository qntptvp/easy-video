"""Still images (PNG/JPG/WebP): probe, ingest, where they may go, render as a cutaway."""

import subprocess
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.analysis.probe import probe_file
from app.jobs.worker import run_worker
from app.main import app
from app.operations import OpContext, OperationError, apply_operation, apply_operations
from app.render.plan import RenderSource
from app.render.runner import render_timeline
from app.schemas.operations import AddItem, AddTrack, InsertClip, TrimItem
from app.schemas.timeline import (
    STILL_DEFAULT_MS,
    STILL_DURATION_MS,
    AssetRef,
    OutputSettings,
    Rational,
    Timeline,
)
from tests.media_helpers import FFMPEG, FFPROBE, close, make_color_video, pixel

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
GREEN, RED = (0, 128, 0), (255, 0, 0)


def make_image(path: Path, colour: str = "green", size: str = "200x100") -> Path:
    cmd = [FFMPEG or "ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color={colour}:s={size}"]
    subprocess.run([*cmd, "-frames:v", "1", str(path)], check=True)
    return path


@needs_ffmpeg
@pytest.mark.parametrize("ext", [".png", ".jpg"])
async def test_probe_still_image(tmp_path: Path, ext: str) -> None:
    p = await probe_file(FFPROBE or "ffprobe", make_image(tmp_path / f"a{ext}"))
    assert p.ref.still and p.ref.has_video and not p.ref.has_audio
    assert p.ref.duration_ms == STILL_DURATION_MS and (p.ref.width, p.ref.height) == (200, 100)


@needs_ffmpeg
async def test_a_video_is_not_a_still(tmp_path: Path) -> None:
    p = await probe_file(FFPROBE or "ffprobe", make_color_video(tmp_path / "v.mp4", ["red"]))
    assert not p.ref.still


STILL = AssetRef(duration_ms=STILL_DURATION_MS, has_video=True, has_audio=False, still=True)
VID = AssetRef(duration_ms=10_000, has_video=True, has_audio=True)


def test_still_goes_on_video_tracks_not_main() -> None:
    c = OpContext(assets={"ast_IMG1": STILL, "ast_VID1": VID})
    tl = apply_operations(Timeline(), [InsertClip(asset_id="ast_VID1"), AddTrack(kind="video")], c)
    with pytest.raises(OperationError) as e:
        apply_operation(tl, InsertClip(asset_id="ast_IMG1"), c)
    assert e.value.code == "still_on_main"
    track = tl.tracks[0].id
    t = apply_operation(tl, AddItem(track_id=track, asset_id="ast_IMG1", at_ms=1000), c)
    item = t.tracks[0].items[0]
    assert (item.in_ms, item.out_ms) == (0, STILL_DEFAULT_MS)  # 5 s unless told otherwise
    t = apply_operation(t, TrimItem(item_id=item.id, out_ms=8000), c)  # any length is fine
    assert t.tracks[0].items[0].duration_ms == 8000
    t2 = apply_operation(tl, AddTrack(kind="audio"), c)
    with pytest.raises(OperationError) as e:
        apply_operation(t2, AddItem(track_id=t2.tracks[1].id, asset_id="ast_IMG1"), c)
    assert e.value.code == "no_audio"
    with pytest.raises(ValueError):
        AssetRef(duration_ms=1000, has_video=True, has_audio=True, still=True)


@needs_ffmpeg
async def test_still_renders_as_a_cutaway(tmp_path: Path) -> None:
    main = make_color_video(tmp_path / "red.mp4", ["red", "red", "red"])
    img = make_image(tmp_path / "g.png", "green", "320x180")
    pm = await probe_file(FFPROBE or "ffprobe", main)
    pi = await probe_file(FFPROBE or "ffprobe", img)
    c = OpContext(assets={"ast_MAIN1": pm.ref, "ast_IMG1": pi.ref})
    out_set = OutputSettings(width=320, height=180, fps=Rational(num=30, den=1))
    tl = apply_operations(Timeline(output=out_set), [InsertClip(asset_id="ast_MAIN1"),
                                                     AddTrack(kind="video")], c)  # fmt: skip
    tl = apply_operation(tl, AddItem(track_id=tl.tracks[0].id, asset_id="ast_IMG1", at_ms=1000,
                                     out_ms=1000), c)  # fmt: skip  # 1..2 s
    out = tmp_path / "o.mp4"
    srcs = {"ast_MAIN1": RenderSource(main, pm.video_stream, pm.audio_stream),
            "ast_IMG1": RenderSource(img, pi.video_stream, pi.audio_stream)}  # fmt: skip
    await render_timeline(tl, srcs, out, tmp_path / "w", ffmpeg_bin=FFMPEG or "ffmpeg",
                          encoder_pref="x264")  # fmt: skip
    assert close(pixel(out, 0.5), RED)
    assert close(pixel(out, 1.5), GREEN)  # the picture covers the main track
    assert close(pixel(out, 2.5), RED)


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
@needs_ffmpeg
async def test_ingest_still_makes_png_proxy_and_poster(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    img = make_image(tmp_path / "logo.png", "green", "400x200")
    r = await client.post("/api/assets", params={"filename": "logo.png"}, content=img.read_bytes())
    aid = r.json()["id"]
    await run_worker("cpu", once=True)
    a = (await client.get(f"/api/assets/{aid}")).json()
    assert a["status"] == "ready" and a["ref"]["still"] is True and a["has_proxy"]
    proxy = await client.get(f"/api/assets/{aid}/proxy")
    assert proxy.status_code == 200 and proxy.headers["content-type"] == "image/png"
    assert proxy.content.startswith(bytes([0x89]) + b"PNG")
    assert (await client.get(f"/api/assets/{aid}/poster")).status_code == 200
    jobs = (await client.get("/api/jobs", params={"kind": "analyze_asset"})).json()
    assert not [j for j in jobs if j["asset_id"] == aid]  # nothing to analyse in a picture
