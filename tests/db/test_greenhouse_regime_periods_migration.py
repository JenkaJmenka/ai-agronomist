"""Migration greenhouse_regime_periods and the GreenhouseRegimePeriod model (SQLite chain).

ADR-102 D1, D12: one additive table with a kind check, a date check and a
scope index; the migration writes no row.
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

_TABLE = "greenhouse_regime_periods"
_INDEX = "ix_greenhouse_regime_periods_scope"
_COLUMNS = {
    "id",
    "tenant_id",
    "greenhouse_id",
    "kind",
    "start_date",
    "end_date",
    "created_at",
    "updated_at",
}


def _revision(config) -> tuple[str, str]:
    found = [
        rev
        for rev in ScriptDirectory.from_config(config).walk_revisions()
        if rev.path.endswith("_greenhouse_regime_periods.py")
    ]
    assert len(found) == 1
    return found[0].revision, found[0].down_revision


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'regime.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def _insert(conn, *, id_: str, kind: str, start: str, end: str | None) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO greenhouse_regime_periods "
            "(id, tenant_id, greenhouse_id, kind, start_date, end_date) "
            "VALUES (:id, 'tenant_mig', 'gh_mig', :kind, :start, :end)"
        ),
        {"id": id_, "kind": kind, "start": start, "end": end},
    )


def test_upgrade_creates_the_table_with_its_checks_and_index(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    revision, down_revision = _revision(config)
    assert down_revision == "047"
    command.upgrade(config, down_revision)
    eng = sa.create_engine(url)
    try:
        assert _TABLE not in sa.inspect(eng).get_table_names()
        command.upgrade(config, revision)
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert set(cols) == _COLUMNS
        assert {name for name, c in cols.items() if c["nullable"]} == {"end_date"}
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == ["id"]
        checks = {c["name"]: c["sqltext"] for c in insp.get_check_constraints(_TABLE)}
        assert set(checks) == {
            "ck_greenhouse_regime_periods_kind",
            "ck_greenhouse_regime_periods_dates",
        }
        assert "'empty'" in checks["ck_greenhouse_regime_periods_kind"]
        assert "'no_crop'" in checks["ck_greenhouse_regime_periods_kind"]
        assert "end_date >= start_date" in checks["ck_greenhouse_regime_periods_dates"]
        indexes = {i["name"]: i["column_names"] for i in insp.get_indexes(_TABLE)}
        assert indexes[_INDEX] == ["tenant_id", "greenhouse_id", "start_date"]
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
    finally:
        eng.dispose()


def test_the_table_is_empty_after_upgrade(engine) -> None:
    with engine.connect() as conn:
        count = conn.execute(sa.text(f"SELECT COUNT(*) FROM {_TABLE}")).scalar_one()
    assert count == 0


def test_the_kind_check_refuses_another_value(engine) -> None:
    with engine.begin() as conn:
        _insert(conn, id_="p-ok", kind="no_crop", start="2026-03-01", end=None)
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            _insert(conn, id_="p-bad", kind="fallow", start="2026-05-01", end=None)
    with engine.connect() as conn:
        kinds = conn.execute(sa.text(f"SELECT kind FROM {_TABLE}")).scalars().all()
    assert kinds == ["no_crop"]


def test_the_date_check_refuses_an_end_before_the_start(engine) -> None:
    with engine.begin() as conn:
        # One day: end equal to start is allowed.
        _insert(conn, id_="p-day", kind="empty", start="2026-04-10", end="2026-04-10")
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            _insert(conn, id_="p-bad", kind="empty", start="2026-04-10", end="2026-04-09")
    with engine.connect() as conn:
        ids = conn.execute(sa.text(f"SELECT id FROM {_TABLE}")).scalars().all()
    assert ids == ["p-day"]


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
