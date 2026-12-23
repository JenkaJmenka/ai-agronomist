"""greenhouse_regime_periods table: dates a greenhouse is marked empty or no_crop.

Revision ID: 048
Revises: 047
Create Date: 2026-12-23

ADR-107 D1, D2. One row per marked period of one greenhouse. A period covers
whole UTC days from ``start_date`` to ``end_date`` (both inclusive); a NULL
``end_date`` is an open period with no end. ``kind`` is 'empty' or 'no_crop'.
Periods of one greenhouse must not overlap; the API refuses an overlap (the
database does not enforce it).

Additive only: creates one table and one index; writes no row (ADR-107 D12).
SQLite and PostgreSQL: no dialect branching. Literals are hard-coded on
purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "048"
down_revision = "047"
branch_labels = None
depends_on = None

_TABLE = "greenhouse_regime_periods"
_INDEX = "ix_greenhouse_regime_periods_scope"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "kind IN ('empty', 'no_crop')", name="ck_greenhouse_regime_periods_kind"
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date",
            name="ck_greenhouse_regime_periods_dates",
        ),
    )
    op.create_index(_INDEX, _TABLE, ["tenant_id", "greenhouse_id", "start_date"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
