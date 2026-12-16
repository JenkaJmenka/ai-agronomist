"""episode_ai_reviews table (ADR-085 section 5.2).

Revision ID: 047
Revises: 046
Create Date: 2026-12-16

One current AI review verdict per persisted ``anomaly_episodes`` row. The row
is deleted with its episode (FK ON DELETE CASCADE). CHECK constraints on
``status`` and on the nullable ``verdict`` and ``confidence`` literals; one
index on (tenant_id, greenhouse_id). SQLite and PostgreSQL: plain
create_table, no dialect branching. Literals are hard-coded on purpose: a
migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "047"
down_revision = "046"
branch_labels = None
depends_on = None

_TABLE = "episode_ai_reviews"
_INDEX = "ix_episode_ai_reviews_tenant_gh"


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
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("verdict", sa.String(32), nullable=True),
        sa.Column("confidence", sa.String(8), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("evidence_refs", sa.JSON(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("evidence_hash", sa.String(64), nullable=True),
        sa.Column("raw_output", sa.Text(), nullable=True),
        sa.Column("unknown_reason", sa.String(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("provider", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'reviewed', 'unknown', 'failed')",
            name="ck_episode_ai_reviews_status",
        ),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('plausible_fault', 'likely_false_alarm', 'cannot_tell')",
            name="ck_episode_ai_reviews_verdict",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="ck_episode_ai_reviews_confidence",
        ),
    )
    op.create_index(_INDEX, _TABLE, ["tenant_id", "greenhouse_id"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
