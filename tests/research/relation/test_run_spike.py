"""Spike machinery on the simulated site of RR-3's tests (no tenant data)."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from tests.research.injection.faults import inject, schedule_events
from tests.research.injection.weeks import week_slice
from tests.research.relation.detector import RelationResidualDetector
from tests.research.relation.features import channel_frame
from tests.research.relation.models import RidgeRelationModel
from tests.research.relation.response import VERDICTS
from tests.research.relation.run_spike import (
    ABLATIONS,
    compare_configs,
    config_id,
    event_rows,
    main,
    main_config_ids,
    parse_config_id,
    summarize_events,
)
from tests.research.relation.spike import (
    FastRidgeRelationModel,
    SpikeDetector,
    SpikeModelSet,
    loo_week_sse,
)
from tests.research.relation.test_relation_residual import EVENT_WEEK, FIT_WEEKS, TABLE, sim_week


@pytest.fixture(scope="module")
def fit_frames():
    return [sim_week(k) for k in FIT_WEEKS]


@pytest.fixture(scope="module")
def site(fit_frames):
    return pd.concat([*fit_frames, sim_week(EVENT_WEEK)], ignore_index=True)


@pytest.fixture(scope="module")
def model_set(site):
    return SpikeModelSet(TABLE, "ridge", weeks=FIT_WEEKS).fit(site)


def test_fast_ridge_chooses_the_same_penalty_and_predicts_the_same(fit_frames, site):
    from tests.research.relation.channels import build_plan

    plan = build_plan(TABLE, list(channel_frame(fit_frames[0]).columns))
    slow = RidgeRelationModel(plan).fit(fit_frames)
    fast = FastRidgeRelationModel(plan).fit(fit_frames)
    assert fast.alpha_ == slow.alpha_
    a, b = slow.predict(site), fast.predict(site)
    np.testing.assert_allclose(a.to_numpy(), b.to_numpy(), rtol=0, atol=1e-9)


def test_loo_week_sse_equals_refits():
    from sklearn.linear_model import Ridge
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    rng = np.random.default_rng(3)
    x = rng.normal(5.0, 2.0, (300, 4))
    x[:, 3] = 7.0  # a constant column: StandardScaler gives it scale 1
    y = x @ np.array([1.0, -2.0, 0.5, 0.0]) + rng.normal(0, 0.3, 300)
    groups = np.repeat(np.arange(3), 100)
    alphas = (0.01, 1.0, 100.0)
    expected = []
    for a in alphas:
        sse = 0.0
        for w in range(3):
            tr, te = groups != w, groups == w
            pipe = make_pipeline(StandardScaler(), Ridge(alpha=a)).fit(x[tr], y[tr])
            sse += float(np.sum((pipe.predict(x[te]) - y[te]) ** 2))
        expected.append(sse)
    np.testing.assert_allclose(loo_week_sse(x, y, groups, alphas), expected, rtol=1e-9)


def test_spike_detector_equals_relation_detector_outside_calibration_weeks(fit_frames, site, model_set):
    """Same plan, scale, k and alerts as RR-3's detector on rows its final model scores."""
    det = SpikeDetector(model_set, 60).fit()
    ref = RelationResidualDetector(TABLE, family="ridge", window_minutes=60).fit(fit_frames)
    assert det.k_ == ref.k_
    for t in ref.plan.target_keys:
        np.testing.assert_allclose(model_set.scale.scale_[t], ref.scale_.scale_[t], rtol=1e-9)
        assert det.levels_[t].gain_z == pytest.approx(ref.levels_[t].gain_z, rel=1e-9)
    events = schedule_events("humidity_offset", "+10_12h")
    edited, _ = inject(site, events, seed=0)
    ours = {(a.channel, a.timestamp) for a in det.alerts(edited) if a.timestamp >= week_slice(
        site, EVENT_WEEK)["Timestamp"].min()}
    theirs = {(a.channel, a.timestamp) for a in ref.alerts(edited) if a.timestamp >= week_slice(
        site, EVENT_WEEK)["Timestamp"].min()}
    assert ours, "the offset in the event week should alert"
    assert ours == theirs


def test_calibration_weeks_are_scored_by_their_leave_out_model(site, model_set):
    cf = channel_frame(site)
    _, pred = model_set.predict(cf)
    i = 2
    held = FIT_WEEKS[i]
    fold = model_set.fold_models[i].predict(cf)
    final = model_set.final.predict(cf)
    rows = ((cf.index >= pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=7 * held))
            & (cf.index < pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=7 * held + 7)))
    np.testing.assert_allclose(pred[rows].to_numpy(), fold[rows].to_numpy(), equal_nan=True)
    event_rows_mask = (cf.index >= pd.Timestamp("2026-01-01", tz="UTC") + pd.Timedelta(days=7 * EVENT_WEEK))
    np.testing.assert_allclose(pred[event_rows_mask].to_numpy(), final[event_rows_mask].to_numpy(), equal_nan=True)
    assert not np.allclose(fold[rows].to_numpy(), final[rows].to_numpy(), equal_nan=True)


def test_predictions_are_cached_per_frame_content(site, model_set):
    model_set.clear_cache()
    model_set.predict(site)
    model_set.predict(site.copy())
    assert len(model_set._cache) == 1
    edited, _ = inject(site, schedule_events("humidity_offset", "+10_12h"), seed=0)
    model_set.predict(edited)
    assert len(model_set._cache) == 2


def test_event_rows_report_targets_and_verdicts(site, model_set):
    det = SpikeDetector(model_set, 60).fit()
    rows = event_rows(det, site, "humidity_offset", "+10_12h", 0)
    weeks = {r["week"] for r in rows}
    assert weeks == set(FIT_WEEKS) | {EVENT_WEEK}  # events outside the frame are left out
    assert len(rows) == 2 * len(weeks)
    for r in rows:
        assert set(r["targets_alerting"]) <= {"temperature", "humidity"}
        assert r["hit"] == ("humidity" in r["targets_alerting"])
        assert r["hit_verdict"] in (None, *VERDICTS)
        assert sum(r["alert_window_verdicts"].values()) == r["alert_windows"]
    assert any(r["hit"] for r in rows)
    summary = summarize_events(rows)["humidity_offset"]
    # The simulated weeks 0, 1, 4, 5, 6, 8 and 13 are all harness calibration weeks.
    assert summary["calibration"]["events"] == len(rows) and summary["test"]["events"] == 0
    assert sum(summary["calibration"]["target_sets"].values()) == summary["calibration"]["events"]


def test_config_ids():
    ids = main_config_ids()
    assert len(ids) == 12 and len(set(ids)) == 12
    assert "ridge:S-roles:3h" in ids and "boosted_trees:S-interim:6h" in ids
    assert parse_config_id("ridge:S-roles:3h") == ("ridge", "S-roles", 180, None)
    assert parse_config_id("boosted_trees:S-roles:1h:target_lags") == ("boosted_trees", "S-roles", 60,
                                                                       "target_lags")
    assert config_id("ridge", "S-roles", 360, "optimistic") == "ridge:S-roles:6h:optimistic"
    assert set(ABLATIONS) == {"optimistic", "target_lags"}
    for bad in ("ridge:S-roles", "lasso:S-roles:3h", "ridge:S-x:3h", "ridge:S-roles:2h",
                "ridge:S-interim:3h:optimistic", "ridge:S-roles:3h:other"):
        with pytest.raises(ValueError):
            parse_config_id(bad)


def test_cli_without_tenant_file_exits_2(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("PASS1_TENANT_CSV", raising=False)
    assert main(["--out", str(tmp_path / "x.json")]) == 2
    monkeypatch.setenv("PASS1_TENANT_CSV", str(tmp_path / "absent.csv"))
    assert main(["--out", str(tmp_path / "x.json")]) == 2
    assert not (tmp_path / "x.json").exists()


def test_compare_configs_finds_differences():
    block = {"events": 24, "hits": 3, "clean_coincidence": 1}
    rep = {"families": {"spike": {"default": {"test": block, "calibration": block, "all": block}}},
           "budget": {s: {"total": {"median": 0.0}} for s in ("test", "calibration", "all")}}
    a = {"configurations": {"ridge:S-roles:3h": {"k": 3.0, "report": rep}}}
    b = json.loads(json.dumps(a))
    assert compare_configs(a, b) == []
    b["configurations"]["ridge:S-roles:3h"]["report"]["families"]["spike"]["default"]["test"]["hits"] = 4
    b["configurations"]["ridge:S-roles:3h"]["report"]["budget"]["test"]["total"]["median"] = 1.0
    diffs = compare_configs(a, b)
    assert len(diffs) == 2 and any("hits" in d for d in diffs) and any("budget" in d for d in diffs)
