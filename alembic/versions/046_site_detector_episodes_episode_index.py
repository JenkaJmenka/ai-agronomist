"""Index on site_detector_episodes for the linked-episode lookup (ADR-085 section 11).

Revision ID: 046
Revises: 045
Create Date: 2026-12-16

The repeats endpoint (src/api/services/episode_repeats.py) looks up the
site-detector row linked to an anomaly episode by tenant_id, greenhouse_id and
anomaly_episode_id. No index covered anomaly_episode_id (code review note P1),
so each request scanned every site-detector row of the greenhouse. This adds
the plain index ix_site_detector_episodes_tenant_gh_episode on
(tenant_id, greenhouse_id, anomaly_episode_id). Additive only: one index, no
data change, no other table. No WHERE clause (ADR-085 section 11: a partial
index would need postgresql_where and sqlite_where kept in step). A plain
CREATE INDEX (not CONCURRENTLY) is enough: the table holds detector episodes,
not readings. Literals are hard-coded on purpose: a migration must not import
src/.
"""

from alembic import op

revision = "046"
down_revision = "045"
branch_labels = None
depends_on = None

_TABLE = "site_detector_episodes"
_INDEX = "ix_site_detector_episodes_tenant_gh_episode"


def upgrade() -> None:
    op.create_index(
        _INDEX,
        _TABLE,
        ["tenant_id", "greenhouse_id", "anomaly_episode_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
