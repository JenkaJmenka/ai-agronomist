"""site_channels and site_channel_events tables (ADR-026 section 1, ADR-016 section 2.3).

Revision ID: 036
Revises: 035
Create Date: 2026-12-09

Per-site channel registry (one row per tenant / greenhouse / channel key) and
its status-change log. Events are deleted with their channel (composite FK,
ON DELETE CASCADE). SQLite and PostgreSQL: plain create_table, no dialect
branching. Literals are hard-coded on purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "036"
down_revision = "035"
branch_labels = None
depends_on = None

_CHANNELS = "site_channels"
_EVENTS = "site_channel_events"
_INDEX = "ix_site_channel_events_tenant_gh_occurred"


def upgrade() -> None:
    op.create_table(
        _CHANNELS,
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("channel_key", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="unclassified"),
        sa.Column("quantity", sa.String(64), nullable=True),
        sa.Column("unit", sa.String(32), nullable=True),
        sa.Column("location", sa.String(64), nullable=True),
        sa.Column("vendor_field", sa.Text(), nullable=True),
        sa.Column("declared_by", sa.String(16), nullable=False, server_default="adapter"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("status_reason", sa.Text(), nullable=True),
        sa.Column("metrics", sa.JSON(), nullable=True),
        sa.Column("first_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calibrated_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calibrated_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("operator_override", sa.JSON(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.PrimaryKeyConstraint("tenant_id", "greenhouse_id", "channel_key"),
        sa.CheckConstraint(
            "declared_by IN ('adapter', 'operator')",
            name="ck_site_channels_declared_by",
        ),
        sa.CheckConstraint(
            "status IN ('measured', 'placeholder', 'flatlined', 'sparse', 'duplicate',"
            " 'derived', 'imputed', 'unclassified', 'absent', 'calibrating', 'suspect')",
            name="ck_site_channels_status",
        ),
    )
    op.create_table(
        _EVENTS,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("channel_key", sa.String(255), nullable=False),
        sa.Column("old_status", sa.String(16), nullable=True),
        sa.Column("new_status", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "greenhouse_id", "channel_key"],
            [f"{_CHANNELS}.tenant_id", f"{_CHANNELS}.greenhouse_id", f"{_CHANNELS}.channel_key"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "trigger IN ('upload', 'live_connect', 'daily', 'operator')",
            name="ck_site_channel_events_trigger",
        ),
    )
    op.create_index(_INDEX, _EVENTS, ["tenant_id", "greenhouse_id", "occurred_at"])


def downgrade() -> None:
    op.drop_index(_INDEX, table_name=_EVENTS)
    op.drop_table(_EVENTS)
    op.drop_table(_CHANNELS)
