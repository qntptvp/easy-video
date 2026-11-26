"""transcript analysis kind (faster-whisper)

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-26
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_asset_analyses_kind", "asset_analyses", type_="check")
    op.create_check_constraint(
        "ck_asset_analyses_kind",
        "asset_analyses",
        "kind IN ('speech', 'scenes', 'thumbnails', 'transcript')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM asset_analyses WHERE kind = 'transcript'")
    op.drop_constraint("ck_asset_analyses_kind", "asset_analyses", type_="check")
    op.create_check_constraint(
        "ck_asset_analyses_kind", "asset_analyses", "kind IN ('speech', 'scenes', 'thumbnails')"
    )
