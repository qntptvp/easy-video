"""Browser-friendly preview proxy (decision 0003). Render never uses the proxy.

Timestamps are passed through so that proxy time == source time; the frontend
can seek the proxy using clip in_ms directly.
"""

from pathlib import Path

from app.analysis.probe import ProbeResult


def build_proxy_args(src: Path, dst: Path, probe: ProbeResult, height: int) -> list[str]:
    args = ["-i", str(src)]
    if probe.video_stream is not None:
        args += [
            "-map",
            f"0:{probe.video_stream}",
            "-vf",
            f"scale=-2:'min({height},ih)':flags=bicubic,format=yuv420p",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-g",
            "30",
            "-keyint_min",
            "30",
            "-sc_threshold",
            "0",  # short GOP → snappy seeking
            "-fps_mode",
            "passthrough",
        ]
    if probe.audio_stream is not None:
        args += [
            "-map",
            f"0:{probe.audio_stream}",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-ac",
            "2",
            "-ar",
            "48000",
        ]
    args += ["-sn", "-dn", "-map_metadata", "-1", "-movflags", "+faststart", "-f", "mp4", str(dst)]
    return args
