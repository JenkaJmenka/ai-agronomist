"""Tests of the relation-discovery runner, its Markdown and check_report (ADR-092 §5.6, §5.7, §6, §7; SRD-7).

No tenant data. The runs use a prebuilt synthetic site (``synthetic.synthetic_site``, five of its
channels, two periods of 22 days) passed through the ``site`` seam, with ``params.N_SURROGATES``
monkeypatched to a small count inside the tests only. The file paths (blocked, unit check, preflight)
use a synthetic CSV written by ``tests.research.injection.corpus.write_raw_csv`` from the committed
fixture ``tests/fixtures/native_july_clearsky.csv``, re-dated and repeated.

Every run fixes the git answer (``CLEAN_GIT``, ADR-092 §16.4): a run on a tree with tracked changes may not
resume, so without it the resume tests would depend on the state of the checkout they run in.
``test_git_meta_answers_from_the_checkout`` calls the real ``git_meta``.
"""

from __future__ import annotations

import ast
import copy
import dataclasses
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
CLEAN_GIT = {"commit": "0" * 40, "commit_date": "2026-12-22T00:00:00+00:00", "tracked_changes_at_run": False}
REAL_GIT_META = run_discovery.git_meta


# --------------------------------------------------------------------------- #
# Helpers and fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture(autouse=True)
def _few_surrogates(monkeypatch):
    """Small surrogate counts, inside the tests only."""
    monkeypatch.setattr(params, "N_SURROGATES", TEST_SURROGATES)


@pytest.fixture(autouse=True)
def _clean_git(monkeypatch):
    """A known-clean git answer for every run (ADR-092 §16.4); a test that needs another one patches again."""
    monkeypatch.setattr(run_discovery, "git_meta", lambda: dict(CLEAN_GIT))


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
    """Spies on the stage computations of ``SPIED``.

    The null-site block reads both sides under its own BH family (``run_discovery.comparison_cells``, ADR-092
    §16.1), which calls ``nulls.apply_fdr`` each time a report is built, on a resume too. That call is part of
    the report, not of a stage, so it is not recorded; every other call of ``nulls.apply_fdr`` is.
    """
    calls: dict[str, list] = {}
    in_comparison: list[int] = []
    for module, name in SPIED:
        original = getattr(module, name)
        label = f"{module.__name__.rsplit('.', 1)[-1]}.{name}"
        calls[label] = []

        def spy(*args, _original=original, _label=label, **kwargs):
            if not (_label == "nulls.apply_fdr" and in_comparison):
                calls[_label].append(1)
            return _original(*args, **kwargs)

        monkeypatch.setattr(module, name, spy)

    original_comparison = run_discovery.comparison_cells

    def comparison(*args, **kwargs):
        in_comparison.append(1)
        try:
            return original_comparison(*args, **kwargs)
        finally:
            in_comparison.pop()

    monkeypatch.setattr(run_discovery, "comparison_cells", comparison)
    return calls


def _temp_dirs(monkeypatch, parent: Path, seed: Path | None = None) -> list[Path]:
    """``tempfile.mkdtemp`` of the runner made under ``parent``; with ``seed`` the new directory starts as a copy
    of it (a resume: nothing is computed). Returns the list of the paths mkdtemp returned."""
    made: list[Path] = []
    real_mkdtemp = run_discovery.tempfile.mkdtemp

    def mkdtemp(*args, **kwargs):
        path = real_mkdtemp(*args, dir=str(parent), **kwargs)
        if seed is not None:
            shutil.copytree(seed, path, dirs_exist_ok=True)
        made.append(Path(path))
        return path

    monkeypatch.setattr(run_discovery.tempfile, "mkdtemp", mkdtemp)
    return made


def _stdout_lines(captured) -> list[str]:
    return [ln for ln in captured.out.splitlines() if ln.strip()]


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
            mp.setattr(run_discovery, "git_meta", lambda: dict(CLEAN_GIT))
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
    # A run prints its work directory first (ADR-092 §16.4); the prep block comes after it.
    assert lines and lines[0] == f"work-dir: {tmp_path / 'work'} (given)", lines
    lines = lines[1:]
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


def test_build_from_file_fetches_the_inventory_rows_once_and_passes_them_on(monkeypatch, synthetic_csv):
    """ADR-092 §16.5 (review N4): the rows are fetched once and handed to ``prep.build_site``; no attribute of
    ``inventory`` is replaced on the way."""
    inv = run_discovery.inventory
    fetched: list[tuple[list[str], object]] = []
    built: list[dict] = []
    real_rows, real_build = inv.site_rows, prep.build_site

    def rows_spy(paths):
        rows = real_rows(paths)
        fetched.append(([str(p) for p in paths], rows))
        return rows

    def build_spy(*args, **kwargs):
        built.append(dict(kwargs, _args=args))
        return real_build(*args, **kwargs)

    monkeypatch.setattr(inv, "site_rows", rows_spy)
    monkeypatch.setattr(prep, "build_site", build_spy)
    site, nodes = run_discovery.build_from_file(synthetic_csv)

    assert len(fetched) == 1, fetched
    paths, rows = fetched[0]
    assert paths == [str(synthetic_csv)]
    assert rows
    assert len(built) == 1 and built[0].get("inventory_rows") is rows, built
    assert nodes and nodes == inv.nodes(rows)
    assert inv.site_rows is rows_spy  # nothing swapped the module attribute
    assert site.channels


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


def test_default_work_dir_is_printed_and_removed_after_the_run(monkeypatch, tmp_path, capsys, fresh_run,
                                                              small_site):
    # The temp dir starts as a copy of the fresh work directory: a resume, so the run computes nothing.
    made = _temp_dirs(monkeypatch, tmp_path, seed=fresh_run[1])
    out = tmp_path / "out"
    assert run_discovery.main(["--out-dir", str(out)], site=small_site) == 0
    lines = _stdout_lines(capsys.readouterr())
    assert len(made) == 1 and not run_discovery.inside_repository(made[0])
    assert lines[0] == f"work-dir: {made[0]} (temporary)", lines
    assert f"work-dir: removed {made[0]}" in lines, lines
    assert lines.index(f"work-dir: removed {made[0]}") > 0
    assert _files(out) == sorted(run_discovery.OUT_FILES.values())
    assert _stable(_read(out)["report"]) == _stable(_done(fresh_run)["report"])
    assert not made[0].exists()


def test_default_work_dir_is_kept_when_the_run_crashes(monkeypatch, tmp_path, capsys, small_site):
    made = _temp_dirs(monkeypatch, tmp_path)

    def broken(*args, **kwargs):
        raise RuntimeError("the first method stage failed")

    monkeypatch.setattr(association, "run", broken)
    with pytest.raises(RuntimeError, match="first method stage failed"):
        run_discovery.main(["--out-dir", str(tmp_path / "out")], site=small_site)
    lines = _stdout_lines(capsys.readouterr())
    assert len(made) == 1 and lines[0] == f"work-dir: {made[0]} (temporary)", lines
    kept = Path(lines[0].split(" ", 1)[1].rsplit(" (", 1)[0])
    assert kept == made[0] and kept.is_dir()
    assert _files(kept) == ["prep.json"]
    assert not any(ln.startswith("work-dir: removed") for ln in lines), lines
    assert _files(tmp_path / "out") == []


def test_default_work_dir_is_removed_when_the_run_stops(monkeypatch, tmp_path, capsys, small_site):
    made = _temp_dirs(monkeypatch, tmp_path)
    monkeypatch.setattr(params, "PREFLIGHT_MAX_HOURS", 1e-9)
    assert run_discovery.main(["--out-dir", str(tmp_path / "out")], site=small_site) == run_discovery.EXIT_STOP
    captured = capsys.readouterr()
    lines = _stdout_lines(captured)
    assert len(made) == 1 and lines[0] == f"work-dir: {made[0]} (temporary)", lines
    named = Path(lines[0].split(" ", 1)[1].rsplit(" (", 1)[0])
    assert named == made[0] and not named.exists()
    assert f"work-dir: removed {made[0]}" in lines, lines
    assert any(ln.startswith("stop:") for ln in captured.err.splitlines()), captured.err
    assert _files(tmp_path / "out") == []


def test_given_work_dir_is_printed_and_kept(tmp_path, capsys, fresh_run, small_site):
    work = tmp_path / "work"
    shutil.copytree(fresh_run[1], work)
    out = tmp_path / "out"
    assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(work)], site=small_site) == 0
    lines = _stdout_lines(capsys.readouterr())
    assert lines[0] == f"work-dir: {work} (given)", lines
    assert not any(ln.startswith("work-dir: removed") for ln in lines), lines
    assert sorted(p.stem for p in work.glob("*.json")) == sorted(run_discovery.STAGES)
    assert _files(out) == sorted(run_discovery.OUT_FILES.values())


def test_input_key_includes_the_tracked_changes_state():
    sha, commit = "a" * 64, "b" * 40
    keys = {state: run_discovery.input_key(sha, commit, state, "association") for state in (False, True, None)}
    assert all(len(k) == 64 for k in keys.values())
    assert len(set(keys.values())) == 3, keys
    assert run_discovery.input_key(sha, commit, False, "association") == keys[False]


def test_resume_is_refused_unless_the_tree_is_known_clean(monkeypatch, tmp_path, capsys, fresh_run, small_site):
    work = tmp_path / "work"
    shutil.copytree(fresh_run[1], work)
    before = {p.name: p.read_bytes() for p in work.iterdir()}
    assert sorted(Path(n).stem for n in before) == sorted(run_discovery.STAGES)
    calls = _spies(monkeypatch)
    for state in (True, None):
        monkeypatch.setattr(run_discovery, "git_meta", lambda s=state: {**CLEAN_GIT, "tracked_changes_at_run": s})
        out = tmp_path / f"out_{state}"
        assert run_discovery.main(["--out-dir", str(out), "--work-dir", str(work)], site=small_site) == \
            run_discovery.EXIT_BLOCKED, state
        blocked = [ln for ln in _lines(capsys.readouterr()) if ln.startswith("blocked:")]
        assert len(blocked) == 1 and "tracked changes" in blocked[0] and "work directory" in blocked[0], blocked
        assert all(not v for v in calls.values()), (state, calls)
        assert _files(out) == []
        assert {p.name: p.read_bytes() for p in work.iterdir()} == before, state

    # The same work directory on a clean tree resumes: the refusal is about the tree, not the directory.
    monkeypatch.setattr(run_discovery, "git_meta", lambda: dict(CLEAN_GIT))
    assert run_discovery.main(["--out-dir", str(tmp_path / "out_clean"), "--work-dir", str(work)],
                              site=small_site) == 0
    assert all(not v for v in calls.values()), calls


def test_edited_tree_with_an_empty_work_dir_is_not_blocked(monkeypatch, tmp_path, capsys, small_site):
    monkeypatch.setattr(run_discovery, "git_meta", lambda: {**CLEAN_GIT, "tracked_changes_at_run": True})
    monkeypatch.setattr(params, "PREFLIGHT_MAX_HOURS", 1e-9)
    work = tmp_path / "work"
    work.mkdir()
    assert run_discovery.main(["--out-dir", str(tmp_path / "out"), "--work-dir", str(work)], site=small_site) == \
        run_discovery.EXIT_STOP
    lines = _lines(capsys.readouterr())
    assert not any(ln.startswith("blocked:") for ln in lines), lines
    assert lines[-1].startswith("stop:"), lines


def test_git_meta_answers_from_the_checkout(monkeypatch):
    """The real ``git_meta`` (every other test fixes its answer): the checkout's commit and tracked changes, or
    None for each when git does not answer."""
    def git(*args):
        done = subprocess.run(["git", *args], cwd=run_discovery.REPO_ROOT, capture_output=True, text=True,
                              check=False)
        return done.stdout.strip() if done.returncode == 0 else None

    status = git("status", "--porcelain", "--untracked-files=no")
    meta = REAL_GIT_META()
    assert set(meta) == {"commit", "commit_date", "tracked_changes_at_run"}
    assert meta["commit"] == git("rev-parse", "HEAD")
    assert meta["tracked_changes_at_run"] == (None if status is None else bool(status))
    monkeypatch.setattr(run_discovery, "GIT", "git-that-does-not-exist-srd9")
    assert REAL_GIT_META() == {"commit": None, "commit_date": None, "tracked_changes_at_run": None}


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
    # ADR-092 §16.1: both sides under one BH family, per method and period over the tested cells of these methods
    # in the primary strata; the q-values of the main BH (all nine strata of a period) are not used.
    for side, given in (("real_site", real), ("null_site", null)):
        cells = nulls.apply_fdr([c for c in given if c.method in run_discovery.NULL_SITE_METHODS
                                 and c.stratum in primary])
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
    # The report names the family, in the JSON and in the Markdown's headline section.
    family = block["bh_family"]
    assert isinstance(family, str) and family.strip()
    md = _done(fresh_run)["markdown"]
    head_section = md.split("## Headline counts", 1)[1].split("\n## ", 1)[0]
    assert family in head_section


def _made_up(method: str, a: str, b: str, stratum: str, p_tail: float) -> Cell:
    return Cell(method=method, a=a, b=b, directed=False, period=stratum.split("|")[0], stratum=stratum,
                status=nulls.TESTED, T=1.0, sign=1, lag_minutes=0, n=100, n_surrogates=TEST_SURROGATES, p_tail=p_tail)


def test_null_site_comparison_uses_one_bh_family_on_both_sides():
    """ADR-092 §16.1 (review F1), on made-up cells: the block reads the real site's primary-stratum cells under BH
    over the comparison family, not with the flags of the main BH (all strata of a period) they arrive with."""
    method = "xcorr"
    assert method in run_discovery.NULL_SITE_METHODS
    keys = ("k1", "k2", "k3", "k4", "k5")
    pairs = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:]]
    other = [f"A|{season}|{light}" for season in params.SEASONS for light in ("all", "day", "night")
             if (season, light) != ("all", "all")]
    assert len(other) == 8
    primary = ["A|all|all", "B|all|all"]
    target = pairs[0]
    null_cells = [_made_up(method, a, b, s, 0.5) for (a, b) in pairs[:3] for s in primary]

    def reading(real_cells):
        fdr = nulls.apply_fdr(real_cells)  # as the fdr stage does: BH over all strata of a period
        flag = next(c for c in fdr if (c.a, c.b, c.stratum) == (*target, "A|all|all")).significant
        block = run_discovery.null_site_block(fdr, nulls.apply_fdr(null_cells), primary)
        return flag, block

    # Case 1: large p_tail in the other strata of A hide the target in the all-strata family; alone in the
    # primary family of (xcorr, A) it is significant.
    case1 = [_made_up(method, *target, "A|all|all", 0.02)]
    case1 += [_made_up(method, *target, s, 0.9) for s in other]
    flag, block = reading(case1)
    assert flag is False
    assert block["real_site"]["tested_cells"] == 1
    assert block["real_site"]["significant_cells"] == 1
    assert block["real_site"]["pairs_with_significant_cell"] == 1

    # Case 2: many tiny p_tail in the other strata of A lift the target in the all-strata family; in the primary
    # family, beside three cells with large p_tail, it is not significant.
    case2 = [_made_up(method, *target, "A|all|all", 0.04)]
    case2 += [_made_up(method, *pairs[k], "A|all|all", 0.9) for k in (1, 2, 3)]
    case2 += [_made_up(method, *pair, s, 1e-6) for pair in pairs for s in other][:30]
    flag, block = reading(case2)
    assert flag is True
    assert block["real_site"]["tested_cells"] == 4
    assert block["real_site"]["significant_cells"] == 0
    assert block["real_site"]["pairs_with_significant_cell"] == 0

    # The null side goes through the same rule: its flags are recomputed too, whatever they arrive with.
    marked = [dataclasses.replace(c, q=0.0, significant=True) for c in null_cells]
    assert run_discovery.null_site_block(case2, marked, primary)["null_site"]["significant_cells"] == 0
    assert [c.significant for c in run_discovery.comparison_cells(marked, primary)] == [False] * len(marked)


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


REVIEW_LIMITS = ("granger_order_outside_null", "event_windows_overlap", "null_site_weekly_rhythm",
                 "null_site_family")


def test_limits_hold_the_review_limits(fresh_run, report, small_site):
    """ADR-092 §16.3, §16.6: the four limits of the review are always listed and printed."""
    md = _done(fresh_run)["markdown"]
    limits_section = md.split("## Limits", 1)[1]
    by_id = {item["id"]: item["text"] for item in report["limits"]}
    for ident in REVIEW_LIMITS:
        assert ident in by_id, (ident, sorted(by_id))
        text = by_id[ident]
        assert isinstance(text, str) and text.strip(), ident
        assert f"- {text}" in limits_section, ident
    # The small site's five shifts are distinct modulo its 22-day periods: no collision.
    for period in SITE_PERIODS:
        days = small_site.blocks[(period, "all")].block_days
        assert days == 22
        residues = [params.null_site_shift_days(i) % days for i in range(len(SITE_KEYS))]
        assert len(set(residues)) == len(SITE_KEYS), residues
    assert "null_site_shift_collision" not in by_id, sorted(by_id)


def test_null_site_shift_collision_is_a_limit_when_two_shifts_coincide(small_site):
    """Two periods of 21 days: two pairs of the five channels share their null-site shift modulo 21, and the
    limit names both pairs (computed here from ``params.null_site_shift_days``)."""
    frame, channels, _ = synthetic.synthetic_site(start="2026-05-01", days=42, seed=6)
    keys = list(SITE_KEYS)
    periods = {"A": ("2026-05-01T00:00:00Z", "2026-05-22T00:00:00Z"),
               "B": ("2026-05-22T00:00:00Z", "2026-06-12T00:00:00Z")}
    site = prep.build_site(frame=frame[keys], channels=[c for c in channels if c.key in keys], periods=periods)
    order = sorted(site.levels.columns)
    expected = []
    for period in periods:
        days = site.blocks[(period, "all")].block_days
        assert days == 21
        residue = {k: params.null_site_shift_days(i) % days for i, k in enumerate(order)}
        expected += [(a, b) for i, a in enumerate(order) for b in order[i + 1:] if residue[a] == residue[b]]
    pairs = sorted(set(expected))
    assert len(pairs) == 2, pairs

    items = {item["id"]: item["text"] for item in run_discovery.limits(site, [])}
    assert "null_site_shift_collision" in items, sorted(items)
    text = items["null_site_shift_collision"]
    for a, b in pairs:
        assert f"{a} and {b}" in text, (a, b, text)
    for period in periods:
        assert f"period {period}" in text, text
    # The 22-day site of the other tests has none.
    assert "null_site_shift_collision" not in {i["id"] for i in run_discovery.limits(small_site, [])}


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

    path = tmp_path / "edited.json"
    path.write_text(json.dumps(flipped), encoding="utf-8")
    capsys.readouterr()
    assert check_report.main([str(path)]) == 1
    out = [ln for ln in capsys.readouterr().out.splitlines() if ln.strip()]
    assert len(out) == 1 and "grade" in out[0], out


def test_expected_grade_reads_the_amended_table():
    """ADR-092 §5.4 as amended (§15, §16.2): the grade comes from the families alone."""
    assert check_report.expected_grade(["association", "direction", "controller"]) == "high"
    assert check_report.expected_grade(["association", "direction"]) == "high"
    assert check_report.expected_grade(["direction", "direction", "controller"]) == "high"
    assert check_report.expected_grade(["association"]) == "medium"
    assert check_report.expected_grade(["controller", "controller"]) == "medium"
    assert check_report.expected_grade([]) is None
    for fams in (["association"], ["controller"], ["association", "direction"],
                 ["association", "direction", "controller"]):
        assert check_report.expected_grade(fams) == links.grade(fams, True)
        assert check_report.expected_grade(fams) in links.GRADES


def test_check_report_flags_a_link_that_is_not_replicated_or_has_a_grade_outside_the_table(report):
    assert check_report.check(report) == []
    assert report["links"] and all(lk["replicated"] is True for lk in report["links"])

    # Every link, whatever its families, with replicated False gives a line about replicated.
    for i, lk in enumerate(report["links"]):
        edited = copy.deepcopy(report)
        edited["links"][i]["replicated"] = False
        problems = check_report.check(edited)
        assert problems and all("replicated" in p for p in problems), (i, lk["families"], problems)
        assert any(f"links[{i}]" in p for p in problems), problems

    # A link of the removed grade 'low', not replicated, with the headline counts edited to agree with it:
    # the counts agree, and the grade and replicated are still each a difference.
    edited = copy.deepcopy(report)
    link = edited["links"][0]
    old = link["grade"]
    link["grade"] = "low"
    link["replicated"] = False
    head = edited["headline"]
    head["links_per_grade"][old] -= 1
    head["links_per_grade"]["low"] = 1
    per = head["links_per_label_and_grade"][link["physics"]["label"]]
    per[old] -= 1
    per["low"] = 1
    problems = check_report.check(edited)
    assert not any(p.startswith("headline.") for p in problems), problems
    grade_lines = [p for p in problems if "grade 'low'" in p]
    replicated_lines = [p for p in problems if "replicated" in p and "grade 'low'" not in p]
    assert grade_lines and replicated_lines, problems
    assert any("not one of" in p for p in grade_lines), grade_lines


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
