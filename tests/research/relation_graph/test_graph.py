"""Tests for the relation-graph harness, part 2: the graph run and report (ADR-064 §5, §7, §15.1, §16; RG-6).

No tenant data. A synthetic site (15-minute cadence, 2026-01-01 to the end of week 42) is written with
``corpus.write_raw_csv`` and passed to the runner as ``source``:

- ``outdoor_temp`` -> ``temperature``: a TRUE lagged link. On the calibration weeks the indoor temperature's
  non-daily part is the outdoor one 30 minutes earlier; on the test weeks it is the outdoor one 180 minutes
  earlier (the link moved, so the test weeks would choose another lag if they could);
- ``outdoor_temp`` -> ``humidity``: a link that exists ON THE TEST WEEKS ONLY;
- ``light`` and ``humidity``: share ONLY the daily cycle (strongly correlated levels, independent noise);
- ``measured_hd``: a deficit calculated from temperature and humidity (identity links).
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy.stats import spearmanr

from src.models.site_detection import relation_catalogue as rc
from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import Hypothesis
from tests.research.injection import corpus
from tests.research.injection import weeks as weeks_mod
from tests.research.injection.metrics import wilson_interval
from tests.research.relation_graph import check_report, graph, graph_markdown, run_graph
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import hypotheses as hyp

CADENCE_MIN = 15
TRUE_LAG_CAL = 30
TRUE_LAG_TEST = 180
SEED = 20261215

HEADERS = {
    "timestamp": "Timestamp",
    "light": "Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]",
    "outdoor_temp": "Outdoor Temp (°C) [connext2:METEO]",
    "temperature": "Measured Greenhouse Temp (°C) [connext2:Compartment 1]",
    "humidity": "Measured Relative Humidity (%) [connext2:Compartment 1]",
    "measured_hd": "Measured Humidity Deficit (g/m³) [connext2:Compartment 1]",
}

NODES = [
    ChannelBinding("humidity", "indoor_sensor", "relative_humidity", "%", "", "measured"),
    ChannelBinding("light", "exogenous_weather", "global_radiation", "", "meteo", "measured"),
    ChannelBinding("measured_hd", "indoor_sensor", "humidity_deficit", "g/m³", "", "measured"),
    ChannelBinding("outdoor_temp", "exogenous_weather", "air_temperature", "°C", "meteo", "measured"),
    ChannelBinding("temperature", "indoor_sensor", "air_temperature", "°C", "", "measured"),
]


# --------------------------------------------------------------------------- #
# The synthetic site
# --------------------------------------------------------------------------- #


def _ar1(rng: np.random.Generator, n: int, phi: float) -> np.ndarray:
    """A unit-variance AR(1) series (memory of hours at this cadence, none after a day)."""
    e = rng.normal(0.0, np.sqrt(1.0 - phi * phi), n)
    out = np.empty(n)
    out[0] = rng.normal()
    for i in range(1, n):
        out[i] = phi * out[i - 1] + e[i]
    return out


def _delayed(x: np.ndarray, minutes: int) -> np.ndarray:
    k = minutes // CADENCE_MIN
    return np.concatenate([np.full(k, x[0]), x[:-k]]) if k else x.copy()


def synthetic_raw() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    start = weeks_mod.week_start(0)
    end = weeks_mod.week_start(max(weeks_mod.CLEAN_WEEKS_TEST) + 1)
    ts = pd.date_range(start, end, freq=f"{CADENCE_MIN}min", inclusive="left")
    n = len(ts)
    hour = (ts.hour + ts.minute / 60.0).to_numpy()
    doy = ts.dayofyear.to_numpy()
    test_part = np.asarray(ts >= weeks_mod.week_start(min(weeks_mod.CLEAN_WEEKS_TEST)))

    sun = np.clip(np.sin(np.pi * (hour - 6.0) / 12.0), 0.0, None)
    cloud = _ar1(rng, n, 0.9)
    outdoor_noise = _ar1(rng, n, 0.9)
    indoor_noise = _ar1(rng, n, 0.9)
    humidity_noise = _ar1(rng, n, 0.9)
    cycle = np.sin(2.0 * np.pi * (hour - 9.0) / 24.0)
    season = 6.0 * np.sin(2.0 * np.pi * (doy - 110) / 365.0)

    light = sun * (500.0 + 120.0 * cloud).clip(50.0)
    outdoor = 8.0 + season + 5.0 * cycle + 2.0 * outdoor_noise
    follows = np.where(test_part, _delayed(outdoor_noise, TRUE_LAG_TEST), _delayed(outdoor_noise, TRUE_LAG_CAL))
    temperature = 20.0 + 0.3 * season + 3.0 * cycle + 1.5 * follows + 0.3 * indoor_noise
    # Humidity: the daily cycle (shared with light) and its own noise; outdoor_temp drives it on the test part only.
    humidity = 72.0 - 10.0 * cycle + 3.0 * humidity_noise + np.where(test_part, -4.0 * outdoor_noise, 0.0)
    deficit = 0.3 * temperature - 0.1 * humidity + 6.0

    return pd.DataFrame({
        HEADERS["timestamp"]: ts,
        HEADERS["light"]: np.round(light, 2),
        HEADERS["outdoor_temp"]: np.round(outdoor, 3),
        HEADERS["temperature"]: np.round(temperature, 3),
        HEADERS["humidity"]: np.round(humidity, 3),
        HEADERS["measured_hd"]: np.round(deficit, 3),
    })


def _static(path: Path, source: str, csv_sha: str, edges: list[Hypothesis]) -> Path:
    doc = hyp.HypothesisFile(
        meta=hyp.Meta(date="2026-12-15", git_commit=None, source=source, variant=None,
                      catalogue_version=rc.CATALOGUE_VERSION, csv_sha256=csv_sha, repeat=1),
        nodes=[hyp.node_from_binding(n) for n in NODES],
        answers=[hyp.Answer(edges=[hyp.edge_from_hypothesis(h) for h in edges], rejections_by_rule={}, error=None)],
    )
    hyp.to_file(path, doc)
    return path


def _llm_answer(edges: list[Hypothesis]) -> hyp.Answer:
    return hyp.Answer(
        edges=[hyp.edge_from_hypothesis(h, "medium", llm=True) for h in edges], rejections_by_rule={}, error=None,
        rule=None, input_tokens=100, output_tokens=50, max_output_tokens=8192, output_at_cap=False,
    )


def _llm(path: Path, csv_sha: str, answers: list[list[Hypothesis]], first: hyp.Answer | None = None) -> Path:
    parsed = [_llm_answer(a) for a in answers]
    if first is not None:
        parsed[0] = first
    fields: dict[str, Any] = {
        "meta": hyp.Meta(
            date="2026-12-15", git_commit=None, source="llm", variant="named",
            catalogue_version=rc.CATALOGUE_VERSION, csv_sha256=csv_sha, repeat=len(answers),
            prompt_version="test", model_requested="m", models_observed=["m"], input_tokens=100 * len(answers),
            output_tokens=50 * len(answers), pack=hyp.PackInfo(channels=len(NODES), left_out=0),
            max_output_tokens=8192, answers_at_cap=0, answers_read=len(answers),
        ),
        "nodes": [hyp.node_from_binding(n) for n in NODES],
        "answers": parsed,
    }
    if len(answers) > 1:
        fields["agreement"] = hyp.agreement([a.edges for a in parsed])
    hyp.to_file(path, hyp.HypothesisFile(**fields))
    return path


def _novel(driver: str, response: str) -> Hypothesis:
    return Hypothesis(driver=driver, response=response, relation_id=None, sign="negative", lag_min_minutes=0,
                      lag_max_minutes=60, condition="always", kind="physical", source="llm")


def _as_llm(h: Hypothesis) -> Hypothesis:
    return Hypothesis(**{**h.__dict__, "source": "llm"})


CATALOGUE = hyp.from_catalogue(NODES)
CONTROL = hyp.control(NODES, exclude=CATALOGUE)
TRUE_LINK = next(h for h in CATALOGUE if h.relation_id == "outdoor_drives_indoor_temperature")
# The llm's first answer: one catalogue edge and one novel edge; the second answer differs on purpose.
LLM_FIRST = [_as_llm(TRUE_LINK), _novel("outdoor_temp", "humidity")]
LLM_SECOND = [_novel("light", "humidity")]


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("rg6")
    raw = synthetic_raw()
    csv = corpus.write_raw_csv(raw, d / "site.csv")
    sha = hyp.file_sha256(csv)
    files = {
        "catalogue": _static(d / "hyp_catalogue.json", "catalogue", sha, list(CATALOGUE)),
        "control": _static(d / "hyp_control.json", "control", sha, list(CONTROL)),
        "llm": _llm(d / "hyp_llm.json", sha, [LLM_FIRST, LLM_SECOND, LLM_FIRST]),
    }
    out = d / "out" / "relation_graph.json"
    code = run_graph.main(
        ["--hypotheses", str(files["catalogue"]), "--hypotheses", str(files["control"]),
         "--hypotheses", str(files["llm"]), "--out", str(out)],
        source=csv,
    )
    return {"dir": d, "csv": csv, "sha": sha, "files": files, "out": out, "code": code, "raw": raw}


@pytest.fixture(scope="module")
def report(site) -> dict[str, Any]:
    assert site["code"] == 0
    return json.loads(site["out"].read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def markdown(site, report) -> str:
    return site["out"].with_suffix(".md").read_text(encoding="utf-8")


def _row(report: dict[str, Any], label: str, driver: str, response: str, relation_id: Any = "*") -> dict[str, Any]:
    rows = [h for h in report["sources"][label]["hypotheses"]
            if h["driver"] == driver and h["response"] == response
            and (relation_id == "*" or h["relation_id"] == relation_id)]
    assert len(rows) == 1, rows
    return rows[0]


def _fake(i: int, kind: str, status: str, source: str, stratum: str | None = None) -> dict[str, Any]:
    """A made-up reported hypothesis (only the fields the counts and the line read)."""
    return {
        "driver": f"d{i}", "response": f"r{i}", "relation_id": None if source == "control" else f"rel{i % 3}",
        "kind": kind, "status": status, "reason": None if status == "confirmed" else "weak",
        "source": source, "stratum": stratum, "group": None, "stability": None,
    }


def _sources(cat_conf: int, cat_n: int, ctl_conf: int, ctl_n: int) -> dict[str, dict[str, Any]]:
    cat = [_fake(i, "physical", "confirmed" if i < cat_conf else "rejected", "catalogue") for i in range(cat_n)]
    ctl = [_fake(1000 + i, "physical", "confirmed" if i < ctl_conf else "rejected", "control", "control_other")
           for i in range(ctl_n)]
    return {"catalogue": {"source": "catalogue", "hypotheses": cat},
            "control": {"source": "control", "hypotheses": ctl}}


# --------------------------------------------------------------------------- #
# (1) frame
# --------------------------------------------------------------------------- #


def test_site_frame_has_channel_key_columns_and_utc_index(site, tmp_path):
    f = frame_mod.site_frame(site["csv"])
    assert set(f.columns) == {"light", "outdoor_temp", "temperature", "humidity", "measured_hd"}
    assert isinstance(f.index, pd.DatetimeIndex) and str(f.index.tz) == "UTC"
    assert f.index.is_monotonic_increasing and f.index.is_unique
    assert len(f) == len(site["raw"]) > 0
    assert all(f[c].dtype == np.float64 for c in f.columns)
    # The file's own cadence, not resampled; each column holds its own header's values.
    assert (f.index[1] - f.index[0]) == pd.Timedelta(minutes=CADENCE_MIN)
    np.testing.assert_allclose(f["temperature"].to_numpy(), site["raw"][HEADERS["temperature"]].to_numpy())
    np.testing.assert_allclose(f["light"].to_numpy(), site["raw"][HEADERS["light"]].to_numpy())
    assert f.attrs["duplicate_rows_dropped"] == 0

    # Unsorted rows and a repeated timestamp: time order, the first row kept, the drop counted.
    raw = site["raw"].iloc[:200].copy()
    dup = raw.iloc[[5]].copy()
    dup[HEADERS["temperature"]] = -99.0
    messy = pd.concat([raw.iloc[100:], raw.iloc[:100], dup], ignore_index=True)
    g = frame_mod.site_frame(corpus.write_raw_csv(messy, tmp_path / "messy.csv"))
    assert g.attrs["duplicate_rows_dropped"] == 1
    assert len(g) == 200 and g.index.is_monotonic_increasing and g.index.is_unique
    assert g["temperature"].iloc[5] == pytest.approx(raw[HEADERS["temperature"]].iloc[5])


def test_week_lists_are_the_injection_harness_lists(report):
    assert frame_mod.week_list("calibration") is weeks_mod.CLEAN_WEEKS_CALIBRATION
    assert frame_mod.week_list("test") is weeks_mod.CLEAN_WEEKS_TEST
    cal, test = frame_mod.weeks("calibration"), frame_mod.weeks("test")
    assert tuple(cal) == weeks_mod.CLEAN_WEEKS_CALIBRATION and tuple(test) == weeks_mod.CLEAN_WEEKS_TEST
    for k, (start, end) in {**cal, **test}.items():
        assert start == weeks_mod.week_start(k) and end == weeks_mod.week_start(k + 1)
    assert report["meta"]["weeks"] == {"calibration": list(weeks_mod.CLEAN_WEEKS_CALIBRATION),
                                       "test": list(weeks_mod.CLEAN_WEEKS_TEST)}
    with pytest.raises(ValueError):
        frame_mod.weeks("other")


# --------------------------------------------------------------------------- #
# (2) graph: validation
# --------------------------------------------------------------------------- #


def test_validate_graph_gets_the_light_channel_and_the_levels_frame(site, monkeypatch):
    """ADR-064 §16: light_binding_of(nodes), dark_level None, frame = the levels the anomalies came from."""
    calls: list[dict[str, Any]] = []
    anomaly_calls: list[pd.DataFrame] = []
    real_validate, real_anomalies = graph.rv.validate_graph, graph.rv.anomalies

    def spy_anomalies(levels):
        anomaly_calls.append(levels)
        return real_anomalies(levels)

    def spy_validate(anom, hyps, cal, light_key, dark_level, test=None, *, frame=None):
        calls.append({"anom": anom, "light_key": light_key, "dark_level": dark_level, "frame": frame,
                      "cal": cal, "test": test, "n": len(hyps)})
        return real_validate(anom, hyps, cal, light_key, dark_level, test, frame=frame)

    monkeypatch.setattr(graph.rv, "anomalies", spy_anomalies)
    monkeypatch.setattr(graph.rv, "validate_graph", spy_validate)
    rep = graph.build_graph_report(frame_mod.site_frame(site["csv"]),
                                   [site["files"]["catalogue"], site["files"]["control"]], NODES, {})
    assert len(anomaly_calls) == 1  # once, for every source
    assert len(calls) == 2 and [c["n"] for c in calls] == [len(CATALOGUE), len(CONTROL)]
    for c in calls:
        assert c["light_key"] == "light" and c["dark_level"] is None
        assert c["frame"] is anomaly_calls[0] and c["frame"].index.equals(c["anom"].index)
        assert tuple(c["cal"]) == weeks_mod.CLEAN_WEEKS_CALIBRATION and tuple(c["test"]) == weeks_mod.CLEAN_WEEKS_TEST
    assert rep["meta"]["light_channel"] == {"key": "light", "role": "exogenous_weather", "quantity": "global_radiation"}
    assert "dark_level" not in json.dumps(rep)


def test_true_link_confirmed_and_shared_cycle_pair_not_in_the_report(site, report):
    true = _row(report, "catalogue", "outdoor_temp", "temperature", "outdoor_drives_indoor_temperature")
    assert true["status"] == "confirmed" and true["reason"] is None
    assert true["lag_star_minutes"] == TRUE_LAG_CAL and true["r"] > 0.3 and true["margin_over_null"] > 0
    assert ["outdoor_temp", "temperature", "outdoor_drives_indoor_temperature"] in report["sources"]["catalogue"]["confirmed_edges"]

    # Positive control: the levels of light and humidity are strongly correlated through the daily cycle alone.
    rho = spearmanr(site["raw"][HEADERS["light"]], site["raw"][HEADERS["humidity"]]).statistic
    assert rho < -0.5
    for d, r in (("light", "humidity"), ("humidity", "light")):
        row = _row(report, "control", d, r)
        assert row["status"] != "confirmed"
        assert [d, r, "novel"] not in report["sources"]["control"]["confirmed_edges"]
    edges = [tuple(e[:2]) for b in report["sources"].values() for e in b["confirmed_edges"]]
    assert ("light", "humidity") not in edges and ("humidity", "light") not in edges


def test_test_weeks_are_reported_and_never_decide(site, report):
    from src.models.site_detection import relation_validation as rv

    true = _row(report, "catalogue", "outdoor_temp", "temperature", "outdoor_drives_indoor_temperature")
    # The calibration weeks chose lag* = 30; the test weeks are judged at that lag, where the link has moved away.
    assert true["status"] == "confirmed" and true["lag_star_minutes"] == TRUE_LAG_CAL
    assert true["stability"]["lag_star_minutes"] == TRUE_LAG_CAL
    assert true["stability"]["status"] != "confirmed"
    # A link that exists on the test weeks only: rejected, its stability block passes.
    late = _row(report, "control", "outdoor_temp", "humidity")
    assert late["status"] == "rejected" and late["stability"]["status"] == "confirmed"
    st = report["sources"]["catalogue"]["stability"]
    rows = report["sources"]["catalogue"]["hypotheses"]
    assert st["confirmed"] == sum(h["status"] == "confirmed" for h in rows) >= 1
    assert st["stable"] == sum(h["status"] == "confirmed" and h["stability"]["status"] == "confirmed" for h in rows)
    assert st["stable"] < st["confirmed"]  # the true link is confirmed and not stable

    # Positive control: had the test weeks decided, lag* would have been 180 and the late link confirmed.
    levels = frame_mod.site_frame(site["csv"])
    anom = rv.anomalies(levels)
    swapped = rv.validate_graph(anom, [TRUE_LINK, next(h for h in CONTROL if (h.driver, h.response) == ("outdoor_temp", "humidity"))],
                                frame_mod.weeks("test"), "light", None, None, frame=levels)
    assert swapped[0].lag_star_minutes == TRUE_LAG_TEST and swapped[1].status == "confirmed"
    # Without test weeks the calibration verdict is the same: the test weeks change nothing but the block.
    alone = rv.validate_graph(anom, [TRUE_LINK], frame_mod.weeks("calibration"), "light", None, None, frame=levels)[0]
    assert (alone.status, alone.lag_star_minutes, alone.r) == (true["status"], true["lag_star_minutes"], true["r"])


def test_first_llm_answer_is_the_graph(report):
    rows = report["sources"]["llm"]["hypotheses"]
    assert [graph.edge_tuple(h) for h in rows] == [hyp.edge_key(h) for h in LLM_FIRST]
    second = {hyp.edge_key(h) for h in LLM_SECOND}
    assert second and not second & {graph.edge_tuple(h) for h in rows}
    assert report["sources"]["llm"]["answer_read"] == 1
    assert report["sources"]["llm"]["first_answer"] == {"error": None, "rule": None, "output_at_cap": False}
    assert all(h["source"] == "llm" for h in rows)


def test_unusable_first_llm_answer_is_reported_not_compared(site, tmp_path):
    """Review N1: a first answer refused by a rule is said to be unusable, never 'every catalogue edge left out'."""
    cut = hyp.Answer(edges=[], rejections_by_rule={}, error=None, rule="schema", input_tokens=100,
                     output_tokens=8192, max_output_tokens=8192, output_at_cap=True)
    bad = _llm(tmp_path / "hyp_llm_cut.json", site["sha"], [LLM_FIRST, LLM_SECOND], first=cut)
    rep = graph.build_graph_report(frame_mod.site_frame(site["csv"]), [site["files"]["catalogue"], bad], NODES, {})
    block = rep["sources"]["llm"]
    assert block["hypotheses"] == [] and block["answer_read"] == 1
    assert block["first_answer"] == {"error": None, "rule": "schema", "output_at_cap": True}
    assert block["comparison"] == {"llm_only": None, "left_out": None, "note": "first answer not usable: schema"}
    md = graph_markdown.render_markdown(rep)
    assert "Source llm: first answer not usable: schema" in md
    assert "Comparison with the catalogue: first answer not usable: schema." in md
    assert "left out:" not in md and "First answer read: error —, rule schema, output at cap yes." in md
    assert check_report.check(rep) == []
    # The comparison the reviewer feared (an empty answer read as "every catalogue edge left out") is caught.
    edited = copy.deepcopy(rep)
    edited["sources"]["llm"]["comparison"] = graph.llm_comparison([], rep["sources"]["catalogue"]["hypotheses"])
    assert edited["sources"]["llm"]["comparison"]["left_out"]["total"] == len(CATALOGUE) > 0
    assert any(p.startswith("$.sources.llm.comparison") for p in check_report.check(edited))
    # A failed call is unusable too, and the error is the reason.
    assert graph.unusable_note({"error": "call_error:Timeout", "rule": None}) == "first answer not usable: call_error:Timeout"
    assert graph.unusable_note({"error": None, "rule": None, "output_at_cap": False}) is None


def test_llm_only_and_left_out_edges_are_counted(report):
    comp = report["sources"]["llm"]["comparison"]
    llm_rows = {graph.edge_tuple(h): h for h in report["sources"]["llm"]["hypotheses"]}
    cat_rows = {graph.edge_tuple(h): h for h in report["sources"]["catalogue"]["hypotheses"]}
    novel = ("outdoor_temp", "humidity", "novel")
    assert comp["note"] is None
    assert comp["llm_only"]["total"] == 1 and comp["llm_only"]["edges"][0]["edge"] == list(novel)
    assert comp["llm_only"]["confirmed"] == int(llm_rows[novel]["status"] == "confirmed")
    left = set(cat_rows) - {hyp.edge_key(TRUE_LINK)}
    assert len(left) == len(CATALOGUE) - 1 > 0
    assert comp["left_out"]["total"] == len(left)
    assert {tuple(e["edge"]) for e in comp["left_out"]["edges"]} == left
    expected_conf = sum(cat_rows[k]["status"] == "confirmed" for k in left)
    assert expected_conf > 0 and comp["left_out"]["confirmed"] == expected_conf
    # Without a catalogue file there is nothing to compare with, and the report says so.
    alone = graph.llm_comparison(list(llm_rows.values()), None)
    assert alone["llm_only"] is None and alone["left_out"] is None and "no catalogue file" in alone["note"]


# --------------------------------------------------------------------------- #
# Line prior_informative (made-up counts)
# --------------------------------------------------------------------------- #


def test_prior_informative_met_with_separated_intervals():
    line = graph.prior_informative(18, 20, 5, 100)
    lo, _ = wilson_interval(18, 20)
    _, hi = wilson_interval(5, 100)
    assert lo > hi
    assert line["met"] is True and line["word"] == "met" and line["why"] is None
    assert line["catalogue_non_identity"] == {"confirmed": 18, "n": 20, "share": 0.9, "wilson95": list(wilson_interval(18, 20))}
    assert line["control_other"]["wilson95"] == list(wilson_interval(5, 100))
    assert graph.lines_of(_sources(18, 20, 5, 100))["prior_informative"]["word"] == "met"


def test_prior_informative_not_met_when_shares_are_equal():
    for c, n in ((10, 20), (50, 100), (20, 20)):
        line = graph.prior_informative(c, n, c, n)
        assert line["met"] is False and line["word"] == "not met"
    assert graph.lines_of(_sources(10, 20, 10, 20))["prior_informative"]["word"] == "not met"


def test_prior_informative_not_met_when_intervals_overlap():
    """A higher point share is not enough: the intervals must be separated (the line compares bounds)."""
    line = graph.prior_informative(6, 10, 4, 10)
    assert line["catalogue_non_identity"]["share"] > line["control_other"]["share"]
    assert line["catalogue_non_identity"]["wilson95"][0] <= line["control_other"]["wilson95"][1]
    assert line["met"] is False and line["word"] == "not met"


def test_prior_informative_not_met_with_an_empty_side():
    for args, side in (((0, 0, 0, 50), "catalogue"), ((10, 10, 0, 0), "control_other"), ((0, 0, 0, 0), "both")):
        line = graph.prior_informative(*args)
        assert line["met"] is False and line["word"] == "not met"
        if side in ("catalogue", "both"):
            assert "no catalogue hypothesis" in line["why"]
        if side in ("control_other", "both"):
            assert "no control_other hypothesis" in line["why"]
    assert graph.lines_of({})["prior_informative"]["why"] is not None


# --------------------------------------------------------------------------- #
# Control strata
# --------------------------------------------------------------------------- #


def test_control_is_split_into_reverse_and_other(site, report):
    cat_pairs = {(h.driver, h.response) for h in CATALOGUE}
    rows = report["sources"]["control"]["hypotheses"]
    reverse = {(h["driver"], h["response"]) for h in rows if h["stratum"] == "control_reverse"}
    other = {(h["driver"], h["response"]) for h in rows if h["stratum"] == "control_other"}
    assert reverse == {(r, d) for d, r in cat_pairs} and ("temperature", "outdoor_temp") in reverse
    assert ("light", "humidity") in other
    # Together the two strata are the control file's hypotheses, each once.
    assert reverse | other == {(h.driver, h.response) for h in CONTROL} and not reverse & other
    strata = report["sources"]["control"]["strata"]
    assert strata["control_reverse"]["total"] == len(reverse) > 0
    assert strata["control_other"]["total"] == len(other) > 0
    assert strata["control_reverse"]["total"] + strata["control_other"]["total"] == len(CONTROL)

    # A pair that is a catalogue pair in both directions gives no control hypothesis.
    nodes = [ChannelBinding("temperature", "indoor_sensor", "air_temperature", "°C", "", "measured"),
             ChannelBinding("measured_leeward_vent_1", "actuator_state", "vent_position", "%", "", "measured")]
    both = hyp.from_catalogue(nodes)
    pairs = {(h.driver, h.response) for h in both}
    assert pairs == {("temperature", "measured_leeward_vent_1"), ("measured_leeward_vent_1", "temperature")}
    assert hyp.control(nodes, exclude=both) == ()

    # Without a catalogue file every control hypothesis is control_other, and the report says so.
    rep = graph.build_graph_report(frame_mod.site_frame(site["csv"]), [site["files"]["control"]], NODES, {})
    block = rep["sources"]["control"]
    assert {h["stratum"] for h in block["hypotheses"]} == {"control_other"}
    assert block["strata"]["control_reverse"]["total"] == 0 and block["strata_note"] == graph.NO_CATALOGUE_NOTE
    assert report["sources"]["control"]["strata_note"] is None


def test_prior_informative_reads_neither_identity_nor_reverse_pairs():
    def word_and_read(sources):
        line = graph.lines_of(sources)["prior_informative"]
        return line["word"], line["catalogue_non_identity"], line["control_other"], line["not_read"]

    # Met: 10 of 10 against 0 of 20. Thirty confirmed reverse pairs must change nothing the line reads.
    base = _sources(10, 10, 0, 20)
    word, cat, ctl, nr = word_and_read(base)
    assert word == "met"
    more = copy.deepcopy(base)
    more["control"]["hypotheses"] += [_fake(2000 + i, "physical", "confirmed", "control", "control_reverse")
                                      for i in range(30)]
    w2, cat2, ctl2, nr2 = word_and_read(more)
    assert (w2, cat2, ctl2) == (word, cat, ctl)
    assert nr2["control_reverse"] == {"confirmed": 30, "n": 30} != nr["control_reverse"]

    # Not met: 3 of 10 against 1 of 20. Forty confirmed identity hypotheses must change nothing the line reads.
    base = _sources(3, 10, 1, 20)
    word, cat, ctl, nr = word_and_read(base)
    assert word == "not met"
    more = copy.deepcopy(base)
    more["catalogue"]["hypotheses"] += [_fake(3000 + i, "identity", "confirmed", "catalogue") for i in range(40)]
    w2, cat2, ctl2, nr2 = word_and_read(more)
    assert (w2, cat2, ctl2) == (word, cat, ctl)
    assert nr2["catalogue_identity"] == {"confirmed": 40, "n": 40} != nr["catalogue_identity"]


# --------------------------------------------------------------------------- #
# Catalogue block, report keys and counts
# --------------------------------------------------------------------------- #


def test_report_states_the_catalogue_version_and_review_counts(report):
    cat = report["catalogue"]
    assert cat["version"] == rc.CATALOGUE_VERSION == "adr-064.1"
    assert cat["reviewed_on"] == rc.CATALOGUE_REVIEWED_ON
    assert cat["review_counts"] == rc.review_counts() and sum(cat["review_counts"].values()) > 0
    assert cat["unverified"] is True  # version 1: every bindable entry is unreviewed
    assert cat["review_sheet"] == "docs/architecture/relation-catalogue-review.md"
    for h in report["sources"]["catalogue"]["hypotheses"]:
        assert h["review_status"] == rc.entry_by_id(h["relation_id"]).review_status == "unreviewed"
        assert h["group"] == rc.entry_by_id(h["relation_id"]).group


def test_report_keys_and_counts_are_consistent(site, report):
    assert tuple(report) == graph.REPORT_KEYS and report["report_kind"] == graph.REPORT_KIND
    assert [h.driver for h in CATALOGUE] == [h["driver"] for h in report["sources"]["catalogue"]["hypotheses"]]
    for label, block in report["sources"].items():
        rows = block["hypotheses"]
        assert rows and block["counts"]["total"] == len(rows)
        for s in graph.STATUSES:
            assert block["counts"]["by_status"][s] == sum(h["status"] == s for h in rows)
        for r in graph.REASONS:
            assert block["counts"]["by_reason"][r] == sum(h["reason"] == r for h in rows)
        for rid, c in block["counts"]["by_relation"].items():
            assert c["total"] == sum(h["relation_id"] == rid for h in rows)
            assert c["confirmed"] == sum(h["relation_id"] == rid and h["status"] == "confirmed" for h in rows)
        for grp, c in block["counts"]["by_group"].items():
            assert c["total"] == sum(h["group"] == grp for h in rows)
        assert block["confirmed_edges"] == [list(graph.edge_tuple(h)) for h in rows if h["status"] == "confirmed"]
    ctl = report["sources"]["control"]
    for s in graph.STRATA:
        assert ctl["strata"][s]["by_status"]["confirmed"] == sum(
            h["stratum"] == s and h["status"] == "confirmed" for h in ctl["hypotheses"])
    meta = report["meta"]
    for key in ("commit", "commit_date", "tracked_changes_at_run", "run_started_utc", "duration_seconds"):
        assert key in meta
    assert meta["tenant"] == {"sha256": site["sha"], "data_lines": len(site["raw"])}
    assert [f["csv_sha256"] for f in meta["hypothesis_files"]] == [site["sha"]] * 3
    assert [(f["source"], f["variant"]) for f in meta["hypothesis_files"]] == [("catalogue", None), ("control", None), ("llm", "named")]
    from src import config
    assert meta["relation_graph_constants"]["RELATION_GRAPH_MIN_ABS_CORRELATION"] == config.RELATION_GRAPH_MIN_ABS_CORRELATION
    assert meta["relation_graph_constants"]["RELATION_GRAPH_LAG_GRID_MINUTES"] == list(config.RELATION_GRAPH_LAG_GRID_MINUTES)
    assert str(site["csv"]) not in site["out"].read_text(encoding="utf-8")
    assert report["lines"] == graph.lines_of(report["sources"])


def test_hypothesis_file_outside_the_repo_is_written_by_name(site, report):
    """Review N5: no absolute path (a home directory) in a committed report."""
    paths = [f["path"] for f in report["meta"]["hypothesis_files"]]
    assert paths == ["hyp_catalogue.json", "hyp_control.json", "hyp_llm.json"]
    assert str(site["dir"]) not in site["out"].read_text(encoding="utf-8")
    inside = Path(__file__)
    assert graph.repo_path(inside) == "tests/research/relation_graph/test_graph.py"
    assert graph.REPO_ROOT == Path(__file__).resolve().parents[3]


def test_git_failure_writes_null_not_a_clean_tree(monkeypatch, tmp_path):
    """Review N2: a failed git check never yields tracked_changes_at_run false."""
    real = run_graph.git_meta()
    assert len(real["commit"]) == 40 and isinstance(real["tracked_changes_at_run"], bool) and real["commit_date"]
    none = {"commit": None, "commit_date": None, "tracked_changes_at_run": None}
    monkeypatch.setattr(run_graph, "GIT", str(tmp_path / "no-such-git"))
    assert run_graph.git_meta() == none
    monkeypatch.undo()
    # Not a work tree: git exits non-zero.
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.setattr(run_graph, "REPO_ROOT", tmp_path)
    assert run_graph.git_meta() == none


def test_forbidden_keys_finds_a_level(report):
    assert graph.forbidden_keys(report) == []
    bad = copy.deepcopy(report)
    bad["sources"]["catalogue"]["hypotheses"][0]["level"] = 12.5
    bad["meta"]["series"] = [1.0, 2.0]
    assert sorted(graph.forbidden_keys(bad)) == ["$.meta.series", "$.sources.catalogue.hypotheses[0].level"]
    assert graph.forbidden_keys({"a": [{"b": {"slope": 1}}]}) == ["$.a[0].b.slope"]


def test_runner_raises_on_a_forbidden_key(site, monkeypatch, tmp_path):
    real = graph.build_graph_report

    def with_level(*args, **kwargs):
        rep = real(*args, **kwargs)
        rep["sources"]["catalogue"]["hypotheses"][0]["level"] = 21.4
        return rep

    monkeypatch.setattr(graph, "build_graph_report", with_level)
    out = tmp_path / "bad.json"
    with pytest.raises(RuntimeError, match="level"):
        run_graph.main(["--hypotheses", str(site["files"]["catalogue"]), "--out", str(out)], source=site["csv"])
    assert not out.exists() and not out.with_suffix(".md").exists()


def test_runner_writes_neither_file_when_the_markdown_fails(site, report, monkeypatch, tmp_path):
    """Review N6: the Markdown is rendered before the JSON is written."""
    monkeypatch.setattr(graph, "build_graph_report", lambda *a, **k: copy.deepcopy(report))

    def broken(rep):
        raise RuntimeError("render failed")

    monkeypatch.setattr(graph_markdown, "render_markdown", broken)
    out = tmp_path / "half.json"
    with pytest.raises(RuntimeError, match="render failed"):
        run_graph.main(["--hypotheses", str(site["files"]["catalogue"]), "--out", str(out)], source=site["csv"])
    assert not out.exists() and not out.with_suffix(".md").exists()


# --------------------------------------------------------------------------- #
# Runner: blocked
# --------------------------------------------------------------------------- #


def test_blocked_without_the_tenant_file(site, monkeypatch, tmp_path, capsys):
    out = tmp_path / "r.json"
    argv = ["--hypotheses", str(site["files"]["catalogue"]), "--out", str(out)]
    monkeypatch.delenv(run_graph.TENANT_ENV, raising=False)
    assert run_graph.main(argv) == run_graph.EXIT_BLOCKED == 3
    assert "blocked:" in capsys.readouterr().err
    monkeypatch.setenv(run_graph.TENANT_ENV, str(tmp_path / "missing.csv"))
    assert run_graph.main(argv) == 3
    # A file that exists but is not the tenant file of REAL-1 (another sha256).
    monkeypatch.setenv(run_graph.TENANT_ENV, str(site["csv"]))
    assert run_graph.main(argv) == 3
    assert "differs from REAL-1" in capsys.readouterr().err
    # Review N6: a missing REAL-1 file is blocked, not a traceback.
    monkeypatch.setattr(run_graph, "BEFORE_PATH", tmp_path / "no_real_data_check.json")
    assert run_graph.main(argv) == 3
    assert "no_real_data_check.json does not exist" in capsys.readouterr().err
    assert not out.exists()


def test_blocked_when_a_hypothesis_file_is_for_another_csv(site, tmp_path, capsys):
    other = _static(tmp_path / "other.json", "catalogue", "0" * 64, list(CATALOGUE))
    out = tmp_path / "r.json"
    code = run_graph.main(["--hypotheses", str(site["files"]["control"]), "--hypotheses", str(other),
                           "--out", str(out)], source=site["csv"])
    assert code == 3 and "blocked:" in capsys.readouterr().err
    assert not out.exists()


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #


def test_markdown_starts_with_the_line(report, markdown):
    first = markdown.splitlines()[0]
    line = report["lines"]["prior_informative"]
    assert first.startswith(f"prior_informative: {line['word']} ")
    for side in ("catalogue_non_identity", "control_other"):
        s = line[side]
        lo, hi = s["wilson95"]
        assert f"{s['confirmed']} of {s['n']} confirmed, Wilson 95 % [{lo:.3f}, {hi:.3f}]" in first


def test_markdown_second_line_says_unverified(report, markdown):
    counts = rc.review_counts()
    expected = (f"catalogue {rc.CATALOGUE_VERSION}: UNVERIFIED, {counts['unreviewed']} of {sum(counts.values())} "
                "entries unreviewed (review sheet: docs/architecture/relation-catalogue-review.md)")
    assert markdown.splitlines()[1] == expected
    assert counts["unreviewed"] > 0
    reviewed = copy.deepcopy(report)
    reviewed["catalogue"].update(reviewed_on="2027-01-20", unverified=False,
                                 review_counts={"unreviewed": 0, "confirmed": 24, "changed": 1, "struck": 1})
    assert graph_markdown.render_markdown(reviewed).splitlines()[1] == (
        "catalogue adr-064.1: REVIEWED on 2027-01-20, 0 of 26 entries unreviewed "
        "(review sheet: docs/architecture/relation-catalogue-review.md)")


def _md_tables(markdown: str) -> dict[str, list[list[str]]]:
    out: dict[str, list[list[str]]] = {}
    label = None
    for line in markdown.splitlines():
        if line.startswith("## Source "):
            label = line[len("## Source "):]
            out[label] = []
        elif label and line.startswith("| ") and not line.startswith("| driver") and not line.startswith(
                "| catalogue entry") and len(line.split(" | ")) == 13:
            out[label].append([c.strip() for c in line.strip("|").split(" | ")])
        elif line.startswith("## Limits"):
            label = None
    return out


def test_markdown_figures_equal_the_json(report, markdown):
    def f3(x):
        return "—" if x is None else f"{x:.3f}"

    tables = _md_tables(markdown)
    assert set(tables) == set(report["sources"])
    for label, block in report["sources"].items():
        rows = tables[label]
        assert len(rows) == len(block["hypotheses"]) > 0
        for cells, h in zip(rows, block["hypotheses"]):
            assert cells[0] == h["driver"] and cells[1] == h["response"]
            assert cells[2] == (h["relation_id"] or "novel") and cells[3] == h["kind"]
            assert cells[4] == (h["stratum"] or h["review_status"] or "—")
            assert cells[5] == h["sign"] and cells[6] == h["status"] and cells[7] == (h["reason"] or "—")
            assert cells[8] == ("—" if h["lag_star_minutes"] is None else str(h["lag_star_minutes"]))
            assert cells[9] == f3(h["r"]) and cells[10] == f3(h["sign_share"]) and cells[11] == f3(h["margin_over_null"])
            assert cells[12].startswith("yes" if h["stability"]["status"] == "confirmed" else "no")
        c = block["counts"]
        assert f"Counts: {c['total']} hypotheses: confirmed {c['by_status']['confirmed']}, " in markdown
        for rid, row in c["by_relation"].items():
            assert f"| {rid} | {row['total']} | {row['confirmed']} | {row['rejected']} | {row['untestable']} |" in markdown
        st = block["stability"]
        assert f"{st['stable']} of {st['confirmed']} confirmed links pass" in markdown
    for name, s in report["sources"]["control"]["strata"].items():
        assert f"- {name}: {s['total']} hypotheses: confirmed {s['by_status']['confirmed']}, " in markdown
    nr = report["lines"]["prior_informative"]["not_read"]
    assert (f"catalogue identity {nr['catalogue_identity']['confirmed']} of {nr['catalogue_identity']['n']} confirmed; "
            f"control_reverse {nr['control_reverse']['confirmed']} of {nr['control_reverse']['n']} confirmed") in markdown
    assert "## Limits (ADR-064 §12)" in markdown and "One site" in markdown and "Typed levels" in markdown
    assert "Multiplicity" in markdown


# --------------------------------------------------------------------------- #
# check_report
# --------------------------------------------------------------------------- #


def test_check_report_passes_on_a_fresh_report(site, capsys):
    import subprocess
    import sys

    assert check_report.check(json.loads(site["out"].read_text(encoding="utf-8"))) == []
    assert check_report.main([str(site["out"])]) == 0
    assert "agrees" in capsys.readouterr().out
    done = subprocess.run([sys.executable, "-m", "tests.research.relation_graph.check_report", str(site["out"])],
                          cwd=Path(__file__).resolve().parents[3], capture_output=True, text=True, check=False,
                          env={k: v for k, v in os.environ.items() if k != "PASS1_TENANT_CSV"})
    assert done.returncode == 0, done.stdout + done.stderr


def _check_file(tmp_path: Path, rep: dict[str, Any], capsys) -> tuple[int, str]:
    p = tmp_path / "edited.json"
    p.write_text(json.dumps(rep), encoding="utf-8")
    code = check_report.main([str(p)])
    return code, capsys.readouterr().out


def test_check_report_fails_when_a_count_or_a_line_is_edited(report, tmp_path, capsys):
    rep = copy.deepcopy(report)
    rep["sources"]["catalogue"]["counts"]["by_status"]["confirmed"] += 1
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.sources.catalogue.counts.by_status.confirmed" in out and len(out.strip().splitlines()) == 1

    rep = copy.deepcopy(report)
    line = rep["lines"]["prior_informative"]
    line["word"] = "met" if line["word"] == "not met" else "not met"
    line["met"] = not line["met"]
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.lines.prior_informative.word" in out and "$.lines.prior_informative.met" in out

    # A hypothesis's status edited without its counts: the counts, the edges and the line no longer agree.
    rep = copy.deepcopy(report)
    row = next(h for h in rep["sources"]["control"]["hypotheses"] if h["stratum"] == "control_other" and h["status"] != "confirmed")
    row["status"], row["reason"] = "confirmed", None
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.sources.control.counts" in out and "$.lines.prior_informative" in out

    rep = copy.deepcopy(report)
    rep["sources"]["control"]["hypotheses"][0]["stratum"] = (
        "control_other" if rep["sources"]["control"]["hypotheses"][0]["stratum"] == "control_reverse" else "control_reverse")
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.sources.control.hypotheses[0].stratum" in out

    for edit in ({"report_kind": "something_else"}, {"extra": 1}):
        rep = {**copy.deepcopy(report), **edit}
        code, out = _check_file(tmp_path, rep, capsys)
        assert code == 1 and out.strip()
    rep = copy.deepcopy(report)
    rep["catalogue"]["unverified"] = False
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.catalogue.unverified" in out


def test_check_report_recomputes_catalogue_fields_from_the_entry(report, tmp_path, capsys):
    """Review N3: kind, group and review status of a catalogue row follow from its relation id."""
    rows = report["sources"]["catalogue"]["hypotheses"]
    i = next(k for k, h in enumerate(rows) if h["kind"] != "identity" and h["status"] == "confirmed")
    for field, value in (("kind", "identity"), ("group", "no_such_group"), ("review_status", "confirmed")):
        rep = copy.deepcopy(report)
        rep["sources"]["catalogue"]["hypotheses"][i][field] = value
        code, out = _check_file(tmp_path, rep, capsys)
        assert code == 1 and f"$.sources.catalogue.hypotheses[{i}].{field}" in out
    # Another catalogue version: the module's entries are not the file's, so the fields are not compared.
    rep = copy.deepcopy(report)
    rep["catalogue"]["version"] = "adr-064.0"
    rep["sources"]["catalogue"]["hypotheses"][i]["review_status"] = "confirmed"  # read by no count
    assert check_report.check(rep) == []


def test_check_report_reports_a_malformed_file_in_one_line(report, tmp_path, capsys):
    """Review N4: a truncated or hand-edited file is one line per difference, never a traceback."""
    p = tmp_path / "truncated.json"
    p.write_text(json.dumps(report)[:500], encoding="utf-8")
    assert check_report.main([str(p)]) == 1
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "not a readable JSON report" in out[0]

    rep = copy.deepcopy(report)
    del rep["sources"]["control"]["hypotheses"]
    del rep["sources"]["catalogue"]["hypotheses"][0]["status"]
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1
    assert out.strip().splitlines() == ["$.sources.catalogue.hypotheses[0].status: missing",
                                        "$.sources.catalogue.hypotheses[0].status: None is not a status",
                                        "$.sources.control.hypotheses: missing"]

    for path, value in ((("sources", "llm", "answer_read"), 2), (("sources", "control", "strata_note"), "edited")):
        rep = copy.deepcopy(report)
        rep[path[0]][path[1]][path[2]] = value
        code, out = _check_file(tmp_path, rep, capsys)
        assert code == 1 and "$." + ".".join(path) in out
    rep = copy.deepcopy(report)
    del rep["sources"]["llm"]["first_answer"]
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.sources.llm.first_answer: missing" in out


def test_check_report_names_each_mistyped_field(report, tmp_path, capsys):
    """Review N4, every shape the structure check reads: one named line each, exit 1, no traceback."""
    def lines(rep: dict[str, Any]) -> list[str]:
        code, out = _check_file(tmp_path, rep, capsys)
        assert code == 1
        return out.strip().splitlines()

    rep = copy.deepcopy(report)
    rep["catalogue"], rep["sources"] = [], []
    assert lines(rep) == ["$.catalogue: not an object", "$.sources: not an object"]

    rep = copy.deepcopy(report)
    rep["sources"]["control"] = "x"
    rep["sources"]["llm"]["hypotheses"] = {}
    rep["sources"]["catalogue"]["hypotheses"][0] = 7
    rep["sources"]["catalogue"]["hypotheses"][1]["reason"] = "no_such_reason"
    assert lines(rep) == ["$.sources.catalogue.hypotheses[0]: not an object",
                          "$.sources.catalogue.hypotheses[1].reason: 'no_such_reason' is not a reason",
                          "$.sources.control: not an object", "$.sources.llm.hypotheses: not a list"]

    rep = copy.deepcopy(report)
    rep["sources"]["catalogue"]["hypotheses"][0]["relation_id"] = "no_such_entry"
    assert "$.sources.catalogue.hypotheses[0].relation_id: 'no_such_entry' is not an entry of adr-064.1" in lines(rep)

    # A field the structure check does not read, mistyped: still one line, not a traceback.
    rep = copy.deepcopy(report)
    rep["catalogue"]["review_counts"] = []
    out = lines(rep)
    assert len(out) == 1 and "malformed report (AttributeError" in out[0]

    assert check_report.main([str(tmp_path / "absent.json")]) == 1
    assert "not a readable JSON report (FileNotFoundError" in capsys.readouterr().out
    assert check_report.main([]) == 2 and "usage" in capsys.readouterr().err
