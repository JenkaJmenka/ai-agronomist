"""anomaly_episodes: path, channels, detectors, peak_score (ADR-018 section 6).

Revision ID: 033
Revises: 032
Create Date: 2026-12-08

Eugene decision 1: every upload rule-detector episode is stored before F1.

- ``path`` String(16) NOT NULL, server_default 'upload': which pipeline wrote
  the row ('upload' or 'drift_watch'). Existing drift-watch rows (detector =
  'drift_watch', ``drift_watch_alerts.ALERT_DETECTOR``) are backfilled; the
  literal is inlined because a migration must not import app code.
- ``channels`` / ``detectors`` JSON nullable: lists of contributing channels
  and detectors. ``peak_score`` Float nullable: peak anomaly score.

The upsert key is unchanged. SQLite and PostgreSQL: batch_alter_table (as in
migration 031); no dialect branching.
"""

from alembic import op
import sqlalchemy as sa

revision = "033"
down_revision = "032"
branch_labels = None
depends_on = None

_TABLE = "anomaly_episodes"


def upgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch:
        batch.add_column(
            sa.Column("path", sa.String(16), nullable=False, server_default="upload")
        )
        batch.add_column(sa.Column("channels", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("detectors", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("peak_score", sa.Float(), nullable=True))
    op.execute(
        sa.text("UPDATE anomaly_episodes SET path = 'drift_watch' WHERE detector = 'drift_watch'")
    )


def downgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch:
        batch.drop_column("peak_score")
        batch.drop_column("detectors")
        batch.drop_column("channels")
        batch.drop_column("path")
