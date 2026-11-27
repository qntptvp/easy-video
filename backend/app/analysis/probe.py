"""ffprobe → AssetRef (immutable metadata snapshot) + stream indexes for render."""

from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.media.ffmpeg import ffprobe_json
from app.schemas.timeline import STILL_DURATION_MS, AssetRef, Rational


class ProbeError(Exception):
    pass


class ProbeResult(BaseModel):
    ref: AssetRef
    video_stream: int | None  # absolute ffmpeg stream index, e.g. "0:<index>"
    audio_stream: int | None
    format_name: str | None = None
    video_codec: str | None = None
    audio_codec: str | None = None


def _rate(value: str | None) -> Rational | None:
    if not value or value in ("0/0", "0/1"):
        return None
    try:
        f = Fraction(value).limit_denominator(1_000_000)
    except (ValueError, ZeroDivisionError):
        return None
    if f.numerator <= 0 or not 1 <= f <= 240 or f.numerator > 1_000_000:
        return None
    return Rational(num=f.numerator, den=f.denominator)


def _rotation(stream: dict[str, Any]) -> int:
    for sd in stream.get("side_data_list") or []:
        if "rotation" in sd:
            try:
                return int(float(sd["rotation"]))
            except (TypeError, ValueError):
                pass
    try:
        return int((stream.get("tags") or {}).get("rotate", 0))
    except ValueError:
        return 0


IMAGE_CODECS = frozenset({"png", "mjpeg", "webp", "bmp", "tiff", "jpegxl"})


def _is_still(fmt: dict[str, Any], video: dict[str, Any] | None, audio: object) -> bool:
    """A single-picture file (ffprobe reports an image codec and no usable duration)."""
    if video is None or audio is not None:
        return False
    name = str(fmt.get("format_name") or "")
    return video.get("codec_name") in IMAGE_CODECS and (
        name == "image2" or name.endswith("_pipe") or _seconds(fmt.get("duration")) is None
    )


def _seconds(value: Any) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def parse_probe(data: dict[str, Any]) -> ProbeResult:
    streams: list[dict[str, Any]] = data.get("streams") or []
    fmt: dict[str, Any] = data.get("format") or {}

    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None and audio is None:
        raise ProbeError("file has no video or audio stream")

    still = _is_still(fmt, video, audio)
    duration = STILL_DURATION_MS / 1000 if still else _seconds(fmt.get("duration"))
    if duration is None:
        candidates = [_seconds(s.get("duration")) for s in (video, audio) if s]
        duration = max((d for d in candidates if d), default=None)
    if duration is None:
        raise ProbeError("could not determine duration")
    duration_ms = int(duration * 1000)  # floor: never claim more than the file has
    if duration_ms <= 0:
        raise ProbeError("file is empty")

    width = height = None
    fps = None
    if video is not None:
        width, height = video.get("width"), video.get("height")
        if width and height and abs(_rotation(video)) % 180 == 90:
            width, height = height, width  # ffmpeg auto-rotates on decode
        fps = _rate(video.get("avg_frame_rate")) or _rate(video.get("r_frame_rate"))

    ref = AssetRef(
        duration_ms=duration_ms,
        has_video=video is not None,
        has_audio=audio is not None,
        width=width or None,
        height=height or None,
        fps=None if still else fps,
        still=still,
    )
    return ProbeResult(
        ref=ref,
        video_stream=int(video["index"]) if video is not None else None,
        audio_stream=int(audio["index"]) if audio is not None else None,
        format_name=fmt.get("format_name"),
        video_codec=video.get("codec_name") if video else None,
        audio_codec=audio.get("codec_name") if audio else None,
    )


async def probe_file(ffprobe_bin: str, path: Path) -> ProbeResult:
    return parse_probe(await ffprobe_json(ffprobe_bin, path))
