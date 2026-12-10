"""Migration 039: site_detectors, site_detector_events, site_detector_episodes (SQLite chain, ADR-030 section 5)."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from src.db.models import (
    SITE_DETECTOR_EPISODE_MODES,
    SITE_DETECTOR_EPISODE_TRIGGERS,
    SITE_DETECTOR_STATES,
    Base,
)
from src.models.site_detection.contracts import STATES
from tests.api._alembic_chain import REPO_ROOT, alembic_config

_TABLES = {"site_detectors", "site_detector_events", "site_detector_episodes"}
_KEY = ["tenant_id", "greenhouse_id", "detector_id", "binding_key"]
_MIGRATION = REPO_ROOT / "alembic" / "versions" / "039_site_detectors.py"

_DETECTOR = (
    "INSERT INTO site_detectors (tenant_id, greenhouse_id, detector_id, binding_key, state)"
    " VALUES ('t', 'g', 'd', 'b', :state)"
)
_EVENT = (
    "INSERT INTO site_detector_events (tenant_id, greenhouse_id, detector_id, binding_key, new_state)"
    " VALUES ('t', 'g', 'd', 'b', 'shadow')"
)
_EPISODE = (
    "INSERT INTO site_detector_episodes (id, tenant_id, greenhouse_id, detector_id, binding_key,"
    " mode, onset_ts, trigger)"
    " VALUES (:id, 't', 'g', 'd', 'b', :mode, :onset, :trigger)"
)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm038.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def _exec(eng, sql: str, **params) -> None:
    with eng.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.execute(sa.text(sql), params)


def _count(eng, table: str) -> int:
    with eng.connect() as conn:
        return conn.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one()


def _episode(eng, id_="e1", mode="shadow", onset="2026-03-01 00:00:00", trigger="upload") -> None:
    _exec(eng, _EPISODE, id=id_, mode=mode, onset=onset, trigger=trigger)


def test_upgrade_creates_three_tables(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "038")
    eng = sa.create_engine(url)
    try:
        assert not _TABLES & set(sa.inspect(eng).get_table_names())
        command.upgrade(config, "039")
        insp = sa.inspect(eng)
        assert _TABLES <= set(insp.get_table_names())
        assert insp.get_pk_constraint("site_detectors")["constrained_columns"] == _KEY
        fks = insp.get_foreign_keys("site_detector_events")
        assert len(fks) == 1
        assert fks[0]["referred_table"] == "site_detectors"
        assert fks[0]["constrained_columns"] == _KEY
        assert fks[0]["options"].get("ondelete") == "CASCADE"
        assert ["tenant_id", "greenhouse_id", "occurred_at"] in [
            i["column_names"] for i in insp.get_indexes("site_detector_events")
        ]
        assert ["tenant_id", "greenhouse_id", "onset_ts"] in [
            i["column_names"] for i in insp.get_indexes("site_detector_episodes")
        ]
        assert [*_KEY, "onset_ts"] in [
            u["column_names"] for u in insp.get_unique_constraints("site_detector_episodes")
        ]
        # No binary column anywhere (ADR-030 section 5).
        for table in _TABLES:
            for col in insp.get_columns(table):
                assert not isinstance(col["type"], sa.LargeBinary), (table, col["name"])
    finally:
        eng.dispose()


def test_state_check_rejects_unknown_value(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        _exec(engine, _DETECTOR, state="bogus")
    for i, state in enumerate(STATES):
        _exec(engine, _DETECTOR.replace("'b'", f"'b{i}'"), state=state)
    assert _count(engine, "site_detectors") == len(STATES)


def test_mode_check_rejects_unknown_value(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        _episode(engine, mode="silent")
    with pytest.raises(sa.exc.IntegrityError):
        _episode(engine, trigger="manual")
    _episode(engine, id_="e1", mode="shadow", onset="2026-03-01 00:00:00")
    _episode(engine, id_="e2", mode="alert", onset="2026-03-02 00:00:00", trigger="timer")
    assert _count(engine, "site_detector_episodes") == 2


def test_episode_unique_key(engine) -> None:
    _episode(engine, id_="e1")
    with pytest.raises(sa.exc.IntegrityError) as exc:
        _episode(engine, id_="e2")
    assert "UNIQUE" in str(exc.value).upper()
    _episode(engine, id_="e3", onset="2026-03-01 00:05:00")
    assert _count(engine, "site_detector_episodes") == 2


def test_event_cascade_on_detector_delete(engine) -> None:
    _exec(engine, _DETECTOR, state="calibrating")
    _exec(engine, _EVENT)
    assert _count(engine, "site_detector_events") == 1
    _exec(engine, "DELETE FROM site_detectors WHERE detector_id = 'd'")
    assert _count(engine, "site_detector_events") == 0


def test_downgrade_drops_tables(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'down.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "039")
    eng = sa.create_engine(url)
    try:
        assert _TABLES <= set(sa.inspect(eng).get_table_names())
        command.downgrade(config, "038")
        tables = set(sa.inspect(eng).get_table_names())
        assert not _TABLES & tables
        assert "site_channels" in tables  # 036 untouched
    finally:
        eng.dispose()
    command.upgrade(config, "head")


def _check_literals(source: str, name: str) -> tuple[str, ...]:
    match = re.search(r'"((?:[^"]|"\s*")*?)",\s*name="' + name + '"', source, re.S)
    assert match, f"constraint {name} not found in migration"
    return tuple(re.findall(r"'([^']*)'", match.group(1)))


def test_vocabulary_matches_model_and_contract() -> None:
    source = _MIGRATION.read_text()
    assert SITE_DETECTOR_STATES == STATES
    assert _check_literals(source, "ck_site_detectors_state") == STATES
    assert _check_literals(source, "ck_site_detector_episodes_mode") == SITE_DETECTOR_EPISODE_MODES
    assert (
        _check_literals(source, "ck_site_detector_episodes_trigger")
        == SITE_DETECTOR_EPISODE_TRIGGERS
    )


def _flatten(ops):
    for op in ops:
        if isinstance(op, list):
            yield from _flatten(op)
        else:
            yield op


def test_orm_matches_migration(engine) -> None:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    ours = [repr(op) for op in _flatten(diff) if "site_detector" in repr(op)]
    assert ours == []
    assert _TABLES <= set(Base.metadata.tables)
