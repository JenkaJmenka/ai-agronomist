"""llm_daily_usage table: per-tenant daily LLM provider call counter (ADR-031 section 4).

Revision ID: 037
Revises: 036
Create Date: 2026-12-09

One row per (tenant_id, day), where day is the UTC date. The counter is raised
atomically with INSERT ... ON CONFLICT DO UPDATE up to the daily cap. SQLite and
PostgreSQL: plain create_table, no dialect branching. Literals are hard-coded on
purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "037"
down_revision = "036"
branch_labels = None
depends_on = None

_TABLE = "llm_daily_usage"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("calls", sa.Integer(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("tenant_id", "day"),
    )


def downgrade() -> None:
    op.drop_table(_TABLE)
