"""episode_verdicts table: operator verdict on one upload anomaly episode (ADR-040 section 2.3).

Revision ID: 038
Revises: 037
Create Date: 2026-12-10

One row per persisted ``anomaly_episodes`` row; a second verdict overwrites
the first. The row is deleted with its episode (FK ON DELETE CASCADE).
Additive only: creates one table and one index, touches no existing table.
SQLite and PostgreSQL: plain create_table, no dialect branching. Literals are
hard-coded on purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "038"
down_revision = "037"
branch_labels = None
depends_on = None

_TABLE = "episode_verdicts"
_INDEX = "ix_episode_verdicts_tenant_gh"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column(
            "episode_id",
            sa.String(36),
            sa.ForeignKey("anomaly_episodes.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("verdict", sa.String(32), nullable=False),
        sa.Column("operator_id", sa.String(255), nullable=False),
        sa.Column("operator_confidence", sa.Float(), nullable=False),
        sa.Column("pattern_type_observed", sa.String(255), nullable=True),
        sa.Column("actual_root_cause", sa.String(1024), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "verdict IN ('confirmed_anomaly', 'false_positive')",
            name="ck_episode_verdicts_verdict",
        ),
    )
    op.create_index(_INDEX, _TABLE, ["tenant_id", "greenhouse_id"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
