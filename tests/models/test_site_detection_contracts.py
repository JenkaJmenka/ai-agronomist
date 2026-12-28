"""Contracts, selection, budget and registry of src/models/site_detection (ADR-030 §4, §5, §9.1)."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from src.config import (
    SITE_DETECTOR_BUDGET_MEDIAN,
    SITE_DETECTOR_BUDGET_P90,
    SITE_DETECTOR_EPISODE_GAP_MINUTES,
    SITE_DETECTOR_EVIDENCE_MAX_LIST,
    SITE_DETECTOR_PARAMS_MAX_LIST,
)
from src.models.site_detection import (
    Bound,
    ChannelBinding,
    Episode,
    Inactive,
    SiteDetector,
    assert_json_value,
    assert_params_value,
    registered_detectors,
)
from src.models.site_detection.budget import budget_stats, episodes_per_week, meets_budget, merge_runs
from src.models.site_detection.selection import (
    by_quantity,
    missing_reason,
    scorable,
    status_reason,
)


def _b(key: str, role: str = "indoor_sensor", quantity: str = "air_temperature", status: str = "measured"):
    return ChannelBinding(channel_key=key, role=role, quantity=quantity, unit="degC", location="", status=status)


def test_registry_lists_registered_kinds():
    dets = registered_detectors()
    assert [d.detector_id for d in dets] == [
        "stuck_tolerant",
        "pair_psychrometric",
        "pair_air_canopy",
        "pair_redundant",
        "activity_in_empty_house",
        "setpoint_not_reached",
        "pinned_at_limit",
    ]
    assert all(isinstance(d, SiteDetector) for d in dets)


def test_scorable_needs_role_and_status():
    unclassified = _b("c1", role="unclassified")
    imputed = _b("c2", status="imputed")
    placeholder = _b("c3", status="placeholder")
    suspect = _b("c4", status="suspect")
    measured_circuit = _b("c5", role="heating_circuit")
    out = scorable([unclassified, imputed, placeholder, suspect, measured_circuit])
    assert out == [suspect, measured_circuit]


def test_by_quantity_ignores_channel_name():
    # Keys say the opposite of what the channel measures.
    rh = _b("Temperature_Air", quantity="relative_humidity")
    temp = _b("RH_percent", quantity="air_temperature")
    bindings = [rh, temp]
    assert by_quantity(bindings, "indoor_sensor", "relative_humidity") == [rh]
    assert by_quantity(bindings, "indoor_sensor", "air_temperature") == [temp]
    assert by_quantity(bindings, "heating_circuit", "air_temperature") == []
    # An unusable status is never selected.
    assert by_quantity([_b("x", status="flatline")], "indoor_sensor", "air_temperature") == []


def test_missing_reason_wording():
    assert missing_reason("indoor_sensor", "relative_humidity") == "missing: indoor_sensor/relative_humidity"
    assert status_reason(_b("ch_7", status="placeholder")) == "channel ch_7 is placeholder"


def test_assert_json_value_rejects_nan_numpy_and_long_list():
    ok = {"count": 3, "mean": 1.5, "verdict": "stuck", "q": [0.1, 0.5, 0.9], "flag": True, "none": None}
    assert_json_value(ok)
    assert_json_value([0] * SITE_DETECTOR_EVIDENCE_MAX_LIST)
    bad = [
        float("nan"),
        {"x": math.inf},
        {"x": -math.inf},
        np.float64(1.0),
        {"n": np.int64(2)},
        np.array([1.0]),
        [0] * (SITE_DETECTOR_EVIDENCE_MAX_LIST + 1),
        {"nested": {"series": list(range(SITE_DETECTOR_EVIDENCE_MAX_LIST + 1))}},
        {1: "non-str key"},
        pd.Timestamp("2026-01-01", tz="UTC"),
    ]
    for value in bad:
        with pytest.raises(ValueError):
            assert_json_value(value)


def test_assert_params_value_has_the_params_list_limit():
    """ADR-090 D3: the rules of assert_json_value with the limit SITE_DETECTOR_PARAMS_MAX_LIST."""
    assert SITE_DETECTOR_PARAMS_MAX_LIST > SITE_DETECTOR_EVIDENCE_MAX_LIST
    assert_params_value([0.5] * SITE_DETECTOR_PARAMS_MAX_LIST)
    assert_params_value({"seasons": {"winter": {"levels": [1.0] * SITE_DETECTOR_PARAMS_MAX_LIST}}})
    # Not vacuous: the same list is too long for evidence.
    with pytest.raises(ValueError, match="SITE_DETECTOR_EVIDENCE_MAX_LIST"):
        assert_json_value([0.5] * SITE_DETECTOR_PARAMS_MAX_LIST)
    bad = [
        [0.5] * (SITE_DETECTOR_PARAMS_MAX_LIST + 1),
        {"nested": {"levels": [1.0] * (SITE_DETECTOR_PARAMS_MAX_LIST + 1)}},
        float("nan"),
        {"x": math.inf},
        {"x": -math.inf},
        np.float64(1.0),
        {"n": np.int64(2)},
        [np.float64(1.0)],
        np.array([1.0]),
        {1: "non-str key"},
        pd.Timestamp("2026-01-01", tz="UTC"),
    ]
    for value in bad:
        with pytest.raises(ValueError):
            assert_params_value(value)
    with pytest.raises(ValueError, match="SITE_DETECTOR_PARAMS_MAX_LIST"):
        assert_params_value([0] * (SITE_DETECTOR_PARAMS_MAX_LIST + 1))


def test_assert_params_value_reads_the_limit_at_call_time(monkeypatch):
    from src.models.site_detection import contracts

    monkeypatch.setattr(contracts, "SITE_DETECTOR_PARAMS_MAX_LIST", 3)
    assert_params_value([0, 1, 2])
    with pytest.raises(ValueError):
        assert_params_value([0, 1, 2, 3])


def test_merge_runs_gap_under_60_minutes():
    assert SITE_DETECTOR_EPISODE_GAP_MINUTES == 60
    t0 = pd.Timestamp("2026-03-02 00:00", tz="UTC")
    m = pd.Timedelta(minutes=1)
    ts = [t0, t0 + 10 * m, t0 + 69 * m,  # 59 min gap: same run
          t0 + 129 * m,                   # exactly 60 min gap: new run
          t0 + 300 * m]                   # far apart: new run
    runs = merge_runs(list(reversed(ts)), SITE_DETECTOR_EPISODE_GAP_MINUTES)
    assert runs == [(t0, t0 + 69 * m), (t0 + 129 * m, t0 + 129 * m), (t0 + 300 * m, t0 + 300 * m)]
    assert merge_runs([], SITE_DETECTOR_EPISODE_GAP_MINUTES) == []


def test_budget_stats_median_and_p90():
    stats = budget_stats([0, 0, 1, 1, 2, 3, 0, 0, 5, 1])
    # sorted: 0 0 0 0 1 1 1 2 3 5 -> median 1, p90 (linear) = 3 + 0.1 * 2 = 3.2
    assert stats["median"] == 1.0
    assert stats["p90"] == pytest.approx(3.2)
    assert stats["max"] == 5
    assert stats["weeks"] == 10
    assert budget_stats([]) == {"median": None, "p90": None, "max": None, "weeks": 0}


def test_episodes_per_week_counts_by_onset():
    w0 = pd.Timestamp("2026-03-02", tz="UTC")  # Monday
    w1 = w0 + pd.Timedelta(days=7)

    def ep(onset):
        return Episode(channel="a", channels=("a",), onset=onset, detected=onset, end=None, ongoing=True)

    eps = [ep(w0), ep(w1 - pd.Timedelta(seconds=1)), ep(w1), ep(w1 + pd.Timedelta(days=30))]
    assert episodes_per_week(eps, [w0, w1]) == [2, 1]


def test_meets_budget_boundary():
    assert (SITE_DETECTOR_BUDGET_MEDIAN, SITE_DETECTOR_BUDGET_P90) == (1.0, 3.0)
    assert meets_budget({"median": 1.0, "p90": 3.0, "max": 4.0, "weeks": 8})
    assert not meets_budget({"median": 1.5, "p90": 3.0, "max": 4.0, "weeks": 8})
    assert not meets_budget({"median": 1.0, "p90": 3.1, "max": 4.0, "weeks": 8})
    assert not meets_budget(budget_stats([]))


class _FakeDetector:
    detector_id = "fake"
    lookback_hours = 6.0

    def plan(self, bindings):
        found = by_quantity(bindings, "indoor_sensor", "air_temperature")
        if not found:
            return [Inactive("fake", missing_reason("indoor_sensor", "air_temperature"))]
        return [Bound(b.channel_key, (b.channel_key,)) for b in found]

    def calibrate(self, bound, clean_frames_by_week):
        return {"weeks": len(clean_frames_by_week)}

    def detect(self, bound, frame, params):
        return []


class _NotADetector:
    detector_id = "broken"

    def plan(self, bindings):
        return []


def test_fake_detector_satisfies_protocol():
    det = _FakeDetector()
    assert isinstance(det, SiteDetector)
    assert not isinstance(_NotADetector(), SiteDetector)
    assert det.plan([]) == [Inactive("fake", "missing: indoor_sensor/air_temperature")]
    assert det.plan([_b("k1")]) == [Bound("k1", ("k1",))]
    params = det.calibrate(Bound("k1", ("k1",)), {})
    assert_json_value(params)
