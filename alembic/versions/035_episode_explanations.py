"""episode_explanations table (ADR-018 section 7.1).

Revision ID: 035
Revises: 034
Create Date: 2026-12-08

One current LLM explanation per persisted ``anomaly_episodes`` row. The row
is deleted with its episode (FK ON DELETE CASCADE). SQLite and PostgreSQL:
plain create_table, no dialect branching.
"""

from alembic import op
import sqlalchemy as sa

revision = "035"
down_revision = "034"
branch_labels = None
depends_on = None

_TABLE = "episode_explanations"
_INDEX = "ix_episode_explanations_tenant_gh_updated"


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
        sa.Column("likely_cause_code", sa.String(), nullable=True),
        sa.Column("likely_cause_label", sa.String(), nullable=True),
        sa.Column("confidence", sa.String(8), nullable=True),
        sa.Column("result", sa.JSON(), nullable=True),
        sa.Column("raw_output", sa.Text(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("evidence_hash", sa.String(64), nullable=True),
        sa.Column("unknown_reason", sa.String(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("provider", sa.String(), nullable=True),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.String(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'explained', 'unknown', 'failed')",
            name="ck_episode_explanations_status",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="ck_episode_explanations_confidence",
        ),
    )
    op.create_index(_INDEX, _TABLE, ["tenant_id", "greenhouse_id", "updated_at"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_TABLE)
    op.drop_table(_TABLE)
