"""voices and narration_lines: text-to-speech of captions (docs/narration-proposal.md N2b)

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "voices",
        sa.Column("id", sa.String(40), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("sample_path", sa.String(1000), nullable=False),
        sa.Column("sample_text", sa.Text(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "narration_lines",
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("caption_id", sa.String(40), primary_key=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("item_id", sa.String(40), nullable=True),
        sa.Column("asset_id", sa.String(40), nullable=True),
        sa.Column(
            "voice_id", sa.String(40), sa.ForeignKey("voices.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("audio_ms", sa.Integer(), nullable=False),
        sa.Column("over_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table("narration_lines")
    op.drop_table("voices")
