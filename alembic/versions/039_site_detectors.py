"""site_detectors, site_detector_events and site_detector_episodes tables (ADR-030 section 5).

Revision ID: 039
Revises: 038
Create Date: 2026-12-10

Per-site detector state (one row per tenant / greenhouse / detector / binding),
its state-change log and the episodes a detector found. Events are deleted with
their detector (composite FK, ON DELETE CASCADE). Every stored value is a plain
column or JSON: nothing pickled or binary (ADR-030 section 5). SQLite and
PostgreSQL: plain create_table, no dialect branching. Literals are hard-coded
on purpose: a migration must not import src/.
"""

from alembic import op
import sqlalchemy as sa

revision = "039"
down_revision = "038"
branch_labels = None
depends_on = None

_DETECTORS = "site_detectors"
_EVENTS = "site_detector_events"
_EPISODES = "site_detector_episodes"
_EVENTS_INDEX = "ix_site_detector_events_tenant_gh_occurred"
_EPISODES_INDEX = "ix_site_detector_episodes_tenant_gh_onset"


def _key_columns() -> list[sa.Column]:
    return [
        sa.Column("tenant_id", sa.String(255), nullable=False),
        sa.Column("greenhouse_id", sa.String(255), nullable=False),
        sa.Column("detector_id", sa.String(64), nullable=False),
        sa.Column("binding_key", sa.String(255), nullable=False),
    ]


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
        _DETECTORS,
        *_key_columns(),
        sa.Column("channels", sa.JSON(), nullable=True),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("state_reason", sa.Text(), nullable=True),
        sa.Column("params", sa.JSON(), nullable=True),
        sa.Column("calibrated_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("calibrated_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("clean_weeks_used", sa.Integer(), nullable=True),
        sa.Column("budget", sa.JSON(), nullable=True),
        sa.Column("evaluated_to", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        sa.PrimaryKeyConstraint("tenant_id", "greenhouse_id", "detector_id", "binding_key"),
        sa.CheckConstraint(
            "state IN ('inactive', 'calibrating', 'shadow', 'alerting', 'suspended')",
            name="ck_site_detectors_state",
        ),
    )
    op.create_table(
        _EVENTS,
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        *_key_columns(),
        sa.Column("old_state", sa.String(16), nullable=True),
        sa.Column("new_state", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "greenhouse_id", "detector_id", "binding_key"],
            [
                f"{_DETECTORS}.tenant_id",
                f"{_DETECTORS}.greenhouse_id",
                f"{_DETECTORS}.detector_id",
                f"{_DETECTORS}.binding_key",
            ],
            ondelete="CASCADE",
        ),
    )
    op.create_index(_EVENTS_INDEX, _EVENTS, ["tenant_id", "greenhouse_id", "occurred_at"])
    op.create_table(
        _EPISODES,
        sa.Column("id", sa.String(36), primary_key=True),
        *_key_columns(),
        sa.Column("channel", sa.String(255), nullable=True),
        sa.Column("channels", sa.JSON(), nullable=True),
        sa.Column("mode", sa.String(8), nullable=False),
        sa.Column("onset_ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("detected_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_ts", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_ongoing", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("trigger", sa.String(8), nullable=False),
        sa.Column("anomaly_episode_id", sa.String(36), nullable=True),
        *_timestamps(),
        sa.UniqueConstraint(
            "tenant_id",
            "greenhouse_id",
            "detector_id",
            "binding_key",
            "onset_ts",
            name="uq_site_detector_episodes_key_onset",
        ),
        sa.CheckConstraint(
            "mode IN ('shadow', 'alert')",
            name="ck_site_detector_episodes_mode",
        ),
        sa.CheckConstraint(
            "trigger IN ('upload', 'timer')",
            name="ck_site_detector_episodes_trigger",
        ),
    )
    op.create_index(_EPISODES_INDEX, _EPISODES, ["tenant_id", "greenhouse_id", "onset_ts"])


def downgrade() -> None:
    op.drop_index(_EPISODES_INDEX, table_name=_EPISODES)
    op.drop_table(_EPISODES)
    op.drop_index(_EVENTS_INDEX, table_name=_EVENTS)
    op.drop_table(_EVENTS)
    op.drop_table(_DETECTORS)
