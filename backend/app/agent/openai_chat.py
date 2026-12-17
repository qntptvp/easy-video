"""The assistant through an OpenAI-compatible chat API (decision 0020), next to Claude Code.

Claude Code runs its own tool loop; a chat-completions API only answers one turn. So this module
runs the loop: it starts the same MCP server Claude Code uses (`app.agent.mcp_server`, the app's
tools and nothing else, every call logged in `agent_actions`), offers its tools as functions,
calls the ones the model asks for and sends the results back, until the model answers in text.
The events are the chat's own (`session`, `text`, `tool`, `tool_result`, `done`, `error`), so the
chat UI does not care which assistant answered.

Settings: base URL and model in `data/assistant/llm.json`; the key encrypted for this Windows
user (DPAPI, like the YouTube token) in `data/assistant/llm-key.bin`. Never in the repo or .env.
Conversations: one JSON file per session in the assistant workspace (pictures dropped once a
turn is over, they would make every later request heavy).
"""

import asyncio
import contextlib
import json
import os
import queue
import re
import sys
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any, Protocol, TextIO
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel

from app.agent.chat import ChatUnavailable, _short, workspace
from app.config import REPO_ROOT, get_settings
from app.youtube import secure

MAX_TURNS = 40  # model calls per message; a Short takes ~15-25
TIMEOUT_S = 180.0  # one model call (7 pictures through the web proxy: 12-35 s; it can hang)
RETRY_DELAY_S = 3.0  # one more try after a timeout or a server error
MAX_TOOL_TEXT = 60_000  # characters of one tool result sent back to the model
MAX_HISTORY = 400  # messages kept per conversation
SESSION_RE = re.compile(r"[0-9a-f-]{36}")
MODEL_RE = re.compile(r"[\w.:/@-]{1,100}")  # same rule as the API schema

PREFACE = """\
Bạn là trợ lý dựng video của app easy-video, chạy qua API kiểu OpenAI (không phải Claude Code).
Vai trò bên dưới viết cho Claude Code; áp dụng nguyên như vậy, với hai khác biệt:
- tool `mcp__easyvideo__X` trong tài liệu chính là function `X` của bạn;
- bạn KHÔNG có WebSearch hay WebFetch: không tra web được; điều chưa chắc thì nói rõ là chưa chắc.
Muốn làm gì trong app thì gọi function, đừng chỉ mô tả.
Gọi function theo từng bước: chỉ gọi cùng lúc các function đọc (get_, list_, search_…). Id
(project, clip, job…) chỉ lấy từ kết quả function đã trả về, không bao giờ tự đặt hay đoán.
Không tự viết kết quả của function; chờ app trả về. Function báo LỖI thì việc đó CHƯA xong:
sửa rồi gọi lại, hoặc nói thật với người dùng là chưa làm được.
Xong việc thì trả lời ngắn gọn bằng tiếng Việt.
"""


# tools that only read: several may run in one turn. Any other call ends the turn's batch, so
# a model that sends a whole plan at once (guessing ids it has not seen yet) gets the real
# result before its next step (Gemini via a web proxy, 2026-12-17)
READ_TOOL_RE = re.compile(r"(get_|list_|search_)\w*|operation_help|browse_files")
FAKE_RESULT_RE = re.compile(r"\[Tool result for", re.IGNORECASE)


# ---------------------------------------------------------------- settings


class LLMConfig(BaseModel):
    base_url: str
    model: str


def _dir() -> Path:
    return get_settings().data_dir / "assistant"


def _config_path() -> Path:
    return _dir() / "llm.json"


def _key_path() -> Path:
    return _dir() / "llm-key.bin"


def normalize_base_url(url: str) -> str:
    """`http://host:port/v1` (a pasted `.../chat/completions` is cut back). http(s) only."""
    u = url.strip().rstrip("/")
    u = u.removesuffix("/chat/completions").rstrip("/")
    parts = urlsplit(u)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("địa chỉ phải bắt đầu bằng http:// hoặc https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("địa chỉ không được chứa tài khoản, ? hay #: key nhập ở ô riêng")
    return u


def load_config() -> LLMConfig | None:
    try:
        return LLMConfig.model_validate_json(_config_path().read_text("utf-8"))
    except (OSError, ValueError):
        return None


def api_key() -> str | None:
    try:
        raw = secure.read_secret(_key_path())
    except OSError:
        return None
    return raw.decode("utf-8") if raw else None


def save_config(base_url: str, model: str, key: str | None) -> LLMConfig:
    """`key` None keeps the saved one; "" removes it (a local proxy may need none)."""
    cfg = LLMConfig(base_url=normalize_base_url(base_url), model=model.strip())
    _dir().mkdir(parents=True, exist_ok=True)
    tmp = _config_path().with_suffix(".part")
    tmp.write_text(cfg.model_dump_json(indent=1), "utf-8")
    os.replace(tmp, _config_path())
    if key is not None:
        if key.strip():
            secure.write_secret(_key_path(), key.strip().encode("utf-8"))
        else:
            _key_path().unlink(missing_ok=True)
    return cfg


def delete_config() -> None:
    _config_path().unlink(missing_ok=True)
    _key_path().unlink(missing_ok=True)


# ---------------------------------------------------------------- one model call


class LLMError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable  # timeout, connection, 429 or 5xx: worth one more try


async def complete(
    client: httpx.AsyncClient,
    cfg: LLMConfig,
    key: str | None,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """One chat completion; returns the assistant message (`content`, `tool_calls`)."""
    body: dict[str, Any] = {"model": cfg.model, "messages": messages}
    if tools:
        body["tools"] = tools
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        r = await client.post(f"{cfg.base_url}/chat/completions", json=body, headers=headers,
                              timeout=TIMEOUT_S)  # fmt: skip
    except httpx.TimeoutException as e:
        raise LLMError(f"API không trả lời sau {TIMEOUT_S:.0f} giây", retryable=True) from e
    except httpx.HTTPError as e:
        msg = f"không gọi được {cfg.base_url}: {e.__class__.__name__} {e}"
        raise LLMError(msg, retryable=True) from e
    if r.status_code != 200:
        retry = r.status_code == 429 or r.status_code >= 500
        raise LLMError(f"API trả lỗi {r.status_code}: {r.text[:300]}", retryable=retry)
    try:
        msg = r.json()["choices"][0]["message"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise LLMError(f"API trả về không đúng dạng chat completion: {r.text[:300]}") from e
    if not isinstance(msg, dict):
        raise LLMError("API trả về không đúng dạng chat completion")
    return msg


async def test_connection(cfg: LLMConfig, key: str | None) -> tuple[float, str]:
    """A tiny question without tools: (seconds, answer)."""
    t = time.monotonic()
    async with httpx.AsyncClient() as client:
        msg = await complete(client, cfg, key, [
            {"role": "user", "content": "Trả lời đúng một chữ: OK"}])  # fmt: skip
    return time.monotonic() - t, str(msg.get("content") or "").strip()[:200]


async def list_models(
    cfg: LLMConfig, key: str | None, transport: httpx.AsyncBaseTransport | None = None
) -> list[str]:
    """The model ids the API offers (`GET {base_url}/models`), sorted; [] if it lists none."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            r = await client.get(f"{cfg.base_url}/models", headers=headers, timeout=20.0)
    except httpx.HTTPError as e:
        raise LLMError(f"không gọi được {cfg.base_url}: {e.__class__.__name__} {e}") from e
    if r.status_code != 200:
        raise LLMError(f"API trả lỗi {r.status_code}: {r.text[:300]}")
    try:
        data = r.json().get("data") or []
        ids = {str(m["id"]) for m in data if isinstance(m, dict) and m.get("id")}
    except (ValueError, AttributeError, TypeError) as e:
        raise LLMError(f"API trả danh sách model không đúng dạng: {r.text[:300]}") from e
    return sorted(i for i in ids if MODEL_RE.fullmatch(i))


# ---------------------------------------------------------------- the tool loop


class ToolResult(BaseModel):
    ok: bool
    text: str
    images: list[tuple[str, str]] = []  # (mime type, base64)


class ToolBox(Protocol):
    async def call(self, name: str, args: dict[str, Any]) -> ToolResult: ...


Emit = Callable[[dict[str, Any]], None]
Complete = Callable[[list[dict[str, Any]], list[dict[str, Any]]], Awaitable[dict[str, Any]]]


def function_specs(tools: list[Any]) -> list[dict[str, Any]]:
    """MCP tools → OpenAI `tools` entries."""
    return [{"type": "function", "function": {
        "name": t.name, "description": (t.description or "")[:4000],
        "parameters": t.input_schema or {"type": "object", "properties": {}},
    }} for t in tools]  # fmt: skip


async def converse(
    complete_fn: Complete,
    toolbox: ToolBox,
    system: str,
    history: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    emit: Emit,
    max_turns: int = MAX_TURNS,
    retry_delay_s: float = RETRY_DELAY_S,
) -> tuple[list[dict[str, Any]], int, str | None]:
    """Run the model until it answers without asking for a tool. `history` ends with the new
    user message; returns (history with the answer, model calls, error or None).

    Pictures go out once, in the call right after the tool that returned them; later calls
    get a short note instead (sending them again made a web proxy time out, 2026-12-17)."""
    msgs = list(history)
    failed = 0
    for turn in range(1, max_turns + 1):
        sent = [
            {"role": "system", "content": system},
            *drop_pictures(msgs[:-1], keep=0),
            *msgs[-1:],
        ]
        try:
            try:
                msg = await complete_fn(sent, tools)
            except LLMError as e:
                if not e.retryable:
                    raise
                await asyncio.sleep(retry_delay_s)
                msg = await complete_fn(sent, tools)
        except LLMError as e:
            return msgs, turn, str(e) + (" (đã thử lại 1 lần)" if e.retryable else "")
        text = msg.get("content")
        if isinstance(text, list):  # some servers send content parts
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        calls = [c for c in msg.get("tool_calls") or [] if isinstance(c, dict)]
        if calls and isinstance(text, str) and FAKE_RESULT_RE.search(text):
            text = None  # results it wrote itself, before any tool ran: never shown or kept
        entry: dict[str, Any] = {"role": "assistant", "content": text or None}
        if calls:
            entry["tool_calls"] = calls
        msgs.append(entry)
        if isinstance(text, str) and text.strip():
            emit({"type": "text", "text": text.strip()})
        if not calls:
            if failed:
                note = (f"(App: trong lúc làm có {failed} lệnh gọi tool báo lỗi. "
                        "Kiểm tra lại trong editor trước khi tin là đã xong.)")  # fmt: skip
                emit({"type": "text", "text": note})
            return msgs, turn, None
        pictures: list[dict[str, Any]] = []
        stop: str | None = None  # why the rest of this batch does not run
        for c in calls:
            cid = str(c.get("id") or uuid.uuid4().hex[:12])
            c["id"] = cid
            fn = c.get("function") or {}
            name = str(fn.get("name", ""))
            if stop:
                msgs.append({"role": "tool", "tool_call_id": cid, "content": "BỎ QUA, chưa chạy: "
                             f"{stop}. Xem kết quả đó rồi mới gọi lại nếu còn cần."})  # fmt: skip
                continue
            bad: str | None = None
            try:
                args = json.loads(fn.get("arguments") or "{}")
                if not isinstance(args, dict):
                    raise ValueError("arguments is not an object")
            except ValueError as e:
                args, bad = {}, f"tham số không phải JSON object: {e}"
            what = args.get("summary") or _short({k: v for k, v in args.items() if k != "ops"})
            emit({"type": "tool", "id": cid, "name": name, "detail": what})
            if bad:
                res = ToolResult(ok=False, text=bad)
            else:
                try:
                    res = await toolbox.call(name, args)
                except Exception as e:  # a broken tool must not end the chat
                    res = ToolResult(ok=False, text=f"{e.__class__.__name__}: {e}")
            emit({"type": "tool_result", "id": cid, "ok": res.ok, "detail": _short(res.text, 200)})
            out = res.text[:MAX_TOOL_TEXT]
            if not res.ok:
                out = "LỖI: " + out
                failed += 1
                stop = f"{name} vừa báo lỗi"
            elif not READ_TOOL_RE.fullmatch(name):
                stop = f"{name} vừa thay đổi dữ liệu, các bước sau phải dựa trên kết quả của nó"
            if res.images:
                out += f"\n[{len(res.images)} ảnh: xem tin nhắn kế tiếp]"
                pictures += [{"type": "image_url", "image_url": {"url": f"data:{m};base64,{d}"}}
                             for m, d in res.images]  # fmt: skip
            msgs.append({"role": "tool", "tool_call_id": cid, "content": out})
        if pictures:  # tool messages carry text only: the pictures follow as a user message
            msgs.append({"role": "user", "content": [
                {"type": "text", "text": "Ảnh do tool vừa trả về:"}, *pictures]})  # fmt: skip
    return msgs, max_turns, f"dừng sau {max_turns} lượt gọi model: chia việc nhỏ hơn rồi nhắn tiếp"


def drop_pictures(msgs: list[dict[str, Any]], keep: int = MAX_HISTORY) -> list[dict[str, Any]]:
    """Pictures → a short note; with `keep` > 0 also only the newest `keep` messages."""
    out = []
    for m in msgs:
        c = m.get("content")
        if isinstance(c, list) and any(p.get("type") == "image_url" for p in c):
            n = sum(p.get("type") == "image_url" for p in c)
            m = {**m, "content": f"[{n} ảnh đã xem ở lượt trước, không gửi lại]"}
        out.append(m)
    if keep and len(out) > keep:  # keep the newest, starting at a user message
        out = out[-keep:]
        while out and out[0].get("role") != "user":
            out.pop(0)
    return out


# ---------------------------------------------------------------- conversations


def _sessions() -> Path:
    return workspace() / "api-sessions"


def load_session(sid: str) -> list[dict[str, Any]] | None:
    if not SESSION_RE.fullmatch(sid):
        return None
    try:
        v = json.loads((_sessions() / f"{sid}.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return v.get("messages") if isinstance(v, dict) else None


def save_session(sid: str, msgs: list[dict[str, Any]]) -> None:
    d = _sessions()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / f"{sid}.part"
    tmp.write_text(json.dumps({"messages": msgs}, ensure_ascii=False), "utf-8")
    os.replace(tmp, d / f"{sid}.json")


# ---------------------------------------------------------------- the app's tools over MCP


class McpToolBox:
    def __init__(self, session: Any) -> None:
        self.session = session

    async def call(self, name: str, args: dict[str, Any]) -> ToolResult:
        r = await self.session.call_tool(name, args)
        texts, images = [], []
        for c in r.content:
            if getattr(c, "type", None) == "text":
                texts.append(c.text)
            elif getattr(c, "type", None) == "image":
                images.append((c.mime_type, c.data))
        return ToolResult(ok=not r.is_error, text="\n".join(texts), images=images)


def system_prompt(instructions: str, role_extra: str) -> str:
    role = (REPO_ROOT / "agent" / "CLAUDE.md").read_text("utf-8")
    parts = [PREFACE, "# Hướng dẫn các tool\n" + instructions, role]
    if role_extra:
        parts.append(role_extra)
    return "\n\n".join(p.strip() for p in parts if p.strip())


class Run:
    """Same face as `chat.Run`: iterate `events()` (blocking, in a thread), `stop()`."""

    def __init__(
        self, message: str, resume: str | None, api_url: str, role_extra: str = "",
        model: str | None = None,
    ) -> None:  # fmt: skip
        cfg = load_config()
        if cfg is None:
            raise ChatUnavailable("chưa cài đặt trợ lý qua API: vào trang Hệ thống, mục Trợ lý AI")
        if model:  # picked in the chat; the saved one is the default
            cfg = cfg.model_copy(update={"model": model})
        history: list[dict[str, Any]] = []
        if resume:
            old = load_session(resume)
            if old is None:
                raise ChatUnavailable("không tìm thấy cuộc trò chuyện cũ: bấm Trò chuyện mới")
            history = old
        self.cfg, self.key = cfg, api_key()
        self.sid = resume or str(uuid.uuid4())
        self.history = [*history, {"role": "user", "content": message}]
        self.api_url, self.role_extra = api_url, role_extra
        self.q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.task: asyncio.Task[None] | None = None
        self.stopped = False
        threading.Thread(target=self._thread, daemon=True).start()

    def _thread(self) -> None:
        log_path = workspace() / "mcp-api.log"  # the MCP server's stderr
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            with open(log_path, "a", encoding="utf-8") as errlog:
                asyncio.run(self._main(errlog))
        except BaseException as e:  # reported to the chat, never raised
            if not self.stopped:
                self.q.put({"type": "error", "message": f"Trợ lý dừng: {e.__class__.__name__} {e}"})
        finally:
            self.q.put(None)

    async def _main(self, errlog: TextIO) -> None:
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.stopped:
            return
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        emit = self.q.put
        emit({"type": "session", "session_id": self.sid})
        env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "app.agent.mcp_server"],
            cwd=str(REPO_ROOT / "backend"), env={**env, "EASYVIDEO_API_URL": self.api_url},
        )  # fmt: skip
        async with stdio_client(params, errlog=errlog) as (r, w), ClientSession(r, w) as s:
            init = await s.initialize()
            tools = function_specs((await s.list_tools()).tools)
            system = system_prompt(init.instructions or "", self.role_extra)
            async with httpx.AsyncClient() as client:

                async def call(
                    msgs: list[dict[str, Any]], t: list[dict[str, Any]]
                ) -> dict[str, Any]:
                    return await complete(client, self.cfg, self.key, msgs, t)

                msgs, turns, err = await converse(call, McpToolBox(s), system, self.history,
                                                  tools, emit)  # fmt: skip
        save_session(self.sid, drop_pictures(msgs))
        last = next(
            (m.get("content") for m in reversed(msgs) if m.get("role") == "assistant"), None
        )
        result = err or (last if isinstance(last, str) else None)
        emit({"type": "done", "session_id": self.sid, "is_error": err is not None,
              "result": result, "turns": turns})  # fmt: skip

    def events(self) -> Iterator[dict[str, Any]]:
        while (ev := self.q.get()) is not None:
            yield ev

    def stop(self) -> None:
        """Cancel the loop; leaving `stdio_client` ends the MCP server process."""
        self.stopped = True
        if self.loop is not None and self.task is not None:
            with contextlib.suppress(RuntimeError):  # the loop already ended
                self.loop.call_soon_threadsafe(self.task.cancel)
