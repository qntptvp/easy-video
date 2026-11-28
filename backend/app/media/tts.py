"""Run the text-to-speech runner (tts/narrate.py) in its own Python environment.

The backend never imports torch: TTS lives in tts/ (its own uv project, PyTorch + OmniVoice,
docs/narration-proposal.md). This module starts it as a child process with a JSON request and
reads progress lines from its stdout; cancellation kills the process.
"""

import asyncio
import contextlib
import json
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from app.config import Settings
from app.media.ffmpeg import CancelFn, ProgressFn

logger = logging.getLogger(__name__)

PAD_MS = 200  # OmniVoice adds 0.1 s of silence at each end of every reading


class TTSUnavailable(Exception):
    """The TTS environment is not installed."""


class TTSError(Exception):
    pass


class TTSCancelled(Exception):
    pass


@dataclass(frozen=True)
class TTSItem:
    key: str
    text: str
    out: Path
    duration_ms: int | None = None  # force this length (without the padding)


def runner_cmd(s: Settings, request: Path, result: Path) -> list[str]:
    uv = shutil.which("uv")
    if not s.tts_installed or uv is None:
        raise TTSUnavailable(
            "chưa cài giọng đọc (TTS): chạy `cd tts; uv sync` (cần ~5GB), rồi thử lại"
        )
    return [uv, "run", "--frozen", "--directory", str(s.tts_dir), "python", "narrate.py",
            str(request), str(result)]  # fmt: skip


async def synthesize(
    s: Settings,
    items: list[TTSItem],
    *,
    voice: tuple[Path, str] | None,
    work: Path,
    steps: int | None = None,
    language: str = "vi",
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
) -> dict[str, int]:
    """Read every item aloud into item.out (WAV, 24 kHz). Returns {key: length in ms}."""
    if not items:
        return {}
    work.mkdir(parents=True, exist_ok=True)
    request, result = work / "request.json", work / "result.json"
    result.unlink(missing_ok=True)
    request.write_text(json.dumps({
        "model": s.tts_model,
        "voice": {"audio": str(voice[0]), "text": voice[1]} if voice else None,
        "language": language,
        "steps": steps or s.tts_steps,
        "items": [{"key": i.key, "text": i.text, "out": str(i.out),
                   "duration_s": i.duration_ms / 1000 if i.duration_ms else None} for i in items],
    }, ensure_ascii=False), "utf-8")  # fmt: skip
    env = {**os.environ, "HF_HOME": str(s.models_dir / "tts"), "PYTHONIOENCODING": "utf-8",
           "HF_HUB_DISABLE_SYMLINKS_WARNING": "1"}  # fmt: skip
    env.pop("VIRTUAL_ENV", None)  # the worker's own venv must not leak into the runner's
    cmd = runner_cmd(s, request, result)
    logger.info("tts: %s items, %s", len(items), cmd)
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env
    )
    assert proc.stdout is not None and proc.stderr is not None
    err: list[bytes] = []
    cancelled = False

    async def drain_stderr() -> None:
        assert proc.stderr is not None
        while chunk := await proc.stderr.read(4096):
            err.append(chunk)
            if len(err) > 200:
                del err[:100]

    async def watch_cancel() -> None:
        nonlocal cancelled
        while should_cancel is not None:
            await asyncio.sleep(1.0)
            if await should_cancel():
                cancelled = True
                proc.kill()
                return

    tasks = [asyncio.create_task(drain_stderr()), asyncio.create_task(watch_cancel())]
    try:
        while line := await proc.stdout.readline():
            with contextlib.suppress(ValueError):
                msg = json.loads(line)
                if on_progress and "done" in msg:
                    await on_progress(msg["done"] / max(1, msg["total"]))
        await proc.wait()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        tasks[1].cancel()
        await tasks[0]
    if cancelled:
        raise TTSCancelled()
    if proc.returncode != 0 or not result.is_file():
        tail = b"".join(err).decode(errors="replace")[-3000:]
        raise TTSError(f"TTS runner exited with code {proc.returncode}\n{tail}")
    data = json.loads(result.read_text("utf-8"))
    return {x["key"]: int(x["ms"]) for x in data["items"]}
