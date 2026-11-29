"""plan_items: the weekly content plan (G2/G3); channel_profiles.planner_weekly

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0011"
down_revision: str | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "('short', 'video', 'improve')"
STATUSES = (
    "('proposed', 'approved', 'rejected', 'building', 'rendering', 'built', 'published', 'failed')"
)


def upgrade() -> None:
    op.add_column(
        "channel_profiles",
        sa.Column("planner_weekly", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "plan_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "profile_id",
            sa.Uuid(),
            sa.ForeignKey("channel_profiles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("week_start", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence", sa.Text(), nullable=True),
        sa.Column(
            "asset_id",
            sa.String(40),
            sa.ForeignKey("assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("start_ms", sa.Integer(), nullable=True),
        sa.Column("end_ms", sa.Integer(), nullable=True),
        sa.Column("video_id", sa.String(32), nullable=True),
        sa.Column("draft", postgresql.JSONB(), nullable=True),
        sa.Column("publish_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(), nullable=False, server_default="{}"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("reviewed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_by", sa.String(16), nullable=False, server_default="user"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(f"kind IN {KINDS}", name="ck_plan_items_kind"),
        sa.CheckConstraint(f"status IN {STATUSES}", name="ck_plan_items_status"),
    )
    op.create_index("ix_plan_items_week", "plan_items", ["profile_id", "week_start"])


def downgrade() -> None:
    op.drop_index("ix_plan_items_week", table_name="plan_items")
    op.drop_table("plan_items")
    op.drop_column("channel_profiles", "planner_weekly")
