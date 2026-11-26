"""thumbnail analysis kind; assets.hidden_at (hide from library without deleting)

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("hidden_at", sa.DateTime(timezone=True), nullable=True))
    op.drop_constraint("ck_asset_analyses_kind", "asset_analyses", type_="check")
    op.create_check_constraint(
        "ck_asset_analyses_kind", "asset_analyses", "kind IN ('speech', 'scenes', 'thumbnails')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM asset_analyses WHERE kind = 'thumbnails'")
    op.drop_constraint("ck_asset_analyses_kind", "asset_analyses", type_="check")
    op.create_check_constraint(
        "ck_asset_analyses_kind", "asset_analyses", "kind IN ('speech', 'scenes')"
    )
    op.drop_column("assets", "hidden_at")
