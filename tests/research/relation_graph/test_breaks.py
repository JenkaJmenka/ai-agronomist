"""Tests for the relation-graph harness, part 3: broken links, M3, M4, M5 and lines 2 to 4 (ADR-064 §6, §7, §17; RG-7).

No tenant data. A synthetic year (15-minute cadence, 2026-01-01 to the end of week 42, Connext headers) is written
with ``corpus.write_raw_csv`` and passed to the runner as ``source``; RR-1's ``evaluate`` runs on it with one family
variant at a time. The node list is hand-made FOR THE TEST ONLY (the real run takes it from the hypothesis file of
RG-5, which comes from the production upload path).

The simulated site:

- ``outdoor_temp`` -> ``temperature`` (30 min) and ``light`` -> ``temperature`` (30 min, by day only: a ``day``
  link that the catalogue's ``radiation_heats_air`` confirms);
- ``temperature`` -> ``humidity`` at lag 0, negative and tight: the one link that is powered at k;
- ``measured_hd`` is calculated from temperature and humidity (two identity links).

Made-up recheck files hold episodes of several detectors and arms; made-up tables drive the lines.
"""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from scipy.signal import lfilter

from src import config
from src.models.site_detection import relation_breaks as rb
from src.models.site_detection import relation_catalogue as rc
from src.models.site_detection import relation_validation as rv
from src.models.site_detection.contracts import ChannelBinding
from tests.research.injection import corpus, detector_api, faults
from tests.research.injection import weeks as weeks_mod
from tests.research.injection.metrics import Alert, wilson_interval
from tests.research.relation_graph import (
    breaks,
    breaks_markdown,
    check_report,
    detector,
    episode_table,
    graph,
    run_breaks,
)
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import hypotheses as hyp

CADENCE_MIN = 15
SEED = 20261215
STUCK = ("humidity_stuck", "24h_sigma_0")
ONLY = f"{STUCK[0]}:{STUCK[1]}"
REPO = Path(__file__).resolve().parents[3]

HEADERS = {
    "timestamp": "Timestamp",
    "light": "Light Intensity (W/m²) [connext2:METEO LIGHT SENSOR]",
    "outdoor_temp": "Outdoor Temp (°C) [connext2:METEO]",
    "temperature": "Measured Greenhouse Temp (°C) [connext2:Compartment 1]",
    "humidity": "Measured Relative Humidity (%) [connext2:Compartment 1]",
    "measured_hd": "Measured Humidity Deficit (g/m³) [connext2:Compartment 1]",
}

# FOR THE TEST ONLY: a hand-made node list with the humidity-like node declared relative_humidity.
NODES = [
    ChannelBinding("humidity", "indoor_sensor", "relative_humidity", "%", "", "measured"),
    ChannelBinding("light", "exogenous_weather", "global_radiation", "", "meteo", "measured"),
    ChannelBinding("measured_hd", "indoor_sensor", "humidity_deficit", "g/m³", "", "measured"),
    ChannelBinding("outdoor_temp", "exogenous_weather", "air_temperature", "°C", "meteo", "measured"),
    ChannelBinding("temperature", "indoor_sensor", "air_temperature", "°C", "", "measured"),
]
CATALOGUE = hyp.from_catalogue(NODES)


# --------------------------------------------------------------------------- #
# The synthetic year
# --------------------------------------------------------------------------- #


def _ar1(rng: np.random.Generator, n: int, phi: float) -> np.ndarray:
    e = rng.normal(0.0, np.sqrt(1.0 - phi * phi), n)
    e[0] = rng.normal()
    return lfilter([1.0], [1.0, -phi], e)


def _delayed(x: np.ndarray, minutes: int) -> np.ndarray:
    k = minutes // CADENCE_MIN
    return np.concatenate([np.full(k, x[0]), x[:-k]]) if k else x.copy()


def synthetic_raw() -> pd.DataFrame:
    rng = np.random.default_rng(SEED)
    ts = pd.date_range(weeks_mod.week_start(0), weeks_mod.week_start(max(weeks_mod.CLEAN_WEEKS_TEST) + 1),
                       freq=f"{CADENCE_MIN}min", inclusive="left")
    n = len(ts)
    hour = (ts.hour + ts.minute / 60.0).to_numpy()
    doy = ts.dayofyear.to_numpy()
    sun = np.clip(np.sin(np.pi * (hour - 6.0) / 12.0), 0.0, None)
    cloud, outdoor_noise, indoor_noise, humidity_noise = (_ar1(rng, n, 0.9) for _ in range(4))
    cycle = np.sin(2.0 * np.pi * (hour - 9.0) / 24.0)
    season = 6.0 * np.sin(2.0 * np.pi * (doy - 110) / 365.0)

    light = sun * (500.0 + 150.0 * cloud).clip(50.0)
    outdoor = 8.0 + season + 5.0 * cycle + 2.0 * outdoor_noise
    driven = 1.5 * _delayed(outdoor_noise, 30) + 0.3 * indoor_noise + 0.006 * _delayed(light, 30)
    temperature = 20.0 + 0.3 * season + 3.0 * cycle + driven
    humidity = 72.0 - 10.0 * cycle - 2.0 * driven + 0.4 * humidity_noise
    deficit = 0.3 * temperature - 0.1 * humidity + 6.0
    return pd.DataFrame({
        HEADERS["timestamp"]: ts,
        HEADERS["light"]: np.round(light, 2),
        HEADERS["outdoor_temp"]: np.round(outdoor, 3),
        HEADERS["temperature"]: np.round(temperature, 3),
        HEADERS["humidity"]: np.round(humidity, 3),
        HEADERS["measured_hd"]: np.round(deficit, 3),
    })


def hypothesis_file(path: Path, csv_sha: str, edges=CATALOGUE, nodes=NODES) -> Path:
    doc = hyp.HypothesisFile(
        meta=hyp.Meta(date="2026-12-15", git_commit=None, source="catalogue", variant=None,
                      catalogue_version=rc.CATALOGUE_VERSION, csv_sha256=csv_sha, repeat=1),
        nodes=[hyp.node_from_binding(n) for n in nodes],
        answers=[hyp.Answer(edges=[hyp.edge_from_hypothesis(h) for h in edges], rejections_by_rule={}, error=None)],
    )
    hyp.to_file(path, doc)
    return path


def _ep(detector_id: str, channel: str, onset: str, end: str | None, verdict: str, ongoing: bool = False) -> dict:
    return {"detector": detector_id, "binding_key": channel, "channels": [channel], "mode": "shadow",
            "onset": onset, "end": end, "ongoing": ongoing, "verdict": verdict, "rule": "S3"}


# Made-up stuck_tolerant episodes on the synthetic year (clean weeks and others), with REAL-1-like verdicts.
REPORT_EPISODES = [
    _ep("stuck_tolerant", "humidity", "2026-01-14T09:00:00+00:00", "2026-01-14T12:00:00+00:00", "true"),
    _ep("stuck_tolerant", "humidity", "2026-03-04T13:00:00+00:00", "2026-03-04T16:30:00+00:00", "true"),
    _ep("stuck_tolerant", "humidity", "2026-04-22T02:00:00+00:00", "2026-04-22T04:00:00+00:00", "false"),
    _ep("stuck_tolerant", "humidity", "2026-05-20T10:00:00+00:00", "2026-05-20T11:00:00+00:00", "false"),
    _ep("stuck_tolerant", "humidity", "2026-07-08T08:00:00+00:00", "2026-07-08T11:00:00+00:00", "false"),
    _ep("stuck_tolerant", "humidity", "2026-08-19T20:00:00+00:00", "2026-08-19T23:00:00+00:00", "unclear"),
    _ep("stuck_tolerant", "measured_hd", "2026-02-11T09:00:00+00:00", "2026-02-11T12:00:00+00:00", "true"),
    _ep("stuck_tolerant", "temperature", "2026-02-12T09:00:00+00:00", "2026-02-12T12:00:00+00:00", "false"),
    _ep("pair_psychrometric", "humidity", "2026-02-13T09:00:00+00:00", "2026-02-13T12:00:00+00:00", "false"),
]


def recheck_doc(sha: str, full: list[dict], other_arm: list[dict] | None = None) -> dict:
    return {
        "meta": {"commit": "e250d16", "tenant": {"sha256": sha, "data_lines": 0}},
        "arms": {"no_config": {"episodes": other_arm or []}, "full": {"episodes": full}},
    }


def write_json(path: Path, doc: dict) -> Path:
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> dict[str, Any]:
    d = tmp_path_factory.mktemp("rg7")
    raw = synthetic_raw()
    csv = corpus.write_raw_csv(raw, d / "site.csv")
    sha = hyp.file_sha256(csv)
    hyp_file = hypothesis_file(d / "hyp_catalogue.json", sha)
    other = [_ep("stuck_tolerant", "humidity", "2026-01-21T09:00:00+00:00", "2026-01-21T12:00:00+00:00", "true")]
    recheck = write_json(d / "recheck.json", recheck_doc(sha, REPORT_EPISODES, other))
    out = d / "out" / "relation_graph_breaks.json"
    csv_reads: list[str] = []
    real_read = corpus.read_raw_csv

    def counting_read(path, *a, **k):
        csv_reads.append(str(path))
        return real_read(path, *a, **k)

    with pytest.MonkeyPatch.context() as mp:  # review N6: the runner parses the tenant CSV once
        mp.setattr(corpus, "read_raw_csv", counting_read)
        code = run_breaks.main(
            ["--hypotheses", str(hyp_file), "--episodes", str(recheck), "--only-family", ONLY, "--out", str(out)],
            source=csv,
        )
    levels = frame_mod.site_frame(csv)
    return {"dir": d, "csv": csv, "sha": sha, "hyp": hyp_file, "recheck": recheck, "out": out, "code": code,
            "raw": corpus.read_raw_csv(csv), "levels": levels, "csv_reads": csv_reads}


@pytest.fixture(scope="module")
def report(site) -> dict[str, Any]:
    assert site["code"] == 0
    return json.loads(site["out"].read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def markdown(site, report) -> str:
    return site["out"].with_suffix(".md").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def run(site) -> breaks.GraphRun:
    return breaks.graph_model(site["levels"], site["hyp"], NODES)


@pytest.fixture(scope="module")
def stuck_raw(site) -> pd.DataFrame:
    """The year with every scheduled 24-hour humidity freeze of RR-1 injected."""
    edited, _ = faults.inject(site["raw"], faults.schedule_events(*STUCK), seed=0)
    return edited


def _link(run_or_model, driver: str, response: str) -> rb.GraphLink:
    model = getattr(run_or_model, "model", run_or_model)
    return next(gl for gl in model.links if gl.link.driver == driver and gl.link.response == response)


# --------------------------------------------------------------------------- #
# (1) The frozen model
# --------------------------------------------------------------------------- #


def test_synthetic_site_has_the_links_the_tests_rely_on(run):
    """Positive controls for the tests below: the links confirm, one is powered, a day link exists."""
    by = {(r.driver, r.response): r for r in run.results}
    for pair in (("outdoor_temp", "temperature"), ("temperature", "humidity"), ("light", "temperature")):
        assert by[pair].status == "confirmed", by[pair]
    assert by[("light", "temperature")].condition == "day" and not by[("light", "temperature")].condition_unavailable
    assert run.model.usable and run.model.k is not None
    assert _link(run, "temperature", "humidity").powered(run.model.k)
    assert not _link(run, "outdoor_temp", "temperature").powered(run.model.k)
    assert run.light_key == "light" and run.dark_level is not None and run.masks is not None


def test_model_and_k_are_frozen_on_calibration_weeks(site, run):
    """Every test week's humidity stops following temperature: no slope, no spread and no k may change."""
    levels = site["levels"].copy()
    test_rows = breaks.split_rows(levels.index, "test")
    hour = (levels.index.hour + levels.index.minute / 60.0).to_numpy()
    flat = 72.0 - 10.0 * np.sin(2.0 * np.pi * (hour - 9.0) / 24.0)
    levels.loc[test_rows, "humidity"] = np.round(flat[test_rows] + 0.05 * np.cos(np.arange(test_rows.sum())), 3)
    edited = breaks.graph_model(levels, site["hyp"], NODES)

    assert run.model.calibration.calibration_weeks == tuple(weeks_mod.CLEAN_WEEKS_CALIBRATION)
    assert edited.model.calibration.calibration_weeks == tuple(weeks_mod.CLEAN_WEEKS_CALIBRATION)
    assert [(gl.link.driver, gl.link.response) for gl in edited.model.links] == [
        (gl.link.driver, gl.link.response) for gl in run.model.links]
    fitted = [gl for gl in run.model.links if gl.link.fitted]
    assert len(fitted) >= 3
    for a, b in zip(run.model.links, edited.model.links):
        assert (a.link.b, a.link.s, a.link.centre) == (b.link.b, b.link.s, b.link.centre)
        assert a.scale == b.scale
    assert edited.model.k == run.model.k is not None
    assert edited.model.calibration.powered_links == run.model.calibration.powered_links
    assert edited.dark_level == run.dark_level

    # Positive controls: the edit is large. The test weeks score differently, and had they been fitted, the
    # slope of temperature -> humidity would differ.
    a = breaks.score_frame(run).status["humidity"].to_numpy()[test_rows]
    b = breaks.score_frame(edited).status["humidity"].to_numpy()[test_rows]
    assert (a != b).any()
    both = {**frame_mod.weeks("calibration"), **frame_mod.weeks("test")}
    wide = rb.build_graph(edited.anom, edited.results, edited.masks, both)
    assert _link(wide, "temperature", "humidity").link.b != _link(run, "temperature", "humidity").link.b


def test_graph_model_validates_the_first_answer_only(site, tmp_path):
    """A second answer exists only in an llm file; the graph reads the first one (ADR-064 §7)."""
    first = [h for h in CATALOGUE if h.relation_id == "air_temperature_lowers_rh"]
    doc = hyp.HypothesisFile(
        meta=hyp.Meta(date="2026-12-15", git_commit=None, source="llm", variant="named",
                      catalogue_version=rc.CATALOGUE_VERSION, csv_sha256=site["sha"], repeat=2,
                      prompt_version="t", model_requested="m", models_observed=["m"], input_tokens=1,
                      output_tokens=1, pack=hyp.PackInfo(channels=5, left_out=0), max_output_tokens=8192,
                      answers_at_cap=0, answers_read=2),
        nodes=[hyp.node_from_binding(n) for n in NODES],
        answers=[
            hyp.Answer(edges=[hyp.edge_from_hypothesis(dataclasses.replace(h, source="llm"), "high", llm=True)
                              for h in edges],
                       rejections_by_rule={}, error=None, rule=None, input_tokens=1, output_tokens=1,
                       max_output_tokens=8192, output_at_cap=False)
            for edges in (first, CATALOGUE)
        ],
        agreement=hyp.Agreement(answers=[1, 2], pairs=[], in_all=[]),
    )
    r = breaks.graph_model(site["levels"], doc, NODES)
    assert [(x.driver, x.response) for x in r.results] == [("temperature", "humidity")]
    assert len(CATALOGUE) > 1
    with pytest.raises(ValueError, match="not in the frame"):
        breaks.graph_model(site["levels"].drop(columns=["humidity"]), doc, NODES)


# --------------------------------------------------------------------------- #
# (2) The detector
# --------------------------------------------------------------------------- #


def _broken_windows(score: rb.GraphScore) -> set[tuple[str, pd.Timestamp]]:
    return {(ch, ts) for ch in score.status.columns for ts in score.index[score.status[ch].to_numpy() == rb.BROKEN]}


def test_detector_alerts_are_exactly_the_broken_channel_windows(run, stuck_raw, site):
    det = detector.GraphDetector(run)
    assert det.name == "relation_graph" and isinstance(det, detector_api.Detector)
    for raw in (stuck_raw, site["raw"]):
        alerts = det.alerts(raw)
        assert all(isinstance(a, Alert) for a in alerts)
        levels = frame_mod.levels_from_raw(raw)[list(run.levels.columns)]
        score = rb.score_graph(rv.anomalies(levels), run.model, breaks.masks_for(levels, "light", run.dark_level))
        expected = _broken_windows(score)
        assert len(alerts) == len({(a.channel, a.timestamp) for a in alerts}) == len(expected)
        assert {(a.channel, a.timestamp) for a in alerts} == expected
    assert len(det.alerts(stuck_raw)) > len(det.alerts(site["raw"])) > 0


def test_detector_recomputes_anomalies_from_the_frame_it_is_given(run, stuck_raw, site, monkeypatch):
    det = detector.GraphDetector(run)
    clean_alerts = det.alerts(site["raw"])
    seen: list[pd.DataFrame] = []
    real = rv.anomalies

    def spy(levels):
        seen.append(levels.copy())
        return real(levels)

    def no_refit(*args, **kwargs):
        raise AssertionError("the detector must not fit a model on a scored frame")

    monkeypatch.setattr(detector.rv, "anomalies", spy)
    monkeypatch.setattr(breaks, "graph_model", no_refit)
    monkeypatch.setattr(rb, "build_graph", no_refit)
    stuck_alerts = det.alerts(stuck_raw)
    assert len(seen) == 1
    expected = frame_mod.levels_from_raw(stuck_raw)[list(run.levels.columns)]
    pd.testing.assert_frame_equal(seen[0], expected)
    assert not seen[0]["humidity"].equals(run.levels["humidity"])  # the injected frame, not the clean one
    assert {(a.channel, a.timestamp) for a in stuck_alerts} != {(a.channel, a.timestamp) for a in clean_alerts}


def test_frozen_response_on_the_synthetic_year_is_hit_and_the_clean_run_is_not(run, site):
    det = detector.GraphDetector(run)
    rep = detector_api.evaluate(det, site["raw"], [STUCK])
    block = rep["families"][STUCK[0]][STUCK[1]]
    for split in ("calibration", "test", "all"):
        assert block[split]["events"] > 0
        assert block[split]["clean_coincidence"] == 0, block[split]
    assert block["all"]["hits"] >= block["all"]["events"] // 2 > 0
    lo, _ = block["all"]["recall_wilson95"]
    _, hi = block["all"]["clean_coincidence_wilson95"]
    assert lo > hi


# --------------------------------------------------------------------------- #
# (3) The episode table (made-up episodes)
# --------------------------------------------------------------------------- #


def test_humidity_episodes_are_selected_by_inventory_quantity():
    nodes = [
        ChannelBinding("probe_a", "indoor_sensor", "relative_humidity", "%", "", "measured"),
        ChannelBinding("humidity_x", "indoor_sensor", "air_temperature", "°C", "", "measured"),
        ChannelBinding("temperature", "indoor_sensor", "air_temperature", "°C", "", "measured"),
    ]
    eps = [
        _ep("stuck_tolerant", "probe_a", "2026-01-01T00:00:00Z", "2026-01-01T03:00:00Z", "true"),
        _ep("stuck_tolerant", "humidity_x", "2026-01-02T00:00:00Z", "2026-01-02T03:00:00Z", "false"),
        _ep("stuck_tolerant", "humidity", "2026-01-03T00:00:00Z", "2026-01-03T03:00:00Z", "false"),  # no node
        _ep("stuck_tolerant", "temperature", "2026-01-04T00:00:00Z", "2026-01-04T03:00:00Z", "false"),
    ]
    got = episode_table.humidity_episodes(recheck_doc("x", eps), nodes)
    assert [e["channels"] for e in got] == [["probe_a"]]


def test_only_arm_full_and_stuck_tolerant_episodes_are_read():
    nodes = [NODES[0]]
    full = [
        _ep("stuck_tolerant", "humidity", "2026-01-01T00:00:00Z", "2026-01-01T03:00:00Z", "true"),
        _ep("pair_psychrometric", "humidity", "2026-01-02T00:00:00Z", "2026-01-02T03:00:00Z", "true"),
        _ep("stuck_tolerant", "humidity", "2026-01-05T00:00:00Z", "2026-01-05T03:00:00Z", "false"),
        {**_ep("stuck_tolerant", "humidity", "2026-01-06T00:00:00Z", "2026-01-06T03:00:00Z", "false"),
         "channels": ["humidity", "temperature"]},
    ]
    other = [_ep("stuck_tolerant", "humidity", "2026-01-03T00:00:00Z", "2026-01-03T03:00:00Z", "true")]
    doc = recheck_doc("x", full, other)
    doc["arms"]["day_window_only"] = {"episodes": other}
    got = episode_table.humidity_episodes(doc, nodes)
    assert [e["onset"] for e in got] == ["2026-01-01T00:00:00Z", "2026-01-05T00:00:00Z"]


def _hand_score(columns: dict[str, list[tuple[str, str | None]]], start: str, links=()) -> rb.GraphScore:
    """A GraphScore at 5 minutes whose channel windows are given as (status, reason) per sample."""
    n = len(next(iter(columns.values())))
    idx = pd.date_range(start, periods=n, freq="5min", tz="UTC")
    status = pd.DataFrame({c: [s for s, _ in v] for c, v in columns.items()}, index=idx)
    reason = pd.DataFrame({c: [r for _, r in v] for c, v in columns.items()}, index=idx)
    return rb.GraphScore(index=idx, window=pd.Timedelta(minutes=config.RELATION_GRAPH_WINDOW_MINUTES),
                         status=status, reason=reason, links=tuple(links))


def _t(start: str, minutes: int) -> str:
    return (pd.Timestamp(start) + pd.Timedelta(minutes=minutes)).isoformat()


H = rb.HOLDS
B = rb.BROKEN
NT = rb.NOT_TESTABLE
DAY0 = "2026-02-02T00:00:00+00:00"


def _pattern() -> list[tuple[str, str | None]]:
    """Hour 0-6: driver_still; 6-10: holds; 10-14: broken at 12:00 only; 14-18: coverage; 18-24: holds."""
    out: list[tuple[str, str | None]] = []
    for i in range(288):
        h = i * 5 / 60
        if h < 6:
            out.append((NT, rb.DRIVER_STILL))
        elif h < 10:
            out.append((H, None))
        elif h < 14:
            out.append((B, None) if i == 144 else (H, None))
        elif h < 18:
            out.append((NT, rb.COVERAGE))
        else:
            out.append((H, None))
    return out


def test_episode_table_counts_by_verdict_and_status():
    nodes = [ChannelBinding("rh_a", "indoor_sensor", "relative_humidity", "%", "", "measured"),
             ChannelBinding("rh_b", "indoor_sensor", "relative_humidity", "%", "", "measured")]
    score = _hand_score({"rh_a": _pattern()}, DAY0)
    eps = [
        _ep("stuck_tolerant", "rh_a", _t(DAY0, 0), _t(DAY0, 300), "true"),      # 00-05: driver_still
        _ep("stuck_tolerant", "rh_a", _t(DAY0, 360), _t(DAY0, 540), "true"),    # 06-09: holds
        _ep("stuck_tolerant", "rh_a", _t(DAY0, 600), _t(DAY0, 780), "true"),    # 10-13: broken at 12:00
        _ep("stuck_tolerant", "rh_a", _t(DAY0, 840), _t(DAY0, 1060), "false"),  # 14-17:40: coverage
        _ep("stuck_tolerant", "rh_a", _t(DAY0, 610), _t(DAY0, 715), "false"),   # ends before 12:00: holds
        _ep("stuck_tolerant", "rh_a", _t(DAY0, 700), _t(DAY0, 730), "unclear"),  # short: one window, 12:10
        _ep("stuck_tolerant", "rh_b", _t(DAY0, 600), _t(DAY0, 780), "unclear"),  # no link: no_powered_link
    ]
    m5 = episode_table.m5_block(recheck_doc("x", eps), nodes, score)
    rows = m5["episodes"]
    assert [(r["status"], r["reason"]) for r in rows] == [
        (NT, rb.DRIVER_STILL), (H, None), (B, None), (NT, rb.COVERAGE), (H, None), (H, None),
        (NT, rb.NO_POWERED_LINK)]
    t = m5["table"]
    assert t["true"] == {"broken": 1, "holds": 1, "not_testable:driver_still": 1, "not_testable:coverage": 0,
                         "not_testable:no_powered_link": 0, "total": 3}
    assert t["false"] == {"broken": 0, "holds": 1, "not_testable:driver_still": 0, "not_testable:coverage": 1,
                          "not_testable:no_powered_link": 0, "total": 2}
    assert t["unclear"] == {"broken": 0, "holds": 1, "not_testable:driver_still": 0, "not_testable:coverage": 0,
                            "not_testable:no_powered_link": 1, "total": 2}
    # Windows read: onset + 120 min <= t <= end, at 5 minutes; the testable ones are broken or holds.
    assert [r["windows_read"] for r in rows] == [37, 13, 13, 21, 1, 1, 13]
    assert [r["testable_windows"] for r in rows] == [0, 13, 13, 0, 1, 1, 0]
    assert rows[0]["duration_hours"] == 5.0 and rows[0]["onset"] == _t(DAY0, 0) and rows[0]["channel"] == "rh_a"
    assert m5["relative_humidity_nodes"] == ["rh_a", "rh_b"]
    # The same status as RG-3's episode_status for every scored episode.
    for r in rows[:6]:
        assert rb.episode_status(score, "rh_a", r["onset"], r["end"]) == (r["status"], r["reason"])


def test_ongoing_episode_ends_at_the_last_sample():
    nodes = [ChannelBinding("rh_a", "indoor_sensor", "relative_humidity", "%", "", "measured")]
    pattern = [(H, None)] * 200 + [(B, None)] + [(H, None)] * 87
    score = _hand_score({"rh_a": pattern}, DAY0)
    stored_end = _t(DAY0, 5 * 150)  # stored before the broken window at sample 200
    for ep in (_ep("stuck_tolerant", "rh_a", _t(DAY0, 5 * 100), stored_end, "true", ongoing=True),
               _ep("stuck_tolerant", "rh_a", _t(DAY0, 5 * 100), None, "true")):
        row = episode_table.m5_block(recheck_doc("x", [ep]), nodes, score)["episodes"][0]
        assert row["end"] == score.index[-1].isoformat() and row["ongoing"] is True
        assert row["duration_hours"] == pytest.approx((score.index[-1] - pd.Timestamp(ep["onset"])) / pd.Timedelta(hours=1))
        assert row["status"] == B
    closed = _ep("stuck_tolerant", "rh_a", _t(DAY0, 5 * 100), stored_end, "true")
    row = episode_table.m5_block(recheck_doc("x", [closed]), nodes, score)["episodes"][0]
    assert row["end"] == pd.Timestamp(stored_end).isoformat() and row["status"] == H and row["ongoing"] is False


def test_episode_table_reads_each_humidity_link_on_its_own(run, site):
    """Per humidity-incident voting link: the link's own status; an unpowered link reads no_powered_link."""
    score = breaks.score_frame(run)
    eps = REPORT_EPISODES[:6]
    m5 = episode_table.m5_block(recheck_doc(site["sha"], eps), NODES, score)
    links = {(lk["driver"], lk["response"]): lk for lk in m5["links"]}
    assert set(links) == {("temperature", "humidity")}  # the identity link humidity -> measured_hd is not read
    lk = links[("temperature", "humidity")]
    assert lk["powered"] is True and len(lk["episodes"]) == len(eps)
    assert lk["table"] == episode_table.table_of(lk["episodes"])
    # With a single powered link on the channel, the link's status is the channel's.
    assert [(e["status"], e["reason"]) for e in lk["episodes"]] == [(r["status"], r["reason"]) for r in m5["episodes"]]

    status, why = episode_table.link_window_status(pd.DataFrame({
        "powered": [False, True, True, True], "reason": ["testable", "testable", "testable", "coverage"],
        "broken": [True, True, False, False]}))
    assert list(status) == [NT, B, H, NT] and list(why) == [rb.NO_POWERED_LINK, None, None, rb.COVERAGE]


# --------------------------------------------------------------------------- #
# (4) Lines on made-up tables
# --------------------------------------------------------------------------- #


def _table(true: tuple[int, int], false: tuple[int, int], unclear: tuple[int, int] = (0, 0)) -> dict:
    out = episode_table.empty_table()
    for verdict, (broken, n) in (("true", true), ("false", false), ("unclear", unclear)):
        out[verdict]["broken"] = broken
        out[verdict]["holds"] = n - broken
        out[verdict]["total"] = n
    return out


def test_line_separates_humidity_episodes_met():
    line = breaks.separates_humidity_episodes(_table((8, 8), (10, 136)))
    assert wilson_interval(8, 8)[0] > wilson_interval(10, 136)[1]
    assert line["met"] is True and line["word"] == "met" and line["why"] is None
    assert line["true"] == {"broken": 8, "n": 8, "share": 1.0, "wilson95": list(wilson_interval(8, 8))}
    assert line["false"]["wilson95"] == list(wilson_interval(10, 136))


def test_line_separates_humidity_episodes_not_met_when_shares_overlap():
    line = breaks.separates_humidity_episodes(_table((6, 8), (60, 136)))
    assert line["true"]["share"] > line["false"]["share"]
    assert line["true"]["wilson95"][0] <= line["false"]["wilson95"][1]
    assert line["met"] is False and line["word"] == "not met" and line["why"] is None
    assert breaks.separates_humidity_episodes(_table((8, 8), (136, 136)))["met"] is False


def test_line_separates_not_met_with_no_true_episode():
    line = breaks.separates_humidity_episodes(_table((0, 0), (0, 136)))
    assert line["met"] is False and line["word"] == "not met" and "no true episode" in line["why"]
    line = breaks.separates_humidity_episodes(_table((8, 8), (0, 0)))
    assert line["met"] is False and "no false episode" in line["why"]


def test_unclear_episodes_are_shown_and_not_read():
    # Met on 8 of 8 against 10 of 136; 11 unclear episodes, all broken, must change nothing the line reads.
    base = breaks.separates_humidity_episodes(_table((8, 8), (10, 136), (0, 0)))
    more = breaks.separates_humidity_episodes(_table((8, 8), (10, 136), (11, 11)))
    assert base["met"] is True and more["met"] is True
    assert (more["true"], more["false"]) == (base["true"], base["false"])
    assert more["not_read"] == {"unclear": {"broken": 11, "n": 11}} != base["not_read"]
    # Positive control: 40 unclear episodes, all broken, read into the false side would flip the word.
    assert wilson_interval(4, 8)[0] > wilson_interval(0, 136)[1]
    assert not wilson_interval(4, 8)[0] > wilson_interval(40, 176)[1]
    flip = breaks.separates_humidity_episodes(_table((4, 8), (0, 136), (40, 40)))
    assert flip["met"] is True and flip["false"] == {"broken": 0, "n": 136, "share": 0.0,
                                                     "wilson95": list(wilson_interval(0, 136))}
    assert flip["not_read"]["unclear"] == {"broken": 40, "n": 40}


def _lk(driver: str, response: str, kind: str = "physical", state: str = rb.CONFIRMED_POWERED,
        stable: str | None = "confirmed") -> dict:
    return {"driver": driver, "response": response, "relation_id": None, "kind": kind, "state": state,
            "stability_status": stable}


def test_line_humidity_link_stable():
    nodes = [{"channel_key": "probe", "quantity": "relative_humidity"},
             {"channel_key": "temp", "quantity": "air_temperature"},
             {"channel_key": "humidity_like", "quantity": "air_temperature"},
             {"channel_key": "hd", "quantity": "humidity_deficit"}]
    other = _lk("temp", "humidity_like")  # powered, stable, but no relative_humidity node by the inventory
    met = breaks.humidity_link_stable([_lk("temp", "probe"), other], nodes)
    assert met["met"] is True and met["word"] == "met" and met["links"] == [["temp", "probe", None]]
    assert (met["confirmed_humidity_links"], met["non_identity"], met["powered"], met["powered_and_stable"]) == (1, 1, 1, 1)
    for only, why in (
        (_lk("probe", "hd", kind="identity"), "identity"),
        (_lk("temp", "probe", state=rb.UNPOWERED), "powered"),
        (_lk("temp", "probe", stable="rejected"), "stability"),
        (_lk("temp", "probe", stable=None), "stability"),
    ):
        line = breaks.humidity_link_stable([only, other], nodes)
        assert line["met"] is False and line["word"] == "not met" and why in line["why"]
    assert "no confirmed link" in breaks.humidity_link_stable([other], nodes)["why"]
    assert "relative_humidity" in breaks.humidity_link_stable([other], nodes[1:])["why"]


def _kp(usable: bool = True, reason: str | None = None) -> dict:
    return {"k": 4.0 if usable else None, "usable": usable, "reason": reason,
            "power": {"links_powered": 2 if usable else 0, "links": 3, "channels_with_powered_link": 3 if usable else 0,
                      "channels": 4}}


def test_line_budget():
    ok = breaks.budget_line({"weeks": 12, "median": 1.0, "p90": 3.0, "max_per_week": 4}, _kp())
    assert ok["met"] is True and ok["word"] == "met"
    assert (ok["links_powered"], ok["links"], ok["channels_with_powered_link"], ok["channels"]) == (2, 3, 3, 4)
    for med, p90 in ((1.5, 2.0), (0.0, 3.1)):
        line = breaks.budget_line({"weeks": 12, "median": med, "p90": p90, "max_per_week": 5}, _kp())
        assert line["met"] is False and line["word"] == "not met" and line["why"] is None
    bad = breaks.budget_line({"weeks": 12, "median": 0.0, "p90": 0.0, "max_per_week": 0},
                             _kp(False, rb.NO_POWERED_LINK_AT_K))
    assert bad["met"] is False and rb.NO_POWERED_LINK_AT_K in bad["why"] and bad["links_powered"] == 0
    empty = breaks.budget_line({"weeks": 0, "median": None, "p90": None, "max_per_week": None}, _kp())
    assert empty["met"] is False and "no clean test week" in empty["why"]


# --------------------------------------------------------------------------- #
# The report
# --------------------------------------------------------------------------- #


def test_copied_baseline_figures_carry_their_commit(report):
    rules = json.loads(breaks.RULES_FILE.read_text(encoding="utf-8"))
    spike = json.loads(breaks.SPIKE_FILE.read_text(encoding="utf-8"))
    src = report["m4"]["copied_from"]
    assert src["rules"] == {"path": "tests/research/results/baseline_rules.json", "commit": rules["meta"]["commit"],
                            "detector": rules["detector"]}
    cid = spike["selected"]["config_id"]
    assert src["relation_spike_v2"] == {"path": "tests/research/results/relation_spike_v2.json",
                                        "commit": spike["meta"]["commit"], "config_id": cid}
    entry = report["m4"]["families"][STUCK[0]][STUCK[1]]
    for name, block in (("rules", rules["families"][STUCK[0]][STUCK[1]]),
                        ("relation_spike_v2", spike["configurations"][cid]["report"]["families"][STUCK[0]][STUCK[1]])):
        for split in ("calibration", "test", "all"):
            assert entry[name][split] == {f: block[split][f] for f in breaks.COPIED_FIELDS}
            assert entry[name][split]["events"] > 0
    assert breaks.copied_figures(None, *STUCK) is None and breaks.copied_figures({"families": {}}, *STUCK) is None


def test_m4_is_evaluate_per_variant_with_the_clean_alerts_once(run, site, report):
    entry = report["m4"]["families"][STUCK[0]][STUCK[1]]["relation_graph"]
    direct = detector_api.evaluate(detector.GraphDetector(run), site["raw"], [STUCK])
    assert entry == direct["families"][STUCK[0]][STUCK[1]]
    assert report["m4"]["clean_budget"] == breaks.counts_budget(direct["budget"])
    assert report["m4"]["detector"] == "relation_graph" and report["meta"]["families"] == [ONLY]
    # The clean-frame budget of M3 and the clean run of evaluate are the same alerts.
    for split in ("test", "calibration"):
        assert report["m3"]["budget"][split] == report["m4"]["clean_budget"][split]

    calls: list[int] = []

    class Counting:
        name = "relation_graph"

        def alerts(self, raw):
            calls.append(1 if raw is site["raw"] else 0)
            return []

    lines: list[str] = []
    out = breaks.m4_block(Counting(), site["raw"], [STUCK, ("humidity_stuck", "8h_sigma_0")], progress=lines.append)
    assert calls.count(1) == 1 and calls.count(0) == 2 and len(lines) == 2
    assert lines[0].startswith(f"m4: {ONLY} test recall 0/") and out["seconds"] >= 0
    assert breaks.variants(["decouple_light_down"]) == [("decouple_light_down", v) for v in faults.FAMILIES["decouple_light_down"]]
    assert len(breaks.variants(None)) == sum(len(v) for v in faults.FAMILIES.values())


def _first_table_and_power(markdown: str) -> tuple[list[str], int, int]:
    lines = markdown.splitlines()
    first = next(i for i, ln in enumerate(lines) if ln.startswith("|"))
    power = lines.index(breaks_markdown.POWER_HEADING)
    return lines, first, power


def test_markdown_first_table_is_the_not_testable_shares(report, markdown):
    lines, first, power = _first_table_and_power(markdown)
    assert lines[first] == breaks_markdown.LINK_SHARE_HEADER
    assert lines[first - 2] == breaks_markdown.NOT_TESTABLE_HEADING
    # Per link, then per channel, then the sentence; the next section is the block k and power.
    channel = lines.index(breaks_markdown.CHANNEL_SHARE_HEADER)
    assert first < channel < power
    assert lines[first + 2: first + 2 + len(report["m3"]["links"])] and len(report["m3"]["links"]) >= 3
    between = lines[channel:power]
    assert breaks_markdown.NO_POWERED_LINK_SENTENCE in between
    assert not [ln for ln in lines[first:power] if ln.startswith("## ")]
    assert power < lines.index("## Lines") < lines.index("## Limits")
    heads = [ln for ln in lines if ln.startswith("## ")]
    assert heads[:4] == [breaks_markdown.NOT_TESTABLE_HEADING, breaks_markdown.POWER_HEADING, "## Lines",
                         "## M5: stuck_tolerant humidity episodes (BACKLOG-36)"]


def _rows_after(lines: list[str], header: str, start: int = 0) -> list[list[str]]:
    i = lines.index(header, start) + 2
    out = []
    while i < len(lines) and lines[i].startswith("| "):
        out.append([c.strip() for c in lines[i].strip("|").split(" | ")])
        i += 1
    return out


def f3(x: Any) -> str:
    return breaks_markdown.fmt(x)


def test_markdown_figures_equal_the_json(report, markdown):
    lines = markdown.splitlines()
    m3 = report["m3"]
    rows = _rows_after(lines, breaks_markdown.LINK_SHARE_HEADER)
    assert len(rows) == len(m3["links"]) > 0
    for cells, lk in zip(rows, m3["links"]):
        assert cells[:6] == [lk["driver"], lk["response"], lk["relation_id"] or "novel", lk["kind"], lk["condition"],
                             lk["state"]]
        for j, s in enumerate(("calibration", "test")):
            sh = lk["shares"][s]
            assert cells[6 + 4 * j: 10 + 4 * j] == [str(sh["windows"]), f3(sh["not_testable"]),
                                                    f3(sh["driver_still"]), f3(sh["coverage"])]
    rows = _rows_after(lines, breaks_markdown.CHANNEL_SHARE_HEADER)
    assert [c[0] for c in rows] == [ch["channel"] for ch in m3["channels"]]
    for cells, ch in zip(rows, m3["channels"]):
        assert cells[1] == f3(ch["has_powered_link"])
        for j, s in enumerate(("calibration", "test")):
            sh = ch["shares"][s]
            assert cells[2 + 6 * j: 8 + 6 * j] == [str(sh["windows"]), f3(sh["not_testable"]), f3(sh["driver_still"]),
                                                   f3(sh["coverage"]), f3(sh["no_powered_link"]), f3(sh["broken"])]
    p = m3["k_and_power"]["power"]
    assert f"- links powered at k: {p['links_powered']} of {p['links']} voting links" in lines
    assert f"- channels with a powered link: {p['channels_with_powered_link']} of {p['channels']}" in lines
    assert any(ln.endswith(": " + ", ".join(p["channels_without_powered_link"])) for ln in lines)
    rows = _rows_after(lines, breaks_markdown.POWERED_BY_K_HEADER)
    assert rows == [[f"{r['k']:.1f}", str(r["links_powered"])] for r in p["powered_links_by_k"]]
    rows = _rows_after(lines, breaks_markdown.POWER_LINK_HEADER)
    assert rows == [[lk["driver"], lk["response"], lk["relation_id"] or "novel", lk["kind"], lk["state"],
                     lk["power_reason"] or "—", str(lk["gain_windows"]), str(lk["gain_windows_min"])]
                    for lk in m3["links"]]
    for name in breaks.LINE_NAMES:
        assert breaks_markdown.line_text(report, name) in lines
        assert breaks_markdown.line_text(report, name).startswith(f"{name}: {report['lines'][name]['word']} ")
    m5 = report["m5"]
    rows = _rows_after(lines, breaks_markdown.M5_HEADER)
    assert rows == [[v, *[str(m5["table"][v][k]) for k in m5["status_keys"]], str(m5["table"][v]["total"])]
                    for v in ("true", "false", "unclear")]
    rows = _rows_after(lines, breaks_markdown.EPISODE_HEADER)
    assert len(rows) == len(m5["episodes"]) > 0
    for cells, e in zip(rows, m5["episodes"]):
        assert cells == [e["channel"], e["onset"], e["end"], f3(e["duration_hours"]), e["verdict"], e["status"],
                         e["reason"] or "—", str(e["windows_read"]), str(e["testable_windows"])]
    t = m3["budget"]["test"]["total"]
    assert f"| {t['weeks']} | test | {f3(t['median'])} | {f3(t['p90'])} | {f3(t['max_per_week'])} | {t['sum']} |" in lines
    test_split = lines.index("Split test:")
    rows = _rows_after(lines, breaks_markdown.M4_HEADER, test_split)
    g = report["m4"]["families"][STUCK[0]][STUCK[1]]["relation_graph"]["test"]
    lo, hi = g["recall_wilson95"]
    assert rows[0][:3] == [STUCK[0], STUCK[1], f"{g['hits']}/{g['events']} [{lo:.3f}, {hi:.3f}]"]
    assert "k does two jobs" in markdown and "A frozen response can still read holds" in markdown
    assert f"{m5['table']['true']['total']} true episodes" in markdown and "variant(s) in" in markdown


_EPISODE_KEYS = {"channel": str, "onset": str, "end": str, "ongoing": bool, "duration_hours": float, "verdict": str,
                 "status": str, "reason": (str, type(None)), "windows_read": int, "testable_windows": int}


def test_report_holds_no_level(report, site):
    assert graph.forbidden_keys(report) == []
    rows = report["m5"]["episodes"]
    assert rows
    for r in rows:
        assert set(r) == set(_EPISODE_KEYS)
        for k, typ in _EPISODE_KEYS.items():
            assert isinstance(r[k], typ), (k, r[k])
        pd.Timestamp(r["onset"]), pd.Timestamp(r["end"])
    for lk in report["m5"]["links"]:
        for r in lk["episodes"]:
            assert set(r) == {"onset", "channel", "verdict", "status", "reason"}
    text = site["out"].read_text(encoding="utf-8")
    assert str(site["csv"]) not in text and "dark_level" not in text
    bad = copy.deepcopy(report)
    bad["m5"]["episodes"][0]["level"] = 71.5
    assert graph.forbidden_keys(bad) == ["$.m5.episodes[0].level"]


def test_report_keys_and_meta(report, site):
    assert tuple(report) == breaks.REPORT_KEYS and report["report_kind"] == breaks.REPORT_KIND
    meta = report["meta"]
    assert meta["tenant"] == {"sha256": site["sha"], "data_lines": len(site["raw"])}
    assert meta["hypothesis_file"]["csv_sha256"] == site["sha"] and meta["hypothesis_file"]["source"] == "catalogue"
    assert meta["light_channel"] == {"key": "light", "role": "exogenous_weather", "quantity": "global_radiation"}
    assert meta["relation_graph_constants"]["RELATION_GRAPH_MIN_SCALE_HOURS"] == config.RELATION_GRAPH_MIN_SCALE_HOURS
    assert report["m5"]["source"]["tenant_sha256"] == site["sha"] and report["m5"]["source"]["arm"] == "full"
    assert len(report["m5"]["episodes"]) == 6  # the six stuck_tolerant humidity episodes of arm full
    assert report["catalogue"]["version"] == rc.CATALOGUE_VERSION
    assert report["m3"]["nodes_without_confirmed_link"] == []


def test_blocked_when_the_recheck_file_is_for_another_tenant_file(site, tmp_path, capsys):
    other = write_json(tmp_path / "recheck_other.json", recheck_doc("0" * 64, REPORT_EPISODES))
    out = tmp_path / "r.json"
    code = run_breaks.main(["--hypotheses", str(site["hyp"]), "--episodes", str(other), "--only-family", ONLY,
                            "--out", str(out)], source=site["csv"])
    err = capsys.readouterr().err
    assert code == run_breaks.EXIT_BLOCKED == 3
    assert err.startswith("blocked:") and "meta.tenant.sha256" in err
    assert not out.exists() and not out.with_suffix(".md").exists()


def test_runner_blocks_on_its_inputs(site, tmp_path, monkeypatch, capsys):
    out = tmp_path / "r.json"
    base = ["--hypotheses", str(site["hyp"]), "--episodes", str(site["recheck"]), "--out", str(out)]
    monkeypatch.delenv(run_breaks.TENANT_ENV, raising=False)
    assert run_breaks.main(base) == 3
    monkeypatch.setenv(run_breaks.TENANT_ENV, str(site["csv"]))  # exists, but is not REAL-1's tenant file
    assert run_breaks.main(base) == 3 and "differs from REAL-1" in capsys.readouterr().err
    other_csv = hypothesis_file(tmp_path / "other.json", "0" * 64)
    for argv, words in (
        (["--hypotheses", str(other_csv), "--episodes", str(site["recheck"]), "--out", str(out)], "made from a CSV"),
        (["--hypotheses", str(tmp_path / "none.json"), "--out", str(out)], "does not exist"),
        (["--hypotheses", str(site["hyp"]), "--episodes", str(tmp_path / "none.json"), "--out", str(out)], "recheck"),
        ([*base, "--only-family", "humidity_stuck:nope"], "unknown family variant"),
    ):
        assert run_breaks.main(argv, source=site["csv"]) == 3
        assert words in capsys.readouterr().err
    assert run_breaks.main(base, source=tmp_path / "missing.csv") == 3
    with pytest.raises(SystemExit):
        run_breaks.main(["--out", str(out)], source=site["csv"])
    assert not out.exists()
    assert run_breaks.parse_families(None) is None and run_breaks.parse_families([ONLY]) == [STUCK]


def test_runner_raises_on_a_forbidden_key(site, tmp_path, monkeypatch):
    real = breaks.m3_block

    def with_level(*args, **kwargs):
        m3 = real(*args, **kwargs)
        m3["links"][0]["level"] = 21.4
        return m3

    monkeypatch.setattr(breaks, "m3_block", with_level)
    out = tmp_path / "bad.json"
    with pytest.raises(RuntimeError, match="level"):
        run_breaks.main(["--hypotheses", str(site["hyp"]), "--episodes", str(site["recheck"]), "--only-family", ONLY,
                         "--out", str(out)], source=site["csv"])
    assert not out.exists() and not out.with_suffix(".md").exists()


# --------------------------------------------------------------------------- #
# M3: k and power (ADR-064 §17.1-§17.3)
# --------------------------------------------------------------------------- #


def test_m3_reports_powered_links_beside_k(report, markdown, run, site):
    summary = rb.summary_json(run.model)
    kp = report["m3"]["k_and_power"]
    assert kp["power"] == summary["power"]
    for key in ("k", "usable", "reason", "first_k_all_weeks", "first_k_forward", "first_k_both_checks",
                "gain_windows_min"):
        assert kp[key] == summary[key]
    p = kp["power"]
    # The synthetic graph: one powered link of three voting links (the two counts differ on purpose).
    assert (p["links_powered"], p["links"]) == (1, 3) and p["judged_at_k"] == kp["k"] is not None
    assert len(p["powered_links_by_k"]) == len(config.RELATION_GRAPH_K_GRID)
    # outdoor_temp's only link is unpowered: it is listed as a channel without a powered link.
    outdoor = [lk for lk in report["m3"]["links"] if "outdoor_temp" in (lk["driver"], lk["response"])]
    assert outdoor and all(lk["state"] == rb.UNPOWERED for lk in outdoor)
    assert "outdoor_temp" in p["channels_without_powered_link"] and "humidity" not in p["channels_without_powered_link"]
    assert {c["channel"]: c["has_powered_link"] for c in report["m3"]["channels"]}["outdoor_temp"] is False

    # The Markdown block k and power comes directly after the first table and holds the same figures.
    lines, first, power = _first_table_and_power(markdown)
    assert lines[first] == breaks_markdown.LINK_SHARE_HEADER
    assert [ln for ln in lines[first:power] if ln.startswith("## ")] == []
    block = lines[power: lines.index("## Lines")]
    assert "- links powered at k: 1 of 3 voting links" in block
    assert f"- channels with a powered link: {p['channels_with_powered_link']} of {p['channels']}" in block
    assert any("channels without a powered link" in ln and ln.endswith(", ".join(p["channels_without_powered_link"]))
               for ln in block)
    assert block[2].startswith(f"- k: {kp['k']:.1f}; usable: yes; reason: —; first k on both checks: "
                               f"{kp['first_k_both_checks']:.1f}")

    # An unusable graph (no k): the reason and the counts at k None are copied as well.
    cal = dataclasses.replace(run.model.calibration, k=None, usable=False, reason=rb.NO_POWERED_LINK_AT_K)
    dead = dataclasses.replace(run, model=dataclasses.replace(run.model, k=None, usable=False, calibration=cal))
    m3 = breaks.m3_block(dead, breaks.score_frame(dead), NODES)
    s2 = rb.summary_json(dead.model)
    assert m3["k_and_power"]["reason"] == rb.NO_POWERED_LINK_AT_K == s2["reason"]
    assert m3["k_and_power"]["power"] == s2["power"] and m3["k_and_power"]["power"]["links_powered"] == 0
    assert m3["k_and_power"]["power"]["channels_without_powered_link"] == list(dead.model.channels())
    assert m3["budget"]["alerts"] == 0
    rep = {**copy.deepcopy(report), "m3": m3}
    assert breaks.budget_line(m3["budget"]["test"]["total"], m3["k_and_power"])["word"] == "not met"
    assert "reason: no_powered_link_at_k" in breaks_markdown.power_lines(rep)[0]


def test_m3_shows_power_reason_and_gain_windows_per_link(report, run):
    summary = rb.summary_json(run.model)
    links = report["m3"]["links"]
    assert len(links) == len(summary["links"]) >= 5
    for row, s in zip(links, summary["links"]):
        assert (row["driver"], row["response"]) == (s["driver"], s["response"])
        assert row["state"] == s["state"] and row["power_reason"] == s["power_reason"]
        assert row["gain_windows"] == s["gain_windows"] and row["gain_windows_min"] == summary["gain_windows_min"]
        assert row["calibration_lowo_share"] == s["testability_share"]
    reasons = {row["power_reason"] for row in links}
    assert {rb.TOO_FEW_WINDOWS, rb.BAND_HOLDS_ZERO, None} <= reasons
    assert summary["gain_windows_min"] == rb.min_scale_windows(pd.Timedelta(minutes=CADENCE_MIN)) == 96
    assert {row["state"] for row in links} == {rb.CONFIRMED_POWERED, rb.UNPOWERED, rb.IDENTITY_EXCLUDED}


def test_m3_shares_are_counted_on_the_calibration_and_test_weeks(report, run):
    score = breaks.score_frame(run)
    rows = {s: breaks.split_rows(score.index, s) for s in breaks.SPLITS}
    assert rows["calibration"].sum() == 13 * 7 * 96 and rows["test"].sum() == 12 * 7 * 96
    for row, (gl, frame) in zip(report["m3"]["links"], score.links):
        for s in breaks.SPLITS:
            reasons = frame["reason"].to_numpy(dtype=object)[rows[s]]
            sh = row["shares"][s]
            assert sh["windows"] == rows[s].sum()
            assert sh["testable"] == pytest.approx((reasons == rb.TESTABLE).mean())
            assert sh["not_testable"] == pytest.approx(1.0 - sh["testable"])
            assert sum(sh[r] for r in breaks.LINK_REASONS) == pytest.approx(1.0)
    for ch in report["m3"]["channels"]:
        sh = ch["shares"]["test"]
        assert sh["broken"] + sh["holds"] + sh["not_testable"] == pytest.approx(1.0)
        nt = sum(sh[r] for r in rb.NOT_TESTABLE_REASONS)
        assert nt == pytest.approx(sh["not_testable"])
        # All or nothing: a channel without a powered link reads no_powered_link in every window.
        assert (sh["no_powered_link"] == 1.0) == (not ch["has_powered_link"])
    hum = next(row for row in report["m3"]["links"] if (row["driver"], row["response"]) == ("temperature", "humidity"))
    assert 0 < hum["shares"]["test"]["testable"] < 1


# --------------------------------------------------------------------------- #
# (8) Frame check
# --------------------------------------------------------------------------- #


def _csv_with(raw: pd.DataFrame, path: Path, *, seconds_at: int | None = None) -> Path:
    corpus.write_raw_csv(raw, path)
    if seconds_at is not None:
        lines = path.read_text(encoding="utf-8").split("\n")
        lines[seconds_at + 1] = lines[seconds_at + 1].replace(";", ":07;", 1)  # one timestamp moved by 7 seconds
        path.write_text("\n".join(lines), encoding="utf-8")
    return path


def test_frame_check_reports_cadence_and_blocks(site, report, tmp_path, monkeypatch, capsys):
    levels = site["levels"]
    fc = breaks.frame_check(levels)
    n = len(levels)
    assert fc["sample_interval_minutes"] == CADENCE_MIN and fc["rows"] == n == fc["grid_rows"]
    assert fc["samples_per_window"] == 120 // CADENCE_MIN == 8
    assert (fc["missing_samples"], fc["off_grid_timestamps"]) == (0, 0)
    assert fc["dense_window_array_mb"] == pytest.approx(n * 8 * 8 / 1e6, abs=1e-3)
    assert breaks.frame_blocked(fc) is None
    # Rows removed: the missing count is the number removed.
    gone = levels.drop(levels.index[[100, 101, 5000, 20000, 20001]])
    fg = breaks.frame_check(gone)
    assert (fg["rows"], fg["grid_rows"], fg["missing_samples"], fg["off_grid_timestamps"]) == (n - 5, n, 5, 0)
    # One timestamp moved by 7 seconds: off the grid, blocked.
    moved = levels.copy()
    moved.index = moved.index.where(np.arange(n) != 300, moved.index[300] + pd.Timedelta(seconds=7))
    fm = breaks.frame_check(moved)
    assert fm["off_grid_timestamps"] == 1 and "off the regular" in breaks.frame_blocked(fm)

    calls: list[int] = []
    monkeypatch.setattr(breaks, "graph_model", lambda *a, **k: calls.append(1))
    out = tmp_path / "r.json"
    argv = ["--hypotheses", str(site["hyp"]), "--episodes", str(site["recheck"]), "--only-family", ONLY,
            "--out", str(out)]
    bad_csv = _csv_with(site["raw"], tmp_path / "moved.csv", seconds_at=300)
    assert run_breaks.main(argv, source=bad_csv) == 3
    cap = capsys.readouterr()
    assert cap.out.startswith("frame: ") and "1 off-grid timestamps" in cap.out
    assert cap.err.startswith("blocked: ") and "off the regular" in cap.err
    assert calls == [] and not out.exists()

    monkeypatch.setattr(breaks, "MAX_DENSE_WINDOW_ARRAY_MB", fc["dense_window_array_mb"] / 2)
    assert run_breaks.main(argv, source=site["csv"]) == 3
    assert "MAX_DENSE_WINDOW_ARRAY_MB" in capsys.readouterr().err and calls == [] and not out.exists()
    monkeypatch.setattr(breaks, "MAX_DENSE_WINDOW_ARRAY_MB", 256)

    pre = tmp_path / "pre"
    pre.mkdir()
    assert run_breaks.main(["--preflight", "--out", str(pre / "x.json")], source=site["csv"]) == 0
    cap = capsys.readouterr()
    assert cap.out.startswith("frame: ") and f"{n} rows" in cap.out and cap.err == ""
    assert list(pre.iterdir()) == [] and calls == []

    # A normal run writes the same figures into meta.frame.
    assert {k: report["meta"]["frame"][k] for k in fc} == fc
    assert report["meta"]["frame"]["duplicate_rows_dropped"] == 0


# --------------------------------------------------------------------------- #
# (9) Masks of the scored frame
# --------------------------------------------------------------------------- #


def test_day_link_is_scored_with_the_masks_of_the_scored_frame(run, site, monkeypatch):
    day = _link(run, "light", "temperature")
    assert day.link.condition == "day" and not day.link.condition_unavailable
    with pytest.raises(ValueError):
        rb.graph_alerts(run.anom, run.model, None)  # positive control: the library needs the masks
    assert run.dark_level == rv.dark_level_of(breaks.week_frames(run.levels, frame_mod.weeks("calibration")), "light")

    # The scored frame's light sensor has an offset of 30 W/m² at all hours: with the FROZEN dark level its
    # nights read as day, which neither the clean frame's mask nor a level re-learned on this frame would give.
    raw = site["raw"].copy()
    raw[HEADERS["light"]] = raw[HEADERS["light"]] + 30.0
    scored = frame_mod.levels_from_raw(raw)[list(run.levels.columns)]
    want = rv.condition_mask(scored, "day", "light", run.dark_level)
    clean = rv.condition_mask(run.levels, "day", "light", run.dark_level)
    relearned = rv.condition_mask(scored, "day", "light", rv.dark_level_of(
        breaks.week_frames(scored, frame_mod.weeks("calibration")), "light"))
    assert not want.equals(clean) and not want.equals(relearned)

    seen: list[dict] = []
    real = rb.score_graph

    def spy(anom, model, masks=None):
        seen.append(masks)
        return real(anom, model, masks)

    monkeypatch.setattr(rb, "score_graph", spy)
    det = detector.GraphDetector(run)
    det.alerts(raw)
    score = det.score(raw)
    recheck = recheck_doc(site["sha"], REPORT_EPISODES)
    m5 = episode_table.m5_block(recheck, NODES, score)
    assert len(m5["episodes"]) == 6
    assert len(seen) == 2
    for masks in seen:
        assert masks is not None and set(masks) == {"day", "night"}
        pd.testing.assert_series_equal(masks["day"], want)
        pd.testing.assert_series_equal(masks["night"], rv.condition_mask(scored, "night", "light", run.dark_level))


# --------------------------------------------------------------------------- #
# check_report
# --------------------------------------------------------------------------- #


def _check_file(tmp_path: Path, rep: dict[str, Any], capsys) -> tuple[int, str]:
    p = tmp_path / "edited.json"
    p.write_text(json.dumps(rep), encoding="utf-8")
    code = check_report.main([str(p)])
    return code, capsys.readouterr().out


def test_check_report_recomputes_the_three_lines(site, report, tmp_path, capsys):
    import os
    import subprocess
    import sys

    assert check_report.check(report) == []
    assert check_report.main([str(site["out"])]) == 0 and "agrees" in capsys.readouterr().out
    done = subprocess.run([sys.executable, "-m", "tests.research.relation_graph.check_report", str(site["out"])],
                          cwd=REPO, capture_output=True, text=True, check=False,
                          env={k: v for k, v in os.environ.items() if k != "PASS1_TENANT_CSV"})
    assert done.returncode == 0, done.stdout + done.stderr
    assert report["lines"] == breaks.lines_of(report)
    for name in breaks.LINE_NAMES:
        rep = copy.deepcopy(report)
        line = rep["lines"][name]
        line["word"] = "met" if line["word"] == "not met" else "not met"
        line["met"] = not line["met"]
        code, out = _check_file(tmp_path, rep, capsys)
        assert code == 1 and f"$.lines.{name}.word" in out and f"$.lines.{name}.met" in out
    # A figure the line reads, edited: the line no longer agrees.
    rep = copy.deepcopy(report)
    rep["m3"]["budget"]["test"]["total"]["median"] = 9.0
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.lines.budget.median" in out


def test_check_report_fails_on_an_edited_table(report, tmp_path, capsys):
    # The table edited: it no longer equals the count of the listed episodes, and the line read from it changes.
    rep = copy.deepcopy(report)
    rep["m5"]["table"]["false"]["broken"] += 1
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.m5.table.false.broken" in out and "$.lines.separates_humidity_episodes.false" in out
    # An episode's status edited without the table: the table no longer equals the episodes.
    rep = copy.deepcopy(report)
    e = rep["m5"]["episodes"][0]
    e["status"], e["reason"] = (rb.HOLDS, None) if e["status"] != rb.HOLDS else (rb.BROKEN, None)
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and f"$.m5.table.{e['verdict']}." in out
    rep = copy.deepcopy(report)
    rep["m5"]["links"][0]["table"]["true"]["total"] += 1
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.m5.links[0].table.true.total" in out
    for edit in ({"report_kind": "something_else"}, {"extra": 1}):
        code, out = _check_file(tmp_path, {**copy.deepcopy(report), **edit}, capsys)
        assert code == 1 and out.strip()
    rep = copy.deepcopy(report)
    rep["m3"]["links"][0]["level"] = 3.0
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "forbidden key" in out


def test_check_report_fails_on_an_edited_powered_count(report, tmp_path, capsys):
    rep = copy.deepcopy(report)
    rep["m3"]["k_and_power"]["power"]["links_powered"] += 1
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "$.m3.k_and_power.power.links_powered" in out
    # A link's state edited without the counts: the counts, the channels and the budget line no longer agree.
    rep = copy.deepcopy(report)
    row = next(lk for lk in rep["m3"]["links"] if lk["state"] == rb.UNPOWERED and "outdoor_temp" in
               (lk["driver"], lk["response"]))
    row["state"] = rb.CONFIRMED_POWERED
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1
    for path in ("power.links_powered", "power.channels_with_powered_link", "power.channels_without_powered_link"):
        assert f"$.m3.k_and_power.{path}" in out
    assert "has_powered_link" in out
    rep = copy.deepcopy(report)
    rep["m3"]["k_and_power"]["power"]["channels_without_powered_link"] = []
    code, out = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "channels_without_powered_link" in out


# --------------------------------------------------------------------------- #
# Code review notes (docs/review/agent-RG-7.md)
# --------------------------------------------------------------------------- #


def test_unknown_verdict_is_never_dropped(site, report, tmp_path, capsys):
    """N1: an episode with a verdict other than true/false/unclear is never left out of the totals."""
    nodes = [ChannelBinding("rh_a", "indoor_sensor", "relative_humidity", "%", "", "measured")]
    score = _hand_score({"rh_a": _pattern()}, DAY0)
    good = _ep("stuck_tolerant", "rh_a", _t(DAY0, 360), _t(DAY0, 540), "true")
    assert episode_table.m5_block(recheck_doc("x", [good]), nodes, score)["table"]["true"]["total"] == 1
    for verdict in (None, "maybe"):
        bad = {**good, "verdict": verdict}
        with pytest.raises(ValueError, match="none of"):
            episode_table.m5_block(recheck_doc("x", [good, bad]), nodes, score)
        with pytest.raises(ValueError, match="none of"):
            episode_table.table_of([{"verdict": verdict, "status": H, "reason": None}])
    with pytest.raises(ValueError, match="status"):
        episode_table.table_of([{"verdict": "true", "status": "total", "reason": None}])

    # The runner stops with exit 3 before any model is built.
    calls: list[int] = []
    odd = [*REPORT_EPISODES[:5], {**REPORT_EPISODES[5], "verdict": "maybe"}]
    recheck = write_json(tmp_path / "odd.json", recheck_doc(site["sha"], odd))
    out = tmp_path / "r.json"
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(breaks, "graph_model", lambda *a, **k: calls.append(1))
        code = run_breaks.main(["--hypotheses", str(site["hyp"]), "--episodes", str(recheck), "--only-family", ONLY,
                                "--out", str(out)], source=site["csv"])
    err = capsys.readouterr().err
    assert code == 3 and err.startswith("blocked:") and "'maybe'" in err and calls == [] and not out.exists()

    # check_report: an episode's verdict edited to an unknown word is a difference, not a silent drop.
    rep = copy.deepcopy(report)
    rep["m5"]["episodes"][0]["verdict"] = "maybe"
    code, text = _check_file(tmp_path, rep, capsys)
    assert code == 1 and "maybe" in text


def test_graph_model_hands_its_dark_level_to_the_validation(site, run, monkeypatch):
    """N2: one source for the frozen dark level; the validation receives the level the model freezes."""
    seen: list[Any] = []
    real = rv.validate_graph

    def spy(anom, hyps, calibration, light_key, dark_level, *a, **k):
        seen.append(dark_level)
        return real(anom, hyps, calibration, light_key, dark_level, *a, **k)

    monkeypatch.setattr(rv, "validate_graph", spy)
    fresh = breaks.graph_model(site["levels"], site["hyp"], NODES)
    assert len(seen) == 1 and seen[0] is not None
    assert seen[0] == fresh.dark_level == run.dark_level
    assert [(r.driver, r.response, r.status) for r in fresh.results] == \
        [(r.driver, r.response, r.status) for r in run.results]


def test_m4_seed_is_the_one_evaluate_used(site, monkeypatch):
    """N3: the report's seed is passed to evaluate and taken from its result, never a literal."""
    seeds: list[int] = []
    real = detector_api.evaluate

    def spy(det, raw, families, *, seed=0):
        seeds.append(seed)
        return real(det, raw, families, seed=seed)

    monkeypatch.setattr(detector_api, "evaluate", spy)

    class Silent:
        name = "relation_graph"

        def alerts(self, raw):
            return []

    out = breaks.m4_block(Silent(), site["raw"], [STUCK], sources=breaks.copied_sources(), seed=7)
    assert seeds == [7] and out["seed"] == 7
    out = breaks.m4_block(Silent(), site["raw"], [STUCK], sources=breaks.copied_sources())
    assert seeds == [7, 0] and out["seed"] == 0


def test_episode_table_copies_match_episode_status():
    """N4: the window selection and the aggregation copied in episode_table equal RG-3's episode_status."""
    rng = np.random.default_rng(64)
    pairs = [(B, None), (H, None), (NT, rb.DRIVER_STILL), (NT, rb.COVERAGE), (NT, rb.NO_POWERED_LINK)]
    # Mostly not-testable windows so that the reason majority (and its ties) is exercised, with rare holds/broken.
    weights = [0.01, 0.04, 0.35, 0.35, 0.25]
    pattern = [pairs[i] for i in rng.choice(len(pairs), size=288 * 3, p=weights)]
    score = _hand_score({"rh_a": pattern}, DAY0)
    st = score.status["rh_a"].to_numpy(dtype=object)
    rs = score.reason["rh_a"].to_numpy(dtype=object)
    outcomes = set()
    for _ in range(400):
        onset = int(rng.integers(0, 288 * 3 - 1))
        length = int(rng.choice([5, 30, 60, 115, 120, 125, 180, 600]))
        a, b = _t(DAY0, 5 * onset), _t(DAY0, 5 * onset + length)
        sel = episode_table.read_rows(score.index, score.window, pd.Timestamp(a), pd.Timestamp(b))
        got = episode_table._aggregate(list(st[sel]), list(rs[sel]))
        assert got == rb.episode_status(score, "rh_a", a, b), (a, b)
        outcomes.add(got)
    # A tie between two reasons: argmax's order over NOT_TESTABLE_REASONS, as in the library.
    tie = _hand_score({"rh_a": [(NT, rb.COVERAGE)] * 2 + [(NT, rb.DRIVER_STILL)] * 2}, DAY0)
    sel = episode_table.read_rows(tie.index, tie.window, tie.index[0], tie.index[-1])
    assert episode_table._aggregate([NT] * 4, [rb.COVERAGE] * 2 + [rb.DRIVER_STILL] * 2) == \
        rb.episode_status(tie, "rh_a", tie.index[0], tie.index[-1]) and sel.size == 1
    assert episode_table._aggregate([], []) == (NT, rb.COVERAGE)
    # Every status and at least two reasons were reached: the comparison is not vacuous.
    assert {s for s, _ in outcomes} == {B, H, NT} and len({r for s, r in outcomes if s == NT}) >= 2


def test_frame_check_of_a_short_file_is_blocked(site, tmp_path, capsys):
    """N5: fewer than two samples is the runner's own exit 3, not a traceback."""
    with pytest.raises(ValueError):
        breaks.frame_check(site["levels"].iloc[:1])
    short = corpus.write_raw_csv(site["raw"].iloc[:1], tmp_path / "short.csv")
    assert run_breaks.main(["--preflight"], source=short) == 3
    err = capsys.readouterr().err
    assert err.startswith("blocked: frame check:") and "two samples" in err


def test_runner_parses_the_tenant_csv_once(site, report):
    """N6: the frame check, the model and M4 share one parse of the CSV."""
    assert report["meta"]["frame"]["rows"] > 0
    assert site["csv_reads"] == [str(site["csv"])]
