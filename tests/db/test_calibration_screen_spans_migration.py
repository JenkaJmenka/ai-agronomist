"""Migration calibration_screen_spans and the CalibrationScreenSpan model (SQLite chain).

ADR-101 section 11.7.9: one additive table with a unique key on
(tenant_id, greenhouse_id, source, channel, onset_ts) and a scope index on
(tenant_id, greenhouse_id, onset_ts); the migration writes no row.
"""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from src.db.models import Base
from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "calibration_screen_spans"
_UNIQUE = "uq_calibration_screen_spans_scope_source_channel_onset"
_INDEX = "ix_calibration_screen_spans_scope_onset"
_COLUMNS = {
    "id",
    "tenant_id",
    "greenhouse_id",
    "source",
    "channel",
    "onset_ts",
    "end_ts",
    "created_at",
}


def _revision(config) -> tuple[str, str]:
    found = [
        rev
        for rev in ScriptDirectory.from_config(config).walk_revisions()
        if rev.path.endswith("_calibration_screen_spans.py")
    ]
    assert len(found) == 1
    return found[0].revision, found[0].down_revision


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'screen.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def _insert(conn, *, id_: str, channel: str, onset: str, end: str) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO calibration_screen_spans "
            "(id, tenant_id, greenhouse_id, source, channel, onset_ts, end_ts) "
            "VALUES (:id, 'tenant_mig', 'gh_mig', 'rolling_z', :channel, :onset, :end)"
        ),
        {"id": id_, "channel": channel, "onset": onset, "end": end},
    )


def test_upgrade_creates_the_table_with_its_unique_key_and_index(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    revision, down_revision = _revision(config)
    assert down_revision == "048"
    command.upgrade(config, down_revision)
    eng = sa.create_engine(url)
    try:
        assert _TABLE not in sa.inspect(eng).get_table_names()
        command.upgrade(config, revision)
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert set(cols) == _COLUMNS
        assert {name for name, c in cols.items() if c["nullable"]} == set()
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == ["id"]
        uniques = {u["name"]: u["column_names"] for u in insp.get_unique_constraints(_TABLE)}
        assert uniques == {
            _UNIQUE: ["tenant_id", "greenhouse_id", "source", "channel", "onset_ts"]
        }
        indexes = {i["name"]: i["column_names"] for i in insp.get_indexes(_TABLE)}
        assert indexes[_INDEX] == ["tenant_id", "greenhouse_id", "onset_ts"]
    finally:
        eng.dispose()


def test_downgrade_drops_it(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'down.db'}"
    config = alembic_config(url, monkeypatch)
    revision, down_revision = _revision(config)
    command.upgrade(config, revision)
    eng = sa.create_engine(url)
    try:
        assert _TABLE in sa.inspect(eng).get_table_names()
        command.downgrade(config, down_revision)
        insp = sa.inspect(eng)
        assert _TABLE not in insp.get_table_names()
        all_indexes = {
            i["name"] for table in insp.get_table_names() for i in insp.get_indexes(table)
        }
        assert _INDEX not in all_indexes
        assert stamped_revision(eng) == down_revision
        # And up again: the downgrade leaves the chain re-appliable.
        command.upgrade(config, revision)
        assert _TABLE in sa.inspect(eng).get_table_names()
    finally:
        eng.dispose()


def test_the_table_is_empty_after_upgrade(engine) -> None:
    with engine.connect() as conn:
        count = conn.execute(sa.text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar_one()
    assert count == 0


def test_the_unique_key_refuses_a_second_row_at_the_same_onset(engine) -> None:
    with engine.begin() as conn:
        _insert(conn, id_="s-1", channel="humidity", onset="2026-03-02 10:00:00", end="2026-03-02 10:20:00")
        # Another channel at the same onset is another key.
        _insert(conn, id_="s-2", channel="measured_hd", onset="2026-03-02 10:00:00", end="2026-03-02 10:05:00")
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            _insert(conn, id_="s-3", channel="humidity", onset="2026-03-02 10:00:00", end="2026-03-02 11:00:00")
    with engine.connect() as conn:
        ids = conn.execute(sa.text(f"SELECT id FROM {_TABLE} ORDER BY id")).scalars().all()
    assert ids == ["s-1", "s-2"]


def _flatten(ops):
    for op in ops:
        if isinstance(op, (list, tuple)) and op and not isinstance(op[0], str):
            yield from _flatten(op)
        else:
            yield op


def test_orm_matches_migration(engine) -> None:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [repr(op) for op in _flatten(diff) if re.search(_TABLE, repr(op))] == []
    table = Base.metadata.tables[_TABLE]
    assert {c.name for c in table.columns} == _COLUMNS
