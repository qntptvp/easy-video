"""What is running on this machine, for the "Hệ thống" panel: workers, GPU, TTS, logs.

Workers write a small heartbeat file (data/run/worker-<queue>.json) every few seconds, also
while a long job runs, so the API can tell whether each one is alive without asking the DB.
`scripts/start.ps1` starts the services hidden and sends their output to data/logs/<name>.log.
"""

import json
import os
import shutil
import subprocess
import time
from collections import deque
from pathlib import Path
from typing import Any

from app.config import Settings

HEARTBEAT_S = 5.0
ALIVE_S = 20.0  # no heartbeat for this long: the worker is considered stopped
LOG_NAMES = ("api", "worker-cpu", "worker-gpu", "frontend")
QUEUES = ("cpu", "gpu")


def run_dir(s: Settings) -> Path:
    return s.data_dir / "run"


def logs_dir(s: Settings) -> Path:
    return s.data_dir / "logs"


def write_heartbeat(s: Settings, queue: str, job: dict[str, Any] | None) -> None:
    d = run_dir(s)
    d.mkdir(parents=True, exist_ok=True)
    part = d / f"worker-{queue}.part.json"
    part.write_text(json.dumps({"queue": queue, "pid": os.getpid(), "at": time.time(),
                                "job": job}), "utf-8")  # fmt: skip
    os.replace(part, d / f"worker-{queue}.json")


def workers(s: Settings, now: float | None = None) -> list[dict[str, Any]]:
    now = now or time.time()
    out = []
    for q in QUEUES:
        path = run_dir(s) / f"worker-{q}.json"
        try:
            hb = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            out.append({"queue": q, "alive": False, "pid": None, "seen_s_ago": None, "job": None})
            continue
        ago = max(0.0, now - float(hb.get("at", 0)))
        alive = ago < ALIVE_S
        out.append({"queue": q, "alive": alive, "pid": hb.get("pid"), "seen_s_ago": round(ago, 1),
                    "job": hb.get("job") if alive else None})  # fmt: skip
    return out


_gpu_cache: tuple[float, dict[str, Any] | None] = (0.0, None)


def gpu() -> dict[str, Any] | None:
    """Name and memory of the NVIDIA GPU (nvidia-smi), cached for 5 s; None without one."""
    global _gpu_cache
    if time.time() - _gpu_cache[0] < 5:
        return _gpu_cache[1]
    info = None
    smi = shutil.which("nvidia-smi")
    if smi:
        try:
            r = subprocess.run([smi, "--query-gpu=name,memory.used,memory.total,utilization.gpu",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True,
                               timeout=5, check=False)  # fmt: skip
            name, used, total, util = (x.strip() for x in r.stdout.splitlines()[0].split(","))
            info = {"name": name, "memory_used_mb": int(used), "memory_total_mb": int(total),
                    "utilization": int(util)}  # fmt: skip
        except (OSError, ValueError, IndexError, subprocess.SubprocessError):
            info = None
    _gpu_cache = (time.time(), info)
    return info


def tail(path: Path, lines: int) -> list[str]:
    """The last `lines` lines of a text file (empty if it does not exist)."""
    if not path.is_file():
        return []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        return [ln.rstrip("\n") for ln in deque(f, maxlen=lines)]
