"""PostgreSQL/pgvector: the kb_chunks migration (ADR-066 sections 5.3 and 6.2).

Opt-in: requires a live PostgreSQL with the pgvector extension.

Local:
  docker compose up -d postgres
  venv/bin/python -m pytest tests/integration/test_pgvector_kb_chunks.py -m postgres -q \\
    --override-ini="addopts="

CI: see .github/workflows/postgres-tests.yml

The migration's own upgrade() runs into a throwaway schema, not the public
one: other postgres tests drop and recreate the public schema from
Base.metadata, so whatever ``alembic upgrade head`` built there may be gone
by the time this file runs. A private schema makes the test independent of
the order and checks the migration's DDL, not the model's.
"""

from __future__ import annotations

import importlib.util
import os
import uuid
from pathlib import Path

import pytest
import pytest_asyncio
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

pytestmark = pytest.mark.postgres

DEFAULT_POSTGRES_URL = (
    "postgresql+asyncpg://postgres:postgres_dev_password@localhost:5432/"
    "greenhouse_monitoring"
)
_TABLE = "kb_chunks"
_VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def _postgres_url() -> str:
    return os.environ.get("POSTGRES_TEST_URL", DEFAULT_POSTGRES_URL)


def _load_migration_module():
    """Import the one *_kb_chunks.py migration by path (alembic/versions is not a package)."""
    paths = sorted(_VERSIONS.glob("*_kb_chunks.py"))
    assert len(paths) == 1, paths
    spec = importlib.util.spec_from_file_location("_mig_kb_chunks", paths[0])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _upgrade(sync_conn) -> None:
    module = _load_migration_module()
    with Operations.context(MigrationContext.configure(sync_conn)):
        module.upgrade()


@pytest_asyncio.fixture
async def migrated_schema():
    """A fresh schema with kb_chunks built by the migration's upgrade(); yields (engine, schema)."""
    schema = f"kb_probe_{uuid.uuid4().hex[:12]}"
    try:
        engine = create_async_engine(_postgres_url(), echo=False)
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            # public stays on the path: the vector type of the extension lives there.
            await conn.execute(text(f'SET LOCAL search_path TO "{schema}", public'))
            await conn.run_sync(_upgrade)
    except Exception as exc:
        try:
            await engine.dispose()
        except Exception:
            pass
        pytest.skip(f"PostgreSQL setup failed: {exc}")

    try:
        yield engine, schema
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await engine.dispose()


async def test_embedding_column_is_vector_1024(migrated_schema) -> None:
    engine, schema = migrated_schema
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT t.typname, format_type(a.atttypid, a.atttypmod), a.attnotnull "
                    "FROM pg_attribute a "
                    "JOIN pg_class c ON c.oid = a.attrelid "
                    "JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "JOIN pg_type t ON t.oid = a.atttypid "
                    "WHERE n.nspname = :schema AND c.relname = :table "
                    "AND a.attname = 'embedding' AND NOT a.attisdropped"
                ),
                {"schema": schema, "table": _TABLE},
            )
        ).one()
    typname, formatted, not_null = row
    assert typname == "vector"
    assert formatted == "vector(1024)"
    assert not_null is False  # the embedding may be NULL (ADR-066 section 6.2)


async def test_no_vector_index_on_kb_chunks(migrated_schema) -> None:
    engine, schema = migrated_schema
    async with engine.connect() as conn:
        indexes = dict(
            (
                await conn.execute(
                    text(
                        "SELECT indexname, indexdef FROM pg_indexes "
                        "WHERE schemaname = :schema AND tablename = :table"
                    ),
                    {"schema": schema, "table": _TABLE},
                )
            ).all()
        )
    # Guard against a vacuous pass: the migration's indexes are really there.
    assert {
        "uq_kb_chunks_scope_chunk",
        "ix_kb_chunks_collection_detector",
        "ix_kb_chunks_tenant_gh",
    } <= set(indexes)
    vector_indexes = {
        name: definition
        for name, definition in indexes.items()
        if "hnsw" in definition.lower() or "ivfflat" in definition.lower()
    }
    assert vector_indexes == {}
