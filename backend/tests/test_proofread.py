"""Caption proofreading of planned Shorts: the assistant proposes text, the app keeps only
plain fixes and applies them as one undoable version. Claude is replaced."""

import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any, ClassVar

import httpx
import pytest

from app.main import app
from app.services import profiles, proofread
from app.youtube import plan_job
from tests.media_helpers import make_color_video
from tests.test_api import upload_ready_asset

CAPS = [{"id": "cap_00001", "text": "hom nay minh lam trung ca muoi"},
        {"id": "cap_00002", "text": "à ờ ngâm nước muối mười hai tiếng"},
        {"id": "cap_00003", "text": "Đã đúng rồi."}]  # fmt: skip


def test_parse_reply() -> None:
    fenced = '```json\n{"fixes": [{"id": "cap_00001", "text": "x"}]}\n```'
    assert proofread.parse_reply(fenced) == [{"id": "cap_00001", "text": "x"}]
    for bad in (None, "không có", '{"fixes": 3}', "{oops}"):
        with pytest.raises(ValueError):
            proofread.parse_reply(bad)


def test_only_plain_fixes_are_kept() -> None:
    fixes = [
        {"id": "cap_00001", "text": "Hôm nay mình làm trứng cá muối."},  # accents: kept
        {"id": "cap_00002", "text": "Ngâm nước muối mười hai tiếng."},  # fillers gone: kept
        {"id": "cap_00003", "text": "Đã đúng rồi."},  # unchanged: nothing to do
        {"id": "cap_00009", "text": "không có câu này"},  # unknown id: ignored
    ]
    ops, refused = proofread.to_ops(CAPS, fixes)
    assert [o["caption_id"] for o in ops] == ["cap_00001", "cap_00002"] and refused == []
    assert ops[0] == {"op": "set_caption", "caption_id": "cap_00001",
                      "text": "Hôm nay mình làm trứng cá muối."}  # fmt: skip

    rewrite = [{"id": "cap_00003", "text": "Món này ngon tuyệt, các bạn nhớ đăng ký kênh nhé!"},
               {"id": "cap_00001", "text": ""}]  # fmt: skip
    ops, refused = proofread.to_ops(CAPS, rewrite)
    assert ops == [] and len(refused) == 2 and "thêm chữ" in refused[0]
    assert proofread.check("cá ngon", "Thịt bò") == "khác câu gốc quá nhiều"


class FakeRun:
    reply: ClassVar[str | None] = None
    messages: ClassVar[list[str]] = []

    def __init__(self, message: str, *a: Any, **k: Any) -> None:
        FakeRun.messages.append(message)

    def events(self) -> Iterator[dict[str, Any]]:
        if FakeRun.reply is None:
            yield {"type": "error", "message": "hết hạn mức"}
        else:
            yield {"type": "done", "result": FakeRun.reply}

    def stop(self) -> None:
        pass


@pytest.fixture
async def http(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
async def test_proofread_a_short(
    http: httpx.AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.agent import chat
    from app.config import get_settings
    from app.db import get_sessionmaker

    aid = await upload_ready_asset(http, make_color_video(tmp_path / "a.mp4", ["red"] * 6))
    pid = (await http.post("/api/projects", json={"name": "Short"})).json()["id"]
    hello = [{"offset_ms": i * 300, "duration_ms": 300, "text": w}
             for i, w in enumerate(CAPS[0]["text"].split())]  # fmt: skip
    ops = [{"op": "insert_clip", "asset_id": aid},
           {"op": "add_caption", "at_ms": 0, "duration_ms": 2400, "text": CAPS[0]["text"],
            "words": hello},
           {"op": "add_caption", "at_ms": 3000, "duration_ms": 2000,
            "text": CAPS[1]["text"]}]  # fmt: skip
    r = await http.post(f"/api/projects/{pid}/timeline/ops", json={"base_version": 1, "ops": ops})
    assert r.status_code == 200, r.text
    caps = r.json()["timeline"]["captions"]["items"]

    monkeypatch.setattr(chat, "Run", FakeRun)
    FakeRun.reply = json.dumps({"fixes": [
        {"id": caps[0]["id"], "text": "Hôm nay mình làm trứng cá muối"},
        {"id": caps[1]["id"], "text": "Hôm nay trời đẹp quá, đi chơi thôi các bạn ơi!"},
    ]}, ensure_ascii=False)  # fmt: skip
    async with get_sessionmaker()() as s:
        prof = await profiles.get(s, get_settings(), None)
    res = await plan_job.proofread_captions(prof, pid)
    assert res["total"] == 2 and res["changed"] == 1 and len(res["refused"]) == 1, res
    assert "Từ điển của kênh" in FakeRun.messages[-1]
    assert plan_job.proofread_note(res) == "trợ lý đã sửa 1/2 câu phụ đề, bỏ 1 chỗ sửa quá tay"

    st = (await http.get(f"/api/projects/{pid}/timeline")).json()
    first = st["timeline"]["captions"]["items"][0]
    assert first["text"] == "Hôm nay mình làm trứng cá muối"
    assert [w["text"] for w in first["words"]][:2] == ["Hôm", "nay"]  # timings kept
    versions = (await http.get(f"/api/projects/{pid}/timeline/versions")).json()
    assert versions[0]["actor"] == "agent"  # one undoable version by the assistant

    FakeRun.reply = None  # out of quota: the Short is built anyway, with a note
    res = await plan_job.proofread_captions(prof, pid)
    assert res["changed"] == 0 and plan_job.proofread_note(res).startswith("phụ đề chưa soát")
