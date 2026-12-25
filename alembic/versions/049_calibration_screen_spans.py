"""calibration_screen_spans table: the weeks the upload's rolling-z rule flags.

Revision ID: 049
Revises: 048
Create Date: 2026-12-25

ADR-101 section 11.7.9. One row per merged span of the upload's statistical
(rolling-z) high rows on one channel. The site detectors' clean-week choice
reads these rows (condition (e) of ``_blocked_weeks``) so the rolling-z weeks
stay out of the calibration when the rolling-z alerts are narrowed. A
re-upload rewrites ``end_ts`` at the unique key.

Additive only: creates one table, its unique constraint and one index; writes
no row. SQLite and PostgreSQL: no dialect branching. Literals are hard-coded on
purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "049"
down_revision = "048"
branch_labels = None
depends_on = None

_TABLE = "calibration_screen_spans"
_UNIQUE = "uq_calibration_screen_spans_scope_source_channel_onset"
_INDEX = "ix_calibration_screen_spans_scope_onset"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.Column("channel", sa.String(255), nullable=False),
        sa.Column("onset_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint(
            "tenant_id", "greenhouse_id", "source", "channel", "onset_ts", name=_UNIQUE
        ),
    )
    op.create_index(_INDEX, _TABLE, ["tenant_id", "greenhouse_id", "onset_ts"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
