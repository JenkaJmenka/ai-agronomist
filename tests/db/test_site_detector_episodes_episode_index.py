"""Index on site_detector_episodes for the linked-episode lookup (ADR-085 section 11, review P1).

Runs on SQLite (throwaway files); the PostgreSQL form is checked by rendering
migration 046 offline. Revisions are named explicitly ("045", "046"), never
"head", so a later migration does not break this file.
"""
from __future__ import annotations

import io
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic import command

# Imported at collection, while tests/conftest.py's SQLite DATABASE_URL is set, so
# alembic/env.py's import of src.db.session cannot build a PostgreSQL engine later.
import src.db.session as db_session
from src.db.models import Base, SiteDetectorEpisode
from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "site_detector_episodes"
_INDEX = "ix_site_detector_episodes_tenant_gh_episode"
_COLUMNS = ["tenant_id", "greenhouse_id", "anomaly_episode_id"]
_ONSET_INDEX = "ix_site_detector_episodes_tenant_gh_onset"


def _index_columns(eng: sa.Engine, table: str) -> dict[str, list[str]]:
    return {ix["name"]: ix["column_names"] for ix in sa.inspect(eng).get_indexes(table)}


def _orm_index() -> sa.Index:
    matches = [ix for ix in SiteDetectorEpisode.__table__.indexes if ix.name == _INDEX]
    assert len(matches) == 1, [ix.name for ix in SiteDetectorEpisode.__table__.indexes]
    return matches[0]


def test_upgrade_creates_index_and_downgrade_drops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'm046.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "045")
    eng = sa.create_engine(url)
    try:
        assert _INDEX not in _index_columns(eng, _TABLE)
        assert stamped_revision(eng) == "045"

        command.upgrade(config, "046")
        assert _index_columns(eng, _TABLE).get(_INDEX) == _COLUMNS
        assert stamped_revision(eng) == "046"

        command.downgrade(config, "045")
        assert _TABLE in sa.inspect(eng).get_table_names()
        indexes = _index_columns(eng, _TABLE)
        assert _INDEX not in indexes
        assert indexes.get(_ONSET_INDEX) == ["tenant_id", "greenhouse_id", "onset_ts"]
        assert stamped_revision(eng) == "045"
    finally:
        eng.dispose()


def test_orm_index_matches_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    orm_index = _orm_index()
    assert [c.name for c in orm_index.columns] == _COLUMNS
    assert orm_index.unique is False

    migrated_url = f"sqlite:///{tmp_path / 'migrated.db'}"
    command.upgrade(alembic_config(migrated_url, monkeypatch), "046")
    created_url = f"sqlite:///{tmp_path / 'created.db'}"
    migrated = sa.create_engine(migrated_url)
    created = sa.create_engine(created_url)
    try:
        Base.metadata.create_all(created)
        migrated_cols = _index_columns(migrated, _TABLE).get(_INDEX)
        created_cols = _index_columns(created, _TABLE).get(_INDEX)
        assert migrated_cols == _COLUMNS
        assert created_cols == migrated_cols
    finally:
        migrated.dispose()
        created.dispose()


def test_migration_046_offline_postgresql_ddl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Migration 046's own PostgreSQL DDL is one plain CREATE INDEX on the three columns."""
    url = "postgresql://localhost/offline_ddl"
    config = alembic_config(url, monkeypatch)
    buffer = io.StringIO()
    config.output_buffer = buffer

    command.upgrade(config, "045:046", sql=True)

    assert db_session.engine.dialect.name == "sqlite"
    script = buffer.getvalue()
    # Alembic prefixes each step with a "-- Running upgrade ..." comment line; drop
    # comment lines so a statement starts at its own SQL.
    statements = [
        " ".join(
            " ".join(ln for ln in s.splitlines() if not ln.lstrip().startswith("--")).split()
        )
        for s in script.split(";")
    ]
    creates = [s for s in statements if "CREATE INDEX" in s and _INDEX in s]
    assert len(creates) == 1, script
    assert creates[0].startswith(
        f"CREATE INDEX {_INDEX} ON {_TABLE} (tenant_id, greenhouse_id, anomaly_episode_id)"
    ), creates[0]


def test_linked_lookup_uses_the_index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    url = f"sqlite:///{tmp_path / 'plan.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "046")
    eng = sa.create_engine(url)
    try:
        with eng.connect() as conn:
            plan = conn.execute(
                sa.text(
                    "EXPLAIN QUERY PLAN SELECT id FROM site_detector_episodes"
                    " WHERE tenant_id = :t AND greenhouse_id = :g AND anomaly_episode_id = :e"
                ),
                {"t": "tenant_a", "g": "gh_1", "e": "ep-1"},
            ).fetchall()
    finally:
        eng.dispose()
    details = " | ".join(str(row[-1]) for row in plan)
    assert _INDEX in details, details
