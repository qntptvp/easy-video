"""youtube_channel_stats.channel: the channel's own totals (subscribers, views, videos)

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("youtube_channel_stats", sa.Column("channel", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("youtube_channel_stats", "channel")
