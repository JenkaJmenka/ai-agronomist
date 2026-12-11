"""SiteRunDetector goes through the production path (ADR-030 §9.2, PR-12 acceptance 1).

One module fixture runs the whole path once on a synthetic 6-week frame with
spies on the production functions, and records what happened:

prepare(clean) -> alerts(clean) -> alerts(frozen) -> alerts(clean) again.

The frozen frame holds ``measured_pipe_1_temp`` at its onset value for 24 h on
both events of test week 25 (``channel_stuck``, jitter 0), via the product
fault wrappers.
"""

from __future__ import annotations

import datetime as dt
import subprocess
from types import SimpleNamespace

import pandas as pd
import pytest

from src.api.services import cold_run_upload as upload_mod
from src.api.services import site_detection_runner as runner_mod
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector
from tests.research.injection.detector_api import Detector
from tests.research.injection.metrics import hit_window
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, WEEK, week_start
from tests.research.product import product_faults as pf
from tests.research.product import site_run_detector as srd
from tests.research.product.conftest import PIPE_COL, SMALL_WEEKS, product_frame

FROZEN = "measured_pipe_1_temp"
FROZEN_VARIANT = pf.channel_stuck_variant(FROZEN, 24, 0.0)
FAULT_WEEK = 25
NON_CALIBRATION_WEEK = 2


class _Spies:
    def __init__(self, mp: pytest.MonkeyPatch) -> None:
        self.phase = "init"
        self.uploads: list[dict] = []
        self.runs: list[dict] = []
        self.calibrations: list[dict] = []
        self.stuck_calibrate: list[dict] = []
        real_upload = upload_mod.run_cold_run_upload
        real_run = runner_mod.run_site_detectors
        real_cal = runner_mod.calibrate_site_detectors
        real_stuck_cal = StuckTolerantDetector.calibrate
        spies = self

        async def upload_spy(**kw):
            spies.uploads.append({"phase": spies.phase, "persist_db": kw.get("persist_db") is not None})
            return await real_upload(**kw)

        async def run_spy(db, **kw):
            spies.runs.append({"phase": spies.phase, **kw})
            return await real_run(db, **kw)

        async def cal_spy(db, **kw):
            spies.calibrations.append({"phase": spies.phase, **kw})
            previous, spies.phase = spies.phase, "explicit_calibration"
            try:
                return await real_cal(db, **kw)
            finally:
                spies.phase = previous

        def stuck_cal_spy(self_, bound, frames, context=None):
            spies.stuck_calibrate.append(
                {
                    "phase": spies.phase,
                    "keys": sorted(pd.Timestamp(k) for k in frames),
                    "ranges": {pd.Timestamp(k): (f.index.min(), f.index.max(), len(f)) for k, f in frames.items()},
                }
            )
            return real_stuck_cal(self_, bound, frames, context=context)

        mp.setattr(upload_mod, "run_cold_run_upload", upload_spy)
        mp.setattr(runner_mod, "run_site_detectors", run_spy)
        mp.setattr(runner_mod, "calibrate_site_detectors", cal_spy)
        mp.setattr(StuckTolerantDetector, "calibrate", stuck_cal_spy)


def _frozen_frame(clean: pd.DataFrame, rows: list[dict]):
    pf.register_channel_stuck(rows)
    events = [e for e in pf.schedule_product_events(pf.CHANNEL_STUCK, FROZEN_VARIANT) if e.week == FAULT_WEEK]
    edited, report = pf.inject_product(clean, events, seed=0)
    return edited, events, report


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    clean = product_frame()
    with pytest.MonkeyPatch.context() as mp:
        mp.delenv("SITE_DETECTORS_ENABLED", raising=False)
        mp.delenv("SITE_INVENTORY_ENABLED", raising=False)
        spies = _Spies(mp)
        det = srd.SiteRunDetector(("stuck_tolerant",))
        try:
            spies.phase = "prepare"
            det.prepare(clean)
            scratch_dir = det.scratch_dir
            db_path = det.db_path
            db_existed = db_path.exists()
            rows_after_prepare = det.detector_rows()
            raw_clean = det.raw_rows()
            frozen, events, report = _frozen_frame(clean, rows_after_prepare)

            spies.phase = "alerts"
            clean_alerts = det.alerts(clean)
            replaced_clean = det.rows_replaced_last
            fault_alerts = det.alerts(frozen)
            replaced_fault = det.rows_replaced_last
            raw_fault = det.raw_rows()
            clean_again = det.alerts(clean)
            replaced_back = det.rows_replaced_last
            raw_back = det.raw_rows()
            rows_after_alerts = det.detector_rows()
        finally:
            # Closed before the tests run: test_adapter_leaves_no_scratch_file
            # checks that this deleted the scratch directory.
            det.close()
    # Patches are undone here; the spies keep what they recorded.
    yield SimpleNamespace(
        det=det, clean=clean, frozen=frozen, events=events, report=report, spies=spies,
        scratch_dir=scratch_dir, db_path=db_path, db_existed=db_existed,
        rows_after_prepare=rows_after_prepare, rows_after_alerts=rows_after_alerts,
        raw_clean=raw_clean, raw_fault=raw_fault, raw_back=raw_back,
        clean_alerts=clean_alerts, fault_alerts=fault_alerts, clean_again=clean_again,
        replaced=(replaced_clean, replaced_fault, replaced_back),
    )


def _in_window(alerts, channel, event):
    lo, hi = hit_window(event)
    return [a for a in alerts if a.channel == channel and lo <= a.timestamp <= hi]


def test_adapter_goes_through_upload_persistence_and_run_site_detectors(run) -> None:
    sp = run.spies
    assert isinstance(run.det, Detector)
    # The clean file went through run_cold_run_upload with persistence ...
    prep_uploads = [u for u in sp.uploads if u["phase"] == "prepare"]
    assert prep_uploads == [{"phase": "prepare", "persist_db": True}]
    # ... whose PR-6 upload trigger ran the site detectors on the stored rows.
    assert [r["trigger"] for r in sp.runs if r["phase"] == "prepare"] == ["upload"]
    assert len(run.raw_clean) == len(run.clean)
    # Every alerts() call ran run_site_detectors over the whole frame, calibrate=False.
    alert_runs = [r for r in sp.runs if r["phase"] == "alerts"]
    assert len(alert_runs) == 3
    ts = run.clean["Timestamp"]
    for r in alert_runs:
        assert r["calibrate"] is False
        assert r["span_start"] == ts.min().to_pydatetime()
        assert r["span_end"] == ts.max().to_pydatetime()
    # The freeze was injected on the pipe column only, on two events of week 25.
    assert len(run.events) == 2 and all(r.samples > 0 for r in run.report.events)
    changed = [c for c in run.clean.columns if not run.clean[c].equals(run.frozen[c])]
    assert changed == [PIPE_COL]
    # An alert on the frozen channel inside an event window, absent from the clean run.
    hit_events = [e for e in run.events if _in_window(run.fault_alerts, FROZEN, e)]
    assert hit_events, f"no {FROZEN} alert in the freeze windows: {run.fault_alerts}"
    for e in hit_events:
        assert not _in_window(run.clean_alerts, FROZEN, e)
    assert all(a.detector == "stuck_tolerant" for a in run.fault_alerts)


def test_calibration_uses_only_the_given_calibration_weeks(run) -> None:
    sp = run.spies
    expected_spans = [(week_start(k).to_pydatetime(), week_start(k + 1).to_pydatetime())
                      for k in CLEAN_WEEKS_CALIBRATION]
    assert len(sp.calibrations) == 1
    assert sp.calibrations[0]["clean_weeks"] == expected_spans
    explicit = [c for c in sp.stuck_calibrate if c["phase"] == "explicit_calibration"]
    assert explicit, "calibrate_site_detectors did not calibrate stuck_tolerant"
    calib_starts = {week_start(k) for k in CLEAN_WEEKS_CALIBRATION}
    # The full calibration of each binding sees exactly the 13 weeks (out-of-fold calls 12).
    assert max(len(c["keys"]) for c in explicit) == len(CLEAN_WEEKS_CALIBRATION)
    excluded = [week_start(NON_CALIBRATION_WEEK), week_start(FAULT_WEEK)]
    rows_seen = 0
    for c in explicit:
        assert set(c["keys"]) <= calib_starts
        for start, (lo, hi, n) in c["ranges"].items():
            if n:
                rows_seen += n
                assert start <= lo and hi < start + WEEK
                for ex in excluded:
                    assert not (ex <= lo < ex + WEEK)
    assert rows_seen > 0
    stuck_rows = [r for r in run.rows_after_prepare if r["detector_id"] == "stuck_tolerant"]
    assert stuck_rows
    for r in stuck_rows:
        assert r["calibrated_from"] == week_start(0).to_pydatetime()
        assert r["calibrated_to"] == week_start(25).to_pydatetime()
        assert r["clean_weeks_used"] == len(CLEAN_WEEKS_CALIBRATION)
        assert r["params"]["weeks"] == len(CLEAN_WEEKS_CALIBRATION)


def test_alerts_run_does_not_recalibrate(run) -> None:
    sp = run.spies
    # Calibration did happen (in prepare), so the spy can see one.
    assert [c for c in sp.stuck_calibrate if c["phase"] == "explicit_calibration"]
    assert [c for c in sp.stuck_calibrate if c["phase"] == "alerts"] == []
    assert [c for c in sp.calibrations if c["phase"] == "alerts"] == []
    assert [u for u in sp.uploads if u["phase"] == "alerts"] == []
    # The frozen frame changed the alerts, but not one site_detectors row.
    assert set(run.fault_alerts) != set(run.clean_alerts)
    assert run.rows_after_alerts == run.rows_after_prepare
    # Same rows, same frozen params -> the second clean run repeats the first.
    assert run.clean_again == run.clean_alerts


def test_row_replacement_restores_and_is_minimal(run) -> None:
    # Exactly the rows whose value the freeze changed (a held sample equal to its
    # original value is not rewritten), and no row on the clean run.
    changed = int((run.clean[PIPE_COL].to_numpy() != run.frozen[PIPE_COL].to_numpy()).sum())
    n_event_rows = sum(r.samples for r in run.report.events)
    assert 0 < changed <= n_event_rows
    assert run.replaced == (0, changed, changed)
    assert srd.reading_values(run.raw_fault) != srd.reading_values(run.raw_clean)
    assert srd.reading_values(run.raw_back) == srd.reading_values(run.raw_clean)


def test_row_replacement_equals_full_reupload(run) -> None:
    other = srd.SiteRunDetector()
    try:
        other.prepare(run.clean)
        assert other.raw_rows() == run.raw_clean
        other.reupload(run.frozen)
        reuploaded = other.raw_rows()
        # Nothing differs from what the re-upload stored, so this runs the
        # detectors on the re-uploaded rows.
        reupload_alerts = other.alerts(run.frozen)
        assert other.rows_replaced_last == 0
    finally:
        other.close()
    assert len(reuploaded) == len(run.clean)
    # Same rows: timestamps, source and every reading value ...
    assert srd.reading_values(reuploaded) != srd.reading_values(run.raw_clean)
    assert srd.reading_values(reuploaded) == srd.reading_values(run.raw_fault)
    # ... and the only other difference is the upload's own scoring tags.
    for (_, _, a), (_, _, b) in zip(reuploaded, run.raw_fault):
        diff = {k for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
        assert diff <= srd.UPLOAD_SCORE_KEYS, diff
    # The site detectors see the same input either way.
    assert reupload_alerts
    assert reupload_alerts == run.fault_alerts


def _repo_untracked() -> set[str]:
    out = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--ignored"],
        cwd=srd.REPO_ROOT, capture_output=True, text=True, check=True,
    ).stdout
    return {line[3:] for line in out.splitlines()}


def test_adapter_leaves_no_scratch_file(run) -> None:
    # The module run: its database existed outside the repository and is gone.
    assert run.db_existed
    assert not run.db_path.resolve().is_relative_to(srd.REPO_ROOT)
    assert not run.scratch_dir.exists()
    # A fresh run, and a failing one, leave nothing behind either.
    before = _repo_untracked()
    with srd.SiteRunDetector() as det:
        det.prepare(product_frame(weeks=SMALL_WEEKS))
        scratch = det.scratch_dir
        assert det.db_path.exists() and det.db_path.stat().st_size > 0
        assert sorted(p.name for p in scratch.iterdir()) == ["scratch.sqlite"]
    assert not scratch.exists()
    with pytest.raises(Exception):
        with srd.SiteRunDetector() as bad:
            bad.prepare(pd.DataFrame({"no_time": [1.0, 2.0]}))
    assert bad.scratch_dir is None
    assert {p for p in _repo_untracked() - before if "pr12" in p or p.endswith((".sqlite", ".csv"))} == set()


def test_bindings_report_settings_not_reading_values(run) -> None:
    # The run's detector is closed; rebuild the report view from the stored rows.
    det = srd.SiteRunDetector(("stuck_tolerant",))
    det.detector_rows = lambda detector_id=None: run.rows_after_prepare  # type: ignore[method-assign]
    bindings = det.bindings()
    assert {b["binding_key"] for b in bindings} == {
        "temperature", "humidity", "measured_plant_temp", FROZEN,
    }
    forbidden = {"noise_floor", "diff_robust_std", "smallest_step", "tolerance", "dwell_values",
                 "dwell_width", "clean_spread_quantiles", "cadence_seconds", "clean_budget"}
    for b in bindings:
        assert b["calibrated_weeks"] == [0, 24]
        assert not forbidden & set(b["params"]), b["params"]
        assert {"min_hours", "tolerance_factor", "dwell_values_count"} <= set(b["params"])


def test_selector_info_is_recorded(run) -> None:
    # Information only: the product selector's weeks per bound channel.
    det = run.det
    assert set(det.selector) == {"temperature", "humidity", "measured_plant_temp", FROZEN}
    for info in det.selector.values():
        assert 0 <= info["listed_weeks_overlapped"] == len(info["listed_weeks_overlapped_ids"])
        assert info["selector_clean_weeks"] >= 0


def test_alerts_before_prepare_raises() -> None:
    with pytest.raises(RuntimeError, match="prepare"):
        srd.SiteRunDetector().alerts(product_frame(weeks=(0,)))
    with pytest.raises(ValueError):
        srd.SiteRunDetector(())


def test_row_replacement_refuses_another_frame_shape() -> None:
    a = product_frame(weeks=(0,))
    with pytest.raises(ValueError, match="same columns"):
        srd._differing_rows(a, a.iloc[:-1])
    shifted = a.copy()
    shifted["Timestamp"] = shifted["Timestamp"] + dt.timedelta(minutes=1)
    with pytest.raises(ValueError, match="same timestamps"):
        srd._differing_rows(a, shifted)
    b = a.copy()
    b.iloc[5, 2] = float("nan")
    b.iloc[9, 1] = b.iloc[9, 1] + 1.0
    assert list(srd._differing_rows(a, b)) == [5, 9]
    assert list(srd._differing_rows(b, b)) == []
