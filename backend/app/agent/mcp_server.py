"""MCP server: the app's editing tools for Claude Code acting as the agent.

Design: docs/agent-scope-proposal.md §7 (P2). Claude Code starts this over stdio (see
`agent-workspace/mcp.json`, `scripts/agent.ps1`) with every built-in tool switched off, so these
tools are all it can do. They call the REST API like the editor does (`X-Actor: agent`), so the
same validation applies and every edit is an ordinary, undoable version. Every call is logged
in `agent_actions` (CLAUDE.md §4.7).

Not here on purpose: upload, deleting files, replacing a whole timeline (§4, §12). Render: only
within the limits the API applies to the agent (owner's decision 2026-12-02, decision 0011).

Run by hand: `uv run python -m app.agent.mcp_server` (needs the API on EASYVIDEO_API_URL).
"""

import asyncio
import contextlib
import json
import os
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, TypeVar, get_args

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.utilities.types import Image
from mcp_types import TextContent
from pydantic import TypeAdapter

from app.schemas.operations import Operation
from app.schemas.timeline import Timeline

API_URL = os.environ.get("EASYVIDEO_API_URL", "http://127.0.0.1:8000")
MAX_OPS = 50  # per apply_ops call: big edits are split, so each step stays reviewable
MAX_LIST = 400  # lines/captions returned at once
RENDER_WAIT_S = 240  # render_video waits this long, then says to call again
NARRATE_WAIT_S = 180  # get_narration(job_id=...) waits this long before returning running status
MAX_FRAMES = 12  # pictures per get_frames call (each costs the model ~300 tokens at 512 px)

INSTRUCTIONS = """\
Tools of the easy-video editor. Times are in milliseconds of TIMELINE time unless stated.
Every edit needs the `base_version` you last read (get_timeline); on a conflict, read again.
Each edit is one undoable version the user sees in the editor. Always pass a short Vietnamese
`summary` of what you changed: it is shown to the user and kept in the log.
When `apply_ops` returns `warnings` (e.g. a text crossing the frame edge), fix them before
rendering: give the text a box `width` (it wraps inside), a smaller `size`, or move it in.
The owner's media files: browse_files → import_file → get_file_status → create_project.
Before talking about the channel's numbers: refresh_channel_stats, then get_channel_stats."""

_OP_MODELS = {
    get_args(m.model_fields["op"].annotation)[0]: m for m in get_args(get_args(Operation)[0])
}
T = TypeVar("T")
_ops_adapter: TypeAdapter[list[Operation]] = TypeAdapter(list[Operation])


def _detail(r: httpx.Response) -> str:
    try:
        d = r.json().get("detail", r.text)
    except ValueError:
        return r.text[:500]
    if isinstance(d, dict):
        return str(d.get("message") or d)
    return str(d)[:1000]


class Api:
    """Thin REST client. Errors become ToolError with the API's own message."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self.c = client

    async def call(self, method: str, path: str, **kw: Any) -> Any:
        r = await self.c.request(method, path, **kw)
        if r.status_code == 409:
            msg = f"Timeline đã đổi ({_detail(r)}). Đọc lại bằng get_timeline rồi thử lại."
            raise ToolError(msg)
        if r.status_code >= 400:
            raise ToolError(f"{r.status_code}: {_detail(r)}")
        if "json" in r.headers.get("content-type", ""):
            return r.json()
        return r.text


def _ms(ms: int) -> str:
    s, ms = divmod(ms, 1000)
    m, s = divmod(s, 60)
    return f"{m:02d}:{s:02d}.{ms // 100}"


def _summary_of(state: dict[str, Any], names: dict[str, str]) -> dict[str, Any]:
    """A compact view of a timeline for the model: positions resolved to timeline time."""
    tl = Timeline.model_validate(state["timeline"])
    out = tl.output
    return {
        "project_id": state["project_id"],
        "version": state["version"],
        "can_undo": state["can_undo"],
        "duration_ms": tl.duration_ms,
        "output": {"width": out.width, "height": out.height, "fit": out.fit},
        "main": [
            {
                "clip_id": p.clip.id,
                "start_ms": p.start_ms,
                "end_ms": p.end_ms,
                "asset": names.get(p.clip.asset_id, p.clip.asset_id),
                "asset_id": p.clip.asset_id,
                "source_in_ms": p.clip.in_ms,
                "source_out_ms": p.clip.out_ms,
            }
            for p in tl.placed()
        ],
        "tracks": [
            {
                "track_id": t.id,
                "kind": t.kind,
                "muted": t.muted,
                "items": [
                    {
                        "item_id": it.id,
                        "asset": names.get(it.asset_id, it.asset_id),
                        "start_ms": tl.item_start_ms(it),
                        "duration_ms": it.out_ms - it.in_ms,
                        "overlay": it.transform is not None,
                    }
                    for it in t.items
                ],
            }
            for t in tl.tracks
        ],
        "captions": {
            "count": len(tl.captions.items),
            "burnt_in": not tl.captions.muted,
            "style": tl.captions.style.model_dump(),
        },
        "titles": [
            {
                "title_id": t.id,
                "start_ms": tl.anchor_ms(t.anchor),
                "duration_ms": t.duration_ms,
                "template": t.template,
                "text": t.text,
            }
            for t in tl.titles
        ],
    }


def build_server(client: httpx.AsyncClient, session_id: str | None = None) -> MCPServer:
    api = Api(client)
    session = session_id or uuid.uuid4().hex
    server = MCPServer("easyvideo", instructions=INSTRUCTIONS)

    async def logged(
        tool: str,
        params: dict[str, Any],
        fn: Callable[[], Awaitable[T]],
        *,
        project_id: str | None = None,
        version_before: int | None = None,
        summary: str | None = None,
    ) -> T:
        """Run one tool and log it (also when it fails). The log never breaks the tool."""
        ok, error = True, None
        result: T | None = None
        try:
            result = await fn()
            return result
        except ToolError as e:
            ok, error = False, str(e)
            raise
        except Exception as e:  # unexpected: logged, then reported to the model
            ok, error = False, f"{type(e).__name__}: {e}"
            raise ToolError(error) from e
        finally:
            after = result.get("version") if isinstance(result, dict) else None
            short = result if isinstance(result, dict) and len(json.dumps(result)) < 4000 else None
            with contextlib.suppress(httpx.HTTPError):
                await client.post("/api/agent-actions", json={
                    "session_id": session, "project_id": project_id, "tool": tool,
                    "params": params, "ok": ok, "result": short, "error": error,
                    "summary": summary, "version_before": version_before,
                    "version_after": after if after != version_before else None,
                })  # fmt: skip

    async def asset_names() -> dict[str, str]:
        rows = await api.call("GET", "/api/assets", params={"hidden": "include"})
        return {a["id"]: a["original_name"] for a in rows}

    async def state(project_id: str) -> dict[str, Any]:
        st: dict[str, Any] = await api.call("GET", f"/api/projects/{project_id}/timeline")
        return st

    # ------------------------------------------------------------------ read

    @server.tool()
    async def list_projects() -> list[dict[str, Any]]:
        """All projects, most recently changed first: id, name, current version."""

        async def run() -> list[dict[str, Any]]:
            rows = await api.call("GET", "/api/projects")
            rows.sort(key=lambda p: p["updated_at"], reverse=True)
            return [{k: p[k] for k in ("id", "name", "head_version", "updated_at")} for p in rows]

        return await logged("list_projects", {}, run)

    @server.tool()
    async def get_timeline(project_id: str) -> dict[str, Any]:
        """The project's current timeline, compact: version (pass it as base_version when
        editing), main-track clips with their timeline times, extra tracks, captions, text."""

        async def run() -> dict[str, Any]:
            return _summary_of(await state(project_id), await asset_names())

        return await logged("get_timeline", {"project_id": project_id}, run, project_id=project_id)

    @server.tool()
    async def get_transcript(
        project_id: str,
        query: str | None = None,
        start_ms: int | None = None,
        end_ms: int | None = None,
    ) -> dict[str, Any]:
        """What is said on the timeline, line by line, in timeline time (words already cut are
        gone). `unsure`: words Whisper was not sure about, often mis-heard. Optional filters:
        `query` (case-insensitive text), `start_ms`/`end_ms` (lines overlapping the range)."""
        params = {"project_id": project_id, "query": query, "start_ms": start_ms, "end_ms": end_ms}

        async def run() -> dict[str, Any]:
            tr = await api.call("GET", f"/api/projects/{project_id}/timeline/transcript")
            lines = tr["lines"]
            if query:
                lines = [ln for ln in lines if query.lower() in ln["text"].lower()]
            if start_ms is not None:
                lines = [ln for ln in lines if ln["end_ms"] > start_ms]
            if end_ms is not None:
                lines = [ln for ln in lines if ln["start_ms"] < end_ms]
            more = len(lines) > MAX_LIST
            return {
                "version": tr["version"],
                "missing_transcripts": tr["missing_asset_ids"],
                "lines": [
                    {**ln, "at": f"{_ms(ln['start_ms'])}–{_ms(ln['end_ms'])}"}
                    for ln in lines[:MAX_LIST]
                ],
                "truncated": more,
            }

        return await logged("get_transcript", params, run, project_id=project_id)

    @server.tool()
    async def get_scenes(project_id: str) -> dict[str, Any]:
        """The shots on the main track, in timeline time (clips split at scene changes). For a
        video without speech: look at a frame of each shot (get_frames) to see what happens."""

        async def run() -> dict[str, Any]:
            sc = await api.call("GET", f"/api/projects/{project_id}/timeline/scenes")
            scenes = [
                {**s, "at": f"{_ms(s['start_ms'])}–{_ms(s['end_ms'])}",
                 "middle_ms": (s["start_ms"] + s["end_ms"]) // 2}
                for s in sc["scenes"]
            ]  # fmt: skip
            return {"version": sc["version"], "missing_scene_analysis": sc["missing_asset_ids"],
                    "scenes": scenes[:MAX_LIST], "truncated": len(scenes) > MAX_LIST}  # fmt: skip

        return await logged("get_scenes", {"project_id": project_id}, run, project_id=project_id)

    @server.tool()
    async def get_frames(
        project_id: str, times_ms: list[int], width: int = 512
    ) -> list[TextContent | Image]:
        """Pictures of the main track at the given timeline times (at most 12 per call), each
        after a line naming its time. Only the main clip is shown: no b-roll, overlays or
        captions. width 160-1280 px; 512 is enough to see what happens."""
        params = {"project_id": project_id, "times_ms": times_ms, "width": width}

        async def run() -> list[TextContent | Image]:
            if not times_ms:
                raise ToolError("times_ms is empty")
            if len(times_ms) > MAX_FRAMES:
                raise ToolError(f"at most {MAX_FRAMES} frames per call; split the request")
            out: list[TextContent | Image] = []
            for t in times_ms:
                r = await client.get(f"/api/projects/{project_id}/timeline/frame",
                                     params={"t_ms": t, "width": width})  # fmt: skip
                if r.status_code != 200:
                    out.append(TextContent(type="text", text=f"{_ms(t)}: {_detail(r)}"))
                    continue
                out.append(TextContent(type="text", text=f"Khung hình lúc {_ms(t)} ({t} ms):"))
                out.append(Image(data=r.content, format="jpeg"))
            return out

        return await logged("get_frames", params, run, project_id=project_id)

    @server.tool()
    async def render_video(project_id: str, summary: str) -> dict[str, Any]:
        """Render the project's current version to MP4 and wait for it (a Short: about 30 s),
        then look at it with get_render_frames. Limits: videos under 3 minutes only (longer:
        ask the owner, who presses Xuất video); one render at a time per project (a running one
        is waited for); a version already rendered gives that render back. Your older renders
        of the project are removed when the new one is done. Nothing is uploaded."""

        async def run() -> dict[str, Any]:
            q = {"project_id": project_id, "kind": "render", "limit": 5}
            jobs = await api.call("GET", "/api/jobs", params=q)
            busy = next((j for j in jobs if j["status"] in ("queued", "running")), None)
            job = busy or await api.call("POST", f"/api/projects/{project_id}/renders", json={})
            for _ in range(RENDER_WAIT_S // 2):
                if job["status"] in ("succeeded", "failed", "cancelled"):
                    break
                await asyncio.sleep(2)
                job = await api.call("GET", f"/api/jobs/{job['id']}")
            res = job.get("result") or {}
            out: dict[str, Any] = {"job_id": job["id"], "status": job["status"],
                                   "version": res.get("version"),
                                   "duration_ms": res.get("duration_ms")}  # fmt: skip
            if busy:
                out["note"] = "đã có bản render đang chạy: đợi bản đó (có thể là phiên bản cũ)"
            if job["status"] == "failed":
                out["error"] = job.get("error")
            elif job["status"] != "succeeded":
                out["note"] = "chưa xong: gọi lại render_video sau ít phút để đợi tiếp"
            return out

        return await logged("render_video", {"project_id": project_id}, run,
                            project_id=project_id, summary=summary)  # fmt: skip

    @server.tool()
    async def get_render_frames(
        project_id: str, times_ms: list[int], width: int = 360
    ) -> list[TextContent | Image]:
        """Pictures of the project's LATEST FINISHED RENDER at the given times (at most 12 per
        call): what viewers will see, with the vertical framing, zoom, effects, b-roll, texts
        and captions. Use it to check a Short before saying it is done (first second, size of
        the subject, text over faces or food). Says when the render is older than the
        timeline: then render_video again (or, over 3 minutes, ask the owner)."""
        params = {"project_id": project_id, "times_ms": times_ms, "width": width}

        async def run() -> list[TextContent | Image]:
            if not times_ms:
                raise ToolError("times_ms is empty")
            if len(times_ms) > MAX_FRAMES:
                raise ToolError(f"at most {MAX_FRAMES} frames per call; split the request")
            out: list[TextContent | Image] = []
            for t in times_ms:
                r = await client.get(f"/api/projects/{project_id}/renders/latest/frame",
                                     params={"t_ms": t, "width": width})  # fmt: skip
                if r.status_code != 200:
                    out.append(TextContent(type="text", text=f"{_ms(t)}: {_detail(r)}"))
                    continue
                if not out:
                    rv, hv = r.headers.get("x-render-version"), r.headers.get("x-head-version")
                    old = f", CŨ HƠN timeline (phiên bản {hv}): chưa có các sửa sau đó"
                    note = f"Bản render phiên bản {rv}" + ("" if rv == hv else old)
                    out.append(TextContent(type="text", text=note))
                out.append(TextContent(type="text", text=f"Bản render lúc {_ms(t)} ({t} ms):"))
                out.append(Image(data=r.content, format="jpeg"))
            return out

        return await logged("get_render_frames", params, run, project_id=project_id)

    @server.tool()
    async def get_captions(
        project_id: str, start_ms: int | None = None, end_ms: int | None = None
    ) -> dict[str, Any]:
        """The subtitle lines: id, timeline start/end, text, and whether word timings remain
        (edited text loses them). Use with set_caption / split_caption / merge_captions."""
        params = {"project_id": project_id, "start_ms": start_ms, "end_ms": end_ms}

        async def run() -> dict[str, Any]:
            st = await state(project_id)
            tl = Timeline.model_validate(st["timeline"])
            caps = []
            for c in tl.captions.items:
                s = tl.caption_start_ms(c)
                e = s + c.duration_ms
                if (start_ms is not None and e <= start_ms) or (end_ms is not None and s >= end_ms):
                    continue
                caps.append({"caption_id": c.id, "start_ms": s, "end_ms": e, "text": c.text,
                             "has_words": bool(c.words)})  # fmt: skip
            return {"version": st["version"], "captions": caps[:MAX_LIST],
                    "truncated": len(caps) > MAX_LIST}  # fmt: skip

        return await logged("get_captions", params, run, project_id=project_id)

    @server.tool()
    async def operation_help(op: str | None = None) -> dict[str, Any]:
        """Without `op`: the names of all timeline operations with one line each. With `op`
        (e.g. "cut_range"): its full JSON schema, to build the `ops` of apply_ops."""

        async def run() -> dict[str, Any]:
            if op is None:
                return {
                    name: ((m.__doc__ or "").strip().splitlines() or [""])[0]
                    for name, m in sorted(_OP_MODELS.items())
                }
            if op not in _OP_MODELS:
                raise ToolError(f"unknown operation {op!r}; call operation_help() for the list")
            schema: dict[str, Any] = _OP_MODELS[op].model_json_schema()
            return schema

        return await logged("operation_help", {"op": op}, run)

    # ------------------------------------------------------------------ edit

    @server.tool()
    async def apply_ops(
        project_id: str, base_version: int, ops: list[dict[str, Any]], summary: str
    ) -> dict[str, Any]:
        """Apply timeline operations, in order and all-or-nothing, as ONE new version (undoable).
        At most 50 operations per call. Cut ranges from the END of the timeline backwards, so
        earlier times do not move. `summary`: one Vietnamese sentence for the user."""
        params = {"project_id": project_id, "base_version": base_version, "ops": ops}

        async def run() -> dict[str, Any]:
            if not 1 <= len(ops) <= MAX_OPS:
                raise ToolError(f"1 to {MAX_OPS} operations per call, got {len(ops)}")
            try:
                _ops_adapter.validate_python(ops)
            except ValueError as e:
                raise ToolError(f"invalid operations: {e}") from None
            before = await state(project_id)
            st = await api.call("POST", f"/api/projects/{project_id}/timeline/ops",
                                json={"base_version": base_version, "ops": ops})  # fmt: skip
            out = {"version": st["version"], "duration_ms": st["duration_ms"],
                   "duration_change_ms": st["duration_ms"] - before["duration_ms"]}  # fmt: skip
            if st.get("warnings"):  # e.g. a text crossing the frame edge: fix it before rendering
                out["warnings"] = [w["message"] for w in st["warnings"]]
            return out

        return await logged("apply_ops", params, run, project_id=project_id,
                            version_before=base_version, summary=summary)  # fmt: skip

    async def _move(kind: str, project_id: str, summary: str) -> dict[str, Any]:
        async def run() -> dict[str, Any]:
            st = await api.call("POST", f"/api/projects/{project_id}/timeline/{kind}")
            return {"version": st["version"], "can_undo": st["can_undo"],
                    "can_redo": st["can_redo"], "duration_ms": st["duration_ms"]}  # fmt: skip

        before = (await state(project_id))["version"]
        return await logged(kind, {"project_id": project_id}, run, project_id=project_id,
                            version_before=before, summary=summary)  # fmt: skip

    @server.tool()
    async def undo(project_id: str, summary: str = "Hoàn tác") -> dict[str, Any]:
        """Go back one version (like Ctrl+Z in the editor)."""
        return await _move("undo", project_id, summary)

    @server.tool()
    async def redo(project_id: str, summary: str = "Làm lại") -> dict[str, Any]:
        """Go forward again after undo."""
        return await _move("redo", project_id, summary)

    async def _planner(
        tool: str, path: str, project_id: str, base_version: int, apply: bool, rule: dict[str, Any],
        summary: str | None,
    ) -> dict[str, Any]:  # fmt: skip
        params = {"project_id": project_id, "base_version": base_version, "apply": apply,
                  "rule": rule}  # fmt: skip

        async def run() -> dict[str, Any]:
            body: dict[str, Any] = {"base_version": base_version, "dry_run": not apply}
            if rule:
                body["rule"] = rule
            r = await api.call("POST", f"/api/projects/{project_id}/timeline/{path}", json=body)
            out = {k: v for k, v in r.items() if k != "state"}
            if "ranges" in out:
                out["cuts"] = len(out["ranges"])
                out["ranges"] = out["ranges"][:MAX_LIST]
            if r.get("state"):
                out["version"] = r["state"]["version"]
                out["duration_ms"] = r["state"]["duration_ms"]
            return out

        return await logged(tool, params, run, project_id=project_id,
                            version_before=base_version, summary=summary)  # fmt: skip

    @server.tool()
    async def auto_cut_silence(
        project_id: str,
        base_version: int,
        apply: bool = False,
        min_silence_ms: int | None = None,
        padding_ms: int | None = None,
        summary: str | None = None,
    ) -> dict[str, Any]:
        """Cut pauses (never into words). apply=false (default) only lists what would be cut;
        apply=true makes one version. Defaults are the editor's."""
        rule = {k: v for k, v in {"min_silence_ms": min_silence_ms,
                                  "padding_ms": padding_ms}.items() if v is not None}  # fmt: skip
        return await _planner("auto_cut_silence", "silence-cut", project_id, base_version,
                              apply, rule, summary)  # fmt: skip

    @server.tool()
    async def auto_cut_fillers(
        project_id: str, base_version: int, apply: bool = False, summary: str | None = None
    ) -> dict[str, Any]:
        """Cut filler words ("ừ", "ờ"...) found in the transcript. apply=false only lists them.
        Whisper rarely writes fillers, so expect few."""
        return await _planner("auto_cut_fillers", "filler-cut", project_id, base_version, apply,
                              {}, summary)  # fmt: skip

    @server.tool()
    async def captions_from_transcript(
        project_id: str, base_version: int, apply: bool = False, summary: str | None = None
    ) -> dict[str, Any]:
        """Replace ALL captions with new ones made from the transcript of what is on the
        timeline. apply=false only counts them. Do this after cutting, not before."""
        return await _planner("captions_from_transcript", "captions-from-transcript", project_id,
                              base_version, apply, {}, summary)  # fmt: skip

    @server.tool()
    async def create_short(
        project_id: str, start_ms: int, end_ms: int, name: str | None = None
    ) -> dict[str, Any]:
        """New vertical (9:16) project from the timeline range [start_ms, end_ms) of the current
        version, with its captions. The source project is not changed."""
        params = {"project_id": project_id, "start_ms": start_ms, "end_ms": end_ms, "name": name}

        async def run() -> dict[str, Any]:
            v = (await state(project_id))["version"]
            body: dict[str, Any] = {"version": v, "start_ms": start_ms, "end_ms": end_ms}
            if name:
                body["name"] = name
            p = await api.call("POST", f"/api/projects/{project_id}/shorts", json=body)
            return {"new_project_id": p["id"], "name": p["name"], "from_version": v}

        return await logged("create_short", params, run, project_id=project_id,
                            summary=f"Tạo Short {_ms(start_ms)}–{_ms(end_ms)}")  # fmt: skip

    # ------------------------------------------------------------------ narration (TTS)

    @server.tool()
    async def list_voices() -> dict[str, Any]:
        """Voices for reading captions aloud, and whether text-to-speech is installed."""

        async def run() -> dict[str, Any]:
            st = await api.call("GET", "/api/tts/status")
            vs = await api.call("GET", "/api/voices")
            voices = [{k: v[k] for k in ("id", "name", "duration_ms")} for v in vs]
            return {"installed": st["installed"], "hint": st["hint"], "voices": voices}

        return await logged("list_voices", {}, run)

    @server.tool()
    async def narrate_captions(
        project_id: str,
        summary: str,
        voice_id: str | None = None,
        caption_ids: list[str] | None = None,
        only_stale: bool = False,
    ) -> dict[str, Any]:
        """Read captions aloud (local TTS) onto the "Lời đọc" track, one undoable version when
        done. Starts a background job (about 2 s per line): follow it with get_narration.
        voice_id None = channel profile's default voice (else model's own), "auto" = model's own;
        caption_ids None = all; only_stale = only those never read or edited since."""
        params = {"project_id": project_id, "voice_id": voice_id, "caption_ids": caption_ids,
                  "only_stale": only_stale}  # fmt: skip

        async def run() -> dict[str, Any]:
            body = {k: v for k, v in params.items() if k != "project_id"}
            job = await api.call("POST", f"/api/projects/{project_id}/narrate", json=body)
            return {"job_id": job["id"], "status": job["status"]}

        return await logged("narrate_captions", params, run, project_id=project_id,
                            summary=summary)  # fmt: skip

    @server.tool()
    async def get_narration(project_id: str, job_id: str | None = None) -> dict[str, Any]:
        """Which captions have a reading: counts per status (ok / none / stale = text edited
        since / too_long = did not fit, shorten the text). With job_id: waits up to 3 minutes
        for the narration job to finish and returns its result too."""

        async def run() -> dict[str, Any]:
            j: dict[str, Any] | None = None
            if job_id:
                j = await api.call("GET", f"/api/jobs/{job_id}")
                for _ in range(NARRATE_WAIT_S // 2):
                    if j["status"] in ("succeeded", "failed", "cancelled"):
                        break
                    await asyncio.sleep(2)
                    j = await api.call("GET", f"/api/jobs/{job_id}")
            n = await api.call("GET", f"/api/projects/{project_id}/narration")
            counts: dict[str, int] = {}
            for ln in n["lines"]:
                counts[ln["status"]] = counts.get(ln["status"], 0) + 1
            out: dict[str, Any] = {"counts": counts, "too_long": [
                {"caption_id": ln["caption_id"], "over_ms": ln["over_ms"]}
                for ln in n["lines"] if ln["status"] == "too_long"]}  # fmt: skip
            if j is not None:
                out["job"] = {k: j[k] for k in ("status", "progress", "message", "error", "result")}
                if j["status"] not in ("succeeded", "failed", "cancelled"):
                    out["note"] = "chưa xong: gọi lại get_narration sau ít phút để đợi tiếp"
            return out

        return await logged("get_narration", {"project_id": project_id, "job_id": job_id}, run,
                            project_id=project_id)  # fmt: skip

    # ------------------------------------------------------------------ channel profile

    @server.tool()
    async def get_profile(project_id: str) -> dict[str, Any]:
        """The channel profile of a project: what the channel is about, its language, how it
        speaks to viewers. Write captions, narration, titles and replies in that voice."""

        async def run() -> dict[str, Any]:
            proj = await api.call("GET", f"/api/projects/{project_id}")
            pid = proj.get("profile_id")
            if not pid:
                return {"prompt": "(project chưa gắn hồ sơ kênh: hỏi người dùng giọng văn)"}
            p = await api.call("GET", f"/api/profiles/{pid}/prompt")
            return {"profile_id": pid, "prompt": p["prompt"]}

        return await logged("get_profile", {"project_id": project_id}, run, project_id=project_id)

    # ------------------------------------------------------------------ content plan (G2)

    @server.tool()
    async def get_plan(profile_id: str, week_start: str | None = None) -> dict[str, Any]:
        """The content plan of a week (any date in it, default: the week being planned): lines
        already there, free Short slots, the long-video slot."""

        async def run() -> dict[str, Any]:
            q = {"profile_id": profile_id, **({"week": week_start} if week_start else {})}
            w = await api.call("GET", "/api/plan", params=q)
            items = [{k: i[k] for k in ("id", "kind", "status", "title", "publish_at",
                                        "source_name", "start_ms", "end_ms", "created_by")}
                     for i in w["items"]]  # fmt: skip
            return {"week_start": w["week_start"], "free_short_slots": w["free_short_slots"],
                    "long_video_slot": w["long_video_slot"], "items": items}  # fmt: skip

        return await logged("get_plan", {"profile_id": profile_id, "week_start": week_start}, run)

    @server.tool()
    async def get_channel_stats(profile_id: str | None = None) -> dict[str, Any]:
        """The channel's numbers as last read (`fetched_at`; refresh_channel_stats reads them
        again). `channel_now`: current totals (subscribers, views, videos), like YouTube
        Studio. `totals_28_days`, traffic and per-video analytics: about two days behind.
        Per video: privacy, length, views (current), average view duration and percentage.
        `note` set: say it to the owner. No profile_id: the default profile's channel."""

        async def run() -> dict[str, Any]:
            q = {"profile_id": profile_id} if profile_id else {}
            st = await api.call("GET", "/api/youtube/stats", params=q)
            vids = [{"video_id": v["id"], "title": v["title"], "privacy": v["privacy"],
                     "published_at": v["published_at"], "length": _ms(v["duration_s"] * 1000),
                     "views": v["views"], "likes": v["likes"], "comments": v["comments"],
                     "last_28_days": v["analytics"]} for v in st["videos"]]  # fmt: skip
            note = st["error"]
            if st["login_expired_at"]:
                note = (f"SỐ CŨ: đăng nhập YouTube hết hạn từ {st['login_expired_at']}. "
                        "Báo chủ kênh bấm Kết nối kênh ở trang YouTube, rồi "
                        "refresh_channel_stats.")  # fmt: skip
            return {"fetched_at": st["fetched_at"], "analytics_ok": st["analytics_ok"],
                    "note": note, "channel_now": st["channel"],
                    "totals_28_days": st["totals"], "traffic": st["traffic"],
                    "videos": vids}  # fmt: skip

        return await logged("get_channel_stats", {"profile_id": profile_id}, run)

    @server.tool()
    async def refresh_channel_stats(profile_id: str | None = None) -> dict[str, Any]:
        """Read the channel's numbers from YouTube again NOW (read only, a few quota units) and
        wait for them (at most ~60 s); then use get_channel_stats. Do this before answering any
        question about views or results. Views, likes and comments are current; the Analytics
        part (watch time, % viewed, traffic) is about two days behind on YouTube's side. The
        Shorts "stayed to watch / swiped away" rate is not in the API (YouTube Studio only)."""

        async def run() -> dict[str, Any]:
            import asyncio

            q = {"profile_id": profile_id} if profile_id else {}
            job = await api.call("POST", "/api/youtube/stats/sync", params=q)
            for _ in range(60):
                j = await api.call("GET", f"/api/jobs/{job['id']}")
                if j["status"] in ("failed", "cancelled"):
                    raise ToolError(f"không cập nhật được: {j.get('error')}")
                if j["status"] == "succeeded":
                    return {"refreshed": True, "result": j["result"]}
                await asyncio.sleep(1)
            return {"refreshed": False, "note": "vẫn đang đọc từ YouTube: gọi lại sau ít phút"}

        return await logged("refresh_channel_stats", {"profile_id": profile_id}, run)

    @server.tool()
    async def recent_comments(profile_id: str, limit: int = 100) -> dict[str, Any]:
        """Recent comments of the channel (all, answered or not): what viewers ask about."""

        async def run() -> dict[str, Any]:
            q = {"profile_id": profile_id, "limit": limit}
            r = await api.call("GET", "/api/youtube/comments", params=q)
            return {"comments": [{"video_title": c["video_title"], "text": c["text"],
                                  "published_at": c["published_at"]}
                                 for c in r["comments"]]}  # fmt: skip

        return await logged("recent_comments", {"profile_id": profile_id, "limit": limit}, run)

    @server.tool()
    async def search_free_audio(
        query: str, kind: str = "music", provider: str = "openverse", max_seconds: int | None = None
    ) -> dict[str, Any]:
        """Free music (kind="music") or sound effects (kind="sfx": sizzle, knife, boiling…) from
        Openverse (no key) or Freesound (provider="freesound", needs the owner's key). Only CC0
        and CC BY come back (commercial use and changes allowed); the app adds CC BY credits to
        the YouTube description itself. English words find much more ("calm cooking piano").
        Each hit: id, title, creator, license, length, page. Then fetch_free_audio(provider, id).
        The YouTube Audio Library has no API: the owner downloads from Studio."""

        async def run() -> dict[str, Any]:
            q: dict[str, Any] = {"q": query, "kind": kind, "provider": provider}
            if max_seconds is not None:
                q["max_seconds"] = max_seconds
            hits = await api.call("GET", "/api/free-audio/search", params=q)
            return {"hits": [
                {"provider": h["provider"], "id": h["id"], "title": h["title"],
                 "creator": h["creator"], "license": h["license"],
                 "length": _ms(h["duration_ms"]) if h["duration_ms"] else None,
                 "page": h["page_url"]}
                for h in hits
            ]}  # fmt: skip

        return await logged("search_free_audio", {"query": query, "kind": kind,
                                                  "provider": provider}, run)  # fmt: skip

    @server.tool()
    async def fetch_free_audio(provider: str, id: str) -> dict[str, Any]:
        """Download one hit of search_free_audio into the library (the owner allowed this for
        CC0 / CC BY). Waits until it is ready (at most ~60 s) and returns its asset_id: then
        place it with apply_ops (add_track kind audio, add_item; music is usually -18 dB under
        speech, or use the track's ducking). Fetching the same file twice reuses it."""

        async def run() -> dict[str, Any]:
            import asyncio

            job = await api.call("POST", "/api/free-audio/fetch", json={"provider": provider,
                                                                        "id": id})  # fmt: skip
            for _ in range(60):
                j = await api.call("GET", f"/api/jobs/{job['id']}")
                if j["status"] == "failed":
                    raise ToolError(f"không tải được: {j.get('error')}")
                if j["status"] == "succeeded":
                    aid = j["result"]["asset_id"]
                    for _ in range(30):  # the library entry is ready once probed
                        a = await api.call("GET", f"/api/assets/{aid}")
                        if a["status"] != "pending":
                            return {"asset_id": aid, "status": a["status"],
                                    "credit": j["result"].get("credit")}  # fmt: skip
                        await asyncio.sleep(1)
                    return {
                        "asset_id": aid,
                        "status": "pending",
                        "credit": j["result"].get("credit"),
                    }
                await asyncio.sleep(1)
            return {"job_id": job["id"], "status": "still downloading: check again later"}

        return await logged("fetch_free_audio", {"provider": provider, "id": id}, run)

    @server.tool()
    async def search_library(profile_id: str, query: str | None = None) -> dict[str, Any]:
        """Video files of the library: id, name, length, vertical or not, whether there is a
        transcript, Shorts already planned from it. Without query: the first transcript lines;
        with query: the lines containing it (times are in the file, ms)."""

        async def run() -> dict[str, Any]:
            q = {"profile_id": profile_id, **({"q": query} if query else {})}
            files = await api.call("GET", "/api/plan/library", params=q)
            for f in files:
                f["length"] = _ms(f.pop("duration_ms"))
                for ln in f["lines"]:
                    ln["at"] = f"{_ms(ln['start_ms'])}–{_ms(ln['end_ms'])}"
            return {"files": files}

        return await logged("search_library", {"profile_id": profile_id, "query": query}, run)

    @server.tool()
    async def get_file_transcript(
        asset_id: str, start_ms: int | None = None, end_ms: int | None = None
    ) -> dict[str, Any]:
        """What is said in a library file, line by line, in FILE time (ms): use these times for
        propose_short. Optional range filter."""

        async def run() -> dict[str, Any]:
            tr = (await api.call("GET", f"/api/assets/{asset_id}/transcript"))["transcript"]
            if not tr:
                return {"lines": [], "note": "file này chưa chép lời"}
            lines = [{"start_ms": sg["start_ms"], "end_ms": sg["end_ms"],
                      "at": f"{_ms(sg['start_ms'])}–{_ms(sg['end_ms'])}",
                      "text": sg["text"].strip()} for sg in tr["segments"]
                     if (start_ms is None or sg["end_ms"] > start_ms)
                     and (end_ms is None or sg["start_ms"] < end_ms)]  # fmt: skip
            return {"duration": _ms(tr["duration_ms"]), "language": tr["language"],
                    "lines": lines[:MAX_LIST], "more": len(lines) > MAX_LIST}  # fmt: skip

        return await logged("get_file_transcript", {"asset_id": asset_id, "start_ms": start_ms,
                                                    "end_ms": end_ms}, run)  # fmt: skip

    # ------------------------------------------------------------------ owner's files (0018)

    @server.tool()
    async def browse_files(path: str | None = None) -> dict[str, Any]:
        """Folders and media files (video, audio, image) on the owner's disk, in the folders the
        owner allowed. No path: those folders. Newest files first; `asset_id` set = already in
        the library. Only media is listed: no documents or other files."""

        async def run() -> dict[str, Any]:
            r = await api.call("GET", "/api/local-files", params={"path": path} if path else {})
            entries = []
            for e in r["entries"]:
                if e["is_dir"]:
                    entries.append({"folder": e["name"], "path": e["path"]})
                else:
                    mb = round(e["size_bytes"] / 1e6, 1)
                    entries.append({"file": e["name"], "path": e["path"], "kind": e["kind"],
                                    "size_mb": mb, "modified": e["modified"],
                                    "asset_id": e["asset_id"]})  # fmt: skip
            return {"folder": r["path"], "allowed": r["roots"], "entries": entries,
                    "truncated": r["truncated"]}  # fmt: skip

        return await logged("browse_files", {"path": path}, run)

    @server.tool()
    async def import_file(path: str) -> dict[str, Any]:
        """Copy one media file (a path from browse_files) into the library; the original is not
        changed. Waits for the copy (at most ~90 s) and returns its asset_id. Then the app makes
        the preview, analyses it and transcribes speech by itself: follow with get_file_status.
        Importing the same file again gives back the same asset."""

        async def run() -> dict[str, Any]:
            import asyncio

            r = await api.call("POST", "/api/local-files/import", json={"path": path})
            if r["asset_id"]:
                return {"asset_id": r["asset_id"], "note": "đã có trong thư viện"}
            job_id = r["job"]["id"]
            for _ in range(90):
                j = await api.call("GET", f"/api/jobs/{job_id}")
                if j["status"] in ("failed", "cancelled"):
                    raise ToolError(f"không nhập được: {j.get('error')}")
                if j["status"] == "succeeded":
                    return {"asset_id": j["result"]["asset_id"],
                            "note": "đang tạo bản xem trước, phân tích và chép lời"}  # fmt: skip
                await asyncio.sleep(1)
            return {"job_id": job_id, "status": "still copying: call import_file again later"}

        return await logged("import_file", {"path": path}, run)

    @server.tool()
    async def get_file_status(asset_id: str) -> dict[str, Any]:
        """Where a library file is: ready or not, length, vertical or not, whether speech and
        scenes are analysed and speech transcribed, and the jobs still running on it."""

        async def run() -> dict[str, Any]:
            a = await api.call("GET", f"/api/assets/{asset_id}")
            an = await api.call("GET", f"/api/assets/{asset_id}/analysis")
            jobs = await api.call("GET", "/api/jobs", params={"asset_id": asset_id, "limit": 20})
            ref = a["ref"] or {}
            active = ("queued", "running", "waiting_quota")
            busy = [{"kind": j["kind"], "status": j["status"],
                     "progress": round(j["progress"], 2)}
                    for j in jobs if j["status"] in active]  # fmt: skip
            failed = [{"kind": j["kind"], "error": j["error"]} for j in jobs
                      if j["status"] == "failed"]  # fmt: skip
            speech = an["speech"]
            return {
                "name": a["original_name"], "status": a["status"], "error": a["error"],
                "length": _ms(ref["duration_ms"]) if ref.get("duration_ms") else None,
                "size": f"{ref.get('width')}x{ref.get('height')}" if ref.get("width") else None,
                "vertical": bool(ref.get("width")) and ref["height"] > ref["width"],
                "speech_analysed": speech is not None,
                "scenes_analysed": an["scenes"] is not None,
                "transcribed": a["has_transcript"],
                "running": busy, "failed": failed,
                "note": ("Không có tiếng nói (hoặc chưa phân tích): video không lời, xem hình "
                         "bằng get_frames.") if speech is not None and not a["has_transcript"]
                and not busy else None,
            }  # fmt: skip

        return await logged("get_file_status", {"asset_id": asset_id}, run)

    @server.tool()
    async def create_project(
        name: str,
        summary: str,
        asset_ids: list[str] | None = None,
        vertical: bool = False,
        profile_id: str | None = None,
    ) -> dict[str, Any]:
        """A new project, with the given library files (ready ones) one after another on the
        main track, whole. vertical=true: 1080x1920 for a Short (blurred fill). The timeline
        then starts at 0 with the first file, so for one file timeline time = file time: look
        with get_frames, read with get_transcript, cut with apply_ops. Existing projects are
        not changed."""
        params = {"name": name, "asset_ids": asset_ids, "vertical": vertical,
                  "profile_id": profile_id}  # fmt: skip

        async def run() -> dict[str, Any]:
            body: dict[str, Any] = {"name": name}
            if profile_id:
                body["profile_id"] = profile_id
            p = await api.call("POST", "/api/projects", json=body)
            ops: list[dict[str, Any]] = [{"op": "insert_clip", "asset_id": a}
                                         for a in asset_ids or []]  # fmt: skip
            if vertical:
                ops.append({"op": "set_output", "width": 1080, "height": 1920, "fit": "blur"})
            version = p["head_version"]
            if ops:
                st = await api.call("POST", f"/api/projects/{p['id']}/timeline/ops",
                                    json={"base_version": version, "ops": ops})  # fmt: skip
                version = st["version"]
            return {"project_id": p["id"], "name": p["name"], "version": version}

        return await logged("create_project", params, run, summary=summary)

    async def _propose(tool: str, body: dict[str, Any]) -> dict[str, Any]:
        async def run() -> dict[str, Any]:
            i = await api.call("POST", "/api/plan/items",
                               json={k: v for k, v in body.items() if v is not None})  # fmt: skip
            return {"item_id": i["id"], "status": i["status"],
                    "note": "Đề xuất; chủ kênh duyệt ở tab Kế hoạch."}  # fmt: skip

        return await logged(tool, body, run, summary=f"Đề xuất: {body.get('title')}")

    @server.tool()
    async def propose_short(
        profile_id: str,
        title: str,
        start_ms: int,
        end_ms: int,
        reason: str,
        evidence: str,
        asset_id: str | None = None,
        project_id: str | None = None,
        publish_at: str | None = None,
        description: str = "",
        tags: list[str] | None = None,
        week_start: str | None = None,
    ) -> dict[str, Any]:
        """Propose a Short: a range of a library file (asset_id, file time) OR of a project
        (project_id, timeline time). publish_at: one of the free slots (ISO time). The app
        refuses overlaps, more than 3 Shorts per source, and lengths outside 5–180 s."""
        draft = {"title": title[:100], "description": description, "tags": tags or []}
        return await _propose("propose_short", {
            "profile_id": profile_id, "kind": "short", "title": title, "reason": reason,
            "evidence": evidence, "asset_id": asset_id, "project_id": project_id,
            "start_ms": start_ms, "end_ms": end_ms, "publish_at": publish_at, "draft": draft,
            "week_start": week_start})  # fmt: skip

    @server.tool()
    async def propose_next_video(
        profile_id: str, title: str, reason: str, shots: str = "", week_start: str | None = None
    ) -> dict[str, Any]:
        """Propose the next long video: working title, why (comments, numbers, gaps), and the
        shots to film."""
        return await _propose("propose_next_video", {
            "profile_id": profile_id, "kind": "video", "title": title, "reason": reason,
            "evidence": shots or None, "week_start": week_start})  # fmt: skip

    @server.tool()
    async def propose_improvement(
        profile_id: str, video_id: str, title: str, reason: str, week_start: str | None = None
    ) -> dict[str, Any]:
        """Suggest a change to a published video (new title or thumbnail frame, chapters...).
        Only a suggestion: the owner changes it in YouTube Studio."""
        return await _propose("propose_improvement", {
            "profile_id": profile_id, "kind": "improve", "video_id": video_id, "title": title,
            "reason": reason, "week_start": week_start})  # fmt: skip

    # ------------------------------------------------------------------ YouTube (drafts only)

    @server.tool()
    async def prepare_upload(
        project_id: str,
        title: str,
        description: str,
        summary: str,
        tags: list[str] | None = None,
        thumbnail_ms: int | None = None,
        thumbnail_text: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Fill the YouTube upload DRAFT of the project's latest finished render: title (max
        100 chars), description (chapters "00:00 ..." of THAT render's version), tags. Nothing
        is sent: the user reviews it in the editor (Xuất video → Đăng lên YouTube) and presses
        Đăng. There is no tool to publish, by design. Never use < or > (YouTube refuses them).
        Thumbnail: `thumbnail_ms` = frame of that render (a close-up of the finished dish, a
        face); `thumbnail_text` = big words on it, {"text": 2–4 words (max 40 chars, NOT the
        title again), "subtitle"?: small line, "look": "yellow"|"outline"|"white_box"|
        "red_banner", "position": "left"|"right"|"center"|"bottom" (the side the food is NOT
        on)}. The user sees the preview in the upload dialog."""
        params = {"project_id": project_id, "title": title, "tags": tags,
                  "thumbnail_ms": thumbnail_ms, "thumbnail_text": thumbnail_text}  # fmt: skip

        async def run() -> dict[str, Any]:
            q = {"project_id": project_id, "kind": "render", "limit": 20}
            jobs = await api.call("GET", "/api/jobs", params=q)
            done = [j for j in jobs if j["status"] == "succeeded"]
            if not done:
                raise ToolError("Chưa có bản render nào xong: nhờ người dùng bấm Xuất video trước.")
            render = max(done, key=lambda j: j["created_at"])
            ups = await api.call("GET", "/api/youtube/uploads", params={"project_id": project_id})
            mine = [u for u in ups if u["render_job_id"] == render["id"]
                    and u["status"] in ("draft", "failed")]  # fmt: skip
            base = mine[0]["draft"] if mine else {}
            draft = {**base, "title": title, "description": description,
                     "tags": tags if tags is not None else base.get("tags", [])}  # fmt: skip
            if thumbnail_ms is not None:
                draft["thumbnail_ms"] = thumbnail_ms
            if thumbnail_text is not None:
                draft["thumbnail_text"] = thumbnail_text
            if mine:
                up = await api.call("PATCH", f"/api/youtube/uploads/{mine[0]['id']}",
                                    json={"draft": draft})  # fmt: skip
            else:
                new = {"project_id": project_id, "render_job_id": render["id"], "draft": draft}
                up = await api.call("POST", "/api/youtube/uploads", json=new)
            return {"upload_id": up["id"], "render_version": up["version"],
                    "still_needed": up["problems"],
                    "note": "Bản nháp; người dùng tự xem lại và bấm Đăng."}  # fmt: skip

        return await logged("prepare_upload", params, run, project_id=project_id,
                            summary=summary)  # fmt: skip

    # ------------------------------------------------------------------ YouTube comments (Y4)

    @server.tool()
    async def list_new_comments(limit: int = 50, profile_id: str | None = None) -> dict[str, Any]:
        """Comments not handled yet (status new) of one channel profile (default profile if
        empty), newest first: id, video, author, text, age. Follow that profile's comment
        rules: reply only when the video itself answers it."""

        async def run() -> dict[str, Any]:
            q: dict[str, Any] = {"status": "new", "limit": limit}
            if profile_id:
                q["profile_id"] = profile_id
            r = await api.call("GET", "/api/youtube/comments", params=q)
            now = datetime.now(UTC)
            out = []
            for c in r["comments"]:
                at = datetime.fromisoformat(c["published_at"])
                out.append({"comment_id": c["id"], "video_id": c["video_id"],
                            "video_title": c["video_title"], "author": c["author"],
                            "text": c["text"], "age_days": round((now - at).days, 1)})  # fmt: skip
            return {"auto_reply_on": r["auto_reply"], "auto_today": r["auto_today"],
                    "daily_cap": r["daily_cap"], "comments": out}  # fmt: skip

        return await logged("list_new_comments", {"limit": limit, "profile_id": profile_id}, run)

    @server.tool()
    async def get_video_context(video_id: str) -> dict[str, Any]:
        """What a video says: title, description (chapters), and for videos made in the app the
        spoken lines "mm:ss text". The only ground an automatic answer may use."""

        async def run() -> dict[str, Any]:
            ctx: dict[str, Any] = await api.call("GET", f"/api/youtube/videos/{video_id}/context")
            return ctx

        return await logged("get_video_context", {"video_id": video_id}, run)

    @server.tool()
    async def reply_comment(comment_id: str, text: str, evidence: str) -> dict[str, Any]:
        """Reply automatically (sent at once, public). Only for comments the rules allow, with
        `evidence` = where the video says it ("02:10 ướp muối 15 phút") or "cảm ơn". The app
        refuses (and queues it for the owner) when the switch is off, the daily cap is reached,
        the comment is too old or already answered, or the text has a link/phone/e-mail."""
        params = {"comment_id": comment_id, "text": text, "evidence": evidence}

        async def run() -> dict[str, Any]:
            c = await api.call("POST", f"/api/youtube/comments/{comment_id}/agent-reply",
                               json={"text": text, "evidence": evidence})  # fmt: skip
            return {"status": c["status"], "reply": c["reply_text"]}

        summary = f"Trả lời bình luận: {text[:80]}"
        return await logged("reply_comment", params, run, summary=summary)

    @server.tool()
    async def queue_for_owner(comment_id: str, reason: str, draft: str = "") -> dict[str, Any]:
        """Leave a comment to the channel owner: `reason` (why not automatic), optional `draft`
        reply they can edit and send."""
        params = {"comment_id": comment_id, "reason": reason, "draft": draft}

        async def run() -> dict[str, Any]:
            c = await api.call("POST", f"/api/youtube/comments/{comment_id}/queue",
                               json={"draft": draft, "reason": reason})  # fmt: skip
            return {"status": c["status"]}

        return await logged("queue_for_owner", params, run)

    # ------------------------------------------------------------------ glossary

    @server.tool()
    async def get_glossary() -> dict[str, Any]:
        """The channel glossary: terms Whisper should know and "wrong => right" fix rules."""

        async def run() -> dict[str, Any]:
            g = await api.call("GET", "/api/glossary")
            return {k: g[k] for k in ("text", "terms", "fixes", "errors")}

        return await logged("get_glossary", {}, run)

    @server.tool()
    async def add_glossary_lines(lines: list[str], summary: str) -> dict[str, Any]:
        """Append lines to the glossary: a term ("Kinmedai") or a fix ("cá chích => cá trích",
        same number of words on both sides). ONLY after the user agreed in the chat. Applies
        to transcriptions made from now on."""

        async def run() -> dict[str, Any]:
            g = await api.call("GET", "/api/glossary")
            text = g["text"].rstrip("\n") + "\n" + "\n".join(x.strip() for x in lines) + "\n"
            saved = await api.call("PUT", "/api/glossary", json={"text": text})
            return {"terms": len(saved["terms"]), "fixes": len(saved["fixes"])}

        return await logged("add_glossary_lines", {"lines": lines}, run, summary=summary)

    return server


def main() -> None:
    client = httpx.AsyncClient(base_url=API_URL, headers={"X-Actor": "agent"}, timeout=120)
    build_server(client).run("stdio")


if __name__ == "__main__":
    main()
