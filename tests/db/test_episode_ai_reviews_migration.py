"""Migration 047: episode_ai_reviews (SQLite chain, ADR-085 section 5.2).

Revisions are named explicitly ("046", "047"), never "head", for the up/down
steps under test.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from alembic import command

from tests.api._alembic_chain import alembic_config, stamped_revision

_EPISODE = (
    "INSERT INTO anomaly_episodes (id, tenant_id, greenhouse_id, channel, detector,"
    " fault_type, onset_ts, end_ts, detected_ts, severity, is_ongoing)"
    " VALUES ('ep1', 't', 'g', 'temperature', 'statistical', 'unknown',"
    " '2026-01-01 00:00:00', '2026-01-01 01:00:00', '2026-01-01 01:00:00',"
    " 'warning', 0)"
)
_REVIEW = (
    "INSERT INTO episode_ai_reviews (episode_id, tenant_id, greenhouse_id, status, verdict, confidence)"
    " VALUES ('ep1', 't', 'g', :status, :verdict, :confidence)"
)


def _insert(eng, status, verdict=None, confidence=None):
    with eng.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.execute(sa.text(_REVIEW), {"status": status, "verdict": verdict, "confidence": confidence})


def _clear(eng):
    with eng.begin() as conn:
        conn.execute(sa.text("DELETE FROM episode_ai_reviews"))


def test_migration_up_and_down(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm047.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "046")
    eng = sa.create_engine(url)
    try:
        assert "episode_ai_reviews" not in sa.inspect(eng).get_table_names()

        command.upgrade(config, "047")
        assert stamped_revision(eng) == "047"
        insp = sa.inspect(eng)
        cols = {c["name"]: c for c in insp.get_columns("episode_ai_reviews")}
        assert set(cols) == {
            "episode_id", "tenant_id", "greenhouse_id", "status", "verdict", "confidence", "reason",
            "evidence_refs", "evidence", "evidence_hash", "raw_output", "unknown_reason", "error",
            "provider", "model", "prompt_version", "input_tokens", "output_tokens", "latency_ms",
            "requested_at", "created_at", "updated_at",
        }
        assert insp.get_pk_constraint("episode_ai_reviews")["constrained_columns"] == ["episode_id"]
        fks = insp.get_foreign_keys("episode_ai_reviews")
        assert [(fk["referred_table"], fk["constrained_columns"], fk["options"].get("ondelete")) for fk in fks] == [
            ("anomaly_episodes", ["episode_id"], "CASCADE")]
        checks = {c["name"] for c in insp.get_check_constraints("episode_ai_reviews")}
        assert {"ck_episode_ai_reviews_status", "ck_episode_ai_reviews_verdict",
                "ck_episode_ai_reviews_confidence"} <= checks
        index_cols = [i["column_names"] for i in insp.get_indexes("episode_ai_reviews")]
        assert ["tenant_id", "greenhouse_id"] in index_cols

        with eng.begin() as conn:
            conn.execute(sa.text(_EPISODE))
        for status in ("pending", "reviewed", "unknown", "failed"):
            _insert(eng, status)
            _clear(eng)
        _insert(eng, "reviewed", "likely_false_alarm", "high")
        _clear(eng)
        with pytest.raises(sa.exc.IntegrityError):
            _insert(eng, "bogus")
        with pytest.raises(sa.exc.IntegrityError):
            _insert(eng, "reviewed", "fault", "low")
        with pytest.raises(sa.exc.IntegrityError):
            _insert(eng, "reviewed", "cannot_tell", "certain")

        # Deleted with its episode.
        _insert(eng, "reviewed", "cannot_tell", "low")
        with eng.begin() as conn:
            conn.exec_driver_sql("PRAGMA foreign_keys=ON")
            conn.execute(sa.text("DELETE FROM anomaly_episodes WHERE id = 'ep1'"))
            assert conn.execute(sa.text("SELECT count(*) FROM episode_ai_reviews")).scalar() == 0

        command.downgrade(config, "046")
        assert stamped_revision(eng) == "046"
        assert "episode_ai_reviews" not in sa.inspect(eng).get_table_names()
    finally:
        eng.dispose()
