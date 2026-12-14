"""Partial index for pending mapping runs and the reaper's literal filter (ADR-060 D2, D3).

Runs on SQLite (throwaway files); the PostgreSQL form is checked by compiling
the ORM index against the postgresql dialect. Revisions are named explicitly
("040", "041"), never "head", so a later migration does not break this file.
"""
from __future__ import annotations

import io
import re
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import pytest_asyncio
import sqlalchemy as sa
from alembic import command
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy.schema import CreateIndex

# Imported at collection, while tests/conftest.py's SQLite DATABASE_URL is set, so
# alembic/env.py's import of src.db.session cannot build a PostgreSQL engine later.
import src.db.session as db_session
from src.api.services.llm.pending_reaper import reap_stale_mapping_runs
from src.db.models import Base, ChannelMappingRun
from tests.api._alembic_chain import alembic_config, stamped_revision

_RUNS = "channel_mapping_runs"
_INDEX = "ix_channel_mapping_runs_pending_tenant_created"
_OLD_INDEX = "ix_channel_mapping_runs_tenant_gh_created"
_WHERE = "WHERE status = 'pending'"
_MAX_AGE = 600


def _index_sql(eng: sa.Engine, name: str) -> str | None:
    """The CREATE INDEX text SQLite stored for ``name``, whitespace-normalised."""
    with eng.connect() as conn:
        sql = conn.execute(
            sa.text("SELECT sql FROM sqlite_master WHERE type = 'index' AND name = :n"),
            {"n": name},
        ).scalar()
    return None if sql is None else " ".join(sql.split())


def _index_columns(eng: sa.Engine, table: str) -> dict[str, list[str]]:
    return {ix["name"]: ix["column_names"] for ix in sa.inspect(eng).get_indexes(table)}


def _orm_index() -> sa.Index:
    matches = [ix for ix in Base.metadata.tables[_RUNS].indexes if ix.name == _INDEX]
    assert len(matches) == 1
    return matches[0]


def test_upgrade_creates_partial_index_and_downgrade_drops_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    url = f"sqlite:///{tmp_path / 'm041.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "040")
    eng = sa.create_engine(url)
    try:
        assert _index_sql(eng, _INDEX) is None
        assert _INDEX not in _index_columns(eng, _RUNS)

        command.upgrade(config, "041")
        assert _index_columns(eng, _RUNS).get(_INDEX) == ["tenant_id", "created_at"]
        sql = _index_sql(eng, _INDEX)
        assert sql is not None
        assert sql.endswith(_WHERE), sql
        assert stamped_revision(eng) == "041"

        command.downgrade(config, "040")
        assert _index_sql(eng, _INDEX) is None
        assert _INDEX not in _index_columns(eng, _RUNS)
        assert _RUNS in sa.inspect(eng).get_table_names()
        assert _index_columns(eng, _RUNS).get(_OLD_INDEX) == [
            "tenant_id",
            "greenhouse_id",
            "created_at",
        ]
        assert stamped_revision(eng) == "040"

        command.upgrade(config, "041")
        assert _index_columns(eng, _RUNS).get(_INDEX) == ["tenant_id", "created_at"]
        again = _index_sql(eng, _INDEX)
        assert again is not None and again.endswith(_WHERE), again
    finally:
        eng.dispose()


def test_orm_index_matches_migration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    orm_index = _orm_index()
    assert [c.name for c in orm_index.columns] == ["tenant_id", "created_at"]

    migrated_url = f"sqlite:///{tmp_path / 'migrated.db'}"
    command.upgrade(alembic_config(migrated_url, monkeypatch), "041")
    created_url = f"sqlite:///{tmp_path / 'created.db'}"
    migrated = sa.create_engine(migrated_url)
    created = sa.create_engine(created_url)
    try:
        Base.metadata.create_all(created)
        migrated_sql = _index_sql(migrated, _INDEX)
        created_sql = _index_sql(created, _INDEX)
        assert migrated_sql is not None and created_sql is not None
        assert migrated_sql.endswith(_WHERE), migrated_sql
        assert created_sql.endswith(_WHERE), created_sql
        migrated_cols = _index_columns(migrated, _RUNS).get(_INDEX)
        created_cols = _index_columns(created, _RUNS).get(_INDEX)
        assert migrated_cols == ["tenant_id", "created_at"]
        assert created_cols == migrated_cols
    finally:
        migrated.dispose()
        created.dispose()


def test_orm_index_is_partial_on_postgresql() -> None:
    ddl = str(CreateIndex(_orm_index()).compile(dialect=postgresql.dialect()))
    assert _WHERE in " ".join(ddl.split()), ddl


def test_migration_041_offline_postgresql_ddl_is_partial(monkeypatch: pytest.MonkeyPatch) -> None:
    """Migration 041's own PostgreSQL DDL is the partial index (review N2).

    Guards the migration, not the ORM: every other test here runs the migration
    on SQLite (sqlite_where) or compiles the ORM index, so dropping
    postgresql_where from op.create_index would leave them green while
    production got a full index. Offline mode renders the SQL without a
    connection.
    """
    url = "postgresql://localhost/offline_ddl"
    config = alembic_config(url, monkeypatch)
    buffer = io.StringIO()
    config.output_buffer = buffer

    command.upgrade(config, "040:041", sql=True)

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
    statement = creates[0]
    assert statement.startswith(
        f"CREATE INDEX {_INDEX} ON {_RUNS} (tenant_id, created_at)"
    ), statement
    assert statement.endswith(_WHERE), statement


@pytest_asyncio.fixture
async def reaper_engine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[tuple[AsyncEngine, async_sessionmaker[AsyncSession]]]:
    monkeypatch.setenv("LLM_PENDING_MAX_AGE_SECONDS", str(_MAX_AGE))
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'reap_literal.db'}", poolclass=NullPool
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    with patch("src.db.session.AsyncSessionLocal", factory):
        yield engine, factory
    await engine.dispose()


async def test_reaper_statements_inline_the_pending_literal(
    reaper_engine: tuple[AsyncEngine, async_sessionmaker[AsyncSession]],
) -> None:
    engine, factory = reaper_engine
    async with factory() as s:
        s.add(
            ChannelMappingRun(
                id="stale",
                tenant_id="tenant_a",
                greenhouse_id="gh_1",
                status="pending",
                requested_by="op-1",
                channel_keys=["hum_probe"],
                created_at=datetime.now(timezone.utc) - timedelta(seconds=_MAX_AGE * 2),
            )
        )
        await s.commit()

    captured: list[str] = []

    def _capture(
        conn: Any, cursor: Any, statement: str, parameters: Any, context: Any, executemany: bool
    ) -> None:
        captured.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _capture)
    try:
        assert await reap_stale_mapping_runs() == 1
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _capture)

    runs_sql = [sql for sql in captured if _RUNS in sql]
    assert any(sql.lstrip().upper().startswith("SELECT") for sql in runs_sql), runs_sql
    assert any(sql.lstrip().upper().startswith("UPDATE") for sql in runs_sql), runs_sql
    pending = re.compile(r"status\s*=\s*'pending'")
    for sql in runs_sql:
        assert pending.search(sql), sql

    async with factory() as s:
        run = (
            await s.execute(select(ChannelMappingRun).where(ChannelMappingRun.id == "stale"))
        ).scalar_one()
    assert (run.status, run.error) == ("failed", "stale_pending")
