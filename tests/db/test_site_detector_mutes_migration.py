"""Migration site_detector_mutes and the SiteDetectorMute model (SQLite chain)."""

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

_TABLE = "site_detector_mutes"
_COLUMNS = {"tenant_id", "greenhouse_id", "detector_id", "muted_by", "muted_at"}
_PK = ["tenant_id", "greenhouse_id", "detector_id"]


def _revision(config) -> tuple[str, str]:
    found = [
        rev
        for rev in ScriptDirectory.from_config(config).walk_revisions()
        if rev.path.endswith("_site_detector_mutes.py")
    ]
    assert len(found) == 1
    return found[0].revision, found[0].down_revision


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'mutes.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def test_upgrade_creates_table_and_downgrade_drops_it(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    revision, down_revision = _revision(config)
    assert down_revision == "043"
    command.upgrade(config, down_revision)
    eng = sa.create_engine(url)
    try:
        assert _TABLE not in sa.inspect(eng).get_table_names()
        command.upgrade(config, revision)
        insp = sa.inspect(eng)
        assert _TABLE in insp.get_table_names()
        cols = {c["name"]: c for c in insp.get_columns(_TABLE)}
        assert set(cols) == _COLUMNS
        assert not any(c["nullable"] for name, c in cols.items() if name not in _PK)
        assert insp.get_pk_constraint(_TABLE)["constrained_columns"] == _PK
        command.downgrade(config, down_revision)
        assert _TABLE not in sa.inspect(eng).get_table_names()
        assert stamped_revision(eng) == down_revision
    finally:
        eng.dispose()


def test_primary_key_and_server_default(engine) -> None:
    insert = sa.text(
        "INSERT INTO site_detector_mutes (tenant_id, greenhouse_id, detector_id, muted_by) "
        "VALUES ('t', 'g', 'stuck_tolerant', 'op')"
    )
    with engine.begin() as conn:
        conn.execute(insert)
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(insert)
    with engine.connect() as conn:
        muted_at = conn.execute(sa.text(f"SELECT muted_at FROM {_TABLE}")).scalar_one()
    assert muted_at is not None


def _flatten(ops):
    for op in ops:
        if isinstance(op, (list, tuple)) and op and not isinstance(op[0], str):
            yield from _flatten(op)
        else:
            yield op


def test_orm_matches_migration(engine) -> None:
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert [repr(op) for op in _flatten(diff) if re.search(_TABLE, repr(op))] == []
    table = Base.metadata.tables[_TABLE]
    assert {c.name for c in table.columns} == _COLUMNS
    assert [c.name for c in table.primary_key.columns] == _PK
