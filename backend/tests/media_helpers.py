"""Generate tiny sample media with ffmpeg (no real video is ever committed)."""

import json
import shutil
import subprocess
from pathlib import Path

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


def make_color_video(
    path: Path,
    colors: list[str],
    *,
    seconds_each: float = 1.0,
    size: str = "320x240",
    fps: int = 30,
    audio: bool = True,
) -> Path:
    """One solid colour per `seconds_each`, optional 440 Hz tone."""
    assert FFMPEG
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    for c in colors:
        args += ["-f", "lavfi", "-i", f"color=c={c}:s={size}:r={fps}:d={seconds_each}"]
    n = len(colors)
    graph = "".join(f"[{i}:v]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]"
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:d={seconds_each * n}"]
    args += ["-filter_complex", graph, "-map", "[v]"]
    if audio:
        args += ["-map", f"{n}:a", "-c:a", "aac"]
    args += [
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-g",
        "15",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    subprocess.run(args, check=True)
    return path


def probe(path: Path) -> dict:  # type: ignore[type-arg]
    assert FFPROBE
    out = subprocess.run(
        [
            FFPROBE,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-count_frames",
            str(path),
        ],
        check=True,
        capture_output=True,
    ).stdout
    return json.loads(out)  # type: ignore[no-any-return]


def pixel(path: Path, t: float, x_frac: float = 0.5, y_frac: float = 0.5) -> tuple[int, int, int]:
    """Average RGB of a small patch around (x_frac, y_frac) at time t."""
    assert FFMPEG
    vf = f"crop=iw/16:ih/16:iw*{x_frac}-iw/32:ih*{y_frac}-ih/32,scale=1:1:flags=area,format=rgb24"
    raw = subprocess.run(
        [
            FFMPEG,
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{t:.3f}",
            "-i",
            str(path),
            "-frames:v",
            "1",
            "-vf",
            vf,
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout
    return raw[0], raw[1], raw[2]


def close(rgb: tuple[int, int, int], expected: tuple[int, int, int], tol: int = 40) -> bool:
    return all(abs(a - b) <= tol for a, b in zip(rgb, expected, strict=True))
