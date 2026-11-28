"""youtube_uploads: drafts and approved uploads to YouTube (docs/youtube-proposal.md Y2)

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "youtube_uploads",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("render_job_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("draft", postgresql.JSONB(), nullable=False),
        sa.Column("drafted_by", sa.String(16), nullable=False),
        sa.Column("approved", postgresql.JSONB(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("job_id", sa.Uuid(), nullable=True),
        sa.Column("session_url", sa.Text(), nullable=True),
        sa.Column("video_id", sa.String(32), nullable=True),
        sa.Column("warnings", postgresql.JSONB(), nullable=False, server_default="[]"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'queued', 'uploading', 'uploaded', 'failed')",
            name="ck_youtube_uploads_status",
        ),
    )
    op.create_index("ix_youtube_uploads_project", "youtube_uploads", ["project_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_youtube_uploads_project", table_name="youtube_uploads")
    op.drop_table("youtube_uploads")
