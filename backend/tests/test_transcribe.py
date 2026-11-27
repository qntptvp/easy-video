"""Transcription (faster-whisper): conversion, device choice, cancel, job, API.

The real-model test needs the `tiny` model already downloaded into <repo>/data/models
(it never downloads); everything else uses a fake model.
"""

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import numpy as np
import pytest
from pydantic import ValidationError

from app.analysis import transcribe as tr
from app.analysis.probe import probe_file
from app.config import Settings
from app.db import get_sessionmaker
from app.jobs.queue import new_job
from app.jobs.worker import run_worker
from app.main import app
from app.models import Asset, AssetAnalysis, Job
from app.schemas.analysis import (
    TranscriptAnalysis,
    TranscriptParams,
    TranscriptSegment,
    TranscriptWord,
)
from tests.conftest import REPO_ROOT
from tests.media_helpers import FFMPEG, FFPROBE, make_color_video, make_speech_wav

needs_ffmpeg = pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="ffmpeg not on PATH")
PARAMS = TranscriptParams(model="fake", device="cpu", compute_type="int8")


def _w(start: float, end: float, word: str, p: float = 0.9) -> SimpleNamespace:
    return SimpleNamespace(start=start, end=end, word=word, probability=p)


def _seg(start: float, end: float, text: str, words: list[SimpleNamespace]) -> SimpleNamespace:
    return SimpleNamespace(start=start, end=end, text=text, words=words)


# ------------------------------------------------------------------ conversion


def test_convert_segment_to_ms() -> None:
    seg = _seg(1.2344, 2.5, " Xin chào các bạn ", [_w(1.2344, 1.6, " Xin"), _w(1.6, 2.5, " chào")])
    c = tr.convert_segment(seg, 10_000)
    assert c is not None
    assert (c.start_ms, c.end_ms, c.text) == (1234, 2500, "Xin chào các bạn")
    assert [(w.start_ms, w.end_ms, w.text) for w in c.words] == [(1234, 1600, " Xin"),
                                                                 (1600, 2500, " chào")]  # fmt: skip


def test_convert_segment_clamps_and_fixes_bad_times() -> None:
    words = [_w(9.8, 9.8, " zero"), _w(10.4, 10.9, " past"), _w(9.9, 9.95, " ")]
    seg = _seg(9.5, 10.7, "end", words)
    c = tr.convert_segment(seg, 10_000)
    assert c is not None
    assert (c.start_ms, c.end_ms) == (9500, 10_000)
    # zero-length word gets 1 ms; word past the end is clamped; blank word dropped
    assert [(w.start_ms, w.end_ms) for w in c.words] == [(9800, 9801), (9999, 10_000)]


def test_convert_segment_without_text_is_dropped() -> None:
    assert tr.convert_segment(_seg(0, 1, "   ", []), 5000) is None


def test_transcript_schema_rejects_bad_segments() -> None:
    seg = {"start_ms": 0, "end_ms": 1000, "text": "a", "words": []}
    TranscriptAnalysis(duration_ms=1000, language="vi", segments=[seg])  # type: ignore[list-item]
    with pytest.raises(ValidationError):
        TranscriptAnalysis(duration_ms=900, language="vi", segments=[seg])  # type: ignore[list-item]
    late = {**seg, "start_ms": 500, "end_ms": 900}
    with pytest.raises(ValidationError):  # not sorted by start
        TranscriptAnalysis(duration_ms=1000, language=None, segments=[late, seg])  # type: ignore[list-item]
    with pytest.raises(ValidationError):  # end <= start
        TranscriptAnalysis(duration_ms=1000, language=None, segments=[{**seg, "end_ms": 0}])  # type: ignore[list-item]


def test_filler_runs_are_dropped() -> None:
    words = [_w(0, 0.4, " Xin"), _w(0.4, 0.8, " cảm"), _w(0.8, 1.2, " ơn")]
    fill = ["ừ", "ừ", "à", "à", "à", "a"]
    junk = [_w(1.2 + i * 0.2, 1.4 + i * 0.2, f" {t}") for i, t in enumerate(fill)]
    c = tr.convert_segment(_seg(0, 2.6, "Xin cảm ơn ừ ừ à à à a", words + junk), 10_000)
    assert c is not None
    d = tr.drop_filler_runs(c)
    assert d is not None
    assert d.text == "Xin cảm ơn" and (d.start_ms, d.end_ms) == (0, 1200) and len(d.words) == 3


def test_short_filler_and_real_speech_are_kept() -> None:
    w = [_w(0, 0.3, " Ừ,"), _w(0.3, 0.6, " ngon"), _w(0.6, 0.9, " à"), _w(0.9, 1.2, " à")]
    c = tr.convert_segment(_seg(0, 1.2, "Ừ, ngon à à", w), 5000)
    assert c is not None and tr.drop_filler_runs(c) is c  # runs of < 4 are real speech
    only = [_w(i * 0.2, i * 0.2 + 0.2, " ừ.") for i in range(5)]
    c = tr.convert_segment(_seg(0, 1, "ừ. ừ. ừ. ừ. ừ.", only), 5000)
    assert c is not None and tr.drop_filler_runs(c) is None


def test_decode_options_are_passed() -> None:
    model = FakeModel()
    asyncio.run(tr.run_transcription(model, np.zeros(16_000, dtype=np.float32), PARAMS, 1000))
    assert model.calls[0]["condition_on_previous_text"] is False
    assert model.calls[0]["hallucination_silence_threshold"] == 2.0


def _ts(start: int, words: list[tuple[int, int, str]]) -> TranscriptSegment:
    ws = [TranscriptWord(start_ms=a, end_ms=b, text=f" {t}", prob=0.9) for a, b, t in words]
    return TranscriptSegment(start_ms=start, end_ms=max(b for _, b, _ in words), text=" ".join(
        t for _, _, t in words), words=ws)  # fmt: skip


def test_clean_blips_drops_zero_length_repetitions() -> None:
    """Real Whisper output (Kinmedai video, 13:54 and 17:07)."""
    a = _ts(832_420, [(832_420, 833_600, "của"), (833_600, 834_660, "cái"),
                      (834_660, 834_820, "đầu"), (834_820, 834_821, "cái"),
                      (834_820, 834_821, "đầu"), (834_820, 835_020, "này")])  # fmt: skip
    b = _ts(1_027_000, [(1_027_000, 1_027_400, "tiếp"), (1_027_400, 1_027_600, "theo"),
                        (1_027_600, 1_027_850, "của")])  # fmt: skip
    c = _ts(1_027_850, [(1_027_850, 1_027_851, "tiếp"), (1_027_850, 1_027_851, "theo"),
                        (1_027_850, 1_027_851, "của")])  # fmt: skip  # a whole repeated segment
    d = _ts(1_027_900, [(1_027_900, 1_028_200, "mình"), (1_028_200, 1_028_400, "nhé")])
    out = tr.clean_blips([a, b, c, d], 2_000_000)
    assert [x.text for x in out] == ["của cái đầu này", "tiếp theo của", "mình nhé"]
    assert [w.text.strip() for w in out[0].words] == ["của", "cái", "đầu", "này"]


def test_clean_blips_keeps_real_untimed_words() -> None:
    """End of the Trứng cá muối video: 'Cảm ơn các bạn đã theo dõi' with 0-ms words."""
    seg = _ts(288_000, [(288_000, 288_190, "Cảm"), (288_190, 288_191, "ơn"),
                        (288_200, 288_230, "các"), (288_230, 288_231, "bạn"),
                        (288_300, 288_570, "đã"), (288_570, 288_571, "theo"),
                        (288_570, 288_571, "dõi")])  # fmt: skip
    (out,) = tr.clean_blips([seg], 300_000)  # the segment ends at the last 0-ms word
    assert out.text == seg.text and len(out.words) == 7
    spans = [(w.start_ms, w.end_ms) for w in out.words]
    assert spans[1] == (288_190, 288_200)  # stretched to the next word
    assert spans[3] == (288_230, 288_300)
    assert spans[6] == (288_570, 288_870)  # last word: BLIP_HOLD_MS, segment end moves too
    assert out.end_ms == 288_870
    assert all(e - s > 1 for s, e in spans)
    (late,) = tr.clean_blips([seg], 288_700)  # never past the end of the asset
    assert late.words[-1].end_ms == 288_700 == late.end_ms
    assert tr.clean_blips([], 1000) == []


# ------------------------------------------------------------------ settings / device


def test_language_setting_empty_means_auto() -> None:
    assert Settings(whisper_language="").whisper_language is None
    assert Settings(whisper_language=" VI ").whisper_language == "vi"


def test_resolve_runtime() -> None:
    yes, no = (lambda: True), (lambda: False)
    assert tr.resolve_runtime("auto", "large-v3-turbo", "small", "auto", yes) == tr.Runtime(
        "large-v3-turbo", "cuda", "float16"
    )
    assert tr.resolve_runtime("auto", "large-v3-turbo", "small", "auto", no) == tr.Runtime(
        "small", "cpu", "int8"
    )
    assert tr.resolve_runtime("cpu", "large-v3", "small", "auto", yes).device == "cpu"
    assert tr.resolve_runtime("cuda", "large-v3", "s", "int8_float16", yes).compute_type == (
        "int8_float16"
    )
    with pytest.raises(tr.TranscriptionUnavailable):
        tr.resolve_runtime("cuda", "large-v3", "small", "auto", no)


# ------------------------------------------------------------------ running (fake model)


class FakeModel:
    """Yields one 1-second segment per second of audio, slowly (like a real model)."""

    def __init__(self, delay_s: float = 0.0) -> None:
        self.delay_s = delay_s
        self.calls: list[dict[str, Any]] = []

    def transcribe(self, audio: Any, **kwargs: Any) -> tuple[Iterator[Any], Any]:
        self.calls.append(kwargs)
        n = int(len(audio) / 16_000)

        def gen() -> Iterator[Any]:
            for i in range(n):
                time.sleep(self.delay_s)
                yield _seg(i, i + 0.8, f"câu {i}", [_w(i, i + 0.8, f" câu{i}")])

        return gen(), SimpleNamespace(language="vi", language_probability=0.97)


async def test_run_transcription_reports_progress() -> None:
    audio = np.zeros(16_000 * 4, dtype=np.float32)
    seen: list[float] = []

    async def on_progress(p: float) -> None:
        seen.append(p)

    model = FakeModel(delay_s=0.03)
    params = PARAMS.model_copy(update={"language": "vi"})
    r = await tr.run_transcription(model, audio, params, 4000, on_progress=on_progress, poll_s=0.02)
    assert [s.text for s in r.segments] == ["câu 0", "câu 1", "câu 2", "câu 3"]
    assert (r.language, r.language_prob) == ("vi", 0.97)
    assert seen and all(0 <= p <= 1 for p in seen) and seen == sorted(seen)
    assert model.calls[0]["language"] == "vi" and model.calls[0]["word_timestamps"] is True


async def test_run_transcription_cancel_stops_between_segments() -> None:
    audio = np.zeros(16_000 * 50, dtype=np.float32)
    calls = 0

    async def cancel() -> bool:
        nonlocal calls
        calls += 1
        return True

    t0 = time.monotonic()
    with pytest.raises(tr.TranscriptionCancelled):
        await tr.run_transcription(FakeModel(delay_s=0.05), audio, PARAMS, 50_000,
                                   should_cancel=cancel, poll_s=0.02)  # fmt: skip
    assert calls >= 1 and time.monotonic() - t0 < 1.5  # did not run all 50 segments


async def test_empty_audio_needs_no_model() -> None:
    r = await tr.run_transcription(FakeModel(), np.zeros(0, dtype=np.float32), PARAMS, 1000)
    assert r.segments == [] and r.language is None


# ------------------------------------------------------------------ job + API (db)


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.fixture
def fake_whisper(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    import app.jobs.handlers as h

    model = FakeModel()

    async def load(rt: tr.Runtime, models_dir: Path) -> FakeModel:
        return model

    monkeypatch.setattr(h, "load_model", load)
    monkeypatch.setattr(h, "resolve_runtime", lambda *a: tr.Runtime("fake", "cpu", "int8"))
    return model


async def _asset_from_file(src: Path, asset_id: str, speech: list[list[int]] | None) -> None:
    from app.config import get_settings

    s = get_settings()
    s.originals_dir.mkdir(parents=True, exist_ok=True)
    dest = s.originals_dir / f"{asset_id}{src.suffix}"
    dest.write_bytes(src.read_bytes())
    p = await probe_file(FFPROBE or "ffprobe", dest)
    async with get_sessionmaker()() as session:
        session.add(Asset(id=asset_id, original_name=src.name, size_bytes=dest.stat().st_size,
                          original_path=f"originals/{dest.name}", status="ready",
                          probe=p.model_dump(mode="json")))  # fmt: skip
        if speech is not None:
            data = {"duration_ms": p.ref.duration_ms, "segments": speech}
            session.add(AssetAnalysis(asset_id=asset_id, kind="speech", params={}, data=data))
        await session.commit()


@pytest.mark.db
@needs_ffmpeg
async def test_transcribe_job_stores_transcript(
    client: httpx.AsyncClient, tmp_path: Path, fake_whisper: FakeModel
) -> None:
    src = make_color_video(tmp_path / "talk.mp4", ["red", "green", "blue"])  # 3 s with audio
    await _asset_from_file(src, "ast_TR1", speech=[[0, 2500]])
    assert (await client.get("/api/assets/ast_TR1/transcript")).json() == {
        "transcript": None, "params": None,
    }  # fmt: skip

    r = await client.post("/api/assets/ast_TR1/transcribe", json={"language": "vi"})
    assert r.status_code == 202, r.text
    assert r.json()["queue"] == "gpu"
    await run_worker("gpu", once=True)
    job = (await client.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["status"] == "succeeded", job
    assert job["result"]["segments"] == 3 and job["result"]["language"] == "vi"
    assert fake_whisper.calls[0]["language"] == "vi"

    body = (await client.get("/api/assets/ast_TR1/transcript")).json()
    assert [s["text"] for s in body["transcript"]["segments"]] == ["câu 0", "câu 1", "câu 2"]
    assert body["params"]["language"] == "vi" and body["params"]["model"] == "fake"
    asset = (await client.get("/api/assets/ast_TR1")).json()
    assert asset["has_transcript"] is True

    # re-run without a body: uses WHISPER_LANGUAGE (unset → auto) and replaces the transcript
    r = await client.post("/api/assets/ast_TR1/transcribe")
    await run_worker("gpu", once=True)
    assert fake_whisper.calls[1]["language"] is None
    body = (await client.get("/api/assets/ast_TR1/transcript")).json()
    assert body["params"]["language"] is None and len(body["transcript"]["segments"]) == 3


@pytest.mark.db
@needs_ffmpeg
async def test_no_speech_skips_model(
    client: httpx.AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.jobs.handlers as h

    async def boom(*a: Any) -> None:
        raise AssertionError("model must not be loaded when VAD found no speech")

    monkeypatch.setattr(h, "load_model", boom)
    monkeypatch.setattr(h, "resolve_runtime", lambda *a: tr.Runtime("fake", "cpu", "int8"))
    src = make_color_video(tmp_path / "tone.mp4", ["red", "green"])
    await _asset_from_file(src, "ast_TR2", speech=[])
    r = await client.post("/api/assets/ast_TR2/transcribe")
    await run_worker("gpu", once=True)
    job = (await client.get(f"/api/jobs/{r.json()['id']}")).json()
    assert job["status"] == "succeeded" and job["result"]["skipped_no_speech"] is True
    body = (await client.get("/api/assets/ast_TR2/transcript")).json()
    assert body["transcript"]["segments"] == [] and body["transcript"]["language"] is None


@pytest.mark.db
@needs_ffmpeg
async def test_transcribe_api_errors(client: httpx.AsyncClient, tmp_path: Path) -> None:
    assert (await client.post("/api/assets/ast_NOPE/transcribe")).status_code == 404
    silent = make_color_video(tmp_path / "silent.mp4", ["red"], audio=False)
    await _asset_from_file(silent, "ast_TR3", speech=None)
    r = await client.post("/api/assets/ast_TR3/transcribe")
    assert r.status_code == 422, r.text
    async with get_sessionmaker()() as session:
        session.add(Asset(id="ast_TR4", original_name="x.mp4", original_path="originals/x.mp4",
                          size_bytes=1, status="pending"))  # fmt: skip
        await session.commit()
    assert (await client.post("/api/assets/ast_TR4/transcribe")).status_code == 409
    r = await client.post("/api/assets/ast_TR3/transcribe", json={"language": "x"})
    assert r.status_code == 422  # too short to be a language code
    r = await client.post("/api/assets/ast_TR3/transcribe", json={"model": "large"})
    assert r.status_code == 422  # unknown field


@pytest.mark.db
@needs_ffmpeg
async def test_analysis_queues_transcription_once(
    client: httpx.AsyncClient, tmp_path: Path, fake_whisper: FakeModel
) -> None:
    """analyze_asset with speech → one low-priority transcribe job; re-analysis adds none."""
    wav = make_speech_wav(tmp_path / "speech.wav")
    if wav is None:
        pytest.skip("Windows SAPI text-to-speech not available")
    await _asset_from_file(wav, "ast_TR5", speech=None)
    tone = make_color_video(tmp_path / "tone.mp4", ["red", "green"])
    await _asset_from_file(tone, "ast_TR6", speech=None)
    async with get_sessionmaker()() as session:
        for aid in ("ast_TR5", "ast_TR6"):
            session.add(new_job("analyze_asset", {"asset_id": aid}, asset_id=aid))
        await session.commit()
    await run_worker("cpu", once=True)
    await run_worker("cpu", once=True)

    async def transcribe_jobs() -> list[Job]:
        from sqlalchemy import select

        async with get_sessionmaker()() as session:
            return list(await session.scalars(select(Job).where(Job.kind == "transcribe_asset")))

    jobs = await transcribe_jobs()
    assert [(j.asset_id, j.priority, j.queue) for j in jobs] == [("ast_TR5", 8, "gpu")]  # tone: no

    await client.post("/api/assets/ast_TR5/analyze")
    await run_worker("cpu", once=True)
    assert len(await transcribe_jobs()) == 1  # still queued → not queued twice
    await run_worker("gpu", once=True)
    await client.post("/api/assets/ast_TR5/analyze")
    await run_worker("cpu", once=True)
    assert len(await transcribe_jobs()) == 1  # transcript exists → not again


# ------------------------------------------------------------------ real model


def _tiny_model() -> Any:
    try:
        from faster_whisper import WhisperModel

        rt = tr.resolve_runtime("auto", "tiny", "tiny", "auto")
        return WhisperModel("tiny", device=rt.device, compute_type=rt.compute_type,
                            download_root=str(REPO_ROOT / "data" / "models"),
                            local_files_only=True)  # fmt: skip
    except Exception:
        return None


@needs_ffmpeg
async def test_real_tiny_model_on_sapi_speech(tmp_path: Path) -> None:
    wav = make_speech_wav(tmp_path / "speech.wav")
    if wav is None:
        pytest.skip("Windows SAPI text-to-speech not available")
    model = await asyncio.to_thread(_tiny_model)
    if model is None:
        pytest.skip("whisper 'tiny' not in data/models (download it once to run this test)")
    p = await probe_file(FFPROBE or "ffprobe", wav)
    assert p.audio_stream is not None
    audio = await tr.decode_audio(FFMPEG or "ffmpeg", wav, p.audio_stream, p.ref.duration_ms,
                                  tmp_path / "w")  # fmt: skip
    r = await tr.run_transcription(model, audio, PARAMS, p.ref.duration_ms)
    text = " ".join(s.text for s in r.segments).lower()
    assert r.language == "en"
    assert "welcome" in text and "channel" in text and "thanks for watching" in text
    words = [w for s in r.segments for w in s.words]
    assert len(words) > 20
    first = next(w for w in words if "welcome" in w.text.lower())
    assert first.start_ms < 1500  # speech starts right away


# ------------------------------------------------------------------ filler cut API


async def _asset_with(asset_id: str, transcript: bool) -> None:
    ref = {"duration_ms": 10_000, "has_video": True, "has_audio": True}
    async with get_sessionmaker()() as session:
        session.add(
            Asset(
                id=asset_id,
                original_name="x.mp4",
                original_path="originals/x.mp4",
                size_bytes=1,
                status="ready",
                probe={"ref": ref, "video_stream": 0, "audio_stream": 1},
            )
        )
        session.add(
            AssetAnalysis(
                asset_id=asset_id,
                kind="speech",
                params={},
                data={"duration_ms": 10_000, "segments": [[1000, 4000]]},
            )
        )
        if transcript:
            words = [
                {"start_ms": s, "end_ms": e, "text": t, "prob": 0.9}
                for s, e, t in [(1000, 1500, " Xin"), (2000, 2300, " ừm"), (3000, 4000, " chào")]
            ]
            data = {
                "duration_ms": 10_000,
                "language": "vi",
                "segments": [
                    {"start_ms": 1000, "end_ms": 4000, "text": "Xin ừm chào", "words": words}
                ],
            }
            session.add(AssetAnalysis(asset_id=asset_id, kind="transcript", params={}, data=data))
        await session.commit()


@pytest.mark.db
async def test_filler_cut_api(client: httpx.AsyncClient) -> None:
    await _asset_with("ast_FCA1", transcript=True)
    pid = (await client.post("/api/projects", json={"name": "p"})).json()["id"]
    ops = [{"op": "insert_clip", "asset_id": "ast_FCA1"}]
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 1, "ops": ops})
    assert r.status_code == 200, r.text
    url = f"/api/projects/{pid}/timeline/filler-cut"
    r = await client.post(url, json={"base_version": 2, "dry_run": True})
    assert r.status_code == 200, r.text
    assert r.json()["ranges"] == [{"op": "cut_range", "start_ms": 1960, "end_ms": 2340}]
    assert r.json()["state"] is None
    r = await client.post(url, json={"base_version": 2})
    assert r.status_code == 200 and r.json()["state"]["duration_ms"] == 10_000 - 380
    r = await client.post(url, json={"base_version": 3})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "no_op"

    await _asset_with("ast_FCB2", transcript=False)
    ops = [{"op": "insert_clip", "asset_id": "ast_FCB2"}]
    r = await client.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 3, "ops": ops})
    r = await client.post(url, json={"base_version": 4, "dry_run": True})
    assert r.status_code == 422
    assert r.json()["detail"] == {
        "code": "transcript_missing",
        "asset_ids": ["ast_FCB2"],
        "message": "no transcript yet for assets: ast_FCB2",
    }
