"""Migration 034: repair path='drift_watch' on drift-watch rows (SQLite chain)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import command

from tests.api._alembic_chain import alembic_config

_INSERT = (
    "INSERT INTO anomaly_episodes (id, tenant_id, greenhouse_id, channel, detector,"
    " fault_type, onset_ts, end_ts, detected_ts, severity, is_ongoing, path)"
    " VALUES (:id, 't', 'g', :id, :det, :ft, '2026-01-01 00:00:00',"
    " '2026-01-01 01:00:00', '2026-01-01 01:00:00', 'warning', 0, :path)"
)

_ROWS = [
    {"id": "dw_up", "det": "drift_watch", "ft": "calibration_drift", "path": "upload"},
    {"id": "dw_ok", "det": "drift_watch", "ft": "calibration_drift", "path": "drift_watch"},
    {"id": "sf", "det": "stuck_fault", "ft": "stuck_fault", "path": "upload"},
    {"id": "st", "det": "statistical", "ft": "outlier", "path": "upload"},
]


def _seed_at_033(url, monkeypatch):
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "033")
    eng = sa.create_engine(url)
    try:
        with eng.begin() as conn:
            for row in _ROWS:
                conn.execute(sa.text(_INSERT), row)
    finally:
        eng.dispose()
    return config


def _paths(url: str) -> dict[str, str]:
    eng = sa.create_engine(url)
    try:
        with eng.begin() as conn:
            return dict(conn.execute(sa.text("SELECT id, path FROM anomaly_episodes")).all())
    finally:
        eng.dispose()


def _cols(url: str) -> set[str]:
    eng = sa.create_engine(url)
    try:
        return {c["name"] for c in sa.inspect(eng).get_columns("anomaly_episodes")}
    finally:
        eng.dispose()


def test_repair_sets_drift_watch_path(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm034.db'}"
    config = _seed_at_033(url, monkeypatch)
    command.upgrade(config, "034")
    assert _paths(url) == {
        "dw_up": "drift_watch", "dw_ok": "drift_watch", "sf": "upload", "st": "upload",
    }


def test_repair_is_idempotent(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm034i.db'}"
    config = _seed_at_033(url, monkeypatch)
    command.upgrade(config, "034")
    first = _paths(url)
    command.downgrade(config, "033")
    command.upgrade(config, "034")
    assert _paths(url) == first
    assert len(first) == len(_ROWS)


def test_downgrade_is_clean(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm034d.db'}"
    config = _seed_at_033(url, monkeypatch)
    command.upgrade(config, "034")
    cols_034, paths_034 = _cols(url), _paths(url)
    command.downgrade(config, "033")
    assert _cols(url) == cols_034
    assert _paths(url) == paths_034
    command.upgrade(config, "head")
