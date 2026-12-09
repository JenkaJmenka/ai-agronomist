"""Episodes, recall with clean coincidence, Wilson, budget and the evaluate report (ADR-029 §3.2)."""

from __future__ import annotations

import json
import math

import numpy as np
import pandas as pd
import pytest

from tests.research.injection.conftest import RH_COL, TEMP_COL
from tests.research.injection.corpus import timestamps
from tests.research.injection.detector_api import Detector, evaluate
from tests.research.injection.faults import FaultEvent
from tests.research.injection.metrics import (
    Alert,
    budget,
    episodes,
    recall_and_coincidence,
    wilson_interval,
)
from tests.research.injection.weeks import week_start

T0 = pd.Timestamp("2026-07-04T10:00Z")
EVENT = FaultEvent("level_shift", "default", 26, T0, T0 + pd.Timedelta(hours=12), ("temperature",))
END = EVENT.end


def _m(minutes: float) -> pd.Timedelta:
    return pd.Timedelta(minutes=minutes)


def test_recall_counts_hit_inside_window_only():
    inside = recall_and_coincidence([EVENT], [Alert("temperature", END + _m(59))], [])
    outside = recall_and_coincidence([EVENT], [Alert("temperature", END + _m(61))], [])
    assert (inside.events, inside.hits) == (1, 1)
    assert (outside.events, outside.hits) == (1, 0)
    assert recall_and_coincidence([EVENT], [Alert("temperature", END + _m(60))], []).hits == 1
    assert recall_and_coincidence([EVENT], [Alert("temperature", T0)], []).hits == 1
    assert recall_and_coincidence([EVENT], [Alert("temperature", T0 - _m(1))], []).hits == 0
    assert inside.delays_minutes == (12 * 60 + 59,)


def test_clean_coincidence_uses_the_same_windows():
    inside = recall_and_coincidence([EVENT], [], [Alert("temperature", END + _m(59))])
    outside = recall_and_coincidence([EVENT], [], [Alert("temperature", END + _m(61))])
    before = recall_and_coincidence([EVENT], [], [Alert("temperature", T0 - _m(1))])
    assert (inside.hits, inside.clean_hits) == (0, 1)
    assert outside.clean_hits == 0
    assert before.clean_hits == 0
    both = recall_and_coincidence(
        [EVENT], [Alert("temperature", T0 + _m(5))], [Alert("temperature", T0 + _m(5))]
    )
    assert (both.hits, both.clean_hits) == (1, 1)


def test_alert_on_other_channel_counts_only_as_any_channel_hit():
    r = recall_and_coincidence(
        [EVENT], [Alert("light", T0 + _m(30))], [Alert("humidity", T0 + _m(30))]
    )
    assert (r.hits, r.any_channel_hits) == (0, 1)
    assert (r.clean_hits, r.clean_any_channel_hits) == (0, 1)
    assert r.median_delay_minutes is None
    multi = FaultEvent("x", "y", 26, T0, END, ("humidity", "light"))
    assert recall_and_coincidence([multi], [Alert("light", T0 + _m(30))], []).hits == 1


def test_episodes_merge_gap_under_60_minutes():
    run = [Alert("temperature", T0 + _m(5 * i)) for i in range(6)]  # 10:00 .. 10:25
    merged = episodes(run + [Alert("temperature", T0 + _m(25 + 59))])
    assert len(merged) == 1
    assert (merged[0].start, merged[0].end, merged[0].alerts) == (T0, T0 + _m(84), 7)
    split = episodes(run + [Alert("temperature", T0 + _m(25 + 60))])
    assert len(split) == 2
    assert split[1].start == T0 + _m(85)
    per_channel = episodes([Alert("temperature", T0), Alert("humidity", T0)])
    assert sorted(e.channel for e in per_channel) == ["humidity", "temperature"]
    assert episodes([]) == []


def _alerts_for_counts(weeks, counts, detector=""):
    alerts = []
    for k, n in zip(weeks, counts):
        for j in range(n):  # one alert per episode, 2 h apart
            alerts.append(Alert("temperature", week_start(k) + pd.Timedelta(hours=2 * j + 1), detector))
    return alerts


def test_budget_median_and_p90():
    weeks = (0, 1, 4, 5, 6)
    counts = (0, 0, 1, 2, 5)
    alerts = _alerts_for_counts(weeks, counts, "rule_a") + [
        Alert("humidity", week_start(5) + pd.Timedelta(hours=3), "rule_b")
    ]
    b = budget(alerts, weeks)
    a = b["per_detector"]["rule_a"]
    assert (a["median"], a["p90"], a["max"], a["sum"], a["weeks"]) == (1.0, pytest.approx(3.8), 5, 8, 5)
    assert b["per_detector"]["rule_b"]["sum"] == 1
    total = b["total"]
    assert total["per_week"] == {"0": 0, "1": 0, "4": 1, "5": 3, "6": 5}
    assert (total["median"], total["p90"], total["max"], total["sum"]) == (1.0, pytest.approx(4.2), 5, 9)
    # An alert outside the listed weeks is not in the budget.
    assert budget([Alert("temperature", week_start(2))], weeks)["total"]["sum"] == 0


def test_wilson_interval_known_values():
    lo, hi = wilson_interval(5, 10)
    assert (lo, hi) == (pytest.approx(0.2366, abs=1e-4), pytest.approx(0.7634, abs=1e-4))
    lo, hi = wilson_interval(0, 10)
    assert lo == 0.0 and hi == pytest.approx(0.2775, abs=1e-4)
    lo, hi = wilson_interval(10, 10)
    assert lo == pytest.approx(0.7225, abs=1e-4) and hi == pytest.approx(1.0, abs=1e-12)
    lo, hi = wilson_interval(1, 25)
    assert (lo, hi) == (pytest.approx(0.0071, abs=1e-4), pytest.approx(0.1954, abs=1e-4))
    assert wilson_interval(0, 0) == (0.0, 1.0)
    with pytest.raises(ValueError):
        wilson_interval(3, 2)


# --- evaluate --------------------------------------------------------------

class JumpDetector:
    """Flags a temperature or humidity sample that jumps by more than 2 units."""

    name = "jump"

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        ts = timestamps(raw_frame)
        out = []
        for channel, col in (("temperature", TEMP_COL), ("humidity", RH_COL)):
            jumps = raw_frame[col].diff().abs().to_numpy() > 2.0
            out += [Alert(channel, t, f"jump:{channel}") for t in ts[jumps]]
        return out


def _numeric_leaves(node):
    if isinstance(node, dict):
        for v in node.values():
            yield from _numeric_leaves(v)
    elif isinstance(node, list):
        for v in node:
            yield from _numeric_leaves(v)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        yield float(node)


def _keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from _keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _keys(v)


def test_report_has_no_reading_values(synth):
    detector = JumpDetector()
    assert isinstance(detector, Detector)
    report = evaluate(detector, synth, ["spike", ("humidity_offset", "-10_12h")], seed=4)
    report = json.loads(json.dumps(report))  # JSON-serialisable, no NaN tricks needed

    spike = report["families"]["spike"]["default"]
    assert spike["events_scheduled"] == 50 and spike["events_outside_frame"] == 46
    assert spike["test"]["events"] == 4 and spike["calibration"]["events"] == 0
    assert spike["test"]["hits"] >= 1, "the spike must be found by a jump detector"
    assert spike["test"]["recall_wilson95"][0] > 0.0
    assert set(report["families"]["humidity_offset"]) == {"-10_12h"}
    assert report["families"]["humidity_offset"]["-10_12h"]["test"]["hits"] == 4
    assert report["budget"]["test"]["total"]["weeks"] == 12

    readings = set()
    for col in synth.columns:
        if col != "Timestamp":
            vals = synth[col].to_numpy(dtype="float64")
            readings |= {round(v, 6) for v in vals if np.isfinite(v) and v != math.floor(v)}
    assert len(readings) > 1000
    leaves = list(_numeric_leaves(report))
    assert leaves
    leaked = [v for v in leaves if round(v, 6) in readings]
    assert leaked == []
    forbidden = {"value", "values", "onset", "end", "reading", "readings", "timestamp"}
    assert not forbidden & {k.lower() for k in _keys(report)}
    assert "2026-" not in json.dumps(report)  # no event or alert timestamps either


def test_evaluate_splits_calibration_and_test_and_reports_delay():
    from tests.research.injection.conftest import synthetic_frame

    frame = synthetic_frame(weeks=(24, 25))
    report = evaluate(JumpDetector(), frame, [("spike", "default")], seed=0)
    block = report["families"]["spike"]["default"]
    assert block["calibration"]["events"] == 2 and block["test"]["events"] == 2
    assert block["all"]["events"] == 4
    assert block["calibration"]["median_delay_minutes"] == 0.0
    assert block["all"]["hits"] == block["calibration"]["hits"] + block["test"]["hits"]
