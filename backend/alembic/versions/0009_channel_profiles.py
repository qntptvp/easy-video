"""channel_profiles: one profile per channel; projects and comments belong to one

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-29

The first profile is created by the app (app.services.profiles.default_profile) from the
existing settings (glossary file, comment rules, YouTube connection), not here: that data
lives in files of DATA_DIR.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "channel_profiles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("topic", sa.String(50), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("language", sa.String(10), nullable=False),
        sa.Column("extra_languages", postgresql.JSONB(), nullable=False),
        sa.Column("address_self", sa.String(30), nullable=False),
        sa.Column("address_viewer", sa.String(30), nullable=False),
        sa.Column("style", sa.Text(), nullable=False),
        sa.Column("avoid", sa.Text(), nullable=False),
        sa.Column("glossary_text", sa.Text(), nullable=True),
        sa.Column(
            "default_voice_id",
            sa.String(40),
            sa.ForeignKey("voices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("youtube_defaults", postgresql.JSONB(), nullable=False),
        sa.Column("comment_rules", sa.Text(), nullable=True),
        sa.Column("auto_reply", sa.Boolean(), nullable=False),
        sa.Column("youtube_channel_id", sa.String(64), nullable=True, unique=True),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("setup_done", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.add_column("projects", sa.Column(
        "profile_id", sa.Uuid(), sa.ForeignKey("channel_profiles.id", ondelete="SET NULL"),
        nullable=True))  # fmt: skip
    op.add_column("youtube_comments", sa.Column(
        "profile_id", sa.Uuid(), sa.ForeignKey("channel_profiles.id", ondelete="CASCADE"),
        nullable=True))  # fmt: skip


def downgrade() -> None:
    op.drop_column("youtube_comments", "profile_id")
    op.drop_column("projects", "profile_id")
    op.drop_table("channel_profiles")
