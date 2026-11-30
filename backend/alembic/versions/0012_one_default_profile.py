"""channel_profiles: at most one default profile

Two requests at the first start after 0009 could both create the default profile. Keep the
oldest default; the others stop being default, and those that hold nothing (no project,
plan line, comment or video) are removed.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-30
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

EXTRA = """
    SELECT id FROM channel_profiles
    WHERE is_default AND id <> (
        SELECT id FROM channel_profiles WHERE is_default ORDER BY created_at, id LIMIT 1)
"""


def upgrade() -> None:
    op.execute(f"""
        DELETE FROM channel_profiles p
        WHERE p.id IN ({EXTRA})
          AND youtube_channel_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM projects WHERE profile_id = p.id)
          AND NOT EXISTS (SELECT 1 FROM plan_items WHERE profile_id = p.id)
          AND NOT EXISTS (SELECT 1 FROM youtube_comments WHERE profile_id = p.id)
          AND NOT EXISTS (SELECT 1 FROM youtube_videos WHERE profile_id = p.id)
    """)
    op.execute(f"UPDATE channel_profiles SET is_default = false WHERE id IN ({EXTRA})")
    op.create_index(
        "uq_channel_profiles_default",
        "channel_profiles",
        ["is_default"],
        unique=True,
        postgresql_where="is_default",
    )


def downgrade() -> None:
    op.drop_index("uq_channel_profiles_default", table_name="channel_profiles")
