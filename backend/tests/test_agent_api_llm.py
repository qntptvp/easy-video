"""The assistant through an OpenAI-compatible API (decision 0020): settings, the tool loop,
conversations, and the endpoints. No real model or MCP server: both are faked."""

import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent import chat, openai_chat
from app.agent.openai_chat import LLMConfig, LLMError, ToolResult
from app.main import app

ORIGIN = "http://localhost:3000"
H = {"X-EasyVideo": "settings", "Origin": ORIGIN}
CFG = LLMConfig(base_url="http://127.0.0.1:8081/v1", model="gemini-4-flash")


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(openai_chat, "_dir", lambda: tmp_path / "assistant")
    monkeypatch.setattr(openai_chat, "workspace", lambda: tmp_path / "ws")
    return tmp_path


def test_base_url_is_normalized_and_checked() -> None:
    n = openai_chat.normalize_base_url
    assert n("http://127.0.0.1:8081/v1/chat/completions") == "http://127.0.0.1:8081/v1"
    assert n("http://localhost:20127/v1/messages") == "http://localhost:20127/v1"
    assert n(" https://api.example.com/v1/ ") == "https://api.example.com/v1"
    for bad in ("ftp://x/v1", "127.0.0.1:8081", "http://user:pw@x/v1", "http://x/v1?key=1"):
        with pytest.raises(ValueError):
            n(bad)


def test_settings_keep_the_key_apart_and_encrypted(store: Path) -> None:
    assert openai_chat.load_config() is None
    openai_chat.save_config("http://127.0.0.1:8081/v1/chat/completions", "gemini-4-flash", "sk-1")
    assert openai_chat.load_config() == CFG
    assert openai_chat.api_key() == "sk-1"
    assert b"sk-1" not in (store / "assistant" / "llm.json").read_bytes()
    openai_chat.save_config(CFG.base_url, "other", None)  # None keeps the key
    assert openai_chat.api_key() == "sk-1"
    openai_chat.save_config(CFG.base_url, "other", "")  # "" removes it
    assert openai_chat.api_key() is None
    openai_chat.delete_config()
    assert openai_chat.load_config() is None


async def test_complete_sends_the_key_and_reports_errors() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if json.loads(req.content)["model"] == "down":
            return httpx.Response(502, text="bad gateway")
        msg = {"role": "assistant", "content": "OK"}
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        msg = await openai_chat.complete(c, CFG, "sk-1", [{"role": "user", "content": "hi"}])
        assert msg["content"] == "OK"
        assert str(seen[0].url) == "http://127.0.0.1:8081/v1/chat/completions"
        assert seen[0].headers["authorization"] == "Bearer sk-1"
        assert "tools" not in json.loads(seen[0].content)
        with pytest.raises(LLMError, match="502"):
            await openai_chat.complete(c, CFG.model_copy(update={"model": "down"}), None, [])
        assert "authorization" not in seen[1].headers  # no key, no header


class FakeTools:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        self.calls.append((name, args))
        if name == "boom":
            raise RuntimeError("hỏng")
        if name == "get_render_frames":
            return ToolResult(ok=True, text="2 khung", images=[("image/jpeg", "QUJD")])
        return ToolResult(ok=name != "bad", text=f"kết quả {name}")


def scripted(*answers: dict[str, Any]) -> tuple[Any, list[list[dict[str, Any]]]]:
    sent: list[list[dict[str, Any]]] = []
    it = iter(answers)

    async def complete_fn(msgs: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Any:
        sent.append(json.loads(json.dumps(msgs)))
        a = next(it)
        if isinstance(a, Exception):
            raise a
        return a

    return complete_fn, sent


def call(cid: str, name: str, args: Any) -> dict[str, Any]:
    a = args if isinstance(args, str) else json.dumps(args)
    return {"id": cid, "type": "function", "function": {"name": name, "arguments": a}}


async def test_the_loop_runs_tools_until_the_model_answers() -> None:
    fn, sent = scripted(
        {  # reads run together; a bad call is an error result, not a crash
            "content": "Để mình xem.",
            "tool_calls": [
                call("c1", "get_render_frames", {"project_id": "p"}),
                call("c2", "get_timeline", "{not json"),
            ],
        },
        {"content": None, "tool_calls": [
            call("c3", "apply_ops", {"project_id": "p", "ops": [1], "summary": "Cắt 1 đoạn"})]},
        {"content": None, "tool_calls": [call("c4", "boom", {})]},
        {"content": "Xong rồi."},
    )  # fmt: skip
    tools, events = FakeTools(), []
    history = [{"role": "user", "content": "cắt giúp"}]
    msgs, turns, err = await openai_chat.converse(fn, tools, "SYS", history, [], events.append)
    assert err is None and turns == 4
    assert [c[0] for c in tools.calls] == ["get_render_frames", "apply_ops", "boom"]
    assert sent[0][0] == {"role": "system", "content": "SYS"} and sent[0][1] == history[0]
    kinds = [(e["type"], e.get("ok")) for e in events]
    assert kinds == [("text", None),
                     ("tool", None), ("tool_result", True), ("tool", None), ("tool_result", False),
                     ("tool", None), ("tool_result", True),
                     ("tool", None), ("tool_result", False),
                     ("text", None), ("text", None)]  # fmt: skip
    assert events[5]["detail"] == "Cắt 1 đoạn"  # the tool's summary is what the chat shows
    assert "2 lệnh gọi tool báo lỗi" in events[-1]["text"]  # errors are never hidden
    second = sent[1]  # what the model got back
    tool_msgs = [m for m in second if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tool_msgs] == ["c1", "c2"]
    assert tool_msgs[1]["content"].startswith("LỖI:") and "JSON" in tool_msgs[1]["content"]
    pics = second[-1]  # pictures follow the tool results as one user message
    assert pics["role"] == "user" and pics["content"][1]["image_url"]["url"].startswith(
        "data:image/jpeg;base64,QUJD"
    )
    assert "hỏng" in [m for m in sent[3] if m["role"] == "tool"][-1]["content"]
    assert msgs[-1] == {"role": "assistant", "content": "Xong rồi."}
    kept = openai_chat.drop_pictures(msgs)
    assert not any(isinstance(m.get("content"), list) for m in kept)


async def test_a_batch_stops_after_a_change_or_an_error() -> None:
    """A model that sends its whole plan at once (create, then edit a project whose id it
    guessed) gets the real result first; results it wrote itself are dropped."""
    fn, sent = scripted(
        {"content": "[Tool result for call_1]: {\"project_id\": \"made-up\"}", "tool_calls": [
            call("c1", "create_project", {"name": "x"}),
            call("c2", "apply_ops", {"project_id": "made-up"}),
            call("c3", "render_video", {"project_id": "made-up"})]},
        {"content": None, "tool_calls": [
            call("c4", "bad", {}), call("c5", "get_timeline", {})]},
        {"content": "Chưa làm được."},
    )  # fmt: skip
    tools, events = FakeTools(), []
    msgs, turns, err = await openai_chat.converse(
        fn, tools, "S", [{"role": "user", "content": "dựng"}], [], events.append
    )
    assert err is None and turns == 3
    assert [c[0] for c in tools.calls] == ["create_project", "bad"]
    first = [m for m in sent[1] if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in first] == ["c1", "c2", "c3"]  # every call answered
    assert first[1]["content"].startswith("BỎ QUA") and "create_project" in first[1]["content"]
    assert msgs[1]["content"] is None  # the made-up result is neither kept nor shown
    assert not any("Tool result" in e.get("text", "") for e in events)
    skipped = [m for m in sent[2] if m["role"] == "tool"][-1]
    assert skipped["content"].startswith("BỎ QUA") and "bad vừa báo lỗi" in skipped["content"]
    assert "1 lệnh gọi tool báo lỗi" in events[-1]["text"]


async def test_a_change_sent_with_the_reads_it_needs_waits_for_them() -> None:
    fn, sent = scripted(
        {"content": None, "tool_calls": [
            call("c1", "search_library", {}),
            call("c2", "propose_short", {"asset_id": "made-up"}),
            call("c3", "get_plan", {})]},
        {"content": None, "tool_calls": [call("c4", "propose_short", {"asset_id": "ast_1"})]},
        {"content": "Đã đề xuất."},
    )  # fmt: skip
    tools, events = FakeTools(), []
    ask = [{"role": "user", "content": "x"}]
    await openai_chat.converse(fn, tools, "S", ask, [], events.append)
    assert [(c[0], c[1].get("asset_id")) for c in tools.calls] == [
        ("search_library", None), ("propose_short", "ast_1")]  # fmt: skip
    first = [m for m in sent[1] if m["role"] == "tool"]
    assert first[1]["content"].startswith("BỎ QUA") and "search_library" in first[1]["content"]
    assert first[2]["content"].startswith("BỎ QUA")  # what follows waits too
    assert "báo lỗi" not in events[-1]["text"]  # skipped is not failed


async def test_the_loop_stops_on_errors_and_at_the_turn_limit() -> None:
    fn, _ = scripted(LLMError("API trả lỗi 500"))
    _, _, err = await openai_chat.converse(fn, FakeTools(), "S", [], [], lambda e: None)
    assert err == "API trả lỗi 500"
    forever = {"content": None, "tool_calls": [call("c", "get_timeline", {})]}
    fn, _ = scripted(forever, forever, forever)
    _, turns, err = await openai_chat.converse(
        fn, FakeTools(), "S", [], [], lambda e: None, max_turns=3
    )
    assert turns == 3 and err is not None and "3 lượt" in err


def test_conversations_are_files_with_safe_names(store: Path) -> None:
    sid = "18ff543e-7786-454c-b093-5583e0364cb3"
    openai_chat.save_session(sid, [{"role": "user", "content": "chào"}])
    assert openai_chat.load_session(sid) == [{"role": "user", "content": "chào"}]
    assert openai_chat.load_session("../../etc/passwd") is None
    assert openai_chat.load_session("00000000-0000-0000-0000-000000000000") is None


def test_run_needs_settings_and_a_known_conversation(store: Path) -> None:
    with pytest.raises(chat.ChatUnavailable, match="Hệ thống"):
        openai_chat.Run("x", None, "http://api")
    openai_chat.save_config(CFG.base_url, CFG.model, None)
    with pytest.raises(chat.ChatUnavailable, match="Trò chuyện mới"):
        openai_chat.Run("x", "00000000-0000-0000-0000-000000000000", "http://api")


def test_the_chat_can_pick_another_model_of_the_api(store: Path) -> None:
    openai_chat.save_config(CFG.base_url, CFG.model, None)
    assert openai_chat.Run("x", None, "http://api").cfg.model == "gemini-4-flash"
    run = openai_chat.Run("x", None, "http://api", "", "gemini-4-pro")
    assert run.cfg.model == "gemini-4-pro" and run.cfg.base_url == CFG.base_url
    assert openai_chat.load_config() == CFG  # the saved default stays


async def test_list_models_reads_the_api_list() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/models" and req.headers["authorization"] == "Bearer k"
        data = [{"id": "gemini-4-pro"}, {"id": "gemini-4-flash"}, {"id": "a b"}, {"x": 1}, "y"]
        return httpx.Response(200, json={"object": "list", "data": data})

    t = httpx.MockTransport(handler)
    assert await openai_chat.list_models(CFG, "k", t) == ["gemini-4-flash", "gemini-4-pro"]
    t = httpx.MockTransport(lambda req: httpx.Response(404, text="no"))
    with pytest.raises(LLMError, match="404"):
        await openai_chat.list_models(CFG, None, t)
    t = httpx.MockTransport(lambda req: httpx.Response(200, text="[1]"))
    with pytest.raises(LLMError, match="không đúng dạng"):
        await openai_chat.list_models(CFG, None, t)


def test_system_prompt_maps_claude_tool_names() -> None:
    s = openai_chat.system_prompt("Times are in ms.", "## Hồ sơ kênh: X")
    assert "mcp__easyvideo__X" in s and "WebSearch" in s  # the preface explains both
    assert "Times are in ms." in s and s.endswith("## Hồ sơ kênh: X")


class FakeApiRun:
    last: "FakeApiRun | None" = None

    def __init__(
        self, message: str, resume: str | None, api_url: str, role_extra: str = "",
        model: str | None = None,
    ) -> None:  # fmt: skip
        self.message, self.resume, self.role_extra = message, resume, role_extra
        self.model = model
        self.stopped = False
        FakeApiRun.last = self

    def events(self) -> Iterator[dict[str, Any]]:
        yield {"type": "session", "session_id": "18ff543e-7786-454c-b093-5583e0364cb3"}
        yield {"type": "done", "session_id": "x", "is_error": False, "result": "ok", "turns": 1}

    def stop(self) -> None:
        self.stopped = True


@pytest.fixture
async def client(db: None) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


@pytest.mark.db
async def test_llm_endpoints_and_chat_with_the_api(
    client: httpx.AsyncClient, store: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await client.get("/api/agent/llm")).json() == {
        "configured": False, "base_url": None, "model": None, "format": "openai",
        "has_key": False}  # fmt: skip
    body = {"base_url": "http://127.0.0.1:8081/v1", "model": "gemini-4-flash", "api_key": "sk-1"}
    assert (await client.put("/api/agent/llm", json=body)).status_code == 403  # no header
    bad = {**H, "Origin": "https://evil.example"}
    assert (await client.put("/api/agent/llm", json=body, headers=bad)).status_code == 403
    r = await client.put("/api/agent/llm", json={**body, "base_url": "ftp://x/v1"}, headers=H)
    assert r.status_code == 422
    r = await client.put("/api/agent/llm", json={**body, "model": "a b"}, headers=H)
    assert r.status_code == 422
    r = await client.put("/api/agent/llm", json=body, headers=H)
    assert r.json() == {"configured": True, "base_url": body["base_url"],
                        "model": "gemini-4-flash", "format": "openai", "has_key": True}  # fmt: skip
    assert "sk-1" not in r.text

    async def fake_test(cfg: LLMConfig, key: str | None) -> tuple[float, str]:
        assert key == "sk-1"
        return 1.234, "OK"

    monkeypatch.setattr(openai_chat, "test_connection", fake_test)
    assert (await client.post("/api/agent/llm/test")).status_code == 403
    r = await client.post("/api/agent/llm/test", headers=H)
    assert r.json() == {"ok": True, "seconds": 1.2, "reply": "OK", "error": None}

    async def fake_models(cfg: LLMConfig, key: str | None) -> list[str]:
        assert key == "sk-1"
        return ["gemini-4-flash", "gemini-4-pro"]

    monkeypatch.setattr(openai_chat, "list_models", fake_models)
    assert (await client.get("/api/agent/llm/models")).status_code == 403
    r = await client.get("/api/agent/llm/models", headers={**H, "X-EasyVideo": "chat"})
    assert r.json() == {"models": ["gemini-4-flash", "gemini-4-pro"], "error": None}

    # the chat with model "api" does not need Claude Code at all
    monkeypatch.setattr(openai_chat, "Run", FakeApiRun)
    monkeypatch.setattr(chat, "auth_status", lambda *a, **k: {"installed": False})
    msg = {"message": "chào", "model": "api", "api_model": "gemini-4-pro"}
    r = await client.post("/api/agent/chat", json={**msg, "api_model": "a b"},
                          headers={**H, "X-EasyVideo": "chat"})  # fmt: skip
    assert r.status_code == 422
    r = await client.post("/api/agent/chat", json=msg, headers={**H, "X-EasyVideo": "chat"})
    assert r.status_code == 200
    events = [json.loads(ln[6:]) for ln in r.text.splitlines() if ln.startswith("data: ")]
    assert [e["type"] for e in events] == ["run", "session", "done"]
    run = FakeApiRun.last
    assert run is not None and not run.stopped and run.message == "chào"
    assert run.model == "gemini-4-pro"
    assert "Hồ sơ kênh" in run.role_extra

    assert (await client.delete("/api/agent/llm", headers=H)).status_code == 204
    assert (await client.get("/api/agent/llm")).json()["configured"] is False


async def test_pictures_stay_for_two_batches_and_a_timeout_is_tried_again() -> None:
    def rf(n: int) -> dict[str, Any]:
        return {"content": None, "tool_calls": [call(f"c{n}", "get_render_frames", {"n": n})]}

    fn, sent = scripted(
        rf(1),
        LLMError("API không trả lời sau 180 giây", retryable=True),
        rf(2),
        rf(3),
        {"content": "Xong."},
    )
    msgs, turns, err = await openai_chat.converse(
        fn, FakeTools(), "S", [{"role": "user", "content": "xem"}], [], lambda e: None,
        retry_delay_s=0,
    )  # fmt: skip
    assert err is None and turns == 4 and len(sent) == 5  # the second call was tried twice

    def pictures(call_msgs: list[dict[str, Any]]) -> int:
        return sum(
            p.get("type") == "image_url"
            for m in call_msgs
            if isinstance(m.get("content"), list)
            for p in m["content"]
        )

    # up to 2 recent picture batches stay visible; the 3rd drops the 1st
    assert [pictures(s) for s in sent] == [0, 1, 1, 2, 2]
    assert "không gửi lại" in json.dumps(sent[4], ensure_ascii=False)
    assert pictures(msgs) == 3  # saved copy drops all of them via drop_pictures
    assert pictures(openai_chat.drop_pictures(msgs)) == 0

    fn, sent = scripted(LLMError("API trả lỗi 401", retryable=False))
    _, _, err = await openai_chat.converse(
        fn, FakeTools(), "S", [], [], lambda e: None, retry_delay_s=0
    )
    assert err == "API trả lỗi 401" and len(sent) == 1  # a wrong key is not retried
    fn, sent = scripted(LLMError("hết giờ", retryable=True), LLMError("hết giờ", retryable=True))
    _, _, err = await openai_chat.converse(
        fn, FakeTools(), "S", [], [], lambda e: None, retry_delay_s=0
    )
    assert err == "hết giờ (đã thử lại 1 lần)" and len(sent) == 2


async def test_duplicate_read_is_skipped_until_a_change() -> None:
    fn, sent = scripted(
        {"content": None, "tool_calls": [
            call("c0", "recent_comments", {"profile_id": "p"}),
            call("c1", "get_render_frames", {"project_id": "p"}),
        ]},
        {"content": None, "tool_calls": [call("c2", "get_render_frames", {"project_id": "p"})]},
        {"content": None, "tool_calls": [call("c3", "get_file_status", {"asset_id": "a"})]},
        {"content": None, "tool_calls": [call("c4", "get_file_status", {"asset_id": "a"})]},
        {"content": None, "tool_calls": [call("c5", "apply_ops", {"project_id": "p"})]},
        {"content": None, "tool_calls": [call("c6", "get_render_frames", {"project_id": "p"})]},
        {"content": "Xong."},
    )  # fmt: skip
    tools, events = FakeTools(), []
    _, _, err = await openai_chat.converse(
        fn, tools, "S", [{"role": "user", "content": "xem"}], [], events.append
    )
    assert err is None
    assert [c[0] for c in tools.calls] == [
        "recent_comments",
        "get_render_frames",
        "get_file_status",
        "get_file_status",
        "apply_ops",
        "get_render_frames",
    ]
    dup = [m for m in sent[2] if m["role"] == "tool"][-1]
    assert dup["content"].startswith("ĐÃ ĐỌC RỒI")


async def test_complete_marks_what_is_worth_retrying() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        model = json.loads(req.content)["model"]
        if model == "slow":
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(int(model))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
        for model, retry in (("slow", True), ("503", True), ("429", True), ("401", False)):
            with pytest.raises(LLMError) as e:
                await openai_chat.complete(c, CFG.model_copy(update={"model": model}), None, [])
            assert e.value.retryable is retry, model


async def test_complete_handles_openai_sse_and_anthropic_messages() -> None:
    def oai_chunk(delta: dict[str, Any]) -> str:
        body = {"object": "chat.completion.chunk", "choices": [{"delta": delta}]}
        return "data: " + json.dumps(body)

    sse_oai = "\n\n".join(
        [
            oai_chunk({"role": "assistant", "content": "Chào "}),
            oai_chunk({"content": "bạn", "tool_calls": [
                {"index": 0, "id": "c1", "function": {"name": "get_tl", "arguments": '{"p":'}}]}),
            oai_chunk({"tool_calls": [{"index": 0, "function": {"arguments": '"1"}'}}]}),
            "data: [DONE]",
        ]
    )  # fmt: skip
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.url.path.endswith("/chat/completions"):
            assert json.loads(req.content)["stream"] is False
            return httpx.Response(200, text=sse_oai, headers={"content-type": "text/event-stream"})
        if req.url.path.endswith("/models"):
            assert req.headers["x-api-key"] == "sk-a" and "anthropic-version" in req.headers
            return httpx.Response(200, json={"data": [{"id": "claude-opus-5-5"}]})
        body = json.loads(req.content)
        assert req.headers["x-api-key"] == "sk-a" and body["stream"] is False
        assert body["system"] == "SYS"
        assert body["tools"] == [
            {"name": "get_tl", "description": "desc", "input_schema": {"type": "object"}}
        ]
        # tool_result + image user message merged into one user turn
        last = body["messages"][-1]
        assert last["role"] == "user" and [b["type"] for b in last["content"]] == [
            "tool_result",
            "text",
            "image",
        ]
        if body["model"] == "sse":

            def ant_ev(obj: dict[str, Any]) -> str:
                return "data: " + json.dumps(obj)

            sse_ant = "\n\n".join(
                [
                    ant_ev({"type": "message_start"}),
                    ant_ev({"type": "content_block_start", "index": 0,
                            "content_block": {"type": "text", "text": ""}}),
                    ant_ev({"type": "content_block_delta", "index": 0,
                            "delta": {"type": "text_delta", "text": "Xong"}}),
                    ant_ev({"type": "content_block_start", "index": 1,
                            "content_block": {"type": "tool_use", "id": "tu1", "name": "get_tl"}}),
                    ant_ev({"type": "content_block_delta", "index": 1,
                            "delta": {"type": "input_json_delta", "partial_json": '{"x":1}'}}),
                    ant_ev({"type": "message_stop"}),
                ]
            )  # fmt: skip
            return httpx.Response(200, text=sse_ant, headers={"content-type": "text/event-stream"})
        return httpx.Response(
            200,
            json={
                "content": [
                    {"type": "text", "text": "OK"},
                    {"type": "tool_use", "id": "tu2", "name": "get_tl", "input": {"k": 2}},
                ]
            },
        )

    t = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=t) as c:
        m = await openai_chat.complete(c, CFG, None, [{"role": "user", "content": "hi"}])
        assert m["content"] == "Chào bạn" and m["tool_calls"][0]["function"] == {
            "name": "get_tl",
            "arguments": '{"p":"1"}',
        }
        ant_cfg = LLMConfig(base_url="http://localhost:20127/v1", model="claude",
                            format="anthropic")  # fmt: skip
        assert await openai_chat.list_models(ant_cfg, "sk-a", t) == ["claude-opus-5-5"]
        msgs = [
            {"role": "system", "content": "SYS"},
            {"role": "user", "content": "xem"},
            {"role": "assistant", "content": None, "tool_calls": [call("c1", "get_tl", {"a": 1})]},
            {"role": "tool", "tool_call_id": "c1", "content": "ok"},
            {"role": "user", "content": [
                {"type": "text", "text": "Ảnh:"},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}},
            ]},
        ]  # fmt: skip
        tools = [{"type": "function", "function": {"name": "get_tl", "description": "desc",
                                                   "parameters": {"type": "object"}}}]  # fmt: skip
        m2 = await openai_chat.complete(c, ant_cfg, "sk-a", msgs, tools)
        assert m2["content"] == "OK" and m2["tool_calls"][0]["id"] == "tu2"
        m3 = await openai_chat.complete(
            c, ant_cfg.model_copy(update={"model": "sse"}), "sk-a", msgs, tools
        )
        assert m3["content"] == "Xong" and m3["tool_calls"][0]["function"]["arguments"] == '{"x":1}'
