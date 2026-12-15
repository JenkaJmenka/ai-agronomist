"""Migration kb_chunk_reviews and the KbChunkReview model (SQLite chain, ADR-066 section 15.3)."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory

from src.db.models import Base
from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "kb_chunk_reviews"
_CHUNKS = "kb_chunks"
_NEW_COLUMN = "reviewed_text_hash"
_COLUMNS = {
    "id",
    "chunk_row_id",
    "scope_key",
    "chunk_id",
    "chunk_version",
    "text_hash",
    "action",
    "previous_status",
    "new_status",
    "reviewer_id",
    "credential_key_id",
    "credential_name",
    "note",
    "created_at",
}
_NULLABLE = {"credential_key_id", "credential_name", "note"}
_INDEXES = {"ix_kb_chunk_reviews_chunk": (["chunk_row_id", "created_at"], False)}
_CHECKS = {"ck_kb_chunk_reviews_action"}


def _review_revision(config) -> tuple[str, str]:
    """(revision, down_revision) of the *_kb_chunk_reviews.py file."""
    found = [
        rev
        for rev in ScriptDirectory.from_config(config).walk_revisions()
        if rev.path.endswith("_kb_chunk_reviews.py")
    ]
    assert len(found) == 1
    return found[0].revision, found[0].down_revision


def _kb_chunks_revision(config) -> str:
    found = [
        rev.revision
        for rev in ScriptDirectory.from_config(config).walk_revisions()
        if rev.path.endswith("_kb_chunks.py")
    ]
    assert len(found) == 1
    return found[0]


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'reviews.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def test_upgrade_adds_table_and_column_and_downgrade_removes_them(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    revision, down_revision = _review_revision(config)
    assert down_revision == _kb_chunks_revision(config)
    command.upgrade(config, down_revision)
    eng = sa.create_engine(url)
    try:
        insp = sa.inspect(eng)
        assert _TABLE not in insp.get_table_names()
        assert _NEW_COLUMN not in {c["name"] for c in insp.get_columns(_CHUNKS)}

        command.upgrade(config, revision)
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert set(cols) == _COLUMNS
        assert {name for name, c in cols.items() if c["nullable"]} == _NULLABLE
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == ["id"]
        fks = insp.get_foreign_keys(_TABLE)
        assert [(fk["constrained_columns"], fk["referred_table"], fk["referred_columns"])
                for fk in fks] == [(["chunk_row_id"], _CHUNKS, ["id"])]
        assert not fks[0].get("options", {}).get("ondelete")
        indexes = {
            ix["name"]: (ix["column_names"], bool(ix["unique"])) for ix in insp.get_indexes(_TABLE)
        }
        assert indexes == _INDEXES
        assert {ck["name"] for ck in insp.get_check_constraints(_TABLE)} == _CHECKS
        chunk_cols = {c["name"]: c for c in insp.get_columns(_CHUNKS)}
        assert chunk_cols[_NEW_COLUMN]["nullable"] is True
        assert str(chunk_cols[_NEW_COLUMN]["type"]) == "VARCHAR(64)"

        command.downgrade(config, down_revision)
        insp = sa.inspect(eng)
        assert _TABLE not in insp.get_table_names()
        assert _CHUNKS in insp.get_table_names()
        assert _NEW_COLUMN not in {c["name"] for c in insp.get_columns(_CHUNKS)}
        assert stamped_revision(eng) == down_revision
    finally:
        eng.dispose()


_INSERT_CHUNK = sa.text(
    "INSERT INTO kb_chunks (id, scope_key, chunk_id, collection, title, body, source, licence, "
    "licence_status, text_origin, language, version, review_status, content_hash, text_hash) "
    "VALUES ('row-1', 'shared', 'crop_climate/x#a', 'crop_climate', 'T', 'B', 'S', 'own', "
    "'checked', 'own', 'en', 1, 'unreviewed', :h, :h)"
)
_INSERT_REVIEW = sa.text(
    "INSERT INTO kb_chunk_reviews (id, chunk_row_id, scope_key, chunk_id, chunk_version, "
    "text_hash, action, previous_status, new_status, reviewer_id) VALUES "
    "(:id, 'row-1', 'shared', 'crop_climate/x#a', 1, :h, :action, 'unreviewed', 'reviewed', 'r')"
)


def test_action_check_rejects_unknown_action(engine) -> None:
    with engine.begin() as conn:
        conn.execute(_INSERT_CHUNK, {"h": "a" * 64})
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunk_reviews_action"):
        with engine.begin() as conn:
            conn.execute(_INSERT_REVIEW, {"id": "bad", "h": "a" * 64, "action": "delete"})
    for action in ("approve", "reject", "ingest_reset"):
        with engine.begin() as conn:
            conn.execute(_INSERT_REVIEW, {"id": action, "h": "a" * 64, "action": action})
    with engine.connect() as conn:
        stored = sorted(r[0] for r in conn.execute(sa.text(f"SELECT action FROM {_TABLE}")))
        created = conn.execute(sa.text(f"SELECT created_at FROM {_TABLE}")).scalars().all()
    assert stored == ["approve", "ingest_reset", "reject"]
    assert all(value is not None for value in created)  # server default now


def _flatten(ops):
    for op in ops:
        if isinstance(op, (list, tuple)) and op and not isinstance(op[0], str):
            yield from _flatten(op)
        else:
            yield op


def test_orm_matches_migration(engine) -> None:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        diff = compare_metadata(ctx, Base.metadata)
    ours = [
        repr(op) for op in _flatten(diff)
        if re.search(_TABLE, repr(op)) or re.search(_NEW_COLUMN, repr(op))
    ]
    assert ours == []
    # Guard against a vacuous pass: the ORM declares the table and the column.
    table = Base.metadata.tables[_TABLE]
    assert {c.name for c in table.columns} == _COLUMNS
    assert {c.name for c in table.columns if c.nullable} == _NULLABLE
    assert {
        ix.name: ([c.name for c in ix.columns], bool(ix.unique)) for ix in table.indexes
    } == _INDEXES
    assert {
        ck.name for ck in table.constraints if isinstance(ck, sa.CheckConstraint)
    } == _CHECKS
    [fk] = list(table.foreign_keys)
    assert fk.target_fullname == "kb_chunks.id" and fk.ondelete is None
    chunk_column = Base.metadata.tables[_CHUNKS].columns[_NEW_COLUMN]
    assert chunk_column.nullable is True and chunk_column.type.length == 64
