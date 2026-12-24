"""ADR-014 step A1: golden-window parity across upload, live and the inference API.

The corpus and the per-path runners are in ``_golden_corpus.py``. The harness
runs once per module (about 2-20 s) and every test reads its output.

Three kinds of assertion:

1. **Pairwise parity** (``test_pairwise_parity``). Each golden case is
   compared across path pairs. Where the paths agree today the test asserts
   equality. Where ADR-014 §1 records the difference, the case is
   ``xfail(strict=True, raises=AssertionError)`` and the reason names the
   §1 row. Strict means that a Phase B fix makes the test fail, so the
   marker must then be removed on purpose. ``raises=AssertionError`` means
   a harness crash is never reported as an expected divergence.
2. **Snapshot** (``test_snapshot_reproduced_exactly``). Today's per-path
   records are stored in ``tests/fixtures/scoring_parity_snapshot.json``.
   The serialised output must match the file byte for byte, so a Phase A
   refactor can prove "no behaviour change". To regenerate after an
   intended Phase B change, run this module with
   ``PARITY_SNAPSHOT_UPDATE=1`` and review the diff.
3. **Clock** (``test_wall_clock_is_frozen_and_sequence_time_fixed``). The
   frozen clock reached the code that reads it, so the clock rows show up as
   deterministic divergences and not as flaky ones.

A verdict is ``(is_anomaly, fault_type)``; on the two paths that run the
comprehensive pipeline (live enrichment and ``/comprehensive``) it also
carries the rule votes, because only there do they share one vocabulary.
LSTM scores are rounded to 6 decimals in the records.
"""

from __future__ import annotations

import json
import os
from typing import Any

import pytest

from tests.parity._golden_corpus import (
    FROZEN_NOW,
    PATHS,
    SNAPSHOT,
    build_corpus,
    run_harness,
)

CASE_IDS: tuple[str, ...] = (
    "clean_day",
    "clean_night",
    "spike",
    "noise",
    "level_shift",
    "oob",
    "stuck",
    "night_light",
    "heat_excursion",
)

# --------------------------------------------------------------------------
# ADR-014 §1 row ids for every divergence observed on main. Wording is short;
# the row in docs/architecture/ADR-014-one-scoring-path.md is the authority.
# --------------------------------------------------------------------------
_ROW1 = "ADR-014 §1 row 1 (normalisation: upload file-adaptive ranges, live/API fixed SENSOR_RANGES)"
_ROW1_8_HEAT = (
    "ADR-014 §1 rows 1 and 8 (upload, with its own normalisation and noise baseline, flags the "
    "heat excursion as noise; live and /comprehensive are quiet: no detector votes and the "
    "PhysicsValidator temperature rule that labelled it was removed, ADR-101 D1)"
)
_ROW2_GATE = "ADR-014 §1 row 2 (pipeline OOB gate returns early with anomaly_score sentinel 1.0)"
_ROW5_OQ6 = (
    "ADR-014 §1 rows 5 and 21, OQ6 (/api/inference is LSTM-only at fixed 0.8 and returns no fault_type)"
)
_ROW16_UPLOAD = "ADR-014 §1 row 16 (upload has no PhysicsValidator nocturnal-light rule)"
_ROW20 = "ADR-014 §1 rows 20 and 21 (two precedence models: upload anomaly_rank_key picks spike_mad over out_of_bounds)"
_ROW8_DAYLIGHT = (
    "ADR-014 §1 row 8 (upload daylight noise baseline, LEGACY_NOISE_DAYLIGHT_FIXED_BASELINE "
    "\"batch\" False: a noon level shift is below 3x the noise ratio on upload only)"
)

# comparison id -> {case id -> xfail reason}. Absent case = must agree today.
#
# ADR-014 B4 (§1 rows 2, 6-9, 12-13, 18; §1 summary item 1) converged on
# 2026-11-28: live runs the rules on every tick and its LSTM score is a field
# only (LEGACY_RULES_BEHIND_LSTM["stream"] False). Live now agrees with
# /comprehensive on every case, so the four live=comprehensive xfails (rows
# 5, 8, 8+13, 9 "behind the LSTM on live") XPASSed and are plain assertions.
# upload=live now carries exactly upload=comprehensive's rows, and
# live=inference exactly inference=comprehensive's (OQ6: /api/inference is
# LSTM-only), because live's verdict is the rule verdict.
#
# Upload noise alerts (user decision 2026-11-30, LEGACY_NOISE_RULE_ENABLED
# "batch" True) fixed row 8 on upload: the noise case (row 8) and the
# level_shift case (rows 8 and 13; live labels it accuracy_decline, the noise
# vote, not change_point) XPASSed on upload=comprehensive and upload=live and
# are plain assertions. heat_excursion still diverges: upload flags it as
# noise; live and /comprehensive flagged it as spike_fault only through
# PhysicsValidator rule 4 (no detector voted), and since ADR-101 D1 (T-PV-2)
# removed that rule they are quiet on it. /api/inference still flags it through
# the LSTM at 0.8, so live=inference now diverges on the OQ6 row like the rest.
#
# Upload daylight noise baseline (user decision 2026-12-05,
# LEGACY_NOISE_DAYLIGHT_FIXED_BASELINE "batch" False) re-opened row 8 for
# level_shift on upload only: the window ends at noon in July (mean light above
# NOISE_DAYLIGHT_LIGHT_WM2), so the noise ratio threshold is 3x and the +3 C
# step no longer fires it. Live and /comprehensive keep the fixed baseline and
# still flag it as accuracy_decline. This is the accepted recall cost measured
# in #202 (daylight level shifts 7/12 with the flag off). The noise case still
# fires on upload.
EXPECTED_DIVERGENCE: dict[str, dict[str, str]] = {
    "score:live=inference": {},
    "score:comprehensive=inference": {"oob": _ROW2_GATE},
    "score:upload=inference": {case: _ROW1 for case in CASE_IDS},
    "verdict:live=comprehensive": {},
    "verdict:upload=comprehensive": {
        "oob": _ROW20,
        "night_light": _ROW16_UPLOAD,
        "heat_excursion": _ROW1_8_HEAT,
        "level_shift": _ROW8_DAYLIGHT,
    },
    "verdict:upload=live": {
        "oob": _ROW20,
        "night_light": _ROW16_UPLOAD,
        "heat_excursion": _ROW1_8_HEAT,
        "level_shift": _ROW8_DAYLIGHT,
    },
    "verdict:inference=comprehensive": {
        case: _ROW5_OQ6
        for case in ("spike", "noise", "level_shift", "oob", "stuck", "night_light", "heat_excursion")
    },
    "verdict:live=inference": {
        case: _ROW5_OQ6
        for case in ("spike", "noise", "level_shift", "oob", "stuck", "night_light", "heat_excursion")
    },
}

# Clock checks only apply where the path did the clock-reading work.
# Live enrichment (the explain run) starts with a live episode, which since
# ADR-014 B4 is the rule verdict: every case but the two clean windows and
# heat_excursion (quiet on live since ADR-101 D1 removed PhysicsValidator rule 4).
_LIVE_ENRICHED: tuple[str, ...] = (
    "spike", "noise", "level_shift", "oob", "stuck", "night_light",
)
# /api/inference emits high_anomalies only above ANOMALY_THRESHOLD.
_INFERENCE_FLAGGED: tuple[str, ...] = ("heat_excursion",)
# ADR-014 B1 fixed rows 12, 16 and 26 for these callers, so the clock
# comparisons are plain assertions now (no xfail).
CLOCK_CASES: dict[str, tuple[str, ...]] = {
    "clock:live_enrichment_gets_sequence_timestamp": _LIVE_ENRICHED,
    "clock:inference_timestamp_is_sequence_time": _INFERENCE_FLAGGED,
}


def _params() -> list[Any]:
    params = []
    for comparison, divergent in EXPECTED_DIVERGENCE.items():
        for case in CASE_IDS:
            marks = []
            if case in divergent:
                marks = [pytest.mark.xfail(strict=True, raises=AssertionError, reason=divergent[case])]
            params.append(pytest.param(case, comparison, marks=marks, id=f"{case}-{comparison}"))
    for comparison, cases in CLOCK_CASES.items():
        for case in cases:
            params.append(pytest.param(case, comparison, id=f"{case}-{comparison}"))
    return params


# --------------------------------------------------------------------------
# Harness fixture
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def harness(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    import logging

    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        return run_harness(tmp_path_factory.mktemp("scoring_parity"))
    finally:
        logging.disable(previous)


def _snapshot_payload(harness: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in harness.items() if not k.startswith("_")}


def _serialise(payload: dict[str, Any]) -> str:
    return json.dumps(payload, indent=1, sort_keys=True, ensure_ascii=True) + "\n"


def _verdict(record: dict[str, Any], *, with_rules: bool) -> tuple:
    if not with_rules:
        return (record["is_anomaly"], record["fault_type"])
    rules = [d for d in record["detectors"] if d != "lstm"]
    return (record["is_anomaly"], record["fault_type"], rules)


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


def test_corpus_is_small_fixed_and_fixture_built() -> None:
    """Nine finite 20x4 windows with fixed timestamps, from committed fixtures."""
    corpus = build_corpus()
    assert tuple(c.case_id for c in corpus) == CASE_IDS
    by_id = {c.case_id: c for c in corpus}
    for case in corpus:
        assert case.window_array.shape == (20, 4), case.case_id
        assert (case.window_array == case.window_array).all(), f"NaN in {case.case_id}"
        gaps = case.frame["timestamp"].diff().dropna().dt.total_seconds().unique().tolist()
        assert gaps == [300.0], f"{case.case_id} cadence {gaps}"
    # Injections touch only the window, never the context rows.
    clean = by_id["clean_day"].frame
    for injected in ("spike", "noise", "level_shift", "oob", "heat_excursion"):
        frame = by_id[injected].frame
        assert frame.iloc[:-20].equals(clean.iloc[:-20]), injected
        assert not frame.iloc[-20:].equals(clean.iloc[-20:]), injected
    assert by_id["clean_night"].window_end.hour == 2
    assert by_id["clean_day"].window_end.hour == 12
    assert set(by_id["stuck"].window["humidity"]) == {100.0}
    assert by_id["oob"].window["temperature"].max() > 80.0


@pytest.mark.parametrize(("case_id", "comparison"), _params())
def test_pairwise_parity(harness: dict[str, Any], case_id: str, comparison: str) -> None:
    """Equal where ADR-014 says the paths agree; strict xfail on a §1 row otherwise."""
    paths = harness["cases"][case_id]["paths"]
    kind, _, pair = comparison.partition(":")
    context = json.dumps(paths, indent=1, sort_keys=True)

    if kind == "score":
        left, right = pair.split("=")
        assert paths[left]["lstm_score"] is not None, context
        assert paths[left]["lstm_score"] == paths[right]["lstm_score"], context
    elif kind == "verdict":
        left, right = pair.split("=")
        with_rules = {left, right} == {"live", "comprehensive"}
        if with_rules:
            live = paths["live"]
            enrichment = live["enrichment"]
            live_view = {
                "is_anomaly": live["is_anomaly"],
                "fault_type": live["fault_type"],
                "detectors": enrichment.get("detectors") or [],
            }
            views = {"live": live_view, "comprehensive": paths["comprehensive"]}
            assert _verdict(views[left], with_rules=True) == _verdict(
                views[right], with_rules=True
            ), context
        else:
            assert _verdict(paths[left], with_rules=False) == _verdict(
                paths[right], with_rules=False
            ), context
    elif comparison == "clock:live_enrichment_gets_sequence_timestamp":
        assert paths["live"]["enrichment"]["ran"], context
        assert paths["live"]["enrichment_got_timestamp"] is True, context
        assert paths["live"]["enrichment_sequence_timestamp"] == harness["cases"][case_id][
            "window_end"
        ], context
    elif comparison == "clock:inference_timestamp_is_sequence_time":
        ts = paths["inference"]["high_anomaly_timestamp"]
        assert ts is not None, context
        window_end = harness["cases"][case_id]["window_end"]
        assert ts.replace("Z", "+00:00") == window_end, context
    else:  # pragma: no cover - table typo guard
        pytest.fail(f"unknown comparison {comparison}")


def test_snapshot_reproduced_exactly(harness: dict[str, Any]) -> None:
    """Today's per-path records equal the committed snapshot, byte for byte."""
    text = _serialise(_snapshot_payload(harness))
    if os.environ.get("PARITY_SNAPSHOT_UPDATE", "").strip() == "1":
        SNAPSHOT.write_text(text, encoding="utf-8")
        pytest.skip(f"snapshot regenerated at {SNAPSHOT}; review the diff")
    assert SNAPSHOT.is_file(), f"missing {SNAPSHOT}; run with PARITY_SNAPSHOT_UPDATE=1"
    expected = SNAPSHOT.read_text(encoding="utf-8")
    assert text == expected, "per-path scoring output changed (Phase A must be byte-identical)"
    assert set(_snapshot_payload(harness)["cases"]) == set(CASE_IDS)
    for case in CASE_IDS:
        assert set(harness["cases"][case]["paths"]) == set(PATHS)


def test_wall_clock_is_frozen_and_sequence_time_fixed(harness: dict[str, Any]) -> None:
    """The frozen clock reached the code; sequence timestamps are the data's own."""
    assert harness["frozen_now"] == FROZEN_NOW.isoformat()
    # /api/inference stamps the flagged window with its own end, not the clock.
    heat = harness["cases"]["heat_excursion"]
    ts = heat["paths"]["inference"]["high_anomaly_timestamp"]
    assert ts.replace("Z", "+00:00") == heat["window_end"] != FROZEN_NOW.isoformat()
    # The same night window with light on: live enrichment now gets the window
    # end (02:00), so it confirms nocturnal light like /comprehensive, with the
    # clock frozen at noon (ADR-014 B1, rows 12, 16, 26).
    night = harness["cases"]["night_light"]["paths"]
    assert harness["cases"]["night_light"]["window_end"].startswith("2026-07-03T02:00")
    assert night["comprehensive"]["physics"] == "nocturnal_light"
    assert night["live"]["enrichment"]["ran"] is True
    assert night["live"]["enrichment"]["physics"] == "nocturnal_light"


def test_comprehensive_response_carries_fault_type(harness: dict[str, Any]) -> None:
    """ADR-014 row 21: the /comprehensive HTTP response carries the pipeline's fault_type."""
    paths = {case: harness["cases"][case]["paths"]["comprehensive"] for case in CASE_IDS}
    assert all(p["response_has_fault_type"] for p in paths.values()), paths
    assert {c: p["response_fault_type"] for c, p in paths.items()} == {
        c: p["fault_type"] for c, p in paths.items()
    }, paths
    # Not vacuous: the injected cases carry a label, the clean ones none.
    assert paths["spike"]["response_fault_type"] is not None, paths
    assert paths["clean_day"]["response_fault_type"] is None, paths
    # ADR-101 D1: no detector votes on heat_excursion, and PhysicsValidator
    # rule 4 that labelled it spike_fault is gone.
    assert paths["heat_excursion"]["response_fault_type"] is None, paths
