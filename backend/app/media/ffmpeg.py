"""Run ffmpeg/ffprobe as subprocesses with progress reporting and cancellation."""

import asyncio
import json
import logging
import shlex
import time
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

ProgressFn = Callable[[float], Awaitable[None]]
CancelFn = Callable[[], Awaitable[bool]]


class FFmpegError(Exception):
    def __init__(self, message: str, stderr_tail: str = "") -> None:
        super().__init__(f"{message}\n{stderr_tail}".strip())
        self.stderr_tail = stderr_tail


class FFmpegCancelled(Exception):
    pass


async def ffprobe_json(ffprobe_bin: str, path: Path) -> dict[str, Any]:
    proc = await asyncio.create_subprocess_exec(
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe failed on {path.name}", err.decode(errors="replace")[-2000:])
    data: dict[str, Any] = json.loads(out)
    return data


async def run_ffmpeg(
    ffmpeg_bin: str,
    args: Sequence[str],
    *,
    total_ms: int | None = None,
    on_progress: ProgressFn | None = None,
    should_cancel: CancelFn | None = None,
    poll_interval_s: float = 1.0,
) -> None:
    """Run ffmpeg. Progress is parsed from `-progress pipe:1`; cancellation kills the process."""
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-nostdin",
        "-y",
        "-loglevel",
        "error",
        "-progress",
        "pipe:1",
        "-nostats",
        *args,
    ]
    logger.info("ffmpeg: %s", shlex.join(cmd))
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    assert proc.stdout is not None and proc.stderr is not None
    stderr_chunks: list[bytes] = []

    async def drain_stderr() -> None:
        assert proc.stderr is not None
        while chunk := await proc.stderr.read(4096):
            stderr_chunks.append(chunk)
            if len(stderr_chunks) > 200:
                del stderr_chunks[:100]

    stderr_task = asyncio.create_task(drain_stderr())
    last_poll = 0.0
    cancelled = False
    try:
        while line := await proc.stdout.readline():
            key, _, value = line.decode(errors="replace").strip().partition("=")
            if key == "out_time_us" and total_ms and on_progress and value.isdigit():
                await on_progress(min(1.0, int(value) / 1000 / total_ms))
            now = time.monotonic()
            if should_cancel and now - last_poll >= poll_interval_s:
                last_poll = now
                if await should_cancel():
                    cancelled = True
                    proc.kill()
                    break
        await proc.wait()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        await stderr_task
    if cancelled:
        raise FFmpegCancelled()
    if proc.returncode != 0:
        tail = b"".join(stderr_chunks).decode(errors="replace")[-3000:]
        raise FFmpegError(f"ffmpeg exited with code {proc.returncode}", tail)


async def ffmpeg_works(ffmpeg_bin: str, args: Sequence[str]) -> bool:
    """Quick capability check (e.g. does NVENC actually run on this machine?)."""
    try:
        proc = await asyncio.create_subprocess_exec(
            ffmpeg_bin,
            "-hide_banner",
            "-nostdin",
            "-loglevel",
            "error",
            *args,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        return await asyncio.wait_for(proc.wait(), timeout=30) == 0
    except (OSError, TimeoutError):
        return False
