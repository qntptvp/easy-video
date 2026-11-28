"""Channel glossary: parsing, fix rules, transcription wiring, API."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pytest

from app.analysis import transcribe as tr
from app.analysis.glossary import DEFAULT_GLOSSARY, apply_fixes, parse_glossary
from app.config import get_settings
from app.main import app
from app.schemas.analysis import TranscriptParams, TranscriptSegment, TranscriptWord
from tests.test_transcribe import FakeModel
from tests.test_transcribe import fake_whisper as fake_whisper  # re-export: pytest fixture


def seg(words: list[str], start: int = 0) -> TranscriptSegment:
    ws = [TranscriptWord(start_ms=start + i * 100, end_ms=start + i * 100 + 90, text=w, prob=0.9)
          for i, w in enumerate(words)]  # fmt: skip
    return TranscriptSegment(start_ms=start, end_ms=start + len(words) * 100,
                             text="".join(words).strip(), words=ws)  # fmt: skip


def test_parse_terms_fixes_comments_and_errors() -> None:
    g = parse_glossary("# c\nKinmedai\n  cá   trích \n\nthịa => thìa\ncá chích => cá trích\n"
                       "a b => c\n=> x\n")  # fmt: skip
    assert g.terms == ("Kinmedai", "cá trích")
    assert g.fixes == ((("thịa",), ("thìa",)), (("cá", "chích"), ("cá", "trích")))
    assert len(g.errors) == 2 and "dòng 7" in g.errors[0] and "dòng 8" in g.errors[1]
    assert g.hotwords == "Kinmedai, cá trích, thìa"  # right sides added, no duplicates
    assert parse_glossary("").hotwords is None
    d = parse_glossary(DEFAULT_GLOSSARY)
    assert not d.errors and "Kinmedai" in d.terms and (("thịa",), ("thìa",)) in d.fixes


def test_apply_fixes_keeps_spacing_punctuation_and_case() -> None:
    g = parse_glossary("thịa => thìa\ncá chích => cá trích\nnihong siu => Nihonshu")
    s = seg([" Khoảng", " 1", " thịa,", " Thịa", " to"])
    out, n = apply_fixes([s, seg([" con", " cá", " Chích."], 1000)], g.fixes)
    assert n == 3
    assert out[0].text == "Khoảng 1 thìa, Thìa to"
    assert [w.text for w in out[0].words][2:4] == [" thìa,", " Thìa"]
    assert out[1].text == "con cá Trích."  # original capitalisation kept
    assert out[0].words[2].start_ms == s.words[2].start_ms  # timings untouched
    # a phrase must match whole consecutive words; a single word of it does not
    out, n = apply_fixes([seg([" chích", " điện"])], g.fixes)
    assert n == 0 and out[0].text == "chích điện"
    assert apply_fixes([s], ()) == ([s], 0)


async def test_transcription_uses_hotwords_and_fixes() -> None:
    model = FakeModel()
    params = TranscriptParams(model="fake", device="cpu", compute_type="int8",
                              hotwords="Kinmedai", fixes=[("câu0", "dòng0")])  # fmt: skip
    r = await tr.run_transcription(model, np.zeros(32_000, dtype=np.float32), params, 2000)
    assert model.calls[0]["hotwords"] == "Kinmedai"
    assert [s.text for s in r.segments] == ["dòng0", "câu 1"]  # fake words: " câu0", " câu1"


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    get_settings().glossary_path.unlink(missing_ok=True)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c
    get_settings().glossary_path.unlink(missing_ok=True)


@pytest.mark.db
async def test_glossary_api_and_job(client: httpx.AsyncClient, tmp_path: Path,
                                    fake_whisper: Any) -> None:  # fmt: skip
    r = (await client.get("/api/glossary")).json()
    assert r["saved"] is False and "Kinmedai" in r["text"]  # a suggestion, not applied yet
    assert r["profile_id"]  # the default profile's glossary (channel profiles)
    bad = await client.put("/api/glossary", json={"text": "a b => c"})
    assert bad.status_code == 422 and bad.json()["errors"]
    assert (await client.get("/api/glossary")).json()["saved"] is False  # nothing saved
    ok = await client.put("/api/glossary", json={"text": "Kinmedai\ncâu0 => dòng0"})
    assert ok.status_code == 200 and ok.json()["saved"] is True
    assert ok.json()["fixes"] == [["câu0", "dòng0"]]
    assert (await client.get("/api/glossary")).json()["terms"] == ["Kinmedai"]

    # a transcription job now uses it
    from app.jobs.worker import run_worker
    from tests.media_helpers import FFMPEG, make_color_video
    from tests.test_transcribe import _asset_from_file

    if not FFMPEG:
        pytest.skip("ffmpeg not on PATH")
    src = make_color_video(tmp_path / "v.mp4", ["red", "green"])
    await _asset_from_file(src, "ast_GLOS1", speech=[[0, 1500]])
    await client.post("/api/assets/ast_GLOS1/transcribe")
    await run_worker("gpu", once=True)
    body = (await client.get("/api/assets/ast_GLOS1/transcript")).json()
    assert fake_whisper.calls[-1]["hotwords"] == "Kinmedai, dòng0"
    assert body["params"]["fixes"] == [["câu0", "dòng0"]]
    assert [s["text"] for s in body["transcript"]["segments"]] == ["dòng0", "câu 1"]


@pytest.mark.db
async def test_each_profile_has_its_own_glossary(client: httpx.AsyncClient) -> None:
    other = (await client.post("/api/profiles", json={"name": "Du lịch", "topic": "travel"})).json()
    await client.put("/api/glossary", json={"text": "Kinmedai"})
    await client.put("/api/glossary", params={"profile_id": other["id"]},
                     json={"text": "Hội An"})  # fmt: skip
    assert (await client.get("/api/glossary")).json()["terms"] == ["Kinmedai"]
    got = (await client.get("/api/glossary", params={"profile_id": other["id"]})).json()
    assert got["terms"] == ["Hội An"]
