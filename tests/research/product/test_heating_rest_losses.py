"""HR-5: why the heating-rest rule cleared the lost REAL-1 true pipe episodes (ADR-058 D5). No tenant file needed."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from tests.research.product import heating_rest_losses as hrl
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_heating_rest_losses as run_mod

RESULTS = Path(__file__).resolve().parents[1] / "results"
REAL1 = RESULTS / "real_data_check.json"
HEATING_REST = RESULTS / "real_data_recheck_heating_rest.json"
LOSSES_JSON = RESULTS / "heating_rest_losses.json"
LOSSES_MD = RESULTS / "heating_rest_losses.md"

PIPE = "circuit_a"                    # a pipe declared under a name without "pipe"
PIPE_B = "measured_pipe_2_temp"       # a pipe declared under a pipe-like name
NOT_PIPE = "measured_pipe_9_temp"     # named like a pipe, declared as air temperature
NAN = float("nan")


def channel(key: str, role: str, quantity: str) -> dict:
    return {"channel_key": key, "role": role, "quantity": quantity}


def loss(binding: str, onset: str, lost_in=("no_config", "full"), detector: str = rr.STUCK_ID) -> dict:
    return {"detector": detector, "binding_key": binding, "channels": binding.split("|"), "onset": onset,
            "end": onset.replace("T00:", "T03:"), "duration_hours": 3.0, "mode_before": "shadow", "rule": "S6",
            "deciding_measures": {}, "lost_in": list(lost_in), "reason": "heating-rest rule; S6", "note": ""}


def index(n: int, start: str = "2026-11-06T00:00:00+00:00") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="5min", tz="UTC")


# ---------------------------------------------------------------------------
# losses
# ---------------------------------------------------------------------------


def test_losses_are_read_from_the_recheck_not_typed():
    before = {"channels": [
        channel(PIPE, "heating_circuit", "pipe_temperature"),
        channel(NOT_PIPE, "indoor_sensor", "air_temperature"),
        channel(PIPE_B, "heating_circuit", "pipe_temperature"),
        channel("temperature", "indoor_sensor", "air_temperature"),
    ]}
    kept_1 = loss(PIPE, "2026-11-06T00:45:00+00:00")
    kept_2 = loss(PIPE_B, "2026-12-31T00:40:00+00:00", lost_in=("no_config",))
    recheck = {"true_lost": [
        loss("temperature|measured_plant_temp", "2026-01-08T00:20:00+00:00", detector=rr.PAIR_ID),
        kept_1,
        loss(NOT_PIPE, "2026-11-07T00:00:00+00:00"),                       # not a pipe by its declaration
        loss(PIPE, "2026-11-08T00:00:00+00:00", lost_in=("full",)),        # a pipe, not lost in no_config
        loss(PIPE_B, "2026-11-09T00:00:00+00:00", detector=rr.PAIR_ID),    # a pipe key, another detector
        kept_2,
        loss("temperature", "2026-11-10T00:00:00+00:00"),                  # not a pipe
    ]}
    got = hrl.losses(before, recheck)
    assert [(e["binding_key"], e["onset"]) for e in got] == [
        (PIPE, "2026-11-06T00:45:00+00:00"), (PIPE_B, "2026-12-31T00:40:00+00:00"),
    ]
    assert got == [kept_1, kept_2]
    # nothing is typed: the same recheck with the pipe declared as air loses it
    before_air = copy.deepcopy(before)
    before_air["channels"][0] = channel(PIPE, "indoor_sensor", "air_temperature")
    assert [e["binding_key"] for e in hrl.losses(before_air, recheck)] == [PIPE_B]


# ---------------------------------------------------------------------------
# span_facts
# ---------------------------------------------------------------------------

# Four samples, margin 1:
#  0: air 20, setpoint 10, outdoor 0   -> both sources: the setpoint decides, not demanded (+10)
#  1: air 20, setpoint NaN, outdoor 25 -> the outdoor decides, not demanded (+5)
#  2: air NaN, setpoint 10, outdoor 25 -> no demand data
#  3: air 20, setpoint 19.5, outdoor 30 -> both sources: the setpoint decides, demanded (+0.5)
AIR = [20.0, 20.0, NAN, 20.0]
SETPOINT = [10.0, NAN, 10.0, 19.5]
OUTDOOR = [0.0, 25.0, 25.0, 30.0]
EXPLAINED = [True, True, False, False]


def facts(margin: float = 1.0, **kw) -> dict:
    idx = index(4)
    args = {"index": idx, "air": AIR, "setpoint": SETPOINT, "outdoor": OUTDOOR, "explained": EXPLAINED,
            "margin": margin, "onset": idx[0], "end": idx[-1]}
    args.update(kw)
    return hrl.span_facts(**args)


def test_span_facts_setpoint_decides_before_outdoor():
    f = facts()
    assert list(f) == list(hrl.FACT_KEYS)
    assert f["samples"] == 4
    assert f["share_setpoint_decided"] == 0.5
    assert f["share_outdoor_decided"] == 0.25
    assert f["share_no_demand_data"] == 0.25
    assert f["share_not_demanded_of_known"] == 0.667
    assert f["air_finite_share"] == 0.75
    assert f["setpoint_finite_share"] == 0.75
    assert f["outdoor_finite_share"] == 1.0
    # sample 0 is setpoint-decided, so its outdoor difference (-20) is not in the outdoor median
    assert f["outdoor_above_air_median_units"] == 5.0
    assert f["air_above_setpoint_median_units"] == 5.25
    assert f["air_above_setpoint_min_units"] == 0.5
    assert f["deciding_source"] == "setpoint"
    # with air NaN at every sample, nothing decides even where setpoint and outdoor are finite
    g = facts(air=[NAN] * 4)
    assert (g["share_setpoint_decided"], g["share_outdoor_decided"], g["share_no_demand_data"]) == (0.0, 0.0, 1.0)
    assert g["share_not_demanded_of_known"] is None
    assert g["air_above_setpoint_median_units"] is None and g["outdoor_above_air_median_units"] is None
    assert g["deciding_source"] == "none"


def test_span_facts_units_are_relative_to_the_threshold():
    one, two = facts(margin=1.0), facts(margin=2.0)
    for k in ("air_above_setpoint_median_units", "air_above_setpoint_min_units", "outdoor_above_air_median_units"):
        assert one[k] != 0
        assert two[k] == pytest.approx(one[k] / 2.0, abs=0.006), k
    for k in hrl.FACT_KEYS:
        if k.startswith("share") or k.endswith("_share") or k in ("samples", "deciding_source"):
            assert two[k] == one[k], k
    assert "margin" not in one
    with pytest.raises(ValueError):
        facts(margin=0.0)


def test_span_facts_first_explained_time_and_deciding_source():
    n = 8
    idx = index(n)
    air = [20.0] * n
    setpoint = [NAN, NAN, 10.0, NAN, NAN, NAN, NAN, NAN]
    outdoor = [25.0] * n
    explained = [True, False, False, False, True, True, False, True]   # sample 0 lies before the span
    f = hrl.span_facts(idx, air, setpoint, outdoor, explained, 1.0, idx[1], idx[6])
    assert f["samples"] == 6
    assert f["explained_at_onset"] is False
    assert f["first_explained_hours"] == round(15 / 60, 2)             # idx[4] is 15 min after idx[1]
    assert f["share_explained"] == round(2 / 6, 3)
    assert f["deciding_source"] == "outdoor"
    assert f["share_setpoint_decided"] == round(1 / 6, 3)
    # the onset given as text, and a span with no explained sample
    g = hrl.span_facts(idx, air, setpoint, outdoor, [False] * n, 1.0, idx[1].isoformat(), idx[3].isoformat())
    assert g["samples"] == 3
    assert g["first_explained_hours"] is None and g["share_explained"] == 0.0
    assert g["deciding_source"] == "outdoor"
    # explained at the first sample: 0 hours
    h = hrl.span_facts(idx, air, setpoint, outdoor, explained, 1.0, idx[4], idx[7])
    assert h["explained_at_onset"] is True and h["first_explained_hours"] == 0.0
    # setpoint decides most of a span
    k = hrl.span_facts(idx, air, [10.0] * n, outdoor, explained, 1.0, idx[0], idx[7])
    assert k["deciding_source"] == "setpoint" and k["share_setpoint_decided"] == 1.0


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def entries() -> list[dict]:
    block = {"air": "temperature", "setpoint": "calculated_heating_temp", "outdoor": None, "margin": 0.1}
    idx = index(4, "2026-11-06T00:45:00+00:00")
    return [{
        "loss": loss(PIPE, "2026-11-06T00:45:00+00:00"),
        "demand_keys": hrl.demand_keys(block),
        "params_has_heating_rest": True,
        "episode_now": False,
        "facts": hrl.span_facts(idx, AIR, SETPOINT, OUTDOOR, EXPLAINED, block["margin"], idx[0], idx[-1]),
    }]


def all_keys(obj) -> set:
    if isinstance(obj, dict):
        return set(obj) | set().union(*(all_keys(v) for v in obj.values()))
    if isinstance(obj, list):
        return set().union(set(), *(all_keys(v) for v in obj))
    return set()


def test_report_holds_no_level_or_threshold():
    meta = {"arm": "no_config", "limits": list(hrl.LIMITS)}
    report = hrl.build_report(meta, entries())
    assert list(report) == list(hrl.REPORT_KEYS)
    assert len(report["spans"]) == 1
    span = report["spans"][0]
    assert list(span) == list(hrl.SPAN_KEYS)
    assert span["demand_keys"] == {"air": "temperature", "setpoint": "calculated_heating_temp", "outdoor": None}
    assert span["onset_month"] == "2026-11"
    assert rr.forbidden_keys(report) == []
    keys = all_keys(report)
    assert not keys & {"margin", "noise_floor", "level", "frozen_level", "dwell_values", "tolerance"}
    assert 0.1 not in [v for v in span.values() if isinstance(v, float)]
    # a planted margin, in the facts or in meta, makes it raise
    planted = entries()
    planted[0]["facts"] = {**planted[0]["facts"], "margin": 0.1}
    with pytest.raises(ValueError):
        hrl.build_report(meta, planted)
    with pytest.raises(ValueError):
        hrl.build_report({**meta, "heating_rest": {"margin": 0.1}}, entries())
    # deterministic: same input, same result and same bytes
    again = hrl.build_report(meta, entries())
    assert again == report
    assert json.dumps(again, indent=1) == json.dumps(report, indent=1)
    assert hrl.render_report(again) == hrl.render_report(report)


# ---------------------------------------------------------------------------
# the runner
# ---------------------------------------------------------------------------


def test_run_is_blocked_without_the_tenant_file(tmp_path, monkeypatch, capsys):
    out_dir = tmp_path / "out"
    out = out_dir / "losses.json"
    monkeypatch.delenv(run_mod.FORCE_OFF_ENV, raising=False)

    monkeypatch.delenv(run_mod.TENANT_ENV, raising=False)
    assert run_mod.main(["--out", str(out)]) == 3
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("blocked:") and run_mod.TENANT_ENV in err[0]

    monkeypatch.setenv(run_mod.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert run_mod.main(["--out", str(out)]) == 3
    assert len(capsys.readouterr().err.strip().splitlines()) == 1

    # a file that is not REAL-1's tenant file: its sha256 differs
    other = tmp_path / "other.csv"
    other.write_text("Timestamp,x\n2026-01-01T00:00:00Z,1\n", encoding="utf-8")
    monkeypatch.setenv(run_mod.TENANT_ENV, str(other))
    assert run_mod.main(["--out", str(out)]) == 3
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "sha256" in err[0]

    monkeypatch.setenv(run_mod.FORCE_OFF_ENV, "1")
    assert run_mod.main(["--out", str(out)]) == 3
    assert run_mod.FORCE_OFF_ENV in capsys.readouterr().err

    assert not out_dir.exists()
    assert not out.with_suffix(".md").exists()


# ---------------------------------------------------------------------------
# the committed result
# ---------------------------------------------------------------------------


def test_committed_heating_rest_losses_are_complete():
    before = json.loads(REAL1.read_text(encoding="utf-8"))
    recheck = json.loads(HEATING_REST.read_text(encoding="utf-8"))
    report = json.loads(LOSSES_JSON.read_text(encoding="utf-8"))
    lost = hrl.losses(before, recheck)
    assert lost, "the committed recheck lists no lost true pipe episode"
    assert [(e["binding_key"], e["onset"], e["end"]) for e in lost] == [
        (s["binding_key"], s["onset"], s["end"]) for s in report["spans"]]
    for e, s in zip(lost, report["spans"]):
        assert list(s) == list(hrl.SPAN_KEYS)
        assert s["reason"] == e["reason"] and s["lost_in"] == e["lost_in"] and s["rule"] == e["rule"]
        assert s["episode_now"] == hrl.episode_now(e, recheck)
        assert s["samples"] > 0
    assert list(report) == list(hrl.REPORT_KEYS)
    assert report["meta"]["tenant_sha256"] == before["meta"]["tenant"]["sha256"]
    assert hrl.render_report(report) == LOSSES_MD.read_text(encoding="utf-8")
    assert rr.forbidden_keys(report) == []
    assert "margin" not in all_keys(report)
