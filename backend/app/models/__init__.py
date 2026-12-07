"""SQLAlchemy models. Must stay compatible with Postgres 12+ (dev machine) and 17 (Docker)."""

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JOB_STATUSES = ("queued", "running", "succeeded", "failed", "waiting_quota", "cancelled")
JOB_QUEUES = ("cpu", "gpu")
ASSET_STATUSES = ("pending", "ready", "failed")
ACTORS = ("user", "agent", "system")


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[Any]: JSONB}  # noqa: RUF012


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200))
    head_version: Mapped[int] = mapped_column(Integer)
    # the channel profile (docs/channel-profiles-proposal.md): language, voice, defaults…
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("channel_profiles.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TimelineVersion(Base):
    """Immutable snapshot. Never updated or deleted during normal editing."""

    __tablename__ = "timeline_versions"
    __table_args__ = (
        CheckConstraint(_in("actor", ACTORS), name="ck_timeline_versions_actor"),
        ForeignKeyConstraint(
            ["project_id", "parent_version"],
            ["timeline_versions.project_id", "timeline_versions.version"],
            name="fk_timeline_versions_parent",
        ),
        Index("ix_timeline_versions_parent", "project_id", "parent_version"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    parent_version: Mapped[int | None] = mapped_column(Integer)
    timeline: Mapped[dict[str, Any]]
    ops: Mapped[list[Any]]
    actor: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Asset(Base):
    """A source file in data/originals. The original file is never modified."""

    __tablename__ = "assets"
    __table_args__ = (CheckConstraint(_in("status", ASSET_STATUSES), name="ck_assets_status"),)

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    original_name: Mapped[str] = mapped_column(String(500))
    original_path: Mapped[str] = mapped_column(String(1000))  # relative to DATA_DIR, POSIX style
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    probe: Mapped[dict[str, Any] | None]
    proxy_path: Mapped[str | None] = mapped_column(String(1000))
    error: Mapped[str | None] = mapped_column(Text)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # E5f: a file fetched from Openverse / Freesound: provider, id, title, creator, licence…
    source: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(_in("status", JOB_STATUSES), name="ck_jobs_status"),
        CheckConstraint(_in("queue", JOB_QUEUES), name="ck_jobs_queue"),
        Index("ix_jobs_claim", "queue", "status", "priority", "created_at"),
        Index("ix_jobs_project", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(40))
    queue: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(16), default="queued")
    priority: Mapped[int] = mapped_column(Integer, default=5)  # lower runs first
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL")
    )
    asset_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("assets.id", ondelete="SET NULL")
    )
    payload: Mapped[dict[str, Any]]
    result: Mapped[dict[str, Any] | None]
    progress: Mapped[float] = mapped_column(Float, default=0.0)
    message: Mapped[str | None] = mapped_column(String(500))
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=2)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    worker_id: Mapped[str | None] = mapped_column(String(100))
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


ANALYSIS_KINDS = ("speech", "scenes", "thumbnails", "transcript")


class AssetAnalysis(Base):
    """Result of a local analysis of one asset, in SOURCE time (independent of any timeline)."""

    __tablename__ = "asset_analyses"
    __table_args__ = (CheckConstraint(_in("kind", ANALYSIS_KINDS), name="ck_asset_analyses_kind"),)

    asset_id: Mapped[str] = mapped_column(
        String(40), ForeignKey("assets.id", ondelete="CASCADE"), primary_key=True
    )
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    params: Mapped[dict[str, Any]]
    data: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentAction(Base):
    """One tool call of the agent (CLAUDE.md §4.7): what, with which arguments, what came of it."""

    __tablename__ = "agent_actions"
    __table_args__ = (Index("ix_agent_actions_project", "project_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE")
    )
    tool: Mapped[str] = mapped_column(String(64))
    params: Mapped[dict[str, Any]]
    ok: Mapped[bool] = mapped_column(Boolean)
    result: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    version_before: Mapped[int | None] = mapped_column(Integer)
    version_after: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Voice(Base):
    """A voice for text-to-speech: a short sample of someone speaking (their own voice)."""

    __tablename__ = "voices"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    sample_path: Mapped[str] = mapped_column(String(1000))  # relative to DATA_DIR, POSIX style
    sample_text: Mapped[str] = mapped_column(Text)  # what is said in the sample
    duration_ms: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NarrationLine(Base):
    """Which spoken audio belongs to which caption (docs/narration-proposal.md N2b).

    Not part of the timeline: the item on the narration track is an ordinary track item. This
    only remembers what text was read, so an edited caption shows as "read again".
    `item_id` None with `over_ms` > 0: the reading was too long for its place, not placed.
    """

    __tablename__ = "narration_lines"

    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    caption_id: Mapped[str] = mapped_column(String(40), primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    item_id: Mapped[str | None] = mapped_column(String(40))
    asset_id: Mapped[str | None] = mapped_column(String(40))
    voice_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("voices.id", ondelete="SET NULL")
    )
    audio_ms: Mapped[int] = mapped_column(Integer)
    over_ms: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


UPLOAD_STATUSES = ("draft", "queued", "uploading", "uploaded", "failed")


class YouTubeUpload(Base):
    """A video for YouTube: a draft until the user approves it, then an upload job's record.

    `draft` holds what will be sent (title, description, tags, privacy, publish_at, flags);
    `approved` is the exact draft the user confirmed, with when (docs/youtube-proposal.md §2).
    """

    __tablename__ = "youtube_uploads"
    __table_args__ = (
        CheckConstraint(_in("status", UPLOAD_STATUSES), name="ck_youtube_uploads_status"),
        Index("ix_youtube_uploads_project", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="CASCADE")
    )
    render_job_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="draft")
    draft: Mapped[dict[str, Any]]
    drafted_by: Mapped[str] = mapped_column(String(16), default="user")
    approved: Mapped[dict[str, Any] | None]
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    session_url: Mapped[str | None] = mapped_column(Text)  # resumable upload session
    video_id: Mapped[str | None] = mapped_column(String(32))
    warnings: Mapped[list[Any]] = mapped_column(default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


COMMENT_STATUSES = ("new", "queued", "auto_replied", "replied", "skipped")


class YouTubeComment(Base):
    """A top-level comment on one of the channel's videos (Y4, docs/youtube-comment-rules.md).

    new → the assistant decides: auto_replied (within the rules and the app's limits) or
    queued (a draft for the owner); the owner sends (replied) or skips it.
    """

    __tablename__ = "youtube_comments"
    __table_args__ = (
        CheckConstraint(_in("status", COMMENT_STATUSES), name="ck_youtube_comments_status"),
        Index("ix_youtube_comments_status", "status", "published_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # the thread / top comment id
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("channel_profiles.id", ondelete="CASCADE")
    )
    video_id: Mapped[str] = mapped_column(String(32))
    video_title: Mapped[str | None] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(200))
    author_channel_id: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    owner_replied: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(16), default="new")
    draft_reply: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)  # why it waits for the owner
    evidence: Mapped[str | None] = mapped_column(Text)  # where in the video the answer is
    reply_text: Mapped[str | None] = mapped_column(Text)
    reply_id: Mapped[str | None] = mapped_column(String(128))
    replied_by: Mapped[str | None] = mapped_column(String(16))  # agent | user
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ChannelProfile(Base):
    """A channel (or line of content): everything that used to be hard-coded for one cooking
    channel (docs/channel-profiles-proposal.md). Each project belongs to one profile; each
    profile is connected to at most one YouTube channel (its token: data/youtube/<id>/)."""

    __tablename__ = "channel_profiles"
    __table_args__ = (  # one default profile (0012)
        Index("uq_channel_profiles_default", "is_default", unique=True,
              postgresql_where=text("is_default")),
    )  # fmt: skip

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100))
    topic: Mapped[str] = mapped_column(String(50), default="other")
    description: Mapped[str] = mapped_column(Text, default="")
    language: Mapped[str] = mapped_column(String(10), default="vi")
    extra_languages: Mapped[list[Any]] = mapped_column(default=list)
    address_self: Mapped[str] = mapped_column(String(30), default="mình")
    address_viewer: Mapped[str] = mapped_column(String(30), default="bạn")
    style: Mapped[str] = mapped_column(Text, default="")
    avoid: Mapped[str] = mapped_column(Text, default="")
    glossary_text: Mapped[str | None] = mapped_column(Text)  # None: not saved yet
    default_voice_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("voices.id", ondelete="SET NULL")
    )
    youtube_defaults: Mapped[dict[str, Any]] = mapped_column(default=dict)
    comment_rules: Mapped[str | None] = mapped_column(Text)  # None: the default rules
    auto_reply: Mapped[bool] = mapped_column(Boolean, default=False)
    planner_weekly: Mapped[bool] = mapped_column(Boolean, default=True)  # G2
    youtube_channel_id: Mapped[str | None] = mapped_column(String(64), unique=True)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False)
    setup_done: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class YouTubeVideo(Base):
    """A video of a profile's channel and its numbers (G1): YouTube Data API counts (fresh)
    and the last 28 days of YouTube Analytics (about two days behind)."""

    __tablename__ = "youtube_videos"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the YouTube video id
    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channel_profiles.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    privacy: Mapped[str] = mapped_column(String(16))  # public | unlisted | private
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # scheduled
    duration_s: Mapped[int] = mapped_column(Integer, default=0)
    views: Mapped[int] = mapped_column(BigInteger, default=0)
    likes: Mapped[int] = mapped_column(BigInteger, default=0)
    comments: Mapped[int] = mapped_column(BigInteger, default=0)
    analytics: Mapped[dict[str, Any] | None]  # 28 days: views, minutes, avg_view_s, avg_view_pct
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class YouTubeChannelStats(Base):
    """Channel-level numbers of a profile (G1): views per day and traffic sources, 28 days."""

    __tablename__ = "youtube_channel_stats"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channel_profiles.id", ondelete="CASCADE"), primary_key=True
    )
    days: Mapped[list[Any]]  # [{day, views, minutes, subs_gained, subs_lost}]
    traffic: Mapped[list[Any]]  # [{source, views, minutes}]
    # Data API channels.statistics, current: {subscribers, views, videos, hidden_subscribers}
    channel: Mapped[dict[str, Any] | None]
    analytics_ok: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


PLAN_KINDS = ("short", "video", "improve")
PLAN_STATUSES = ("proposed", "approved", "rejected", "building", "rendering", "built",
                 "published", "failed")  # fmt: skip


class PlanItem(Base):
    """One line of a profile's weekly content plan (G2/G3, docs/content-planner-proposal.md).

    short: a range of a library file or a project to turn into a Short; approved → the app
    builds it (building → rendering → built: a draft upload waiting for the owner's Đăng).
    video: an idea for the next long video. improve: a suggestion for a published video.
    """

    __tablename__ = "plan_items"
    __table_args__ = (
        CheckConstraint(_in("kind", PLAN_KINDS), name="ck_plan_items_kind"),
        CheckConstraint(_in("status", PLAN_STATUSES), name="ck_plan_items_status"),
        Index("ix_plan_items_week", "profile_id", "week_start"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("channel_profiles.id", ondelete="CASCADE")
    )
    week_start: Mapped[date] = mapped_column(Date)  # the Monday of the planned week
    kind: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default="proposed")
    title: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str | None] = mapped_column(Text)
    asset_id: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("assets.id", ondelete="SET NULL")
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("projects.id", ondelete="SET NULL")
    )
    start_ms: Mapped[int | None] = mapped_column(Integer)
    end_ms: Mapped[int | None] = mapped_column(Integer)
    video_id: Mapped[str | None] = mapped_column(String(32))  # improve: the published video
    draft: Mapped[dict[str, Any] | None]  # title, description, tags for the upload
    publish_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any]] = mapped_column(default=dict)  # short/render/upload ids
    error: Mapped[str | None] = mapped_column(Text)
    reviewed: Mapped[bool] = mapped_column(Boolean, default=False)  # the owner watched the build
    created_by: Mapped[str] = mapped_column(String(16), default="user")  # user | agent
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
