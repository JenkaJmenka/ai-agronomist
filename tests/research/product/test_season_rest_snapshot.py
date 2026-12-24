"""Tests of the season-rest snapshot tool (ADR-090 section 9.5.3, check 2).

Synthetic frames only (``conftest.product_frame()`` and the two-season frame of
``HI-11``). No tenant file is read. The full snapshot is built twice per module
through the CLI; the patched tests build only the scenarios they compare.
"""

from __future__ import annotations

import inspect
import json
import re

import pytest

from src.models.operational_config_store import default_operational_config
from src.models.site_detection import stuck_tolerant
from tests.research.product import run_season_rest_snapshot as snapshot
from tests.research.product import season_rest_fault as srf

SELECTED = "selected/two_season/default_table"
FROZEN_DEFAULT = ("frozen/product_frame/default_table", "frozen/two_season/default_table")
EMPTY = tuple(n for n in snapshot.SCENARIOS if n.endswith("/empty_table"))


# The module fixture `runs` builds the full snapshot twice through
# snapshot.main, and its setup counts toward the time limit of the first test
# that uses it. CI's default of 300 s per test (research-tests.yml,
# --timeout=300) was not enough on the CI runner (PR 418, run 51609329011).
# 900 s is a bound for this file only, below the job's 30-minute cut, not a
# measured duration. ADR-114.
pytestmark = pytest.mark.timeout(900)


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    out = tmp_path_factory.mktemp("season_rest_snapshot")
    first, second = out / "a.json", out / "b.json"
    codes = (snapshot.main(["--out", str(first)]), snapshot.main(["--out", str(second)]))
    return {"codes": codes, "first": first.read_bytes(), "second": second.read_bytes()}


@pytest.fixture(scope="module")
def doc(runs):
    return json.loads(runs["first"])


def _humidity_row(scenario: dict) -> dict:
    rows = snapshot.humidity_rows(scenario)
    assert len(rows) == 1
    return rows[0]


def test_snapshot_is_byte_identical_on_a_second_run(runs, doc) -> None:
    assert runs["codes"] == (0, 0)
    assert runs["first"] == runs["second"]
    assert runs["first"].endswith(b"}\n")
    assert runs["first"].decode("utf-8") == snapshot.dumps(doc)
    assert list(doc) == sorted(snapshot.SCENARIOS) and len(doc) == 6
    for name, scenario in doc.items():
        assert set(scenario) == {"detector_rows", "episodes"}, name
        assert [r for r in scenario["detector_rows"] if r["params"]], name
    assert any(doc[n]["episodes"] for n in doc)


def test_snapshot_reaches_both_runner_paths(doc) -> None:
    assert snapshot.inert_reasons(doc) == []
    # (i) the selection path: the upload's own calibration chose rest weeks per season.
    params = _humidity_row(doc[SELECTED])["params"]
    assert snapshot.SEASON_KEY in params
    default_seasons = set(default_operational_config()["season_map"].values())
    assert default_seasons == {"summer", "winter"}
    assert set(params[snapshot.SEASON_KEY]["seasons"]) == default_seasons
    # (ii) the frozen path: at least one season of the humidity row has a level.
    views = [srf.season_levels_view(_humidity_row(doc[n])["params"]) for n in FROZEN_DEFAULT]
    assert any(s["levels_count"] > 0 for v in views for s in v["seasons"].values())
    # (iii) the empty table: no row of any empty_table scenario has season levels.
    for name in EMPTY:
        assert all(snapshot.SEASON_KEY not in (r["params"] or {}) for r in doc[name]["detector_rows"]), name
    # The two paths differ: the frozen rows sit on the 13 calibration weeks, the selected row does not.
    frozen_used = {_humidity_row(doc[n])["clean_weeks_used"] for n in FROZEN_DEFAULT}
    assert frozen_used == {13}
    assert _humidity_row(doc[SELECTED])["clean_weeks_used"] != 13


def test_snapshot_holds_no_clock_and_no_commit() -> None:
    source = inspect.getsource(snapshot)
    assert "def two_season_frame" in source  # the source read is the tool's
    for pattern in (r"datetime\.now", r"\.utcnow", r"time\.time", r"time\.monotonic", r"\bgit\b", r"subprocess"):
        assert not re.search(pattern, source), pattern


def test_snapshot_changes_when_a_season_level_changes(doc, monkeypatch) -> None:
    names = ("frozen/product_frame/default_table", "frozen/product_frame/empty_table")
    monkeypatch.setattr(stuck_tolerant, "SITE_DETECTOR_PARAMS_MAX_LIST", 0)
    patched = snapshot.build_snapshot(names)
    assert patched[names[0]] != doc[names[0]]
    assert snapshot.dumps({names[0]: patched[names[0]]}) != snapshot.dumps({names[0]: doc[names[0]]})
    view = srf.season_levels_view(_humidity_row(patched[names[0]])["params"])
    assert view["season_levels_present"] and all(s["levels_count"] == 0 for s in view["seasons"].values())
    assert patched[names[1]] == doc[names[1]]
    assert snapshot.dumps({names[1]: patched[names[1]]}) == snapshot.dumps({names[1]: doc[names[1]]})


def test_inert_snapshot_exits_5(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.setattr(stuck_tolerant, "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES", ())
    out = tmp_path / "inert.json"
    assert snapshot.main(["--out", str(out)], scenarios=("frozen/product_frame/default_table", SELECTED)) == 5
    assert not out.exists()
    captured = capsys.readouterr()
    lines = [x for x in captured.err.splitlines() if x.startswith("inert: ")]
    assert len(lines) == 2, captured.err
    assert SELECTED in lines[0] and "no season" in lines[1]
    assert "wrote" not in captured.out
    # (iii): season levels under the empty table make the snapshot inert as well.
    leaked = {"frozen/product_frame/empty_table": {"episodes": [], "detector_rows": [
        {"detector_id": "stuck_tolerant", "binding_key": "humidity", "channels": ["humidity"],
         "params": {snapshot.SEASON_KEY: {}}}]}}
    reasons = snapshot.inert_reasons(leaked)
    assert len(reasons) == 1 and "empty table" in reasons[0]
    leaked["frozen/product_frame/empty_table"]["detector_rows"][0]["params"] = {}
    assert snapshot.inert_reasons(leaked) == []
