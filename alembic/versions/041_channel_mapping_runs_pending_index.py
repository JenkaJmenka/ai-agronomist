"""Partial index on channel_mapping_runs for pending runs (ADR-060 D2).

Revision ID: 041
Revises: 040
Create Date: 2026-12-14

The stale-run reaper (ADR-057 D1) looks for pending runs older than a cutoff,
per tenant, on every interval. This adds the partial index
ix_channel_mapping_runs_pending_tenant_created on (tenant_id, created_at)
WHERE status = 'pending', so that query reads only the few pending rows
instead of the whole table. Additive only: one index, no data change, no other
table. SQLite and PostgreSQL: both postgresql_where and sqlite_where are set,
because with only postgresql_where the SQLite index would silently be a full
index (same pattern as migration 026). A plain CREATE INDEX (not
CONCURRENTLY) is enough: the table is small. Literals are hard-coded on
purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "041"
down_revision = "040"
branch_labels = None
depends_on = None

_RUNS = "channel_mapping_runs"
_INDEX = "ix_channel_mapping_runs_pending_tenant_created"


def upgrade() -> None:
    op.create_index(
        _INDEX,
        _RUNS,
        ["tenant_id", "created_at"],
        unique=False,
        postgresql_where=sa.text("status = 'pending'"),
        sqlite_where=sa.text("status = 'pending'"),
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_RUNS)
