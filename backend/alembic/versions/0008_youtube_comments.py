"""youtube_comments: comments of the channel, the assistant's replies and drafts (Y4)

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "youtube_comments",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("video_id", sa.String(32), nullable=False),
        sa.Column("video_title", sa.Text(), nullable=True),
        sa.Column("author", sa.String(200), nullable=False),
        sa.Column("author_channel_id", sa.String(64), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner_replied", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("draft_reply", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column("reply_text", sa.Text(), nullable=True),
        sa.Column("reply_id", sa.String(128), nullable=True),
        sa.Column("replied_by", sa.String(16), nullable=True),
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('new', 'queued', 'auto_replied', 'replied', 'skipped')",
            name="ck_youtube_comments_status",
        ),
    )
    op.create_index("ix_youtube_comments_status", "youtube_comments", ["status", "published_at"])


def downgrade() -> None:
    op.drop_index("ix_youtube_comments_status", table_name="youtube_comments")
    op.drop_table("youtube_comments")
