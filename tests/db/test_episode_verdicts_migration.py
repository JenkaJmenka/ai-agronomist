"""Migration 038: episode_verdicts (SQLite chain, ADR-040 section 2.3)."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from src.db.models import Base
from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "episode_verdicts"
_INDEX = "ix_episode_verdicts_tenant_gh"
_COLUMNS = {
    "episode_id",
    "tenant_id",
    "greenhouse_id",
    "verdict",
    "operator_id",
    "operator_confidence",
    "pattern_type_observed",
    "actual_root_cause",
    "created_at",
    "updated_at",
}


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm038.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def test_upgrade_creates_table_and_downgrade_drops_it(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "037")
    eng = sa.create_engine(url)
    try:
        assert _TABLE not in sa.inspect(eng).get_table_names()
        command.upgrade(config, "head")
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert set(cols) == _COLUMNS
        nullable = {name for name, c in cols.items() if c["nullable"]}
        assert nullable == {"pattern_type_observed", "actual_root_cause"}
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == ["episode_id"]
        indexes = {ix["name"]: ix["column_names"] for ix in insp.get_indexes(_TABLE)}
        assert indexes.get(_INDEX) == ["tenant_id", "greenhouse_id"]
        fks = insp.get_foreign_keys(_TABLE)
        assert [(fk["referred_table"], fk["constrained_columns"]) for fk in fks] == [
            ("anomaly_episodes", ["episode_id"])
        ]

        # Version-agnostic: walk down to 038 (a no-op while it is head), then one revision.
        command.downgrade(config, "038")
        command.downgrade(config, "-1")
        tables = set(sa.inspect(eng).get_table_names())
        assert _TABLE not in tables
        assert "llm_daily_usage" in tables  # only 038 was undone
        assert stamped_revision(eng) == "037"
    finally:
        eng.dispose()
    command.upgrade(config, "head")
    eng = sa.create_engine(url)
    try:
        assert _TABLE in sa.inspect(eng).get_table_names()
    finally:
        eng.dispose()


def _seed_episode(conn, episode_id: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO anomaly_episodes (id, tenant_id, greenhouse_id, channel, detector, "
            "fault_type, onset_ts, end_ts, detected_ts, severity, is_ongoing, path) VALUES "
            "(:id, 't', 'g', :id, 'statistical', 'unknown', "
            "'2026-12-01 09:00:00', '2026-12-01 09:15:00', '2026-12-01 09:15:00', "
            "'warning', 0, 'upload')"
        ),
        {"id": episode_id},
    )


_INSERT_VERDICT = sa.text(
    f"INSERT INTO {_TABLE} (episode_id, tenant_id, greenhouse_id, verdict, operator_id, "
    "operator_confidence) VALUES (:id, 't', 'g', :verdict, 'op', 0.8)"
)


def test_check_rejects_unknown_verdict(engine) -> None:
    with engine.begin() as conn:
        _seed_episode(conn, "ep-1")
        _seed_episode(conn, "ep-2")
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(_INSERT_VERDICT, {"id": "ep-1", "verdict": "maybe"})
    with engine.begin() as conn:
        conn.execute(_INSERT_VERDICT, {"id": "ep-2", "verdict": "false_positive"})
    with engine.connect() as conn:
        rows = conn.execute(
            sa.text(f"SELECT episode_id, verdict, created_at, updated_at FROM {_TABLE}")
        ).all()
    assert [(r[0], r[1]) for r in rows] == [("ep-2", "false_positive")]
    assert rows[0][2] is not None and rows[0][3] is not None  # server_default now


def _flatten(ops):
    for op in ops:
        if isinstance(op, list):
            yield from _flatten(op)
        else:
            yield op


def test_orm_matches_migration(engine) -> None:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        diff = compare_metadata(ctx, Base.metadata)
    ours = [
        repr(op)
        for op in _flatten(diff)
        if re.search(_TABLE, repr(op))
        or any(
            re.search(_TABLE, str(part))
            for part in (getattr(op, "table_name", ""), getattr(op, "index_name", ""))
        )
    ]
    assert ours == []
    # Guard against a vacuous pass: the ORM really declares the table.
    assert _TABLE in Base.metadata.tables
