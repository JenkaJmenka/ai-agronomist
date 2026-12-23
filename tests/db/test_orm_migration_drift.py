"""ORM metadata vs the alembic chain: report tables/columns with no migration.

Production builds its schema from ``alembic upgrade head``; ``init_db()``'s
``metadata.create_all`` at API startup quietly creates whatever the chain
forgot, so a missed migration only shows up on a fresh database. This test
runs the whole chain on an empty SQLite database and compares the result with
``Base.metadata``, table by table and column by column.

Known drift is allowlisted, not fixed here:

* ``operator_feedback``: ORM class with no migration at all (no writer in
  ``src/`` either; see the overengineering analysis, finding D1). Whether to
  add a migration or drop the class needs a production row count first.

A new ORM table or column without a migration fails
``test_no_new_drift_beyond_the_allowlist``. Fixing a known item fails it too,
so the allowlist shrinks with the fix; ``test_schema_has_no_drift`` is a
strict xfail that starts passing (and so fails as XPASS) on the same day.

SQLite limitation: this compares names only (tables, columns), not types,
indexes or Postgres-only DDL; the Postgres CI job covers those.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from alembic import command

from src.db.models import Base
from tests.api._alembic_chain import alembic_config

# ORM tables no migration creates. Remove an entry in the PR that fixes it.
KNOWN_TABLES_WITHOUT_MIGRATION: frozenset[str] = frozenset({"operator_feedback"})
# (table, column) pairs in the ORM that no migration creates.
KNOWN_COLUMNS_WITHOUT_MIGRATION: frozenset[tuple[str, str]] = frozenset()

# Tables alembic itself owns.
_ALEMBIC_TABLES = frozenset({"alembic_version"})


@pytest.fixture(scope="module")
def migrated_schema(tmp_path_factory):
    """{table: {columns}} of an empty database after ``upgrade head``."""
    mp = pytest.MonkeyPatch()
    try:
        url = f"sqlite:///{tmp_path_factory.mktemp('drift') / 'drift.db'}"
        command.upgrade(alembic_config(url, mp), "head")
        engine = sa.create_engine(url)
        try:
            inspector = sa.inspect(engine)
            return {
                name: {col["name"] for col in inspector.get_columns(name)}
                for name in inspector.get_table_names()
            }
        finally:
            engine.dispose()
    finally:
        mp.undo()


def _orm_schema() -> dict[str, set[str]]:
    return {
        table.name: set(table.columns.keys())
        for table in Base.metadata.tables.values()
        if table.schema is None
    }


def _drift(migrated: dict[str, set[str]]) -> tuple[set[str], set[tuple[str, str]], set[str]]:
    orm = _orm_schema()
    missing_tables = set(orm) - set(migrated)
    missing_columns = {
        (table, column)
        for table in set(orm) & set(migrated)
        for column in orm[table] - migrated[table]
    }
    unmapped_tables = set(migrated) - set(orm) - _ALEMBIC_TABLES
    return missing_tables, missing_columns, unmapped_tables


def test_the_orm_declares_tables_at_all():
    """Guards the comparison below against an empty metadata (vacuous pass)."""
    assert len(_orm_schema()) > 20


def test_no_new_drift_beyond_the_allowlist(migrated_schema):
    missing_tables, missing_columns, unmapped_tables = _drift(migrated_schema)
    assert missing_tables == set(KNOWN_TABLES_WITHOUT_MIGRATION), (
        f"ORM tables without a migration: {sorted(missing_tables)}; "
        f"allowlisted: {sorted(KNOWN_TABLES_WITHOUT_MIGRATION)}. Add a migration "
        "for a new table, or remove a fixed entry from the allowlist."
    )
    assert missing_columns == set(KNOWN_COLUMNS_WITHOUT_MIGRATION), (
        f"ORM columns without a migration: {sorted(missing_columns)}"
    )
    assert not unmapped_tables, (
        f"Migrations create tables the ORM does not map: {sorted(unmapped_tables)}"
    )


@pytest.mark.xfail(
    strict=True,
    reason="known drift: operator_feedback has no migration (analysis D1)",
)
def test_schema_has_no_drift(migrated_schema):
    missing_tables, missing_columns, unmapped_tables = _drift(migrated_schema)
    assert not (missing_tables or missing_columns or unmapped_tables)
