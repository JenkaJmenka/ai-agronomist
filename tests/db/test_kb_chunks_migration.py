"""Migration kb_chunks and the KbChunk model (SQLite chain, ADR-066 section 6.2)."""

from __future__ import annotations

import datetime
import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.orm import Session

from src.db.models import KB_EMBEDDING_DIM, Base, KbChunk
from tests.api._alembic_chain import alembic_config, stamped_revision

_TABLE = "kb_chunks"
_COLUMNS = {
    "id",
    "scope_key",
    "chunk_id",
    "tenant_id",
    "greenhouse_id",
    "collection",
    "title",
    "body",
    "source",
    "licence",
    "licence_status",
    "text_origin",
    "language",
    "crop",
    "stage",
    "detector",
    "sensor_type",
    "version",
    "review_status",
    "reviewed_by",
    "review_date",
    "reviewed_text_hash",
    "stale_review",
    "content_hash",
    "text_hash",
    "embedding",
    "embedding_model",
    "source_path",
    "retired_at",
    "created_at",
    "updated_at",
}
_NULLABLE = {
    "tenant_id",
    "greenhouse_id",
    "crop",
    "stage",
    "detector",
    "sensor_type",
    "reviewed_by",
    "review_date",
    "reviewed_text_hash",
    "embedding",
    "embedding_model",
    "source_path",
    "retired_at",
}
_INDEXES = {
    "uq_kb_chunks_scope_chunk": (["scope_key", "chunk_id"], True),
    "ix_kb_chunks_collection_detector": (["collection", "detector"], False),
    "ix_kb_chunks_tenant_gh": (["tenant_id", "greenhouse_id"], False),
}


def _kb_revision(config) -> tuple[str, str]:
    """(revision, down_revision) of the *_kb_chunks.py file, read from the script directory."""
    found = [
        rev
        for rev in ScriptDirectory.from_config(config).walk_revisions()
        if rev.path.endswith("_kb_chunks.py")
    ]
    assert len(found) == 1
    return found[0].revision, found[0].down_revision


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'kb.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


_INSERT = sa.text(
    f"INSERT INTO {_TABLE} (id, scope_key, chunk_id, tenant_id, greenhouse_id, collection, "
    "title, body, source, licence, licence_status, text_origin, language, version, "
    "review_status, reviewed_by, review_date, content_hash, text_hash) VALUES "
    "(:id, :scope_key, :chunk_id, :tenant_id, :greenhouse_id, 'crop_climate', 'Title', "
    "'Body text', :source, 'CC-BY-4.0', :licence_status, 'original', 'en', 1, "
    ":review_status, :reviewed_by, :review_date, :hash, :hash)"
)


def _row(**overrides) -> dict:
    row = {
        "id": "row-1",
        "scope_key": "shared",
        "chunk_id": "crop_climate/tomato#vpd",
        "tenant_id": None,
        "greenhouse_id": None,
        "source": "Wageningen UR, 2019",
        "licence_status": "unchecked",
        "review_status": "unreviewed",
        "reviewed_by": None,
        "review_date": None,
        "hash": "0" * 64,
    }
    row.update(overrides)
    return row


def _insert(engine, **overrides) -> None:
    with engine.begin() as conn:
        conn.execute(_INSERT, _row(**overrides))


def _ids(engine) -> list[str]:
    with engine.connect() as conn:
        return sorted(r[0] for r in conn.execute(sa.text(f"SELECT id FROM {_TABLE}")))


def test_upgrade_creates_table_and_downgrade_drops_it(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    revision, down_revision = _kb_revision(config)
    command.upgrade(config, down_revision)
    eng = sa.create_engine(url)
    try:
        assert _TABLE not in sa.inspect(eng).get_table_names()
        command.upgrade(config, "head")
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert {name for name, c in cols.items() if c["nullable"]} == _NULLABLE
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == ["id"]
        indexes = {
            ix["name"]: (ix["column_names"], bool(ix["unique"])) for ix in insp.get_indexes(_TABLE)
        }
        assert indexes == _INDEXES
        checks = {ck["name"] for ck in insp.get_check_constraints(_TABLE)}
        assert checks == {
            "ck_kb_chunks_review_status",
            "ck_kb_chunks_reviewed_has_reviewer",
            "ck_kb_chunks_source_not_empty",
            "ck_kb_chunks_licence_status",
            "ck_kb_chunks_greenhouse_needs_tenant",
        }

        # Version-agnostic: walk down to the kb revision (a no-op while it is head), then one.
        command.downgrade(config, revision)
        command.downgrade(config, "-1")
        tables = set(sa.inspect(eng).get_table_names())
        assert _TABLE not in tables
        assert "channel_mapping_runs" in tables  # only the kb revision was undone
        assert stamped_revision(eng) == down_revision
    finally:
        eng.dispose()
    command.upgrade(config, "head")
    eng = sa.create_engine(url)
    try:
        assert _TABLE in sa.inspect(eng).get_table_names()
    finally:
        eng.dispose()


def test_columns_match_adr(engine) -> None:
    names = {c["name"] for c in sa.inspect(engine).get_columns(_TABLE)}
    assert names == _COLUMNS


def _flatten(ops):
    for op in ops:
        if isinstance(op, (list, tuple)) and op and not isinstance(op[0], str):
            yield from _flatten(op)
        else:
            yield op


def test_model_matches_migration(engine) -> None:
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        diff = compare_metadata(ctx, Base.metadata)
    ours = [repr(op) for op in _flatten(diff) if re.search(_TABLE, repr(op))]
    assert ours == []
    # Guard against a vacuous pass: the ORM declares the table, with the same
    # columns and indexes the migration created.
    table = Base.metadata.tables[_TABLE]
    assert {c.name for c in table.columns} == _COLUMNS
    assert {c.name for c in table.columns if c.nullable} == _NULLABLE
    assert {
        ix.name: ([c.name for c in ix.columns], bool(ix.unique)) for ix in table.indexes
    } == _INDEXES
    assert {
        ck.name for ck in table.constraints if isinstance(ck, sa.CheckConstraint)
    } == {ck["name"] for ck in sa.inspect(engine).get_check_constraints(_TABLE)}


def test_source_must_not_be_empty(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunks_source_not_empty"):
        _insert(engine, id="empty", source="")
    _insert(engine, id="ok", source="Wageningen UR, 2019")
    assert _ids(engine) == ["ok"]


def test_reviewed_needs_reviewer_and_date(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunks_reviewed_has_reviewer"):
        _insert(engine, id="no-reviewer", chunk_id="a", review_status="reviewed",
                review_date=datetime.date(2026, 12, 15))
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunks_reviewed_has_reviewer"):
        _insert(engine, id="no-date", chunk_id="b", review_status="reviewed",
                reviewed_by="agronomist")
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunks_review_status"):
        _insert(engine, id="bad-status", chunk_id="c", review_status="approved")
    _insert(engine, id="ok", chunk_id="d", review_status="reviewed",
            reviewed_by="agronomist", review_date=datetime.date(2026, 12, 15))
    assert _ids(engine) == ["ok"]


def test_greenhouse_needs_tenant(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunks_greenhouse_needs_tenant"):
        _insert(engine, id="gh-only", scope_key="g:gh1", greenhouse_id="gh1")
    _insert(engine, id="ok", scope_key="t:t1|g:gh1", tenant_id="t1", greenhouse_id="gh1")
    assert _ids(engine) == ["ok"]


def test_licence_status_must_be_unchecked_or_checked(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError, match="ck_kb_chunks_licence_status"):
        _insert(engine, id="maybe", chunk_id="a", licence_status="maybe")
    _insert(engine, id="ok", chunk_id="b", licence_status="unchecked")
    assert _ids(engine) == ["ok"]


def test_same_chunk_id_twice_in_shared_scope_is_rejected(engine) -> None:
    _insert(engine, id="first", scope_key="shared", tenant_id=None)
    with pytest.raises(sa.exc.IntegrityError, match="UNIQUE"):
        _insert(engine, id="second", scope_key="shared", tenant_id=None)
    assert _ids(engine) == ["first"]


def test_same_chunk_id_in_two_scopes_is_allowed(engine) -> None:
    _insert(engine, id="shared", scope_key="shared")
    _insert(engine, id="tenant", scope_key="t:t1", tenant_id="t1")
    _insert(engine, id="site", scope_key="t:t1|g:gh1", tenant_id="t1", greenhouse_id="gh1")
    assert _ids(engine) == ["shared", "site", "tenant"]


def _chunk(**overrides) -> KbChunk:
    values = dict(
        scope_key="shared",
        chunk_id="crop_climate/tomato#vpd",
        collection="crop_climate",
        title="Title",
        body="Body text",
        source="Wageningen UR, 2019",
        licence="CC-BY-4.0",
        licence_status="unchecked",
        text_origin="original",
        language="en",
        version=1,
        review_status="unreviewed",
        content_hash="0" * 64,
        text_hash="0" * 64,
    )
    values.update(overrides)
    return KbChunk(**values)


def test_embedding_may_be_null(engine) -> None:
    # The column accepts a real SQL NULL (nullable in the migration).
    _insert(engine, id="raw-null", chunk_id="raw-null")
    with engine.connect() as conn:
        null_ids = [
            r[0]
            for r in conn.execute(
                sa.text(f"SELECT chunk_id FROM {_TABLE} WHERE embedding IS NULL")
            )
        ]
    assert null_ids == ["raw-null"]
    # Through the model: None is accepted and read back as None. (On SQLite the
    # JSON impl of EmbeddingType writes a model-side None as JSON 'null', not
    # SQL NULL; on PostgreSQL the Vector impl writes SQL NULL.)
    with Session(engine) as session:
        session.add(_chunk(chunk_id="no-vector", embedding=None))
        session.add(_chunk(chunk_id="vector", embedding=[0.5] * KB_EMBEDDING_DIM))
        session.commit()
    with Session(engine) as session:
        loaded = {c.chunk_id: c for c in session.scalars(sa.select(KbChunk))}
        assert loaded["raw-null"].embedding is None
        assert loaded["no-vector"].embedding is None
        assert loaded["no-vector"].stale_review is False  # server default false
        assert loaded["vector"].embedding == [0.5] * KB_EMBEDDING_DIM


def _value_error_in(exc: BaseException) -> ValueError | None:
    """The ValueError EmbeddingType raised, whether or not SQLAlchemy wrapped it."""
    seen = exc
    while seen is not None:
        if isinstance(seen, ValueError):
            return seen
        seen = getattr(seen, "orig", None) or seen.__cause__
    return None


def test_embedding_of_wrong_length_is_rejected(engine) -> None:
    with Session(engine) as session:
        session.add(_chunk(embedding=[0.1] * 8))
        with pytest.raises((ValueError, sa.exc.StatementError)) as raised:
            session.commit()
    error = _value_error_in(raised.value)
    assert error is not None
    assert str(error) == f"Embedding has 8 dimensions, expected {KB_EMBEDDING_DIM}"
    assert _ids(engine) == []
