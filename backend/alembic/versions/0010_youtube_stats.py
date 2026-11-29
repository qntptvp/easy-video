"""youtube_videos, youtube_channel_stats: the channel's numbers (G1)

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PROFILE = "channel_profiles.id"


def upgrade() -> None:
    op.create_table(
        "youtube_videos",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column(
            "profile_id", sa.Uuid(), sa.ForeignKey(PROFILE, ondelete="CASCADE"), nullable=False
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("privacy", sa.String(16), nullable=False),
        sa.Column("publish_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_s", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("views", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("likes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("comments", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("analytics", postgresql.JSONB(), nullable=True),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_youtube_videos_profile_id", "youtube_videos", ["profile_id"])
    op.create_table(
        "youtube_channel_stats",
        sa.Column(
            "profile_id", sa.Uuid(), sa.ForeignKey(PROFILE, ondelete="CASCADE"), primary_key=True
        ),
        sa.Column("days", postgresql.JSONB(), nullable=False),
        sa.Column("traffic", postgresql.JSONB(), nullable=False),
        sa.Column("analytics_ok", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "fetched_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("youtube_channel_stats")
    op.drop_index("ix_youtube_videos_profile_id", table_name="youtube_videos")
    op.drop_table("youtube_videos")
