"""ADR-014 A8 part 2: ``sensor_readings.fault_type`` (migration 032).

The golden (``golden/a8_fault_labels.json``) was generated from the code
BEFORE the column existed: fixture A uploaded through the real sync path,
then every read endpoint that labels a row. Writing the label at upload
time must not change one byte of that output. Floats are compared with
``rel_tol=1e-9`` because the last digit of a float sum differs between Python
versions (ADR-038); labels, keys and every other value are compared exactly.
"""

from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
from typing import Any, AsyncIterator

import sqlalchemy as sa
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.main import app
from src.db.session import get_db
from tests.api._alembic_chain import alembic_config
from tests.api._episode_view_fixtures import (  # noqa: F401
    GH_ID,
    QUERY_THRESHOLD,
    TENANT,
    WINDOW_END,
    WINDOW_START,
    BothViews,
    both_views,
)

GOLDEN = Path(__file__).parent / "golden" / "a8_fault_labels.json"

# ADR-022: AnomalyEpisodeSummary fields added after the golden was recorded
# (T4). record_id is a per-run UUID; the golden predates all of them.
# ADR-077 D2: verdict is joined from episode_verdicts and is None when the
# episode has no linked record or the record has no verdict; it does not
# depend on fault_type, which is what the golden guards.
_POST_GOLDEN_EPISODE_KEYS = (
    "record_id",
    "explanation_status",
    "explanation_confidence",
    "likely_cause_label",
    "verdict",
)


def _golden_mismatches(actual: Any, expected: Any, path: str = "$") -> list[str]:
    """ADR-038 §2: one line per mismatch (path, golden value, actual value).

    dict/dict: equal key sets, then each value; list/list: equal lengths, then
    each element in order; two numbers of which at least one is a float (bool
    is not a number here): ``math.isclose(rel_tol=1e-9, abs_tol=0.0)``; every
    other pair: ``==``.
    """
    if isinstance(expected, dict) and isinstance(actual, dict):
        out: list[str] = []
        for key in sorted(expected.keys() - actual.keys(), key=repr):
            out.append(f"{path}[{key!r}]: missing key, golden {expected[key]!r}")
        for key in sorted(actual.keys() - expected.keys(), key=repr):
            out.append(f"{path}[{key!r}]: extra key, actual {actual[key]!r}")
        for key in sorted(expected.keys() & actual.keys(), key=repr):
            out.extend(_golden_mismatches(actual[key], expected[key], f"{path}[{key!r}]"))
        return out
    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            return [f"{path}: list length golden {len(expected)}, actual {len(actual)}"]
        out = []
        for i, (a, e) in enumerate(zip(actual, expected)):
            out.extend(_golden_mismatches(a, e, f"{path}[{i}]"))
        return out

    def _is_number(v: Any) -> bool:
        return not isinstance(v, bool) and isinstance(v, (int, float))

    if (
        _is_number(expected)
        and _is_number(actual)
        and (isinstance(expected, float) or isinstance(actual, float))
    ):
        equal = math.isclose(actual, expected, rel_tol=1e-9, abs_tol=0.0)
    else:
        equal = actual == expected
    return [] if equal else [f"{path}: golden {expected!r}, actual {actual!r}"]


def _snapshot(views: BothViews) -> dict[str, Any]:
    async def override_get_db() -> AsyncIterator[AsyncSession]:
        yield views.session

    base = {
        "tenant_id": TENANT,
        "greenhouse_id": GH_ID,
        "start": WINDOW_START.isoformat(),
        "end": WINDOW_END.isoformat(),
        "threshold": QUERY_THRESHOLD,
    }
    calls = {
        "episodes": ("/api/anomalies/episodes", {}),
        "groups_type": ("/api/anomalies/groups", {"group_by": "type"}),
        "groups_sensor": ("/api/anomalies/groups", {"group_by": "sensor"}),
        "groups_date": ("/api/anomalies/groups", {"group_by": "date"}),
        "enriched": ("/api/anomalies/enriched", {}),
    }
    snap: dict[str, Any] = {"upload_response_episodes": views.all_response}
    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            for name, (path, extra) in calls.items():
                resp = client.get(path, params={**base, **extra})
                assert resp.status_code == 200, resp.text
                snap[name] = resp.json()
    finally:
        app.dependency_overrides.clear()
    for item in snap["episodes"]["episodes"]:
        for key in _POST_GOLDEN_EPISODE_KEYS:
            item.pop(key, None)
    return json.loads(json.dumps(snap, sort_keys=True))




async def test_labels_match_pre_change_golden(both_views: BothViews) -> None:
    snap = _snapshot(both_views)
    if os.environ.get("A8_WRITE_GOLDEN") == "1":
        GOLDEN.write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n")
    mismatches = _golden_mismatches(snap, json.loads(GOLDEN.read_text()))
    assert not mismatches, "\n".join(mismatches)
    flagged = (await both_views.session.execute(sa.text(
        "SELECT trigger_detector, fault_type FROM sensor_readings "
        "WHERE trigger_detector IS NOT NULL AND trigger_detector != ''"
    ))).all()
    assert flagged, "fixture A must flag rows"
    from src.models.scoring import BATCH_PROFILE
    from src.models.scoring.labels import legacy_upload_fault_label
    for detector, stored in flagged:
        assert stored == legacy_upload_fault_label(detector, BATCH_PROFILE)


async def test_pre_change_null_rows_keep_their_label(both_views: BothViews) -> None:
    await both_views.session.execute(sa.text("UPDATE sensor_readings SET fault_type = NULL"))
    await both_views.session.commit()
    mismatches = _golden_mismatches(_snapshot(both_views), json.loads(GOLDEN.read_text()))
    assert not mismatches, "\n".join(mismatches)


def test_032_up_down_up(tmp_path, monkeypatch) -> None:
    url = f"sqlite:///{tmp_path / 'm032.db'}"
    config = alembic_config(url, monkeypatch)

    def cols() -> dict[str, Any]:
        eng = sa.create_engine(url)
        try:
            return {c["name"]: c for c in sa.inspect(eng).get_columns("sensor_readings")}
        finally:
            eng.dispose()

    command.upgrade(config, "head")
    col = cols()["fault_type"]
    assert col["nullable"] and col["type"].length == 64
    command.downgrade(config, "031")
    assert "fault_type" not in cols()
    command.upgrade(config, "head")
    assert "fault_type" in cols()


# ADR-038: the comparison helper by itself, on the golden in memory only.

def _leaves(node: Any, path: tuple = ()) -> list[tuple[tuple, Any]]:
    if isinstance(node, dict):
        return [leaf for k, v in node.items() for leaf in _leaves(v, (*path, k))]
    if isinstance(node, list):
        return [leaf for i, v in enumerate(node) for leaf in _leaves(v, (*path, i))]
    return [(path, node)]


def _path_str(path: tuple) -> str:
    return "$" + "".join(f"[{p!r}]" for p in path)


def _set(tree: Any, path: tuple, value: Any) -> None:
    node = tree
    for p in path[:-1]:
        node = node[p]
    node[path[-1]] = value


def _golden() -> Any:
    golden = json.loads(GOLDEN.read_text())
    assert golden, "golden must not be empty"
    return golden


def test_golden_compare_accepts_identical_tree() -> None:
    golden = _golden()
    assert _golden_mismatches(copy.deepcopy(golden), golden) == []


def test_golden_compare_accepts_last_digit_float_difference() -> None:
    golden = _golden()
    paths = [p for p, v in _leaves(golden) if isinstance(v, float) and v == -3.4800000000000004]
    assert paths, "golden must hold -3.4800000000000004"
    actual = copy.deepcopy(golden)
    for p in paths:
        _set(actual, p, -3.480000000000001)
    assert actual != golden
    assert _golden_mismatches(actual, golden) == []


def test_golden_compare_rejects_float_changed_by_1e6_relative() -> None:
    golden = _golden()
    actual = copy.deepcopy(golden)
    visited = 0
    for path, value in _leaves(golden):
        if isinstance(value, bool) or not isinstance(value, float) or value == 0.0:
            continue
        visited += 1
        _set(actual, path, value * (1 + 1e-6))
        mismatches = _golden_mismatches(actual, golden)
        _set(actual, path, value)
        assert len(mismatches) == 1, (path, mismatches)
        assert mismatches[0].startswith(_path_str(path) + ":"), (path, mismatches)
    assert visited > 0, "golden must hold non-zero float leaves"


def test_golden_compare_rejects_changed_zero_float() -> None:
    golden = _golden()
    zeros = [p for p, v in _leaves(golden) if isinstance(v, float) and v == 0.0]
    assert zeros, "golden must hold a 0.0 leaf"
    actual = copy.deepcopy(golden)
    _set(actual, zeros[0], 1e-12)
    mismatches = _golden_mismatches(actual, golden)
    assert len(mismatches) == 1 and mismatches[0].startswith(_path_str(zeros[0]) + ":")


def test_golden_compare_rejects_changed_label() -> None:
    golden = _golden()
    actual = copy.deepcopy(golden)
    visited = 0
    for path, value in _leaves(golden):
        if not isinstance(value, str):
            continue
        visited += 1
        _set(actual, path, value + "x")
        mismatches = _golden_mismatches(actual, golden)
        _set(actual, path, value)
        assert len(mismatches) == 1, (path, mismatches)
        assert mismatches[0].startswith(_path_str(path) + ":"), (path, mismatches)
    assert visited > 0, "golden must hold string leaves"


def test_golden_compare_rejects_structure_changes() -> None:
    golden = _golden()
    leaves = _leaves(golden)
    episode = golden["episodes"]["episodes"][0]
    assert isinstance(episode, dict) and episode

    removed = copy.deepcopy(golden)
    removed_key = sorted(episode)[0]
    del removed["episodes"]["episodes"][0][removed_key]
    added = copy.deepcopy(golden)
    added["episodes"]["episodes"][0]["not_in_golden"] = episode[sorted(episode)[0]]
    shorter = copy.deepcopy(golden)
    assert len(shorter["episodes"]["episodes"]) > 1
    shorter["episodes"]["episodes"].pop()

    int_path, int_value = next(
        (p, v) for p, v in leaves if isinstance(v, int) and not isinstance(v, bool)
    )
    int_changed = copy.deepcopy(golden)
    _set(int_changed, int_path, int_value + 1)
    bool_path, bool_value = next((p, v) for p, v in leaves if isinstance(v, bool))
    bool_flipped = copy.deepcopy(golden)
    _set(bool_flipped, bool_path, not bool_value)
    null_path = next(p for p, v in leaves if v is None)
    null_replaced = copy.deepcopy(golden)
    _set(null_replaced, null_path, 0.0)

    cases = {
        "removed key": removed,
        "added key": added,
        "list element removed": shorter,
        "int leaf + 1": int_changed,
        "bool leaf flipped": bool_flipped,
        "null -> 0.0": null_replaced,
    }
    for name, actual in cases.items():
        assert _golden_mismatches(actual, golden), name
