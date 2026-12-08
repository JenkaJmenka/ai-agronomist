"""anomaly_episodes: repair path for drift-watch rows written since 033.

Revision ID: 034
Revises: 033
Create Date: 2026-12-08

ADR-019; code review N1. Migration 033 backfilled ``path = 'drift_watch'`` for
existing drift-watch rows, but ``write_drift_alerts`` did not set ``path``, so
every drift-watch row written after 033 was stored with the default 'upload'.
The writer now sets it; this migration repairs the rows written in between.
The literal is inlined because a migration must not import app code.

Data-only: no schema change. Idempotent.
"""

from alembic import op
import sqlalchemy as sa

revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE anomaly_episodes SET path = 'drift_watch'"
            " WHERE detector = 'drift_watch' AND path <> 'drift_watch'"
        )
    )


def downgrade() -> None:
    """No-op: the repair cannot be undone faithfully (the original wrong
    'upload' values are not recorded), and 'drift_watch' is the correct value
    at revision 033 too (ADR-019 section 2)."""
    pass
