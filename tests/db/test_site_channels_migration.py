"""Migration 036: site_channels and site_channel_events (SQLite chain, ADR-026 section 1)."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from src.db.models import (
    SITE_CHANNEL_EVENT_TRIGGERS,
    SITE_CHANNEL_STATUSES,
    Base,
)
from tests.api._alembic_chain import REPO_ROOT, alembic_config

_CHANNEL = (
    "INSERT INTO site_channels (tenant_id, greenhouse_id, channel_key, status, declared_by)"
    " VALUES ('t', 'g', 'temp_1', :status, :declared_by)"
)
_EVENT = (
    "INSERT INTO site_channel_events (tenant_id, greenhouse_id, channel_key, new_status, trigger)"
    " VALUES ('t', 'g', 'temp_1', 'measured', :trigger)"
)
_MIGRATION = REPO_ROOT / "alembic" / "versions" / "036_site_channels.py"


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm036.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def _add_channel(eng, status="measured", declared_by="adapter"):
    with eng.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.execute(sa.text(_CHANNEL), {"status": status, "declared_by": declared_by})


def _add_event(eng, trigger="upload"):
    with eng.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.execute(sa.text(_EVENT), {"trigger": trigger})


def test_upgrade_creates_both_tables_and_downgrade_drops_them(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "035")
    eng = sa.create_engine(url)
    try:
        assert "site_channels" not in sa.inspect(eng).get_table_names()
        command.upgrade(config, "036")
        insp = sa.inspect(eng)
        tables = set(insp.get_table_names())
        assert {"site_channels", "site_channel_events"} <= tables
        assert insp.get_pk_constraint("site_channels")["constrained_columns"] == [
            "tenant_id",
            "greenhouse_id",
            "channel_key",
        ]
        index_cols = [i["column_names"] for i in insp.get_indexes("site_channel_events")]
        assert ["tenant_id", "greenhouse_id", "occurred_at"] in index_cols
        fks = insp.get_foreign_keys("site_channel_events")
        assert fks[0]["referred_table"] == "site_channels"
        assert fks[0]["constrained_columns"] == ["tenant_id", "greenhouse_id", "channel_key"]

        command.downgrade(config, "035")
        tables = set(sa.inspect(eng).get_table_names())
        assert "site_channels" not in tables
        assert "site_channel_events" not in tables
    finally:
        eng.dispose()
    command.upgrade(config, "head")


def test_status_check_rejects_unknown_value(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        _add_channel(engine, status="bogus")
    _add_channel(engine, status="calibrating")


def test_declared_by_check_rejects_unknown_value(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        _add_channel(engine, declared_by="robot")
    _add_channel(engine, declared_by="operator")


def test_event_trigger_check_rejects_unknown_value(engine) -> None:
    _add_channel(engine)
    with pytest.raises(sa.exc.IntegrityError):
        _add_event(engine, trigger="bogus")
    _add_event(engine, trigger="daily")


def test_events_cascade_with_channel(engine) -> None:
    _add_channel(engine)
    _add_event(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        assert conn.execute(sa.text("SELECT count(*) FROM site_channel_events")).scalar() == 1
        conn.execute(sa.text("DELETE FROM site_channels WHERE channel_key = 'temp_1'"))
        assert conn.execute(sa.text("SELECT count(*) FROM site_channel_events")).scalar() == 0


def _check_literals(source: str, name: str) -> tuple[str, ...]:
    match = re.search(r'"((?:[^"]|"\s*")*?)",\s*name="' + name + '"', source, re.S)
    assert match, f"constraint {name} not found in migration"
    expr = match.group(1)
    return tuple(re.findall(r"'([^']*)'", expr))


def test_status_vocabulary_matches_model() -> None:
    source = _MIGRATION.read_text()
    assert _check_literals(source, "ck_site_channels_status") == SITE_CHANNEL_STATUSES
    assert _check_literals(source, "ck_site_channel_events_trigger") == SITE_CHANNEL_EVENT_TRIGGERS
    assert _check_literals(source, "ck_site_channels_declared_by") == ("adapter", "operator")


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
        if re.search(r"site_channels|site_channel_events", repr(op))
        or any(
            re.search(r"site_channel", str(part))
            for part in (getattr(op, "table_name", ""), getattr(op, "index_name", ""))
        )
    ]
    assert ours == []
    # Guard against a vacuous pass: the ORM really declares both tables.
    assert {"site_channels", "site_channel_events"} <= set(Base.metadata.tables)
