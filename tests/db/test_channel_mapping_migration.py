"""Migration 040: channel_mapping_runs and channel_mapping_proposals (SQLite chain, ADR-041 section 5.7)."""

from __future__ import annotations

import re

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext

from src.db.models import (
    CHANNEL_MAPPING_PROPOSAL_STATUSES,
    CHANNEL_MAPPING_RUN_STATUSES,
    Base,
)
from tests.api._alembic_chain import alembic_config, stamped_revision

_RUNS = "channel_mapping_runs"
_PROPOSALS = "channel_mapping_proposals"
_TABLES = (_RUNS, _PROPOSALS)
_RUN_COLUMNS = {
    "id",
    "tenant_id",
    "greenhouse_id",
    "status",
    "requested_by",
    "channel_keys",
    "evidence",
    "evidence_hash",
    "raw_output",
    "unknown_reason",
    "error",
    "provider",
    "model",
    "prompt_version",
    "input_tokens",
    "output_tokens",
    "latency_ms",
    "created_at",
    "updated_at",
}
_RUN_NOT_NULL = {
    "id",
    "tenant_id",
    "greenhouse_id",
    "status",
    "requested_by",
    "channel_keys",
    "created_at",
    "updated_at",
}
_PROPOSAL_COLUMNS = {
    "id",
    "run_id",
    "tenant_id",
    "greenhouse_id",
    "channel_key",
    "status",
    "role",
    "quantity",
    "unit",
    "location",
    "confidence",
    "evidence_refs",
    "unknown_reason",
    "decided_by",
    "decided_at",
    "created_at",
    "updated_at",
}
_PROPOSAL_NOT_NULL = {
    "id",
    "run_id",
    "tenant_id",
    "greenhouse_id",
    "channel_key",
    "status",
    "created_at",
    "updated_at",
}


@pytest.fixture
def engine(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'm040.db'}"
    command.upgrade(alembic_config(url, monkeypatch), "head")
    eng = sa.create_engine(url)
    try:
        yield eng
    finally:
        eng.dispose()


def test_upgrade_creates_tables_and_downgrade_drops_them(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'up.db'}"
    config = alembic_config(url, monkeypatch)
    command.upgrade(config, "039")
    eng = sa.create_engine(url)
    try:
        tables = set(sa.inspect(eng).get_table_names())
        assert not tables & set(_TABLES)
        assert "site_detectors" in tables

        command.upgrade(config, "head")
        insp = sa.inspect(eng)
        assert set(_TABLES) <= set(insp.get_table_names())

        run_cols = {c["name"]: c for c in insp.get_columns(_RUNS)}
        assert set(run_cols) == _RUN_COLUMNS
        assert {n for n, c in run_cols.items() if not c["nullable"]} == _RUN_NOT_NULL
        assert insp.get_pk_constraint(_RUNS)["constrained_columns"] == ["id"]
        run_indexes = {ix["name"]: ix["column_names"] for ix in insp.get_indexes(_RUNS)}
        assert run_indexes.get("ix_channel_mapping_runs_tenant_gh_created") == [
            "tenant_id",
            "greenhouse_id",
            "created_at",
        ]

        prop_cols = {c["name"]: c for c in insp.get_columns(_PROPOSALS)}
        assert set(prop_cols) == _PROPOSAL_COLUMNS
        assert {n for n, c in prop_cols.items() if not c["nullable"]} == _PROPOSAL_NOT_NULL
        assert insp.get_pk_constraint(_PROPOSALS)["constrained_columns"] == ["id"]
        prop_indexes = {ix["name"]: ix["column_names"] for ix in insp.get_indexes(_PROPOSALS)}
        assert prop_indexes.get("ix_channel_mapping_proposals_tenant_gh_key_created") == [
            "tenant_id",
            "greenhouse_id",
            "channel_key",
            "created_at",
        ]
        uniques = {
            u["name"]: u["column_names"] for u in insp.get_unique_constraints(_PROPOSALS)
        }
        assert uniques.get("uq_channel_mapping_proposals_run_channel") == [
            "run_id",
            "channel_key",
        ]
        fks = insp.get_foreign_keys(_PROPOSALS)
        assert [
            (fk["referred_table"], fk["constrained_columns"], fk["referred_columns"])
            for fk in fks
        ] == [(_RUNS, ["run_id"], ["id"])]
        assert fks[0]["options"].get("ondelete") == "CASCADE"
        assert insp.get_foreign_keys(_RUNS) == []

        # Version-agnostic: walk down to 040 (a no-op while it is head), then one revision.
        command.downgrade(config, "040")
        command.downgrade(config, "-1")
        tables = set(sa.inspect(eng).get_table_names())
        assert not tables & set(_TABLES)
        assert "site_detectors" in tables  # only 040 was undone
        assert stamped_revision(eng) == "039"
    finally:
        eng.dispose()
    command.upgrade(config, "head")
    eng = sa.create_engine(url)
    try:
        assert set(_TABLES) <= set(sa.inspect(eng).get_table_names())
    finally:
        eng.dispose()


_INSERT_RUN = sa.text(
    f"INSERT INTO {_RUNS} (id, tenant_id, greenhouse_id, status, requested_by, channel_keys) "
    "VALUES (:id, 't', 'g', :status, 'op', '[\"temp_1\"]')"
)
_INSERT_PROPOSAL = sa.text(
    f"INSERT INTO {_PROPOSALS} (run_id, tenant_id, greenhouse_id, channel_key, status, "
    "confidence) VALUES (:run_id, 't', 'g', :key, :status, :confidence)"
)


def test_checks_reject_unknown_values(engine) -> None:
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(_INSERT_RUN, {"id": "run-bad", "status": "maybe"})
    with engine.begin() as conn:
        conn.execute(_INSERT_RUN, {"id": "run-1", "status": "pending"})

    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                _INSERT_PROPOSAL,
                {"run_id": "run-1", "key": "k_status", "status": "maybe", "confidence": "low"},
            )
    with pytest.raises(sa.exc.IntegrityError):
        with engine.begin() as conn:
            conn.execute(
                _INSERT_PROPOSAL,
                {
                    "run_id": "run-1",
                    "key": "k_conf",
                    "status": "proposed",
                    "confidence": "certain",
                },
            )
    with engine.begin() as conn:
        conn.execute(
            _INSERT_PROPOSAL,
            {"run_id": "run-1", "key": "temp_1", "status": "proposed", "confidence": "high"},
        )
        conn.execute(
            _INSERT_PROPOSAL,
            {"run_id": "run-1", "key": "temp_2", "status": "unknown", "confidence": None},
        )
    with pytest.raises(sa.exc.IntegrityError):  # unique (run_id, channel_key)
        with engine.begin() as conn:
            conn.execute(
                _INSERT_PROPOSAL,
                {"run_id": "run-1", "key": "temp_1", "status": "proposed", "confidence": "low"},
            )

    with engine.connect() as conn:
        runs = conn.execute(
            sa.text(f"SELECT id, status, created_at, updated_at FROM {_RUNS}")
        ).all()
        proposals = conn.execute(
            sa.text(
                f"SELECT channel_key, status, confidence, created_at FROM {_PROPOSALS} "
                "ORDER BY channel_key"
            )
        ).all()
    assert [(r[0], r[1]) for r in runs] == [("run-1", "pending")]
    assert runs[0][2] is not None and runs[0][3] is not None  # server_default now
    assert [(p[0], p[1], p[2]) for p in proposals] == [
        ("temp_1", "proposed", "high"),
        ("temp_2", "unknown", None),
    ]
    assert all(p[3] is not None for p in proposals)


def test_cascade_deletes_proposals(engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.execute(_INSERT_RUN, {"id": "run-a", "status": "done"})
        conn.execute(_INSERT_RUN, {"id": "run-b", "status": "done"})
        for run_id in ("run-a", "run-b"):
            conn.execute(
                _INSERT_PROPOSAL,
                {"run_id": run_id, "key": "temp_1", "status": "proposed", "confidence": "low"},
            )
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        conn.execute(sa.text(f"DELETE FROM {_RUNS} WHERE id = 'run-a'"))
    with engine.connect() as conn:
        remaining = conn.execute(sa.text(f"SELECT run_id FROM {_PROPOSALS}")).scalars().all()
    assert remaining == ["run-b"]


def _flatten(ops):
    for op in ops:
        if isinstance(op, list):
            yield from _flatten(op)
        else:
            yield op


def test_orm_matches_migration(engine) -> None:
    pattern = "channel_mapping_"
    with engine.connect() as conn:
        ctx = MigrationContext.configure(conn)
        diff = compare_metadata(ctx, Base.metadata)
    ours = [
        repr(op)
        for op in _flatten(diff)
        if re.search(pattern, repr(op))
        or any(
            re.search(pattern, str(part))
            for part in (getattr(op, "table_name", ""), getattr(op, "index_name", ""))
        )
    ]
    assert ours == []
    # Guard against a vacuous pass: the ORM really declares both tables.
    for table in _TABLES:
        assert table in Base.metadata.tables


_CHECKS = {
    _RUNS: ("ck_channel_mapping_runs_status",),
    _PROPOSALS: (
        "ck_channel_mapping_proposals_status",
        "ck_channel_mapping_proposals_confidence",
    ),
}


def _literals(sqltext: object) -> tuple[str, ...]:
    return tuple(re.findall(r"'([^']*)'", str(sqltext)))


def test_check_vocabulary_matches_model(engine) -> None:
    """compare_metadata ignores CHECK constraints, so compare their literals here.

    The migrated schema and the ORM (``create_all`` schema of most unit tests)
    must accept exactly the same values (code review F2-5, note N1).
    """
    inspector = sa.inspect(engine)
    for table, names in _CHECKS.items():
        migrated = {
            ck["name"]: _literals(ck["sqltext"]) for ck in inspector.get_check_constraints(table)
        }
        orm = {
            ck.name: _literals(ck.sqltext)
            for ck in Base.metadata.tables[table].constraints
            if isinstance(ck, sa.CheckConstraint)
        }
        for name in names:
            assert migrated.get(name), f"{name} missing from the migrated schema"
            assert orm.get(name), f"{name} missing from the ORM"
            assert migrated[name] == orm[name], name
    migrated_runs = {
        ck["name"]: _literals(ck["sqltext"]) for ck in inspector.get_check_constraints(_RUNS)
    }
    migrated_proposals = {
        ck["name"]: _literals(ck["sqltext"]) for ck in inspector.get_check_constraints(_PROPOSALS)
    }
    assert migrated_runs["ck_channel_mapping_runs_status"] == CHANNEL_MAPPING_RUN_STATUSES
    assert (
        migrated_proposals["ck_channel_mapping_proposals_status"]
        == CHANNEL_MAPPING_PROPOSAL_STATUSES
    )
    assert migrated_proposals["ck_channel_mapping_proposals_confidence"] == (
        "low",
        "medium",
        "high",
    )
