"""Migration 045: episode_verdicts allows 'unclear' (SQLite chain, ADR-077 D3)."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.script import ScriptDirectory

from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "episode_verdicts"

_INSERT_VERDICT = sa.text(
    f"INSERT INTO {_TABLE} (episode_id, tenant_id, greenhouse_id, verdict, operator_id, "
    "operator_confidence, actual_root_cause) VALUES (:id, 't', 'g', :verdict, :op, 0.7, :cause)"
)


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


def _seed_verdict(conn, episode_id: str, verdict: str) -> None:
    _seed_episode(conn, episode_id)
    conn.execute(
        _INSERT_VERDICT,
        {"id": episode_id, "verdict": verdict, "op": f"op-{episode_id}", "cause": f"c-{episode_id}"},
    )


def _rows(eng) -> list[tuple]:
    with eng.connect() as conn:
        return [
            tuple(r)
            for r in conn.execute(
                sa.text(
                    f"SELECT episode_id, tenant_id, greenhouse_id, verdict, operator_id, "
                    f"operator_confidence, actual_root_cause, created_at, updated_at "
                    f"FROM {_TABLE} ORDER BY episode_id"
                )
            ).all()
        ]


def test_upgrade_allows_unclear_and_keeps_rows(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm045_up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "044")
    eng = sa.create_engine(url)
    try:
        assert stamped_revision(eng) == "044"
        # At 044 the check still has two values: 'unclear' is rejected.
        with eng.begin() as conn:
            _seed_episode(conn, "ep-u0")
        with pytest.raises(sa.exc.IntegrityError):
            with eng.begin() as conn:
                conn.execute(
                    _INSERT_VERDICT, {"id": "ep-u0", "verdict": "unclear", "op": "o", "cause": None}
                )

        with eng.begin() as conn:
            _seed_verdict(conn, "ep-a", "confirmed_anomaly")
            _seed_verdict(conn, "ep-b", "false_positive")
        before = _rows(eng)
        assert [(r[0], r[3]) for r in before] == [
            ("ep-a", "confirmed_anomaly"),
            ("ep-b", "false_positive"),
        ]

        command.upgrade(config, "045")
        assert stamped_revision(eng) == "045"
        assert _rows(eng) == before

        with eng.begin() as conn:
            conn.execute(
                _INSERT_VERDICT, {"id": "ep-u0", "verdict": "unclear", "op": "o", "cause": None}
            )
        assert [(r[0], r[3]) for r in _rows(eng)] == [
            ("ep-a", "confirmed_anomaly"),
            ("ep-b", "false_positive"),
            ("ep-u0", "unclear"),
        ]

        with eng.begin() as conn:
            _seed_episode(conn, "ep-m")
        with pytest.raises(sa.exc.IntegrityError):
            with eng.begin() as conn:
                conn.execute(
                    _INSERT_VERDICT, {"id": "ep-m", "verdict": "maybe", "op": "o", "cause": None}
                )
        assert "ep-m" not in {r[0] for r in _rows(eng)}
    finally:
        eng.dispose()


def test_downgrade_deletes_unclear_rows_and_restores_the_check(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm045_down.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "045")
    eng = sa.create_engine(url)
    try:
        with eng.begin() as conn:
            _seed_verdict(conn, "ep-a", "confirmed_anomaly")
            _seed_verdict(conn, "ep-b", "false_positive")
            _seed_verdict(conn, "ep-c", "unclear")
        before = _rows(eng)
        assert [r[3] for r in before] == ["confirmed_anomaly", "false_positive", "unclear"]

        command.downgrade(config, "044")
        assert stamped_revision(eng) == "044"
        after = _rows(eng)
        assert [r[0] for r in after] == ["ep-a", "ep-b"]
        assert after == before[:2]
        # The episode itself stays; only its verdict row is gone.
        with eng.connect() as conn:
            assert conn.execute(
                sa.text("SELECT count(*) FROM anomaly_episodes WHERE id = 'ep-c'")
            ).scalar_one() == 1

        with pytest.raises(sa.exc.IntegrityError):
            with eng.begin() as conn:
                conn.execute(
                    _INSERT_VERDICT, {"id": "ep-c", "verdict": "unclear", "op": "o", "cause": None}
                )
        assert [r[0] for r in _rows(eng)] == ["ep-a", "ep-b"]

        # The downgrade of 045 does not step over main's 044 (ADR-084 D3).
        assert "site_detector_mutes" in sa.inspect(eng).get_table_names()

        # 045 -> 044 and back works.
        command.upgrade(config, "045")
        assert stamped_revision(eng) == "045"
        again = _rows(eng)
        assert [r[0] for r in again] == ["ep-a", "ep-b"]
        assert again == before[:2]
        with eng.begin() as conn:
            conn.execute(
                _INSERT_VERDICT, {"id": "ep-c", "verdict": "unclear", "op": "o", "cause": None}
            )
        assert [(r[0], r[3]) for r in _rows(eng)] == [
            ("ep-a", "confirmed_anomaly"),
            ("ep-b", "false_positive"),
            ("ep-c", "unclear"),
        ]
    finally:
        eng.dispose()


def test_unclear_follows_site_detector_mutes(tmp_path, monkeypatch) -> None:
    config = alembic_config(f"sqlite:///{tmp_path / 'm045_chain.db'}", monkeypatch)
    revisions = list(ScriptDirectory.from_config(config).walk_revisions())
    unclear = [r for r in revisions if r.path.endswith("_episode_verdicts_unclear.py")]
    mutes = [r for r in revisions if r.path.endswith("_site_detector_mutes.py")]
    assert len(unclear) == 1
    assert len(mutes) == 1
    assert unclear[0].revision == "045"
    assert unclear[0].down_revision == mutes[0].revision

