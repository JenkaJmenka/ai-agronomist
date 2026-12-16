"""episode_verdicts: allow a third verdict 'unclear' (ADR-077 D3).

Revision ID: 045
Revises: 044
Create Date: 2026-12-16

This file was first numbered 044. It was renumbered to 045 on 2026-12-16
because main's 044 is site_detector_mutes (ADR-084).

Replaces the check constraint ``ck_episode_verdicts_verdict`` (migration 038)
by ``verdict IN ('confirmed_anomaly', 'false_positive', 'unclear')`` so the
operator can record "looked, cannot tell". The upgrade changes no row.
SQLite and PostgreSQL: ``batch_alter_table`` (a table copy on SQLite, a plain
ALTER on PostgreSQL), as migration 029 does for ``ck_incidents_fault_type``.

The downgrade is LOSSY by design (ADR-077 D3): it DELETEs every row whose
verdict is 'unclear' before restoring the two-value constraint, because those
rows would violate it and there is no two-value label they could become. The
episodes concerned simply return to the open review queue.

Literals are hard-coded on purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "045"
down_revision = "044"
branch_labels = None
depends_on = None

_TABLE = "episode_verdicts"
_CONSTRAINT = "ck_episode_verdicts_verdict"

_CHECK_V2 = "verdict IN ('confirmed_anomaly', 'false_positive', 'unclear')"
_CHECK_V1 = "verdict IN ('confirmed_anomaly', 'false_positive')"


def upgrade() -> None:
    with op.batch_alter_table(_TABLE) as batch_op:
        batch_op.drop_constraint(_CONSTRAINT, type_="check")
        batch_op.create_check_constraint(_CONSTRAINT, _CHECK_V2)


def downgrade() -> None:
    op.execute(sa.text(f"DELETE FROM {_TABLE} WHERE verdict = 'unclear'"))
    with op.batch_alter_table(_TABLE) as batch_op:
        batch_op.drop_constraint(_CONSTRAINT, type_="check")
        batch_op.create_check_constraint(_CONSTRAINT, _CHECK_V1)
