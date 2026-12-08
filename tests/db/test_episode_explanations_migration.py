"""Migration 035: episode_explanations (SQLite chain, ADR-018 section 7.1)."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from alembic import command

from tests.api._alembic_chain import alembic_config

_EPISODE = (
    "INSERT INTO anomaly_episodes (id, tenant_id, greenhouse_id, channel, detector,"
    " fault_type, onset_ts, end_ts, detected_ts, severity, is_ongoing)"
    " VALUES ('ep1', 't', 'g', 'temperature', 'statistical', 'unknown',"
    " '2026-01-01 00:00:00', '2026-01-01 01:00:00', '2026-01-01 01:00:00',"
    " 'warning', 0)"
)
_EXPLANATION = (
    "INSERT INTO episode_explanations (episode_id, tenant_id, greenhouse_id, status, confidence)"
    " VALUES ('ep1', 't', 'g', :status, :confidence)"
)


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm035.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    with eng.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    try:
        yield eng
    finally:
        eng.dispose()


def _insert(eng, status, confidence=None):
    with eng.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.execute(sa.text(_EXPLANATION), {"status": status, "confidence": confidence})


def _seed_episode(eng):
    with eng.begin() as conn:
        conn.execute(sa.text(_EPISODE))


def test_upgrade_creates_table_and_index(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "034")
    eng = sa.create_engine(url)
    try:
        assert "episode_explanations" not in sa.inspect(eng).get_table_names()
        command.upgrade(config, "035")
        insp = sa.inspect(eng)
        cols = {c["name"]: c for c in insp.get_columns("episode_explanations")}
        assert {"episode_id", "status", "result", "raw_output", "evidence_hash", "updated_at"} <= set(cols)
        assert cols["evidence_hash"]["type"].length == 64
        index_cols = [i["column_names"] for i in insp.get_indexes("episode_explanations")]
        assert ["tenant_id", "greenhouse_id", "updated_at"] in index_cols
    finally:
        eng.dispose()


def test_downgrade_drops_table(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'down.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "035")
    command.downgrade(config, "034")
    eng = sa.create_engine(url)
    try:
        assert "episode_explanations" not in sa.inspect(eng).get_table_names()
    finally:
        eng.dispose()
    command.upgrade(config, "head")


def test_cascade_delete(engine) -> None:
    _seed_episode(engine)
    _insert(engine, "explained", "high")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        assert conn.execute(sa.text("SELECT count(*) FROM episode_explanations")).scalar() == 1
        conn.execute(sa.text("DELETE FROM anomaly_episodes WHERE id = 'ep1'"))
        assert conn.execute(sa.text("SELECT count(*) FROM episode_explanations")).scalar() == 0


def test_status_check_rejects_unknown_value(engine) -> None:
    _seed_episode(engine)
    with pytest.raises(sa.exc.IntegrityError):
        _insert(engine, "bogus")
    _insert(engine, "pending")


def test_confidence_check_rejects_unknown_value(engine) -> None:
    _seed_episode(engine)
    with pytest.raises(sa.exc.IntegrityError):
        _insert(engine, "explained", "certain")
