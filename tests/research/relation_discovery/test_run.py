"""Tests of the relation-discovery runner, its Markdown and check_report (ADR-092 §5.6, §5.7, §6, §7; SRD-7).

No tenant data. The runs use a prebuilt synthetic site (``synthetic.synthetic_site``, five of its
channels, two periods of 22 days) passed through the ``site`` seam, with ``params.N_SURROGATES``
monkeypatched to a small count inside the tests only. The file paths (blocked, unit check, preflight)
use a synthetic CSV written by ``tests.research.injection.corpus.write_raw_csv`` from the committed
fixture ``tests/fixtures/native_july_clearsky.csv``, re-dated and repeated.
"""

from __future__ import annotations

import ast
import copy
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.models.site_detection.relation_catalogue import CATALOGUE_VERSION, review_counts
from tests.research.injection.corpus import read_raw_csv, timestamp_column, write_raw_csv
from tests.research.relation_discovery import (
    association,
    check_report,
    conditional,
    direction,
    events,
    links,
    nulls,
    params,
    prep,
    report_markdown,
    run_discovery,
    synthetic,
)
from tests.research.relation_discovery.nulls import Cell

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "native_july_clearsky.csv"

TEST_SURROGATES = 5
SITE_KEYS = ("heating_sp", "light", "noise_only", "pipe", "temperature")
# Two periods of 22 days: the null-site shifts 7 * (i + 1) + 3 = 10, 17, 24, 31, 38 days are distinct modulo 22
# (10, 17, 2, 9, 16), so every channel lands at its own offset and no pair keeps its coupling. With 21 days,
# 38 = 17 (mod 21) and 31 = 10 (mod 21): two pairs would keep their coupling on the null site.
SITE_DAYS = 44
SITE_PERIODS = {"A": ("2026-05-01T00:00:00Z", "2026-05-23T00:00:00Z"),
                "B": ("2026-05-23T00:00:00Z", "2026-06-14T00:00:00Z")}
SPIED = (
    (association, "run"), (direction, "run"), (conditional, "run"), (events, "run"), (nulls, "apply_fdr"),
    (nulls, "null_site"), (links, "build_links"), (conditional, "diagnostics"),
)
VOLATILE_META = ("run_started_utc", "durations_seconds", "jobs", "resumed_stages")


# --------------------------------------------------------------------------- #
# Helpers and fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def _few_surrogates(monkeypatch):
    """Small surrogate counts, inside the tests only."""
    monkeypatch.setattr(params, "N_SURROGATES", TEST_SURROGATES)


def _small_site() -> prep.Site:
    frame, channels, _ = synthetic.synthetic_site(start="2026-05-01", days=SITE_DAYS, seed=6)
    keys = list(SITE_KEYS)
    return prep.build_site(frame=frame[keys], channels=[c for c in channels if c.key in keys],
                           periods=SITE_PERIODS)


def _files(directory: Path) -> list[str]:
    return sorted(p.name for p in Path(directory).iterdir()) if Path(directory).exists() else []


def _read(directory: Path) -> dict[str, object]:
    out = {}
    for name, file in run_discovery.OUT_FILES.items():
        text = (Path(directory) / file).read_text(encoding="utf-8")
        out[name] = text if file.endswith(".md") else json.loads(text)
    return out


def _stable(report: dict) -> dict:
    """The report without the meta fields that differ between two runs of the same input."""
    out = copy.deepcopy(report)
    for key in VOLATILE_META:
        out["meta"].pop(key)
    return out


def _lines(captured) -> list[str]:
    return [ln for ln in (captured.out + captured.err).splitlines() if ln.strip()]


def _spies(monkeypatch) -> dict[str, list]:
    calls: dict[str, list] = {}
    for module, name in SPIED:
        original = getattr(module, name)
        label = f"{module.__name__.rsplit('.', 1)[-1]}.{name}"
        calls[label] = []

        def spy(*args, _original=original, _label=label, **kwargs):
            calls[_label].append(1)
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, name, spy)
    return calls


def _synthetic_csv(path: Path, weeks: int = 4, start: str = "2026-06-17", edit=None) -> Path:
    """The fixture's week, re-dated to ``start`` and repeated ``weeks`` times, written as a raw vendor CSV."""
    raw = read_raw_csv(FIXTURE)
    ts = timestamp_column(raw)
    offset = raw[ts] - raw[ts].iloc[0]
    parts = []
    for k in range(weeks):
        part = raw.copy()
        part[ts] = pd.Timestamp(start, tz="UTC") + offset + pd.Timedelta(days=7 * k)
        parts.append(part)
    frame = pd.concat(parts, ignore_index=True)
    if edit is not None:
        edit(frame)
    return write_raw_csv(frame, path)


@pytest.fixture(scope="module")
def small_site() -> prep.Site:
    return _small_site()


@pytest.fixture(scope="module")
def fresh_run(small_site, tmp_path_factory):
    """One run with one job: (out_dir, work_dir, outputs), or the exception the run raised.

    An exception is kept, not raised, so that every test that reads the outputs fails on it
    (``_done``) instead of erroring in the fixture.
    """
    out = tmp_path_factory.mktemp("out1")
    work = tmp_path_factory.mktemp("work1")
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(params, "N_SURROGATES", TEST_SURROGATES)
            code = run_discovery.main(["--out-dir", str(out), "--work-dir", str(work), "--jobs", "1"],
                                      site=small_site)
    except Exception as exc:  # noqa: BLE001 - reported by _done in each test
        return out, work, exc
    return out, work, (_read(out) if code == 0 else RuntimeError(f"run exited {code}"))


def _done(run) -> dict:
    """The outputs of a fixture run; the test fails when the run raised or exited non-zero."""
    if isinstance(run[2], BaseException):
        pytest.fail(f"the run did not write its files: {run[2]!r}")
    return run[2]


@pytest.fixture(scope="module")
def report(fresh_run) -> dict:
    return _done(fresh_run)["report"]


@pytest.fixture(scope="module")
def synthetic_csv(tmp_path_factory) -> Path:
    return _synthetic_csv(tmp_path_factory.mktemp("csv") / "synthetic.csv")


# --------------------------------------------------------------------------- #
# Blocked (exit 3)
# --------------------------------------------------------------------------- #


def test_blocked_without_the_tenant_file(monkeypatch, tmp_path, capsys):
    out = tmp_path / "out"
    monkeypatch.delenv(run_discovery.TENANT_ENV, raising=False)
    assert run_discovery.main(["--out-dir", str(out)]) == run_discovery.EXIT_BLOCKED
    lines = _lines(capsys.readouterr())
    assert len(lines) == 1 and lines[0].startswith("blocked:") and run_discovery.TENANT_ENV in lines[0], lines
    assert _files(out) == []

    monkeypatch.setenv(run_discovery.TENANT_ENV, str(tmp_path / "no_such_file.csv"))
    assert run_discovery.main(["--preflight"]) == run_discovery.EXIT_BLOCKED
    assert run_discovery.main(["--out-dir", str(out)]) == run_discovery.EXIT_BLOCKED
    lines = _lines(capsys.readouterr())
    assert len(lines) == 2 and all(ln.startswith("blocked:") for ln in lines), lines
    assert _files(out) == []
    assert _files(tmp_path) == []


def test_blocked_when_the_sha_differs_from_real_data_check(monkeypatch, tmp_path, capsys, synthetic_csv):
    out = tmp_path / "out"
    recorded = json.loads(run_discovery.BEFORE_PATH.read_text(encoding="utf-8"))["meta"]["tenant"]["sha256"]
    own = run_discovery.file_sha256(synthetic_csv)
    assert own != recorded
    monkeypatch.setenv(run_discovery.TENANT_ENV, str(synthetic_csv))
    calls = _spies(monkeypatch)

    assert run_discovery.main(["--preflight"]) == run_discovery.EXIT_BLOCKED
    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(tmp_path / "work")]) == \
        run_discovery.EXIT_BLOCKED
    lines = _lines(capsys.readouterr())
    assert len(lines) == 2, lines
    for line in lines:
        assert line.startswith("blocked:") and own in line and recorded in line, line
    assert _files(out) == [] and _files(tmp_path / "work") == []
    assert all(not v for v in calls.values()), calls

    # The same file passes once the recorded sha256 is its own: the sha is what blocked it.
    before = tmp_path / "real_data_check.json"
    before.write_text(json.dumps({"meta": {"tenant": {"sha256": own}}}), encoding="utf-8")
    monkeypatch.setattr(run_discovery, "BEFORE_PATH", before)
    assert run_discovery.main(["--preflight"]) == 0
    assert any(ln.startswith("estimate:") for ln in _lines(capsys.readouterr()))


def test_blocked_on_a_suspect_unit(tmp_path, capsys):
    def corrupt(frame: pd.DataFrame) -> None:
        rh = next(c for c in frame.columns if "Relative Humidity" in c)
        air = next(c for c in frame.columns if "Greenhouse Temp" in c)
        frame[rh] = frame[rh] * 10.0  # percent written as per mille: far above 100
        frame[air] = frame[air] + 120.0  # far above the 80 degC limit

    bad = _synthetic_csv(tmp_path / "bad.csv", weeks=1, start="2026-07-01", edit=corrupt)
    out = tmp_path / "out"
    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(tmp_path / "work")], source=bad) == \
        run_discovery.EXIT_BLOCKED
    lines = _lines(capsys.readouterr())
    assert len(lines) == 2, lines
    keys = set()
    for line in lines:
        assert line.startswith("blocked: unit_suspect: "), line
        assert f"reason={prep.SHARE_OUTSIDE_RANGE}" in line, line
        keys.add(line.split()[2])
        share = float(re.search(r"share=([0-9.]+)", line).group(1))
        assert share > params.UNIT_SUSPECT_SHARE
    assert len(keys) == 2, lines
    assert any("humidity" in k for k in keys) and any("temperature" in k for k in keys), keys
    assert _files(out) == [] and _files(tmp_path / "work") == []

    assert run_discovery.main(["--preflight"], source=bad) == run_discovery.EXIT_BLOCKED
    assert len([ln for ln in _lines(capsys.readouterr()) if ln.startswith("blocked: unit_suspect:")]) == 2

    # The same week without the edit is not blocked.
    good = _synthetic_csv(tmp_path / "good.csv", weeks=1, start="2026-07-01")
    assert run_discovery.main(["--preflight"], source=good) == 0
    assert not any(ln.startswith("blocked:") for ln in _lines(capsys.readouterr()))


# --------------------------------------------------------------------------- #
# Preflight and the estimate
# --------------------------------------------------------------------------- #


def test_preflight_prints_frame_units_plan_and_estimate_and_writes_nothing(monkeypatch, tmp_path, capsys,
                                                                           synthetic_csv):
    monkeypatch.chdir(tmp_path)
    results_before = _files(run_discovery.RESULTS_DIR)
    calls = _spies(monkeypatch)
    assert run_discovery.main(["--preflight", "--jobs", "2"], source=synthetic_csv) == 0
    lines = _lines(capsys.readouterr())
    print("\n".join(lines))  # the estimate line, for the report of the task

    frame = [ln for ln in lines if ln.startswith("frame:")]
    units = [ln for ln in lines if ln.startswith("unit:")]
    plan = [ln for ln in lines if ln.startswith("plan:")]
    estimate = [ln for ln in lines if ln.startswith("estimate:")]
    assert len(frame) == 1 and len(plan) == 1 and len(estimate) == 1, lines
    assert len(lines) == 3 + len(units), lines
    rows = 4 * 2016
    assert f"rows={rows}" in frame[0] and "interval=5min" in frame[0] and "missing=0" in frame[0], frame
    assert "off_grid=0" in frame[0] and "duplicates=0" in frame[0], frame
    n_channels = int(re.search(r"channels=(\d+)", plan[0]).group(1))
    assert n_channels == len(units) >= 10, (plan, units)
    assert f"pairs={n_channels * (n_channels - 1) // 2}" in plan[0], plan
    assert re.search(r"strata_testable=A:\d+,B:\d+", plan[0]), plan
    for method in links.METHODS:
        assert re.search(rf"\b{method}:\d+", plan[0]), (method, plan)
    for ln in units:
        for field in ("key=", "origin=", "role=", "quantity=", "unit=", "share_outside_range="):
            assert field in ln, ln
    light = [ln for ln in units if ln.startswith("unit: key=light ")]
    assert len(light) == 1 and "light_source_unit=W/m²" in light[0], units
    assert sum("light_source_unit=" in ln for ln in units) == 1
    hours = float(re.search(r"hours=([0-9.]+)", estimate[0]).group(1))
    assert 0.0 < hours <= params.PREFLIGHT_MAX_HOURS and "jobs=2" in estimate[0], estimate

    assert _files(tmp_path) == []
    assert _files(run_discovery.RESULTS_DIR) == results_before
    assert all(not v for v in calls.values()), calls


def test_estimate_above_the_limit_stops_preflight_and_run(monkeypatch, tmp_path, capsys, small_site):
    monkeypatch.setattr(params, "PREFLIGHT_MAX_HOURS", 1e-9)
    calls = _spies(monkeypatch)
    out, work = tmp_path / "out", tmp_path / "work"

    assert run_discovery.main(["--preflight"], site=small_site) == run_discovery.EXIT_STOP
    lines = _lines(capsys.readouterr())
    assert [ln for ln in lines if ln.startswith("stop:")] and lines[-1].startswith("stop:"), lines
    assert any(ln.startswith("estimate:") for ln in lines)

    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(work)], site=small_site) == \
        run_discovery.EXIT_STOP
    lines = _lines(capsys.readouterr())
    assert lines[-1].startswith("stop:") and "PREFLIGHT_MAX_HOURS" in lines[-1], lines
    assert calls["association.run"] == [] and all(not v for v in calls.values()), calls
    assert _files(out) == [] and _files(work) == []


def test_estimate_scales_with_jobs_and_cells(small_site):
    plan = run_discovery.plan(small_site)
    pairs = len(SITE_KEYS) * (len(SITE_KEYS) - 1) // 2
    strata = len(prep.stratum_ids(small_site.periods))
    assert plan["pairs"] == pairs and plan["strata"] == strata == 18
    assert plan["cells"]["xcorr"] == pairs * strata and plan["cells"]["granger"] == 2 * pairs * strata
    controllers = {c.key for c in small_site.channels if c.role in params.CONTROLLER_ROLES}
    driven = sum(1 for x in SITE_KEYS for y in SITE_KEYS if x != y and x in controllers)
    assert plan["cells"]["event_response"] == driven * strata > 0
    assert plan["null_site_cells"] == {"xcorr": 2 * pairs, "mi": 2 * pairs, "granger": 4 * pairs, "te": 4 * pairs}
    est = run_discovery.estimate(small_site, plan, 1)
    per = est["seconds_per_cell"]
    assert set(per) == set(links.METHODS) and all(v > 0 for v in per.values()), per
    expected = sum(per[m] * n for m, n in plan["cells"].items()) + sum(
        per[m] * n for m, n in plan["null_site_cells"].items())
    assert est["hours"] == pytest.approx(expected / 3600.0)
    est4 = run_discovery.estimate(small_site, plan, 4)
    expected4 = sum(est4["seconds_per_cell"][m] * n for m, n in plan["cells"].items()) + sum(
        est4["seconds_per_cell"][m] * n for m, n in plan["null_site_cells"].items())
    assert est4["hours"] == pytest.approx(expected4 / 4 / 3600.0)


# --------------------------------------------------------------------------- #
# Work directory, run, resume, jobs
# --------------------------------------------------------------------------- #


def test_work_dir_inside_the_repository_is_refused(monkeypatch, tmp_path, capsys, small_site):
    calls = _spies(monkeypatch)
    out = tmp_path / "out"
    inside = run_discovery.REPO_ROOT / "tests" / "research" / "relation_discovery" / "_srd7_refused_work_dir"
    assert not inside.exists()
    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(inside)], site=small_site) == \
        run_discovery.EXIT_BLOCKED
    lines = _lines(capsys.readouterr())
    assert len(lines) == 1 and lines[0].startswith("blocked:") and "inside the repository" in lines[0], lines
    assert not inside.exists() and _files(out) == []
    assert all(not v for v in calls.values()), calls
    assert run_discovery.inside_repository(run_discovery.REPO_ROOT)
    assert run_discovery.inside_repository(run_discovery.REPO_ROOT / "not_there" / "x")
    assert not run_discovery.inside_repository(tmp_path)


def test_default_work_dir_is_a_new_temp_dir_outside_the_repository(monkeypatch, tmp_path, fresh_run, small_site):
    made = []
    real_mkdtemp = run_discovery.tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, dir=str(tmp_path), **kwargs)
        made.append(Path(path))
        return path

    monkeypatch.setattr(run_discovery.tempfile, "mkdtemp", mkdtemp)
    out = tmp_path / "out"
    calls = _spies(monkeypatch)
    assert run_discovery.main(["--out-dir", str(out)], site=small_site) == 0
    assert len(made) == 1 and not run_discovery.inside_repository(made[0])
    assert sorted(p.stem for p in made[0].glob("*.json")) == sorted(run_discovery.STAGES)
    assert calls["association.run"], calls  # nothing to resume from in a new directory
    assert _stable(_read(out)["report"]) == _stable(_done(fresh_run)["report"])


def test_run_writes_four_files_with_the_report_keys(fresh_run, small_site):
    out, work, outputs = fresh_run[0], fresh_run[1], _done(fresh_run)
    assert _files(out) == sorted(run_discovery.OUT_FILES.values())
    report = outputs["report"]
    assert tuple(report) == run_discovery.REPORT_KEYS
    assert sorted(p.stem for p in work.glob("*.json")) == sorted(run_discovery.STAGES)

    tests = outputs["tests"]
    cells = [Cell.from_json(c) for c in tests["cells"]]
    null_cells = [Cell.from_json(c) for c in tests["null_site_cells"]]
    assert {c.method for c in cells} == set(links.METHODS)
    assert {c.stratum for c in cells} == set(prep.stratum_ids(small_site.periods))
    assert sum(c.status == nulls.TESTED for c in cells) > 100
    assert all(c.q is not None for c in cells if c.status == nulls.TESTED)
    assert null_cells and {c.method for c in null_cells} == set(run_discovery.NULL_SITE_METHODS)

    prep_doc = outputs["prep"]
    assert [r["key"] for r in prep_doc["unit_table"]] == sorted(SITE_KEYS)
    assert prep_doc["summary"]["grid_samples"] == SITE_DAYS * 288

    assert report["links"] and report["headline"]["links_found"] == len(report["links"])
    assert report["meta"]["jobs"] == 1 and report["meta"]["params"] == params.as_json()
    assert report["meta"]["params"]["N_SURROGATES"] == TEST_SURROGATES
    assert set(report["meta"]["durations_seconds"]) == set(run_discovery.STAGES)
    assert report["meta"]["tenant"]["source"] == "site" and len(report["meta"]["tenant"]["sha256"]) == 64
    for key in ("commit", "commit_date", "tracked_changes_at_run", "python", "numpy"):
        assert key in report["meta"], key
    assert report["catalogue"]["version"] == CATALOGUE_VERSION
    every_link_diagnosed = [lk for lk in report["links"] if set(lk["diagnostics"]) == set(SITE_PERIODS)]
    assert len(every_link_diagnosed) == len(report["links"])


def test_resume_reads_a_stage_only_with_the_same_input_key(monkeypatch, tmp_path, fresh_run, small_site):
    work = tmp_path / "work"
    shutil.copytree(fresh_run[1], work)
    keys_before = {s: json.loads((work / f"{s}.json").read_text())["input_key"] for s in run_discovery.STAGES}
    assert len(set(keys_before.values())) == len(run_discovery.STAGES)

    # Same input: every stage is read, nothing is computed, the report is the same.
    calls = _spies(monkeypatch)
    out = tmp_path / "out_same"
    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(work)], site=small_site) == 0
    assert all(not v for v in calls.values()), calls
    again = _read(out)
    assert again["report"]["meta"]["resumed_stages"] == list(run_discovery.STAGES)
    assert _stable(again["report"]) == _stable(_done(fresh_run)["report"])
    assert again["tests"] == _done(fresh_run)["tests"] and again["markdown"] == _done(fresh_run)["markdown"]

    # One stage file with another key: only that stage is computed again.
    events_file = work / "events.json"
    stored = json.loads(events_file.read_text())
    stored["input_key"] = "0" * 64
    events_file.write_text(json.dumps(stored))
    for v in calls.values():
        v.clear()
    assert run_discovery.main(["--out-dir", str(tmp_path / "out_events"), "--work-dir", str(work)],
                              site=small_site) == 0
    assert len(calls["events.run"]) == 1, calls
    assert all(not v for k, v in calls.items() if k != "events.run"), calls
    assert json.loads(events_file.read_text())["input_key"] == keys_before["events"]

    # One params value changed: every key changes and every stage is computed again.
    monkeypatch.setattr(params, "SUGGESTIVE_P", params.SUGGESTIVE_P / 2)
    for v in calls.values():
        v.clear()
    assert run_discovery.main(["--out-dir", str(tmp_path / "out_changed"), "--work-dir", str(work)],
                              site=small_site) == 0
    for label in ("association.run", "direction.run", "conditional.run", "events.run", "nulls.apply_fdr",
                  "nulls.null_site", "links.build_links"):
        assert calls[label], (label, calls)
    keys_after = {s: json.loads((work / f"{s}.json").read_text())["input_key"] for s in run_discovery.STAGES}
    assert all(keys_after[s] != keys_before[s] for s in run_discovery.STAGES)
    changed = _read(tmp_path / "out_changed")["report"]
    assert changed["meta"]["resumed_stages"] == []
    assert changed["meta"]["params"]["SUGGESTIVE_P"] == params.SUGGESTIVE_P


def test_reports_are_identical_with_one_and_two_jobs(tmp_path, fresh_run, small_site):
    out = tmp_path / "out2"
    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(tmp_path / "work2"), "--jobs", "2"],
                              site=small_site) == 0
    two = _read(out)
    one = _done(fresh_run)
    assert two["report"]["meta"]["jobs"] == 2 and one["report"]["meta"]["jobs"] == 1
    assert two["report"]["meta"]["resumed_stages"] == []
    assert _stable(two["report"]) == _stable(one["report"])
    assert two["tests"] == one["tests"]
    assert two["prep"] == one["prep"]
    assert two["markdown"] == one["markdown"]


# --------------------------------------------------------------------------- #
# Null site and what may be written
# --------------------------------------------------------------------------- #


def test_null_site_is_reported_beside_the_real_site(fresh_run, report, small_site):
    tests = _done(fresh_run)["tests"]
    real = [Cell.from_json(c) for c in tests["cells"]]
    null = [Cell.from_json(c) for c in tests["null_site_cells"]]
    primary = [links.primary_stratum(p) for p in SITE_PERIODS]
    assert {c.stratum for c in null} == set(primary)
    assert {c.method for c in null} == set(run_discovery.NULL_SITE_METHODS)
    pairs = len(SITE_KEYS) * (len(SITE_KEYS) - 1) // 2
    assert len(null) == pairs * 2 * (1 + 1 + 2 + 2)

    block = report["null_site"]
    assert block["strata"] == primary and block["methods"] == list(run_discovery.NULL_SITE_METHODS)
    same = [c for c in real if c.method in run_discovery.NULL_SITE_METHODS and c.stratum in primary]
    for side, cells in (("real_site", same), ("null_site", null)):
        tested = [c for c in cells if c.status == nulls.TESTED]
        assert tested
        assert block[side]["tested_cells"] == len(tested)
        assert block[side]["significant_cells"] == sum(c.significant for c in tested)
        assert block[side]["pairs_with_significant_cell"] == len({links.pair_of(c) for c in tested if c.significant})
        assert block[side]["pairs_found"] == sum(d["found"] for d in links.pair_decisions(cells))
    # The real site's figures are the real site's: its planted links are found there, not on the null site.
    assert block["real_site"]["pairs_found"] > block["null_site"]["pairs_found"]
    real_t = next(c for c in real if (c.method, c.a, c.b, c.stratum) == ("xcorr", "light", "temperature", "A|all|all"))
    null_t = next(c for c in null if (c.method, c.a, c.b, c.stratum) == ("xcorr", "light", "temperature", "A|all|all"))
    assert real_t.T > null_t.T
    # Beside each other in the headline and in the Markdown's first line.
    head = report["headline"]["null_site"]
    for side in ("real_site", "null_site"):
        for key in ("significant_cells", "pairs_with_significant_cell", "pairs_found"):
            assert head[side][key] == block[side][key]
    first = _done(fresh_run)["markdown"].splitlines()[0]
    assert f"real site {block['real_site']['pairs_found']} pairs found" in first
    assert f"null site {block['null_site']['pairs_found']} pairs found" in first


def _all_keys(node) -> set[str]:
    if isinstance(node, dict):
        out = {str(k) for k in node}
        for v in node.values():
            out |= _all_keys(v)
        return out
    if isinstance(node, list):
        out = set()
        for v in node:
            out |= _all_keys(v)
        return out
    return set()


def test_report_holds_no_level(fresh_run, small_site):
    outputs = _done(fresh_run)
    assert small_site.dark_level is not None and small_site.light_key == "light"
    for name in ("report", "tests", "prep"):
        doc = outputs[name]
        assert run_discovery.forbidden_keys(doc) == [], name
        keys = _all_keys(doc)
        assert keys, name
        assert not keys & run_discovery.FORBIDDEN_KEYS, (name, keys & run_discovery.FORBIDDEN_KEYS)
        assert not any("dark" in k for k in keys), name
    meta = outputs["report"]["meta"]
    assert meta["light"] == {"key": "light", "role": "exogenous_weather"}
    assert "dark" not in json.dumps(meta)
    # No series: no list of numbers in any file comes near the length of the frame (a day is 288 samples).
    n = len(small_site.levels)

    def longest_numbers(node) -> int:
        if isinstance(node, dict):
            return max([longest_numbers(v) for v in node.values()] or [0])
        if isinstance(node, list):
            own = len(node) if node and all(isinstance(v, (int, float)) for v in node) else 0
            return max([own] + [longest_numbers(v) for v in node])
        return 0

    assert longest_numbers(outputs["tests"]) > 0  # the scan sees the surrogate shift lists
    for name in ("report", "tests", "prep"):
        assert longest_numbers(outputs[name]) < 288 < n, name


def test_runner_raises_on_a_forbidden_key(monkeypatch, tmp_path, fresh_run, small_site):
    assert run_discovery.forbidden_keys({"a": [{"values": [1]}, {"b": {"dark_level": 1.0}}]}) == [
        "$.a[0].values", "$.a[1].b.dark_level"]
    assert run_discovery.forbidden_keys({"r_max": 0.4, "null_mean": 0.1, "minutes": 5}) == []
    for key in run_discovery.FORBIDDEN_KEYS:
        assert run_discovery.forbidden_keys({"x": {key: 0}}) == [f"$.x.{key}"]

    work = tmp_path / "work"
    shutil.copytree(fresh_run[1], work)
    original = run_discovery.catalogue_block
    monkeypatch.setattr(run_discovery, "catalogue_block", lambda: {**original(), "dark_level": 3.0})
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="dark_level"):
        run_discovery.main(["--out-dir", str(out), "--work-dir", str(work)], site=small_site)
    assert _files(out) == []


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #


def test_markdown_order_and_unverified_second_line(fresh_run, report):
    md = _done(fresh_run)["markdown"]
    lines = md.splitlines()
    counts = review_counts()
    n, m = counts["unreviewed"], sum(counts.values())
    assert n > 0
    assert lines[1] == f"catalogue {CATALOGUE_VERSION}: UNVERIFIED, {n} of {m} entries unreviewed"
    assert lines[0].startswith("Relation discovery (ADR-092), headline: links found ")
    positions = [lines.index(s) for s in report_markdown.SECTIONS]
    assert positions == sorted(positions) and positions[0] > 1
    assert re.search(r"\b(recommend\w*|conclu\w*|we suggest|should)\b", md, flags=re.I) is None
    assert re.search(r"\b(met|not met|pass mark: (yes|no))\b", md.replace("not a pass mark", ""), flags=re.I) is None

    reviewed = copy.deepcopy(report)
    reviewed["catalogue"].update(unverified=False, unreviewed=0, reviewed_on="2027-01-05")
    second = report_markdown.render_markdown(reviewed).splitlines()[1]
    assert second == f"catalogue {CATALOGUE_VERSION}: REVIEWED on 2027-01-05, 0 of {m} entries unreviewed"


def _table_rows(md: str, section: str) -> list[list[str]]:
    lines = md.splitlines()
    start = lines.index(section)
    rows = []
    for ln in lines[start + 1:]:
        if ln.startswith("## "):
            break
        if ln.startswith("|") and not ln.startswith("|---"):
            rows.append([c.strip() for c in ln.strip("|").split(" | ")])
    return rows


def test_markdown_figures_equal_the_json(fresh_run, report):
    md = _done(fresh_run)["markdown"]
    fmt = report_markdown.fmt

    rows = _table_rows(md, "## Links")
    header, body = rows[0], rows[1:]
    assert header == list(report_markdown.LINK_COLUMNS)
    assert len(body) == len(report["links"]) > 0
    col = {name: i for i, name in enumerate(header)}
    for row, link in zip(body, report["links"]):
        assert (row[col["a"]], row[col["b"]]) == (link["a"], link["b"])
        assert row[col["confidence"]] == link["grade"]
        assert row[col["label (catalogue id)"]].split(" ")[0] == link["physics"]["label"]
        for ident in link["physics"]["catalogue_ids"]:
            assert ident in row[col["label (catalogue id)"]]
        for key in ("r_A", "r_B", "mi_A", "mi_B"):
            assert row[col[key]] == fmt(link["strength"][key]), key
        assert row[col["pair_q"]] == fmt(link["pair_q"], 4)
        assert row[col["lag (min)"]].split(" ")[0] == fmt(link["lag"]["minutes"])
        assert row[col["direction"]] == link["direction"]
        assert row[col["families"]] == ", ".join(link["families"])
        assert row[col["replicated"]].startswith(f"yes ({len(link['replicated_cells'])}:")
    grades = dict(r for r in _table_rows(md, "## Headline counts")[1:] if r[0] in report["headline"]["links_per_grade"]
                  and len(r) == 2)
    assert {g: int(v) for g, v in grades.items()} == report["headline"]["links_per_grade"]

    headline = _table_rows(md, "## Headline counts")
    readings = {r[0]: (int(r[1]), int(r[2])) for r in headline if len(r) == 3 and r[1].isdigit()
                and r[0] in ("pairs found (§5.1)", "significant cells", "tested cells")}
    ns = report["null_site"]
    assert readings["pairs found (§5.1)"] == (ns["real_site"]["pairs_found"], ns["null_site"]["pairs_found"])
    assert readings["significant cells"] == (ns["real_site"]["significant_cells"], ns["null_site"]["significant_cells"])
    assert readings["tested cells"] == (ns["real_site"]["tested_cells"], ns["null_site"]["tested_cells"])

    strata = _table_rows(md, "## Found links per stratum")[1:]
    assert len(strata) == len(report["per_stratum"])
    for row, (sid, value) in zip(strata, report["per_stratum"].items()):
        assert row[0] == sid.replace("|", "/")
        assert (int(row[1]), int(row[2]), int(row[3])) == (
            value["found_links_significant"], value["tested_cells"], value["significant_cells"])

    sugg = _table_rows(md, "## Suggestive pairs")[1:]
    assert len(sugg) == len(report["suggestive"]) == report["headline"]["suggestive"]
    for row, s in zip(sugg, report["suggestive"]):
        assert (row[0], row[1], row[2], row[3], row[4]) == (
            s["a"], s["b"], ", ".join(s["basis"]), fmt(s["pair_p"], 4), fmt(s["pair_q"], 4))
    missed = _table_rows(md, "## Catalogue hypotheses not found")[1:]
    assert [(r[0], r[1], r[2]) for r in missed] == [(m["driver"], m["response"], m["relation_id"])
                                                     for m in report["missed"]]
    units = [r for r in _table_rows(md, "## Prep") if len(r) == 7][1:]
    assert [r[0] for r in units] == [r["key"] for r in report["prep_counts"]["unit_table"]]


# --------------------------------------------------------------------------- #
# check_report
# --------------------------------------------------------------------------- #


def test_check_report_passes_on_a_fresh_report(fresh_run, report):
    assert check_report.check(report) == []
    path = fresh_run[0] / run_discovery.OUT_FILES["report"]
    assert check_report.main([str(path)]) == 0
    env = {k: v for k, v in __import__("os").environ.items() if k != run_discovery.TENANT_ENV}
    done = subprocess.run([sys.executable, "-m", "tests.research.relation_discovery.check_report", str(path)],
                          cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout + done.stderr


def _grade_flipped(report: dict) -> dict:
    """A link's grade changed, with the headline counts moved with it: only the grade rule can see it."""
    edited = copy.deepcopy(report)
    link = edited["links"][0]
    old = link["grade"]
    new = "medium" if old == "high" else "high"
    link["grade"] = new
    head = edited["headline"]
    head["links_per_grade"][old] -= 1
    head["links_per_grade"][new] += 1
    per = head["links_per_label_and_grade"][link["physics"]["label"]]
    per[old] -= 1
    per[new] += 1
    return edited


def test_check_report_fails_on_an_edited_count_or_grade(tmp_path, capsys, report):
    edits = {
        "links_found": lambda r: r["headline"].__setitem__("links_found", r["headline"]["links_found"] + 1),
        "links_per_grade": lambda r: r["headline"]["links_per_grade"].__setitem__(
            "medium", r["headline"]["links_per_grade"]["medium"] + 1),
        "suggestive": lambda r: r["headline"].__setitem__("suggestive", r["headline"]["suggestive"] + 1),
        "missed": lambda r: r["headline"].__setitem__("missed", r["headline"]["missed"] - 1),
        "found_links_significant": lambda r: r["per_stratum"]["A|all|all"].__setitem__(
            "found_links_significant", r["per_stratum"]["A|all|all"]["found_links_significant"] + 1),
        "pair_q": lambda r: r["links"][0].__setitem__("pair_q", 0.5),
        "forbidden key": lambda r: r["meta"].__setitem__("dark_level", 1.0),
        "top-level keys": lambda r: r.pop("limits"),
    }
    for needle, edit in edits.items():
        edited = copy.deepcopy(report)
        edit(edited)
        problems = check_report.check(edited)
        assert problems and any(needle in p for p in problems), (needle, problems)

    flipped = _grade_flipped(report)
    problems = check_report.check(flipped)
    assert len(problems) == 1 and "grade" in problems[0] and "recomputed" in problems[0], problems

    not_replicated = copy.deepcopy(report)
    two_families = next(lk for lk in not_replicated["links"] if len(lk["families"]) >= 2)
    two_families["replicated"] = False
    problems = check_report.check(not_replicated)
    assert len(problems) == 1 and "recomputed 'medium'" in problems[0], problems

    path = tmp_path / "edited.json"
    path.write_text(json.dumps(flipped), encoding="utf-8")
    capsys.readouterr()
    assert check_report.main([str(path)]) == 1
    out = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len(out) == 1 and "grade" in out[0], out


def test_expected_grade_reads_the_table():
    assert check_report.expected_grade(["association", "direction"], True) == "high"
    assert check_report.expected_grade(["association"], True) == "medium"
    assert check_report.expected_grade(["association", "controller"], False) == "medium"
    assert check_report.expected_grade(["association"], False) == "low"
    assert check_report.expected_grade([], True) is None
    for fams in (["association"], ["association", "direction"], ["association", "direction", "controller"]):
        assert check_report.expected_grade(fams, True) == links.grade(fams, True)


# --------------------------------------------------------------------------- #
# ADR-092 D9
# --------------------------------------------------------------------------- #

BANNED_IMPORTS = ("src.api.services.llm", "anthropic", "openai", "httpx", "requests")


def _banned(name: str) -> bool:
    return any(name == b or name.startswith(b + ".") for b in BANNED_IMPORTS)


def test_no_module_imports_an_llm_or_http_client():
    files = sorted(PACKAGE.glob("*.py"))
    assert len(files) >= 12 and PACKAGE / "run_discovery.py" in files
    seen_imports = 0
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            else:
                continue
            seen_imports += 1
            assert not any(_banned(n) for n in names), (path.name, names)
    assert seen_imports > 50
    # The scan itself can see a banned import.
    assert _banned("httpx") and _banned("src.api.services.llm.client") and not _banned("requests_toolbelt")
