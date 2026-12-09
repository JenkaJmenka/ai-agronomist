"""Migration 037: llm_daily_usage (SQLite chain, ADR-031 section 4)."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from src.db.models import Base
from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "llm_daily_usage"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm037.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def test_upgrade_to_head_creates_table_and_downgrade_drops_it(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "036")
    eng = sa.create_engine(url)
    try:
        assert _TABLE not in sa.inspect(eng).get_table_names()
        command.upgrade(config, "head")
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == ["tenant_id", "day"]
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert set(cols) == {"tenant_id", "day", "calls"}
        assert not any(c["nullable"] for c in cols.values())

        # Version-agnostic: walk down to 037 (a no-op while it is head), then one revision.
        command.downgrade(config, "037")
        command.downgrade(config, "-1")
        tables = set(sa.inspect(eng).get_table_names())
        assert _TABLE not in tables
        assert "site_channels" in tables  # only 037 was undone
        assert stamped_revision(eng) == "036"
    finally:
        eng.dispose()
    command.upgrade(config, "head")


def test_primary_key_rejects_second_row_for_same_day(engine) -> None:
    insert = sa.text(f"INSERT INTO {_TABLE} (tenant_id, day) VALUES (:t, '2026-12-01')")
    with engine.begin() as conn:
        conn.execute(insert, {"t": "a"})
        conn.execute(insert, {"t": "b"})
        assert conn.execute(sa.text(f"SELECT calls FROM {_TABLE} WHERE tenant_id='a'")).scalar() == 0
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(insert, {"t": "a"})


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
