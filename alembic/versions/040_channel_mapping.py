"""channel_mapping_runs and channel_mapping_proposals tables (ADR-041 section 5.7).

Revision ID: 040
Revises: 039
Create Date: 2026-12-11

One run row per F2 "suggest roles" provider call, and one proposal row per
target channel of that run. Proposals are deleted with their run (FK ON DELETE
CASCADE). There is no FK to site_channels: a proposal is a historical record
and must outlive a channel's re-declaration. Additive only: creates two tables
and two indexes, touches no existing table. SQLite and PostgreSQL: plain
create_table, no dialect branching. Literals are hard-coded on purpose: a
migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "040"
down_revision = "039"
branch_labels = None
depends_on = None

_RUNS = "channel_mapping_runs"
_PROPOSALS = "channel_mapping_proposals"
_RUNS_INDEX = "ix_channel_mapping_runs_tenant_gh_created"
_PROPOSALS_INDEX = "ix_channel_mapping_proposals_tenant_gh_key_created"


def _timestamps() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    ]


def upgrade() -> None:
    op.create_table(
        _RUNS,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("requested_by", sa.String(255), nullable=False),
        sa.Column("channel_keys", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("evidence_hash", sa.String(64), nullable=True),
        sa.Column("raw_output", sa.Text(), nullable=True),
        sa.Column("unknown_reason", sa.String(255), nullable=True),
        sa.Column("error", sa.String(255), nullable=True),
        sa.Column("provider", sa.String(64), nullable=True),
        sa.Column("model", sa.String(64), nullable=True),
        sa.Column("prompt_version", sa.String(64), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        *_timestamps(),
        sa.CheckConstraint(
            "status IN ('pending', 'done', 'unknown', 'failed')",
            name="ck_channel_mapping_runs_status",
        ),
    )
    op.create_index(_RUNS_INDEX, _RUNS, ["tenant_id", "greenhouse_id", "created_at"])

    op.create_table(
        _PROPOSALS,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "run_id",
            sa.String(36),
            sa.ForeignKey("channel_mapping_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("channel_key", sa.String(255), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("role", sa.String(32), nullable=True),
        sa.Column("quantity", sa.String(64), nullable=True),
        sa.Column("unit", sa.String(32), nullable=True),
        sa.Column("location", sa.String(64), nullable=True),
        sa.Column("confidence", sa.String(8), nullable=True),
        sa.Column("evidence_refs", sa.JSON(), nullable=True),
        sa.Column("unknown_reason", sa.String(255), nullable=True),
        sa.Column("decided_by", sa.String(255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "run_id", "channel_key", name="uq_channel_mapping_proposals_run_channel"
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'unknown', 'confirmed', 'rejected', 'superseded')",
            name="ck_channel_mapping_proposals_status",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR confidence IN ('low', 'medium', 'high')",
            name="ck_channel_mapping_proposals_confidence",
        ),
    )
    op.create_index(
        _PROPOSALS_INDEX,
        _PROPOSALS,
        ["tenant_id", "greenhouse_id", "channel_key", "created_at"],
    )


def downgrade() -> None:
    op.drop_index(_PROPOSALS_INDEX, table_name=_PROPOSALS)
    op.drop_table(_PROPOSALS)
    op.drop_index(_RUNS_INDEX, table_name=_RUNS)
    op.drop_table(_RUNS)
