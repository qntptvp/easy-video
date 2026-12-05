"""Chat with the assistant from the app: each message runs the user's Claude Code once (P2).

Decision 0011 / docs/decisions/0013-agent-chat.md. Same sandbox as scripts/agent.ps1: no built-in
tools (`--tools=`) except WebSearch/WebFetch for the chat, only the easyvideo MCP server, in a
workspace outside the repo, role from agent/CLAUDE.md. The message goes in on stdin (never on a
command line: `claude` is often a .cmd shim, and cmd.exe would interpret & | > in the text).
`--resume` continues the session.

Only the unmodified `claude` binary is started with the user's own login; this app never reads
or stores Claude credentials (CLAUDE.md §12).

Output: `claude -p --output-format stream-json --verbose` prints one JSON event per line; they
are reduced to the few events the chat UI shows (see `simplify`).
"""

import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.config import REPO_ROOT

MAX_MESSAGE = 8000


class ChatUnavailable(Exception):
    """Claude Code is not installed (or not found)."""


def workspace() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "easy-video-agent"


def claude_binary() -> str:
    """The real claude executable. An npm `claude.cmd` shim is resolved to the .exe it runs."""
    found = os.environ.get("CLAUDE_BIN") or shutil.which("claude")
    if not found:
        raise ChatUnavailable(
            "không tìm thấy Claude Code (lệnh claude). Cài Claude Code rồi đăng nhập."
        )
    p = Path(found)
    if p.suffix.lower() in (".cmd", ".bat", ".ps1"):
        exe = p.parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if not exe.is_file():
            raise ChatUnavailable(f"không chạy được {p.name} an toàn (không thấy claude.exe)")
        return str(exe)
    return str(p)


_auth_cache: tuple[float, dict[str, Any]] = (0.0, {})


def auth_status(max_age_s: float = 30) -> dict[str, Any]:
    """Is Claude Code installed and logged in? From `claude auth status --json`, keeping only
    what the app needs: never the token, nor the email (CLAUDE.md §12, privacy)."""
    global _auth_cache
    if time.monotonic() - _auth_cache[0] < max_age_s:
        return _auth_cache[1]
    out: dict[str, Any] = {"installed": False, "logged_in": False, "plan": None,
                           "expires_at": None, "error": None}  # fmt: skip
    try:
        exe = claude_binary()
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        r = subprocess.run([exe, "auth", "status", "--json"], capture_output=True, timeout=20,
                           check=False, creationflags=no_window)  # fmt: skip
        out["installed"] = True
        v = json.loads(r.stdout.decode("utf-8", errors="replace") or "{}")
        out["logged_in"] = bool(v.get("loggedIn"))
        out["plan"] = v.get("planTier") or v.get("subscriptionType")
        out["expires_at"] = v.get("loginExpiresAt")
        if v.get("authMethod") not in (None, "claude.ai"):
            out["plan"] = f"{out['plan'] or ''} ({v.get('authMethod')})".strip()
    except ChatUnavailable as e:
        out["error"] = str(e)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        out["error"] = f"không đọc được trạng thái đăng nhập: {e}"
    _auth_cache = (time.monotonic(), out)
    return out


def open_login_window() -> None:
    """A console window running `claude auth login`: the user signs in in the browser there.
    The app only starts it; the login stays between the user and Claude Code."""
    global _auth_cache
    exe = claude_binary()
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.Popen([exe, "auth", "login"], creationflags=flags, cwd=str(Path.home()))
    _auth_cache = (0.0, {})  # read it again next time


def prepare_workspace(api_url: str, role_extra: str = "", role_key: str = "default") -> Path:
    """Role, permissions and MCP config, rewritten each run so edits in agent/ apply.

    `role_extra`: the channel profile's part of the role (P2), appended to agent/CLAUDE.md;
    one role file per profile (`role_key`), so runs for different channels do not mix."""
    ws = workspace()
    (ws / ".claude").mkdir(parents=True, exist_ok=True)
    role = (REPO_ROOT / "agent" / "CLAUDE.md").read_text("utf-8")
    if role_extra:
        role = role.rstrip("\n") + "\n\n" + role_extra
    (ws / f"role-{role_key}.md").write_text(role, "utf-8")
    shutil.copyfile(REPO_ROOT / "agent" / "settings.json", ws / ".claude" / "settings.json")
    mcp = {"mcpServers": {"easyvideo": {
        "type": "stdio", "command": shutil.which("uv") or "uv",
        "args": ["run", "--directory", str(REPO_ROOT / "backend"), "python", "-m",
                 "app.agent.mcp_server"],
        "env": {"EASYVIDEO_API_URL": api_url},
    }}}  # fmt: skip
    (ws / "mcp-chat.json").write_text(json.dumps(mcp, indent=1), "utf-8")
    return ws


MODELS = ("sonnet", "opus", "haiku", "fable")
EFFORTS = ("low", "medium", "high")
WEB_TOOLS = ("WebSearch", "WebFetch")
# the owner's disk (decision 0018): only where the owner watches, like the web tools
DISK_TOOLS = ("mcp__easyvideo__browse_files", "mcp__easyvideo__import_file")


def command(
    ws: Path,
    resume: str | None,
    model: str = "sonnet",
    effort: str = "medium",
    role_key: str = "default",
    web: bool = False,
) -> list[str]:
    """`web`: also WebSearch and WebFetch (read-only lookups). Only for the chat, which the
    owner watches; jobs that read strangers' text alone (comments, captions) never get them,
    nor the tools that read the owner's disk."""
    if model not in MODELS or effort not in EFFORTS:  # they go on a command line: only known words
        raise ValueError(f"unknown model/effort: {model}/{effort}")
    tools = [
        "--tools=",
        "--allowedTools",
        "mcp__easyvideo",
        "--disallowedTools",
        ",".join(WEB_TOOLS + DISK_TOOLS),
    ]
    if web:
        tools = [
            "--tools=" + ",".join(WEB_TOOLS),
            "--allowedTools",
            "mcp__easyvideo," + ",".join(WEB_TOOLS),
        ]
    cmd = [claude_binary(), *tools, "--strict-mcp-config", "--mcp-config",
           str(ws / "mcp-chat.json"),
           "--append-system-prompt-file", str(ws / f"role-{role_key}.md"),
           "--model", model, "--effort", effort,
           "-p", "--output-format", "stream-json", "--verbose"]  # fmt: skip
    if resume:
        cmd += ["--resume", resume]
    return cmd


def _short(v: Any, n: int = 160) -> str:
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
    return s if len(s) <= n else s[: n - 1] + "…"


def simplify(ev: dict[str, Any]) -> list[dict[str, Any]]:
    """One stream-json event → the chat's events: session, text, tool, tool_result, done."""
    t = ev.get("type")
    if t == "system" and ev.get("subtype") == "init":
        bad = [m.get("name") for m in ev.get("mcp_servers", []) if m.get("status") != "connected"]
        out: list[dict[str, Any]] = [{"type": "session", "session_id": ev.get("session_id")}]
        if bad:
            msg = f"không nối được tool của app ({', '.join(bad)}): API có đang chạy không?"
            out.append({"type": "error", "message": msg})
        return out
    if t == "assistant":
        out = []
        for b in ev.get("message", {}).get("content", []):
            if b.get("type") == "text" and b.get("text", "").strip():
                out.append({"type": "text", "text": b["text"]})
            elif b.get("type") == "tool_use":
                name = str(b.get("name", "")).removeprefix("mcp__easyvideo__")
                inp = b.get("input") or {}
                what = inp.get("summary") or _short({k: v for k, v in inp.items() if k != "ops"})
                out.append({"type": "tool", "id": b.get("id"), "name": name, "detail": what})
        return out
    if t == "user":
        out = []
        for b in ev.get("message", {}).get("content", []):
            if isinstance(b, dict) and b.get("type") == "tool_result":
                c = b.get("content")
                text = (
                    " ".join(x.get("text", "") for x in c if isinstance(x, dict))
                    if isinstance(c, list)
                    else str(c or "")
                )
                out.append({"type": "tool_result", "id": b.get("tool_use_id"),
                            "ok": not b.get("is_error"), "detail": _short(text, 200)})  # fmt: skip
        return out
    if t == "result":
        return [{"type": "done", "session_id": ev.get("session_id"),
                 "is_error": bool(ev.get("is_error")), "result": ev.get("result"),
                 "turns": ev.get("num_turns")}]  # fmt: skip
    return []


class Run:
    """One `claude -p` process: write the message to stdin, iterate its simplified events."""

    def __init__(
        self,
        message: str,
        resume: str | None,
        api_url: str,
        model: str = "sonnet",
        effort: str = "medium",
        role_extra: str = "",
        role_key: str = "default",
        web: bool = False,
    ) -> None:
        if not re.fullmatch(r"[\w-]{1,64}", role_key):
            raise ValueError("bad role key")
        ws = prepare_workspace(api_url, role_extra, role_key)
        env = {**os.environ, "ENABLE_CLAUDEAI_MCP_SERVERS": "false"}
        env.pop("VIRTUAL_ENV", None)
        self.proc = subprocess.Popen(
            command(ws, resume, model, effort, role_key, web), cwd=ws, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
        assert self.proc.stdin is not None
        self.proc.stdin.write(message.encode("utf-8"))
        self.proc.stdin.close()
        self.stderr: list[bytes] = []
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self) -> None:
        assert self.proc.stderr is not None
        for chunk in iter(lambda: self.proc.stderr.read(4096), b""):  # type: ignore[union-attr]
            self.stderr = [*self.stderr[-50:], chunk]

    def events(self) -> Iterator[dict[str, Any]]:
        """Blocking: run it in a thread."""
        assert self.proc.stdout is not None
        done = False
        for raw in self.proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            for e in simplify(ev):
                done = done or e["type"] == "done"
                yield e
        code = self.proc.wait()
        if not done:
            tail = b"".join(self.stderr).decode("utf-8", errors="replace").strip()[-500:]
            yield {"type": "error", "message": f"Claude Code dừng (mã {code}). {tail}".strip()}

    def stop(self) -> None:
        """Kill it and its children (the MCP server it started)."""
        if self.proc.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"],
                           capture_output=True, check=False)  # fmt: skip
        else:
            self.proc.kill()
