"""Application settings, read from the repo-root `.env` (see `.env.example`)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://easyvideo:easyvideo@127.0.0.1:5432/easyvideo"
    data_dir: Path = Path("data")
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    render_encoder: Literal["auto", "nvenc", "x264"] = "auto"
    proxy_height: int = Field(default=720, ge=144, le=2160)
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- transcription (faster-whisper) ---
    transcribe_auto: bool = True  # queue a transcription after analysis when speech was found
    whisper_model: str = "large-v3-turbo"
    whisper_device: Literal["auto", "cuda", "cpu"] = "auto"
    whisper_compute_type: str = "auto"  # auto: float16 on cuda, int8 on cpu
    whisper_cpu_model: str = "small"  # used when device resolves to cpu (much slower than gpu)
    whisper_language: str | None = None  # None/empty = auto-detect, e.g. "vi", "en"
    whisper_beam_size: int = Field(default=5, ge=1, le=10)

    # --- text-to-speech (OmniVoice, its own environment in tts/, docs/narration-proposal.md) ---
    tts_dir: Path = REPO_ROOT / "tts"
    tts_model: str = "kjanh/KhanhTTS-OmniVoice"
    tts_steps: int = Field(default=32, ge=4, le=64)

    # --- free audio (E5f): Openverse needs nothing; Freesound needs a free API key ---
    freesound_api_key: str | None = None

    # --- local files the assistant may copy into the library (decision 0018) ---
    # folders separated by ";", e.g. "D:\" (empty: none). Media files only; data_dir never.
    import_roots: str = ""

    worker_poll_interval_s: float = 1.0
    job_heartbeat_s: float = 10.0
    job_stale_after_s: float = 120.0

    @field_validator("data_dir")
    @classmethod
    def _resolve_data_dir(cls, v: Path) -> Path:
        return v if v.is_absolute() else (REPO_ROOT / v).resolve()

    @field_validator("whisper_language")
    @classmethod
    def _empty_language_is_auto(cls, v: str | None) -> str | None:
        return (v.strip().lower() or None) if v else None

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def import_root_list(self) -> list[Path]:
        """Existing folders of IMPORT_ROOTS, resolved."""
        out = []
        for p in self.import_roots.split(";"):
            if p.strip() and Path(p.strip()).is_dir():
                out.append(Path(p.strip()).resolve())
        return out

    # --- data layout (all intermediate files live under derived/ and tmp/) ---
    @property
    def originals_dir(self) -> Path:
        return self.data_dir / "originals"

    @property
    def derived_dir(self) -> Path:
        return self.data_dir / "derived"

    @property
    def renders_dir(self) -> Path:
        return self.data_dir / "renders"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def glossary_path(self) -> Path:
        """Channel glossary (user data, edited in the UI; not removed by `clean`)."""
        return self.data_dir / "glossary.txt"

    @property
    def voices_dir(self) -> Path:
        """Voice samples for TTS (user data: kept by `clean`)."""
        return self.data_dir / "tts" / "voices"

    @property
    def tts_installed(self) -> bool:
        """The TTS environment exists (`cd tts; uv sync`)."""
        return (self.tts_dir / ".venv").is_dir() and (self.tts_dir / "narrate.py").is_file()

    @property
    def models_dir(self) -> Path:
        """Downloaded ML models (Whisper). Not intermediate: `clean` keeps it unless --models."""
        return self.data_dir / "models"


@lru_cache
def get_settings() -> Settings:
    return Settings()
