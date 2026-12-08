"""Migration 033: anomaly_episodes path/channels/detectors/peak_score (SQLite chain)."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import command

from tests.api._alembic_chain import alembic_config

_NEW = {"path", "channels", "detectors", "peak_score"}

_INSERT = (
    "INSERT INTO anomaly_episodes (id, tenant_id, greenhouse_id, channel, detector,"
    " fault_type, onset_ts, end_ts, detected_ts, severity, is_ongoing)"
    " VALUES (:id, 't', 'g', 'temperature', :det, :ft, '2026-01-01 00:00:00',"
    " '2026-01-01 01:00:00', '2026-01-01 01:00:00', 'warning', 0)"
)


def _cols(url: str) -> set[str]:
    eng = sa.create_engine(url)
    try:
        return {c["name"] for c in sa.inspect(eng).get_columns("anomaly_episodes")}
    finally:
        eng.dispose()


def test_upgrade_adds_columns_and_backfills_drift_watch(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm033.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "032")
    assert not (_NEW & _cols(url))

    eng = sa.create_engine(url)
    with eng.begin() as conn:
        conn.execute(sa.text(_INSERT), {"id": "dw", "det": "drift_watch", "ft": "calibration_drift"})
        conn.execute(sa.text(_INSERT), {"id": "sf", "det": "stuck_fault", "ft": "stuck_fault"})

    command.upgrade(config, "033")
    assert _NEW <= _cols(url)
    with eng.begin() as conn:
        paths = dict(conn.execute(sa.text("SELECT id, path FROM anomaly_episodes")).all())
        nulls = conn.execute(
            sa.text("SELECT channels, detectors, peak_score FROM anomaly_episodes")
        ).all()
    eng.dispose()
    assert paths == {"dw": "drift_watch", "sf": "upload"}
    assert all(row == (None, None, None) for row in nulls)


def test_downgrade_removes_columns(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm033d.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "033")
    assert _NEW <= _cols(url)
    command.downgrade(config, "032")
    assert not (_NEW & _cols(url))
    command.upgrade(config, "head")
