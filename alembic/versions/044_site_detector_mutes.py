"""site_detector_mutes table: operator mute per detector kind and greenhouse.

Revision ID: 044
Revises: 043
Create Date: 2026-12-16

One row per (tenant_id, greenhouse_id, detector_id) while that detector kind
is muted at that greenhouse; unmuting deletes the row. A muted kind runs in
shadow as if its code alerting switch were off; a mute can never turn
alerting on. ``muted_by`` is the operator id of the request that muted it.

Additive only: creates one table; touches no existing row. SQLite and
PostgreSQL: no dialect branching. Literals are hard-coded on purpose: a
migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "044"
down_revision = "043"
branch_labels = None
depends_on = None

_TABLE = "site_detector_mutes"


def upgrade() -> None:
    op.create_table(
        _TABLE,
        sa.Column("tenant_id", sa.String(255), primary_key=True),
        sa.Column("greenhouse_id", sa.String(255), primary_key=True),
        sa.Column("detector_id", sa.String(64), primary_key=True),
        sa.Column("muted_by", sa.String(255), nullable=False),
        sa.Column(
            "muted_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )


def downgrade() -> None:
    op.drop_table(_TABLE)
