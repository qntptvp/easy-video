"""Request/response models of the REST API (also the source of the frontend's TS types)."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.analysis import (
    CaptionRule,
    FillerRule,
    SceneAnalysis,
    SilenceRule,
    SpeechAnalysis,
    ThumbnailSheet,
    TimelineScene,
    TranscriptAnalysis,
    TranscriptLine,
    TranscriptParams,
)
from app.schemas.operations import CutRange
from app.schemas.timeline import AssetRef, OutputSettings, Timeline


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    output: OutputSettings | None = None
    profile_id: uuid.UUID | None = Field(default=None, description="Default: the default profile")


class ProjectUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=200)
    profile_id: uuid.UUID | None = None


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    head_version: int
    profile_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ProjectCardOut(ProjectOut):
    """A project on the Project page (U5a): what it is, how long, its cover and its YouTube
    state. Read-only facts from the head timeline and the latest upload."""

    kind: Literal["short", "video", "source"]
    duration_ms: int
    width: int
    height: int
    cover_ms: int | None = Field(
        description="Timeline time of the cover (GET /api/projects/{id}/timeline/frame?t_ms=)"
    )
    upload_status: str | None = None
    video_id: str | None = None
    privacy: str | None = None
    publish_at: datetime | None = None
    views: int | None = Field(default=None, description="From the last channel numbers fetch")


class LayoutWarning(BaseModel):
    target_id: str = Field(description="The element the warning is about (e.g. a text's ttl_ id)")
    message: str


class TimelineStateOut(BaseModel):
    project_id: uuid.UUID
    version: int
    can_undo: bool
    can_redo: bool
    duration_ms: int
    timeline: Timeline
    warnings: list[LayoutWarning] = Field(
        default_factory=list, description="Layout problems, e.g. a text crossing the frame edge"
    )


class UndoRedoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int | None = Field(default=None, ge=1)


class VersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    version: int
    parent_version: int | None
    actor: Literal["user", "agent", "system"]
    ops: list[dict[str, Any]]
    created_at: datetime


class AssetOut(BaseModel):
    id: str
    original_name: str
    size_bytes: int
    status: Literal["pending", "ready", "failed"]
    error: str | None
    ref: AssetRef | None
    has_proxy: bool
    has_thumbnails: bool = False
    has_poster: bool = Field(default=False, description="A poster image exists (library thumbnail)")
    has_transcript: bool = False
    hidden: bool = False
    created_at: datetime


JobStatus = Literal["queued", "running", "succeeded", "failed", "waiting_quota", "cancelled"]


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    queue: Literal["cpu", "gpu"]
    status: JobStatus
    project_id: uuid.UUID | None
    asset_id: str | None
    payload: dict[str, Any]
    result: dict[str, Any] | None
    progress: float
    message: str | None
    error: str | None
    attempts: int
    max_attempts: int
    cancel_requested: bool
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class RenderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int | None = Field(default=None, ge=1, description="Default: current head version")


class OperationErrorOut(BaseModel):
    code: str
    message: str
    op_index: int | None = None
    details: dict[str, Any] = {}


class ConflictOut(BaseModel):
    code: Literal["version_conflict"] = "version_conflict"
    message: str
    head_version: int


class ErrorOut(BaseModel):
    detail: Any


class AssetAnalysisOut(BaseModel):
    """Local analysis results, in SOURCE time of the asset. null = not analysed (yet)."""

    speech: SpeechAnalysis | None
    scenes: SceneAnalysis | None
    thumbnails: ThumbnailSheet | None = None


class TranscriptOut(BaseModel):
    transcript: TranscriptAnalysis | None
    params: TranscriptParams | None


class TranscribeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: uuid.UUID | None = Field(
        default=None, description="Use this project's profile (language, glossary)"
    )
    language: str | None = Field(
        default=None,
        min_length=2,
        max_length=8,
        description="Force a language (e.g. 'vi'); null = auto-detect. Omit: WHISPER_LANGUAGE.",
    )


class SilenceCutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int = Field(ge=1)
    rule: SilenceRule = SilenceRule()
    dry_run: bool = Field(default=False, description="Only return the ranges that would be cut")


class FillerCutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int = Field(ge=1)
    rule: FillerRule = FillerRule()
    dry_run: bool = Field(default=False, description="Only return the ranges that would be cut")


class TranscriptMissingOut(BaseModel):
    code: Literal["transcript_missing"] = "transcript_missing"
    message: str
    asset_ids: list[str]


class CaptionsFromTranscriptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_version: int = Field(ge=1)
    rule: CaptionRule = CaptionRule()
    dry_run: bool = Field(default=False, description="Only count the captions that would be made")


class CaptionsFromTranscriptOut(BaseModel):
    captions: int
    replaced: int = Field(description="Captions that existed before (removed by this)")
    state: TimelineStateOut | None = Field(default=None, description="New timeline (not dry_run)")


class ShortCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, description="Version of the source project to take the range from")
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    name: str | None = Field(default=None, min_length=1, max_length=200)


class SilenceCutOut(BaseModel):
    ranges: list[CutRange]
    removed_ms: int
    state: TimelineStateOut | None = Field(
        default=None, description="New timeline (not for dry_run)"
    )


class AnalysisMissingOut(BaseModel):
    code: Literal["analysis_missing"] = "analysis_missing"
    message: str
    asset_ids: list[str]


class AssetUsageProject(BaseModel):
    project_id: uuid.UUID
    name: str
    versions: list[int] = Field(description="Timeline versions that contain this asset")
    in_current: bool = Field(description="Used by the project's current (head) version")


class AssetUsageOut(BaseModel):
    projects: list[AssetUsageProject]
    deletable: bool = Field(description="True when no timeline version anywhere uses the asset")


class TimelineScenesOut(BaseModel):
    """The shots of a timeline version, in timeline time (for the agent: what to look at)."""

    version: int
    scenes: list[TimelineScene]
    missing_asset_ids: list[str] = Field(
        description="Video clips whose asset has no scene analysis yet (one scene per clip)"
    )


class TimelineTranscriptOut(BaseModel):
    """What is said on a timeline version, in timeline time (for the agent and search)."""

    version: int
    lines: list[TranscriptLine]
    missing_asset_ids: list[str] = Field(
        description="Clips whose asset has speech but no transcript yet (not included)"
    )


class AgentActionIn(BaseModel):
    """One tool call of the agent, sent by its MCP server (CLAUDE.md §4.7)."""

    session_id: str = Field(min_length=1, max_length=64)
    project_id: uuid.UUID | None = None
    tool: str = Field(min_length=1, max_length=64)
    params: dict[str, Any]
    ok: bool
    result: dict[str, Any] | None = None
    error: str | None = None
    summary: str | None = Field(default=None, max_length=2000, description="What the agent did")
    version_before: int | None = None
    version_after: int | None = None


class AgentActionOut(AgentActionIn):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_at: datetime


class TimelineHeadEvent(BaseModel):
    """SSE `head` event: the project's current version changed (any editor or the agent)."""

    version: int
    actor: Literal["user", "agent", "system"]
    summary: str | None = Field(description="The agent's own summary, for its versions")


# ---------------------------------------------------------------- narration (TTS)


class VoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    sample_text: str
    duration_ms: int
    created_at: datetime


class VoiceCreate(BaseModel):
    """A voice from a stretch of speech: a project's timeline range (current version), or a
    source range of an asset. 3-15 s of one person speaking clearly, no music."""

    name: str = Field(min_length=1, max_length=100)
    project_id: uuid.UUID | None = None
    asset_id: str | None = None
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    sample_text: str | None = Field(
        default=None, max_length=1000, description="What is said; default: from the transcript"
    )


class TTSStatusOut(BaseModel):
    installed: bool
    model: str
    steps: int
    hint: str | None = Field(description="What to do when not installed")


class NarrateIn(BaseModel):
    voice_id: str | None = Field(default=None, description="None = the model's own voice")
    caption_ids: list[str] | None = Field(default=None, description="None = all captions")
    only_stale: bool = Field(
        default=False, description="Only captions never read, edited since, or too long"
    )
    steps: int | None = Field(default=None, ge=4, le=64, description="None = TTS_STEPS (32)")


class NarrationLineOut(BaseModel):
    caption_id: str
    status: Literal["none", "ok", "stale", "too_long"]
    item_id: str | None
    audio_ms: int | None
    over_ms: int


class NarrationOut(BaseModel):
    """Which captions have a reading on the narration track ("Lời đọc")."""

    track_id: str | None
    lines: list[NarrationLineOut]


# ---------------------------------------------------------------- system status


class WorkerStatus(BaseModel):
    queue: Literal["cpu", "gpu"]
    alive: bool
    pid: int | None
    seen_s_ago: float | None = Field(description="Seconds since its last heartbeat")
    job: dict[str, Any] | None = Field(description="The job it is running: id, kind")


class GPUStatus(BaseModel):
    name: str
    memory_used_mb: int
    memory_total_mb: int
    utilization: int


class ClaudeStatus(BaseModel):
    """Claude Code on this machine (for the assistant). Never the token or the email."""

    installed: bool
    logged_in: bool
    plan: str | None = Field(description="e.g. max_5x")
    expires_at: str | None = Field(description="When the login runs out (ISO time)")
    error: str | None


class SystemOut(BaseModel):
    """What runs on this machine, for the "Hệ thống" panel."""

    api_pid: int
    db_ok: bool
    workers: list[WorkerStatus]
    queued: dict[str, int] = Field(description="Jobs waiting per queue")
    gpu: GPUStatus | None
    tts_installed: bool
    claude: ClaudeStatus
    disk_free_gb: float = Field(description="Free space on the drive of DATA_DIR")
    logs: list[str] = Field(description="Names of the log files that exist")


class RenderGroupOut(BaseModel):
    files: int
    bytes: int


class RendersOut(BaseModel):
    """Rendered MP4s in DATA_DIR/renders: all of them, and what "Dọn" would delete."""

    total: RenderGroupOut
    uploaded: RenderGroupOut = Field(description="Every upload of the render is on YouTube")
    orphan: RenderGroupOut = Field(description="Leftovers no finished render owns")


class RendersCleanupOut(BaseModel):
    deleted_files: int
    freed_bytes: int
    after: RendersOut


class LogOut(BaseModel):
    name: str
    path: str
    lines: list[str]


# ---------------------------------------------------------------- agent chat


class AgentChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    session_id: str | None = Field(
        default=None, max_length=64, pattern=r"^[0-9a-fA-F-]+$",
        description="The conversation to continue (from a previous answer); none = new",
    )  # fmt: skip
    project_id: uuid.UUID | None = Field(default=None, description="The project open in the editor")
    model: Literal["sonnet", "opus", "haiku", "fable", "api"] = Field(
        default="sonnet",
        description="Claude Code model alias (smaller = less of the plan's usage); `api`: the "
        "OpenAI-compatible API set up under GET/PUT /api/agent/llm (decision 0020)",
    )
    effort: Literal["low", "medium", "high"] = "medium"
    api_model: str | None = Field(
        default=None, max_length=100, pattern=r"^[\w.:/@-]+$",
        description="With model `api`: which of the API's models (GET /api/agent/llm/models); "
        "none = the saved one",
    )  # fmt: skip


class AgentLLMModelsOut(BaseModel):
    models: list[str] = []
    error: str | None = None


class AgentLLMOut(BaseModel):
    """The assistant through an OpenAI/Anthropic-compatible API (decision 0020). Never the key."""

    configured: bool
    base_url: str | None = None
    model: str | None = None
    format: Literal["openai", "anthropic"] = "openai"
    has_key: bool = False


class AgentLLMIn(BaseModel):
    base_url: str = Field(min_length=8, max_length=300, description="e.g. http://127.0.0.1:8081/v1")
    model: str = Field(min_length=1, max_length=100, pattern=r"^[\w.:/@-]+$")
    format: Literal["openai", "anthropic"] = "openai"
    api_key: str | None = Field(
        default=None, max_length=500, description='None keeps the saved key; "" removes it'
    )


class AgentLLMTestOut(BaseModel):
    ok: bool
    seconds: float | None = None
    reply: str | None = None
    error: str | None = None


class AgentChatEvent(BaseModel):
    """One event of the answer stream."""

    type: Literal["run", "session", "text", "tool", "tool_result", "done", "error"]
    run_id: str | None = Field(
        default=None, description="run: first event of POST; follow it again with "
        "GET /api/agent/chat/runs/{run_id}?after=<events seen after this one>",
    )  # fmt: skip
    session_id: str | None = None
    text: str | None = None
    id: str | None = None
    name: str | None = Field(default=None, description="tool: which app tool")
    detail: str | None = Field(default=None, description="tool: its summary; tool_result: output")
    ok: bool | None = None
    is_error: bool | None = None
    result: str | None = None
    turns: int | None = None
    message: str | None = Field(default=None, description="error: what went wrong")


# ---------------------------------------------------------------- YouTube


class YouTubeStatusOut(BaseModel):
    analytics: bool = Field(False, description="the token may read YouTube Analytics (G1)")
    profile_id: uuid.UUID = Field(description="the channel profile this connection belongs to")
    has_client: bool = Field(description="data/youtube/client_secret.json is there")
    project_id: str | None
    connected: bool
    channel_id: str | None
    channel_title: str | None
    verified: bool | None = Field(
        default=None, description="Phone-verified (custom thumbnails, uploads over 15 min)"
    )
    login_pending: bool
    login_error: str | None
    error: str | None
    expired_at: datetime | None = Field(
        default=None, description="the login ran out then (Google refused it): connect again"
    )


class YouTubeAlertOut(BaseModel):
    profile_id: uuid.UUID
    profile_name: str
    expired_at: datetime
    message: str


class ThumbnailText(BaseModel):
    """E5e: big words on the thumbnail (chiến lược §4: 3–4 words, not the title again)."""

    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=40)
    subtitle: str | None = Field(default=None, max_length=60)
    look: Literal["yellow", "outline", "white_box", "red_banner"] = "yellow"
    position: Literal["left", "right", "center", "bottom"] = "left"


class UploadDraft(BaseModel):
    """What will be sent to YouTube (checked like YouTube does: no < >, length limits)."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=60)
    category_id: str = Field(default="26", pattern=r"^\d{1,3}$", description="26 = Howto & Style")
    privacy: Literal["private", "unlisted", "public"] = "private"
    publish_at: datetime | None = Field(
        default=None, description="Scheduled: stays private until then (needs privacy=private)"
    )
    made_for_kids: bool | None = Field(default=None, description="Must be answered before upload")
    synthetic_media: bool = Field(
        default=False, description="Realistic altered or synthetic content (e.g. a cloned voice)"
    )
    captions: bool = Field(default=True, description="Also upload the version's captions (SRT)")
    thumbnail_ms: int | None = Field(default=None, ge=0, description="Frame of the render")
    thumbnail_text: ThumbnailText | None = Field(
        default=None, description="E5e: words on the thumbnail (needs thumbnail_ms)"
    )

    @model_validator(mode="after")
    def _youtube_rules(self) -> "UploadDraft":
        for name in ("title", "description"):
            if any(ch in getattr(self, name) for ch in "<>"):
                raise ValueError(f"{name}: YouTube does not allow < or >")
        if sum(len(t) for t in self.tags) + max(0, len(self.tags) - 1) > 500:
            raise ValueError("tags: at most 500 characters in all")
        if self.publish_at is not None and self.privacy != "private":
            raise ValueError("publish_at needs privacy 'private' (YouTube rule)")
        return self


def upload_problems(d: UploadDraft, now: datetime) -> list[str]:
    """Why this draft cannot be sent yet (empty = ready)."""
    out = []
    if not d.title.strip():
        out.append("cần tiêu đề")
    if d.made_for_kids is None:
        out.append("chọn video có dành cho trẻ em hay không")
    if d.publish_at is not None and d.publish_at <= now:
        out.append("giờ hẹn phải ở tương lai")
    return out


class UploadCreate(BaseModel):
    project_id: uuid.UUID
    render_job_id: uuid.UUID
    draft: UploadDraft | None = None


class UploadUpdate(BaseModel):
    draft: UploadDraft


class UploadPublish(BaseModel):
    confirm: Literal[True] = Field(description="The user reviewed the summary and pressed Đăng")


class UploadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    render_job_id: uuid.UUID
    version: int
    status: Literal["draft", "queued", "uploading", "uploaded", "failed"]
    draft: UploadDraft
    drafted_by: str
    approved_at: datetime | None
    job_id: uuid.UUID | None
    video_id: str | None
    warnings: list[str]
    error: str | None
    problems: list[str] = Field(default_factory=list, description="What is missing before upload")
    render_duration_ms: int | None = None
    created_at: datetime
    updated_at: datetime


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    video_id: str
    video_title: str | None
    author: str
    text: str
    published_at: datetime
    owner_replied: bool
    status: Literal["new", "queued", "auto_replied", "replied", "skipped"]
    draft_reply: str | None
    reason: str | None
    evidence: str | None
    reply_text: str | None
    replied_by: str | None
    replied_at: datetime | None


class CommentsOut(BaseModel):
    profile_id: uuid.UUID
    auto_reply: bool
    auto_today: int
    daily_cap: int
    max_age_days: int
    comments: list[CommentOut]


class CommentSettingsIn(BaseModel):
    auto_reply: bool


class CommentReplyIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    evidence: str | None = Field(default=None, max_length=300)


class CommentQueueIn(BaseModel):
    draft: str = Field(default="", max_length=500)
    reason: str = Field(min_length=1, max_length=300)


class ThumbnailIn(BaseModel):
    at_ms: int = Field(ge=0, description="Frame of the render to use")


class ThumbnailPreviewIn(BaseModel):
    """E5e: the thumbnail a draft would get (frame of the version at at_ms, plus the text)."""

    model_config = ConfigDict(extra="forbid")
    version: int | None = Field(default=None, ge=1, description="Default: the head version")
    at_ms: int = Field(ge=0)
    text: ThumbnailText | None = None


# ---------------------------------------------------------------- channel profiles


class YouTubeDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")
    privacy: Literal["private", "unlisted", "public"] = "private"
    category_id: str = Field(default="22", pattern=r"^\d{1,3}$")
    tags: list[str] = Field(default_factory=list, max_length=60)
    made_for_kids: bool | None = None


class ProfileIn(BaseModel):
    """Create (all fields) or update (only the fields sent) a channel profile."""

    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=100)
    topic: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=1000)
    language: str | None = Field(default=None, min_length=2, max_length=10)
    extra_languages: list[str] | None = Field(default=None, max_length=10)
    address_self: str | None = Field(default=None, min_length=1, max_length=30)
    address_viewer: str | None = Field(default=None, min_length=1, max_length=30)
    style: str | None = Field(default=None, max_length=500)
    avoid: str | None = Field(default=None, max_length=500)
    default_voice_id: str | None = None
    youtube_defaults: YouTubeDefaults | None = None
    comment_rules: str | None = Field(default=None, max_length=20_000)
    setup_done: bool | None = None
    planner_weekly: bool | None = Field(
        default=None, description="Let the assistant plan the next week every Sunday evening (G2)"
    )


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    topic: str
    description: str
    language: str
    extra_languages: list[str]
    address_self: str
    address_viewer: str
    style: str
    avoid: str
    default_voice_id: str | None
    youtube_defaults: dict[str, Any]
    comment_rules: str = Field(description="The rules in use (the default ones if never edited)")
    auto_reply: bool
    youtube_channel_id: str | None
    is_default: bool
    setup_done: bool
    planner_weekly: bool = True
    projects: int = 0


class ProfilesMetaOut(BaseModel):
    topics: dict[str, dict[str, Any]]
    languages: dict[str, str]
    setup_needed: bool = Field(description="Show the setup wizard (no profile set up yet)")
    default_profile_id: uuid.UUID


# ------------------------------------------------------------------ channel numbers (G1)


class VideoStatsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    published_at: datetime | None
    privacy: str
    publish_at: datetime | None
    duration_s: int
    views: int
    likes: int
    comments: int
    analytics: dict[str, Any] | None = Field(
        description="last 28 days: views, minutes, avg_view_s, avg_view_pct, subs_gained…"
    )


class ChannelStatsOut(BaseModel):
    profile_id: uuid.UUID
    fetched_at: datetime | None = Field(description="None: never fetched yet")
    analytics_ok: bool
    error: str | None
    period_days: int
    totals: dict[str, float] = Field(description="views, minutes, subs_gained, subs_lost")
    days: list[dict[str, Any]]
    traffic: list[dict[str, Any]]
    videos: list[VideoStatsOut]
    channel: dict[str, Any] | None = Field(
        default=None, description="current totals: subscribers, views, videos (Data API)"
    )
    login_expired_at: datetime | None = Field(
        default=None, description="set: the numbers are old, the YouTube login ran out then"
    )


# ------------------------------------------------------------------ content plan (G2/G3)

PlanKind = Literal["short", "video", "improve"]
PlanStatus = Literal["proposed", "approved", "rejected", "building", "rendering", "built",
                     "published", "failed"]  # fmt: skip


class PlanDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field(default="", max_length=100)
    description: str = Field(default="", max_length=5000)
    tags: list[str] = Field(default_factory=list, max_length=30)


class PlanItemIn(BaseModel):
    """A new plan line. From the assistant it is a proposal; from the owner it is approved."""

    model_config = ConfigDict(extra="forbid")
    profile_id: uuid.UUID | None = Field(default=None, description="Default profile if empty")
    week_start: date | None = Field(
        default=None, description="Any day of the week; default: the week being planned"
    )
    kind: PlanKind
    title: str = Field(min_length=1, max_length=200)
    reason: str = Field(default="", max_length=2000)
    evidence: str | None = Field(default=None, max_length=2000)
    asset_id: str | None = None
    project_id: uuid.UUID | None = None
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, gt=0)
    video_id: str | None = Field(default=None, max_length=32)
    draft: PlanDraft | None = None
    publish_at: datetime | None = None


class PlanItemUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["approved", "rejected", "proposed"] | None = Field(
        default=None, description="Only the owner approves or rejects"
    )
    title: str | None = Field(default=None, min_length=1, max_length=200)
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, gt=0)
    draft: PlanDraft | None = None
    publish_at: datetime | None = None
    clear_publish_at: bool = False
    reviewed: bool | None = Field(default=None, description="The owner watched the built Short")


class PlanItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    profile_id: uuid.UUID
    week_start: date
    kind: PlanKind
    status: PlanStatus
    title: str
    reason: str
    evidence: str | None
    asset_id: str | None
    project_id: uuid.UUID | None
    start_ms: int | None
    end_ms: int | None
    video_id: str | None
    draft: dict[str, Any] | None
    publish_at: datetime | None
    result: dict[str, Any]
    error: str | None
    reviewed: bool
    created_by: str
    source_name: str | None = Field(default=None, description="File or project name")
    upload_status: str | None = None
    upload_problems: list[str] = Field(default_factory=list)


class PlanWeekOut(BaseModel):
    profile_id: uuid.UUID
    week_start: date
    free_short_slots: list[datetime]
    long_video_slot: datetime
    planner_weekly: bool
    job: JobOut | None = Field(description="The latest planning job of this week")
    items: list[PlanItemOut]


class PlanPublishIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_ids: list[uuid.UUID] = Field(min_length=1, max_length=20)
    confirm: Literal[True] = Field(description="The owner saw the summary and pressed Đăng")
