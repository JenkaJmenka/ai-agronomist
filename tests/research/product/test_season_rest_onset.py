"""The read-only onset check of the season rest levels, ADR-090 section 9.6.3 (task HI-15).

The pure functions (``season_rest_onset``) are tested on series, params and arm
documents built here; the CLI (``run_season_rest_onset``) on the arm files that
``run_season_rest_fault.main`` writes for ``conftest.product_frame()``. No
tenant file is read.
"""

from __future__ import annotations

import copy
import inspect
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.models.operational_config_store import default_operational_config
from src.models.site_detection.contracts import Bound
from src.models.site_detection.stuck_tolerant import StuckTolerantDetector
from tests.research.injection import faults
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST, week_start
from tests.research.product import run_season_rest_fault as arm_cli
from tests.research.product import run_season_rest_onset as cli
from tests.research.product import season_rest_fault as srf
from tests.research.product import season_rest_onset as sro
from tests.research.product.conftest import PRODUCT_WEEKS, product_frame

VARIANTS: tuple[str, ...] = tuple(faults.FAMILIES[srf.FAMILY])
SEASON_MAP: dict[str, str] = dict(default_operational_config()["season_map"])
STEP = pd.Timedelta(minutes=5)


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def onset_of(week: int, day: int) -> dict:
    """The scheduled onset dict of (week, day)."""
    found = [o for o in sro.scheduled_onsets() if (o["week"], o["day"]) == (week, day)]
    assert len(found) == 1
    return found[0]


SUMMER_ONSET = onset_of(35, 5)   # 7 September: summer in the default map
WINTER_ONSET = onset_of(41, 3)   # October: winter


def params(*, width: float | None = 0.5, tolerance: float = 0.25, summer=(), winter=(), pooled=(),
           limit: float | None = None, min_hours: float = 1.0, min_samples: int = 13) -> dict:
    p = {
        "usable": True,
        "min_hours": min_hours,
        "min_samples": min_samples,
        "tolerance": tolerance,
        "dwell_values": [float(v) for v in pooled],
        "dwell_values_by_season": {
            "season_map": dict(SEASON_MAP),
            "seasons": {
                "summer": {"weeks": 5, "count": len(summer), "over_limit": False, "levels": [float(v) for v in summer]},
                "winter": {"weeks": 8, "count": len(winter), "over_limit": False, "levels": [float(v) for v in winter]},
            },
        },
    }
    if width is not None:
        p["dwell_width"] = width
    if limit is not None:
        p["limit_rest"] = {"level": float(limit), "side": "upper", "always": True}
    return p


def flat_series(onset: pd.Timestamp, value: float = 60.0, before_h: float = 3.0, after_h: float = 10.0) -> pd.Series:
    idx = pd.date_range(onset - pd.Timedelta(hours=before_h), onset + pd.Timedelta(hours=after_h), freq=STEP)
    return pd.Series(np.full(idx.size, value), index=idx)


def one_fact(series: pd.Series, p: dict, onset: dict = SUMMER_ONSET) -> dict:
    facts = sro.onset_facts(series, p, [onset], SEASON_MAP)
    assert len(facts) == 1
    return facts[0]


def ev(variant: str, week: int, day: int, *, hit: bool, clean: bool, split: str = "test") -> dict:
    return {"key": srf.event_key(variant, week, day), "variant": variant, "week": week, "day": day,
            "split": split, "season": "summer", "hit": hit, "clean": clean}


# ---------------------------------------------------------------------------
# The schedule
# ---------------------------------------------------------------------------


def test_scheduled_onsets_are_one_per_week_and_day(monkeypatch) -> None:
    onsets = sro.scheduled_onsets()
    weeks = sorted(set(CLEAN_WEEKS_TEST) | set(CLEAN_WEEKS_CALIBRATION))
    assert [(o["week"], o["day"]) for o in onsets] == [(w, d) for w in weeks for d in faults.EVENT_DAYS]
    assert {o["split"] for o in onsets if o["week"] in CLEAN_WEEKS_TEST} == {"test"}
    assert {o["split"] for o in onsets if o["week"] in CLEAN_WEEKS_CALIBRATION} == {"calibration"}
    first = faults.schedule_events(srf.FAMILY, VARIANTS[0])
    for o in onsets:
        match = [e for e in first if e.week == o["week"] and srf.event_day(e) == o["day"]]
        assert len(match) == 1 and pd.Timestamp(match[0].onset) == o["onset"]
    assert SUMMER_ONSET["onset"] == pd.Timestamp("2026-09-07T02:00:00Z")

    real = faults.schedule_events

    def shifted(family: str, variant: str):
        events = real(family, variant)
        if variant == VARIANTS[-1]:
            e = events[0]
            events[0] = faults.FaultEvent(e.family, e.variant, e.week, e.onset + pd.Timedelta(hours=1),
                                          e.end + pd.Timedelta(hours=1), e.channels)
        return events

    monkeypatch.setattr(faults, "schedule_events", shifted)
    with pytest.raises(ValueError, match="disagree"):
        sro.scheduled_onsets()


# ---------------------------------------------------------------------------
# Near a level
# ---------------------------------------------------------------------------


def test_held_value_at_the_width_edge_is_near() -> None:
    s = flat_series(SUMMER_ONSET["onset"], 60.0)
    edge, beyond = 60.5, 60.5 + 2 ** -10  # |h - L| == width (0.5) exactly, then one step further
    # season list
    assert one_fact(s, params(summer=[edge]))["held_near_season_level"] is True
    assert one_fact(s, params(summer=[120.0 - edge]))["held_near_season_level"] is True  # below h
    assert one_fact(s, params(summer=[beyond]))["held_near_season_level"] is False
    # pooled list
    f = one_fact(s, params(pooled=[edge]))
    assert f["held_near_pooled_level"] is True and f["held_near_season_level"] is False
    assert one_fact(s, params(pooled=[beyond]))["held_near_pooled_level"] is False
    # limit
    f = one_fact(s, params(limit=edge))
    assert f["held_at_limit"] is True and f["held_near_pooled_level"] is False
    assert one_fact(s, params(limit=beyond))["held_at_limit"] is False
    assert one_fact(s, params())["held_at_limit"] is False  # no limit_rest: False
    # the width falls back to the tolerance when dwell_width is absent
    assert one_fact(s, params(width=None, tolerance=0.5, summer=[edge]))["held_near_season_level"] is True
    assert one_fact(s, params(width=None, tolerance=0.5, summer=[beyond]))["held_near_season_level"] is False
    # dwell_width wins over the tolerance
    assert one_fact(s, params(width=0.25, tolerance=0.5, summer=[edge]))["held_near_season_level"] is False


def test_only_the_levels_of_the_onset_season_count() -> None:
    s = flat_series(SUMMER_ONSET["onset"], 60.0)
    winter_only = one_fact(s, params(winter=[60.0]))
    assert winter_only["season"] == "summer"
    assert winter_only["held_near_season_level"] is False
    assert one_fact(s, params(summer=[60.0]))["held_near_season_level"] is True
    w = flat_series(WINTER_ONSET["onset"], 60.0)
    winter_fact = one_fact(w, params(winter=[60.0]), WINTER_ONSET)
    assert winter_fact["season"] == "winter" and winter_fact["held_near_season_level"] is True
    assert one_fact(w, params(summer=[60.0]), WINTER_ONSET)["held_near_season_level"] is False
    # the flat-at-level boolean reads the same season filter
    assert one_fact(s, params(winter=[60.0]))["clean_flat_at_season_level_before_onset"] is False
    assert one_fact(s, params(summer=[60.0]))["clean_flat_at_season_level_before_onset"] is True


def test_held_value_is_the_first_finite_sample_of_the_hold_window() -> None:
    onset = SUMMER_ONSET["onset"]
    s = flat_series(onset, 80.0)  # 80 before the onset
    s[s.index >= onset] = 60.0
    s[onset] = np.nan
    s[onset + STEP] = 70.0  # the first finite sample of the window
    f = one_fact(s, params(summer=[70.0]))
    assert f["no_sample"] is False and f["held_near_season_level"] is True
    assert one_fact(s, params(summer=[60.0]))["held_near_season_level"] is False
    assert one_fact(s, params(summer=[80.0]))["held_near_season_level"] is False

    hold = sro.shortest_duration()
    assert hold == pd.Timedelta(hours=8)
    empty = s.copy()
    empty[(empty.index >= onset) & (empty.index < onset + hold)] = np.nan
    assert np.isfinite(empty[onset + hold])  # the first sample after the window is finite, and not used
    f = one_fact(empty, params(summer=[60.0, 70.0, 80.0], pooled=[60.0], limit=60.0))
    assert f["no_sample"] is True
    assert all(f[k] is None for k in sro.FACT_BOOLEANS)
    assert set(sro.FACT_BOOLEANS) <= set(f)


def test_flat_before_onset_needs_samples_and_spread() -> None:
    onset = SUMMER_ONSET["onset"]
    p_level = params(summer=[60.0], min_hours=1.0, min_samples=13, tolerance=0.25)
    p_away = params(summer=[70.0], min_hours=1.0, min_samples=13, tolerance=0.25)
    # flat at a level: 13 samples in [onset - 1 h, onset], spread 0
    s = flat_series(onset, 60.0)
    window = s[(s.index >= onset - pd.Timedelta(hours=1)) & (s.index <= onset)]
    assert window.size == 13
    f = one_fact(s, p_level)
    assert f["clean_flat_before_onset"] is True and f["clean_flat_at_season_level_before_onset"] is True
    # flat away from every level
    f = one_fact(s, p_away)
    assert f["clean_flat_before_onset"] is True and f["clean_flat_at_season_level_before_onset"] is False
    # too few samples: one sample of the window missing
    few = s.copy()
    few[onset - pd.Timedelta(minutes=30)] = np.nan
    f = one_fact(few, p_level)
    assert f["clean_flat_before_onset"] is False and f["clean_flat_at_season_level_before_onset"] is False
    # spread above the tolerance
    noisy = s.copy()
    noisy[::2] = 61.0
    f = one_fact(noisy, p_level)
    assert f["clean_flat_before_onset"] is False and f["clean_flat_at_season_level_before_onset"] is False
    # a spread exactly at the tolerance is flat (<=), above it is not
    edge = s.copy()
    edge[(edge.index >= onset - pd.Timedelta(hours=1)) & (edge.index <= onset - pd.Timedelta(minutes=35))] = 60.25
    edge[(edge.index > onset - pd.Timedelta(minutes=35)) & (edge.index <= onset)] = 60.0
    assert one_fact(edge, p_level)["clean_flat_before_onset"] is True
    edge[(edge.index >= onset - pd.Timedelta(hours=1)) & (edge.index <= onset - pd.Timedelta(minutes=35))] = 60.5
    assert one_fact(edge, p_level)["clean_flat_before_onset"] is False


# ---------------------------------------------------------------------------
# Outcomes, tables and the word
# ---------------------------------------------------------------------------


def test_arm_outcomes_count_lost_per_onset() -> None:
    before, after = [], []
    for v in VARIANTS:
        before.append(ev(v, 35, 5, hit=True, clean=False))    # lost in every variant
        after.append(ev(v, 35, 5, hit=False, clean=False))
        before.append(ev(v, 34, 3, hit=True, clean=False))    # lost in none
        after.append(ev(v, 34, 3, hit=True, clean=False))
        before.append(ev(v, 33, 3, hit=True, clean=True))     # clean before: never counted
        after.append(ev(v, 33, 3, hit=False, clean=False))
        before.append(ev(v, 37, 3, hit=True, clean=False))    # found after only through a clean alert: lost
        after.append(ev(v, 37, 3, hit=True, clean=True))
    before.append(ev(VARIANTS[0], 18, 3, hit=True, clean=False, split="calibration"))  # one variant only
    after.append(ev(VARIANTS[0], 18, 3, hit=False, clean=False, split="calibration"))
    out = sro.arm_outcomes({"events": before}, {"events": after})
    n = len(VARIANTS)
    assert out["35|5"] == {"week": 35, "day": 5, "split": "test", "variants": n, "clean_before_variants": 0,
                           "found_before_variants": n, "lost_variants": n}
    assert out["34|3"] == {"week": 34, "day": 3, "split": "test", "variants": n, "clean_before_variants": 0,
                           "found_before_variants": n, "lost_variants": 0}
    assert out["33|3"] == {"week": 33, "day": 3, "split": "test", "variants": n, "clean_before_variants": n,
                           "found_before_variants": 0, "lost_variants": 0}
    assert out["37|3"]["lost_variants"] == n
    assert out["18|3"] == {"week": 18, "day": 3, "split": "calibration", "variants": 1, "clean_before_variants": 0,
                           "found_before_variants": 1, "lost_variants": 1}
    assert set(out) == {"35|5", "34|3", "33|3", "37|3", "18|3"}


def _fact(week: int, day: int, near: bool | None, split: str = "test") -> dict:
    f = {"week": week, "day": day, "split": split, "season": "summer", "onset": "x", "no_sample": near is None}
    f.update({k: (None if near is None else False) for k in sro.FACT_BOOLEANS})
    if near is not None:
        f["held_near_season_level"] = near
    return f


def _outcome(week: int, day: int, found: int, lost: int, split: str = "test") -> dict:
    return {"week": week, "day": day, "split": split, "variants": 8, "clean_before_variants": 8 - found,
            "found_before_variants": found, "lost_variants": lost}


def test_tables_count_near_and_lost_per_split() -> None:
    facts = [_fact(35, 5, True), _fact(34, 3, True), _fact(33, 3, False), _fact(30, 3, False),
             _fact(29, 3, None), _fact(28, 3, True), _fact(18, 3, False, "calibration"), _fact(27, 3, True)]
    outcomes = {"35|5": _outcome(35, 5, 8, 8), "34|3": _outcome(34, 3, 8, 0), "33|3": _outcome(33, 3, 8, 2),
                "30|3": _outcome(30, 3, 8, 0), "29|3": _outcome(29, 3, 8, 8),
                "28|3": _outcome(28, 3, 0, 0),  # never found before: in no count
                "18|3": _outcome(18, 3, 4, 4, "calibration")}  # 27|3 has no outcome: in no count
    t = sro.tables(facts, outcomes)
    assert t["test"] == {"near_lost": 1, "near_kept": 1, "far_lost": 1, "far_kept": 1, "no_sample": 1}
    assert t["calibration"] == {"near_lost": 0, "near_kept": 0, "far_lost": 1, "far_kept": 0, "no_sample": 0}


def test_word_follows_the_rule() -> None:
    def table(near_lost=0, near_kept=0, far_lost=0, far_kept=0) -> dict:
        return {"near_lost": near_lost, "near_kept": near_kept, "far_lost": far_lost, "far_kept": far_kept,
                "no_sample": 0}

    assert sro.word(table(near_lost=1, far_kept=16)) == "confirmed"
    assert sro.word(table(near_lost=3)) == "confirmed"
    assert sro.word(table(far_lost=1, far_kept=16)) == "refuted"
    assert sro.word(table(near_lost=1, far_lost=1)) == "refuted"
    assert sro.word(table(near_lost=2, near_kept=0, far_lost=1)) == "refuted"
    assert sro.word(table(near_lost=1, near_kept=1, far_kept=10)) == "mixed"
    assert sro.word(table(far_kept=17)) == "mixed"  # nothing lost
    assert sro.word(table(near_kept=2, far_kept=3)) == "mixed"
    # the word of a report is the word of its test table, never of the calibration one
    facts = [_fact(35, 5, True), _fact(18, 3, False, "calibration")]
    outcomes = {"35|5": _outcome(35, 5, 8, 8), "18|3": _outcome(18, 3, 8, 8, "calibration")}
    doc = sro.report({"rule": sro.RULE}, facts, outcomes, {})
    assert doc["tables"]["calibration"]["far_lost"] == 1
    assert doc["word"] == "confirmed"


# ---------------------------------------------------------------------------
# The link to the detector
# ---------------------------------------------------------------------------


def _hold_frame(onset: pd.Timestamp) -> tuple[pd.DataFrame, float]:
    """A noisy clean series over two days with the value at ``onset`` held for 8 h."""
    idx = pd.date_range(onset - pd.Timedelta(hours=24), onset + pd.Timedelta(hours=24), freq=STEP)
    rng = np.random.default_rng(7)
    values = np.round(70.0 + rng.normal(0.0, 1.0, idx.size), 1)
    held = float(values[idx.get_loc(onset)])
    values[(idx >= onset) & (idx < onset + pd.Timedelta(hours=8))] = held
    return pd.DataFrame({"humidity": values}, index=idx), held


def _episodes_in(episodes, onset: pd.Timestamp) -> list:
    end = onset + pd.Timedelta(hours=8)
    return [e for e in episodes if onset <= pd.Timestamp(e.detected) <= end]


def test_near_a_season_level_is_what_hides_a_hold_from_the_detector() -> None:
    onset = SUMMER_ONSET["onset"]
    frame, held = _hold_frame(onset)
    bound = Bound("humidity", ("humidity",))
    with_level = params(summer=[held + 0.25], width=0.25, tolerance=0.05, min_hours=1.0, min_samples=7)
    without = params(summer=[held + 5.0], width=0.25, tolerance=0.05, min_hours=1.0, min_samples=7)
    detector = StuckTolerantDetector()

    hidden = detector.detect(bound, frame, with_level)
    assert _episodes_in(hidden, onset) == []
    assert one_fact(frame["humidity"], with_level)["held_near_season_level"] is True

    shown = detector.detect(bound, frame, without)
    assert len(_episodes_in(shown, onset)) == 1
    assert one_fact(frame["humidity"], without)["held_near_season_level"] is False
    # the clean noise outside the hold is not flagged in either run
    assert len(shown) == 1 and hidden == []


# ---------------------------------------------------------------------------
# The band and the report
# ---------------------------------------------------------------------------


def test_band_counts_samples_near_the_season_levels() -> None:
    def week(k: int, value: float, n: int, offset: int = 0) -> pd.Series:
        idx = pd.date_range(week_start(k) + pd.Timedelta(hours=offset), periods=n, freq="1h")
        return pd.Series(np.full(n, value), index=idx)

    s = pd.concat([week(25, 60.0, 10), week(25, 65.0, 5, offset=24), week(41, 50.0, 7), week(0, 60.0, 9)])
    s[s.index[0]] = np.nan
    b = sro.band(s, params(summer=[60.5], winter=[60.0], width=0.5), SEASON_MAP, CLEAN_WEEKS_TEST)
    assert b == {"summer": {"samples": 14, "samples_near_season_level": 9},
                 "winter": {"samples": 7, "samples_near_season_level": 0}}


def _small_report() -> dict:
    onset = SUMMER_ONSET["onset"]
    s = flat_series(onset, 60.0)
    p = params(summer=[60.0], pooled=[61.0], limit=99.0)
    facts = sro.onset_facts(s, p, [SUMMER_ONSET, WINTER_ONSET], SEASON_MAP)
    outcomes = {"35|5": _outcome(35, 5, 8, 8)}
    band = sro.band(s, p, SEASON_MAP, CLEAN_WEEKS_TEST)
    return sro.report({"rule": sro.RULE, "family": sro.FAMILY, "channel": sro.CHANNEL}, facts, outcomes, band)


def test_output_holds_no_float_and_no_forbidden_key() -> None:
    doc = _small_report()
    assert tuple(doc) == sro.REPORT_KEYS
    assert sro.forbidden(doc) == []
    assert doc["onsets"][0]["held_near_season_level"] is True
    assert doc["onsets"][1]["no_sample"] is True and doc["onsets"][1]["lost_variants"] is None
    assert doc["band"]["summer"]["samples_near_season_level"] > 0
    assert doc["limits"] == [
        "Booleans and counts only; no value, level or width is written.",
        "The flat test before the onset uses the spread only, not the persistence statistic of the detector.",
        "One site, one seed, levels from the 13 calibration weeks.",
    ]
    assert json.loads(json.dumps(doc)) == doc
    md = sro.render_markdown(doc)
    assert md.splitlines()[2] == f"**Word: {doc['word']}**"
    assert md.index("## test") < md.index("## calibration") < md.index("## Per onset") < md.index("## Limits")
    for text in sro.LIMITS:
        assert text in md

    assert sro.forbidden({"a": [1, {"b": 0.5}], "levels": [], "c": np.float64(1.0), "d": True}) == [
        "$.levels", "$.a[1].b", "$.c"]
    facts = [dict(doc["onsets"][0])]
    for over in ({"held": 60.0}, {"levels": [60]}, {"dwell_width": 1}):
        bad = [dict(facts[0], **over)]
        with pytest.raises(RuntimeError, match="forbidden"):
            sro.report({"rule": sro.RULE}, bad, {}, {})
    with pytest.raises(RuntimeError, match="forbidden"):
        sro.report({"rule": sro.RULE}, facts, {}, {"summer": {"samples": 1, "share": 0.5}})
    with pytest.raises(RuntimeError, match="forbidden"):
        sro.report({"rule": sro.RULE, "level": 3}, facts, {}, {})


# ---------------------------------------------------------------------------
# The CLI
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def arm_files(tmp_path_factory) -> dict[str, Path]:
    out = tmp_path_factory.mktemp("season_rest_onset_arms")
    frame = product_frame()
    paths = {}
    for name in srf.ARMS:
        path = out / f"{name}.json"
        assert arm_cli.main(["--arm", name, "--out", str(path)], frame=frame) == 0
        paths[name] = path
    return paths


def _argv(arms: dict[str, Path], out: Path, **over: Path) -> list[str]:
    a = {**arms, **over}
    return ["--before", str(a["before"]), "--after", str(a["after"]), "--out", str(out)]


def test_cli_on_synthetic_frame(arm_files, tmp_path, capsys) -> None:
    frame = product_frame()
    out = tmp_path / "onset.json"
    assert cli.main(_argv(arm_files, out), frame=frame) == 0
    first_json, first_md = out.read_bytes(), out.with_suffix(".md").read_bytes()
    assert capsys.readouterr().out.count("wrote ") == 2
    doc = json.loads(first_json)
    assert tuple(sorted(doc)) == tuple(sorted(sro.REPORT_KEYS))
    assert sro.forbidden(doc) == []
    counted = sorted(set(CLEAN_WEEKS_TEST) | set(CLEAN_WEEKS_CALIBRATION))
    expected = [(w, d) for w in counted if w in PRODUCT_WEEKS for d in faults.EVENT_DAYS]
    assert [(o["week"], o["day"]) for o in doc["onsets"]] == expected
    assert all(o["no_sample"] is False and o["variants"] == len(VARIANTS) for o in doc["onsets"])
    assert doc["word"] in ("confirmed", "refuted", "mixed")
    assert doc["word"] == sro.word(doc["tables"]["test"])
    meta = doc["meta"]
    assert meta["rule"] == "ADR-090 section 9.6.3" and meta["tenant_sha256"] is None and meta["tenant_rows"] is None
    assert meta["season_map"] == arm_cli.SEASON_DOCUMENT["season_map"]
    assert meta["arm_files"]["after"]["sha256"] == cli.rps.file_sha256(arm_files["after"])
    assert len(meta["commit"]) == 40
    assert set(doc["band"]) == {"summer", "winter"}
    assert doc["band"]["summer"]["samples"] > 0  # week 25 is a test week in summer
    assert first_json.endswith(b"\n") and first_md.decode().splitlines()[2].startswith("**Word: ")

    assert cli.main(_argv(arm_files, out), frame=frame) == 0
    assert out.read_bytes() == first_json
    assert out.with_suffix(".md").read_bytes() == first_md


def test_cli_refuses_another_calibration(arm_files, tmp_path, capsys) -> None:
    after = json.loads(arm_files["after"].read_text(encoding="utf-8"))
    digest = after["pooled_params_digest"]
    after["pooled_params_digest"] = ("0" if digest[0] != "0" else "1") + digest[1:]
    changed = tmp_path / "after.json"
    changed.write_text(json.dumps(after), encoding="utf-8")
    out = tmp_path / "onset.json"
    assert cli.main(_argv(arm_files, out, after=changed), frame=product_frame()) == 5
    assert not out.exists() and not out.with_suffix(".md").exists()
    assert "not the same calibration: the params digest" in capsys.readouterr().err


def test_self_check_names_each_mismatch() -> None:
    p = params(summer=[60.0])
    onsets = [onset_of(25, 3), onset_of(25, 5)]
    events = [ev(v, 25, d, hit=True, clean=False) for v in VARIANTS for d in (3, 5)]

    def doc(name: str, **over) -> dict:
        d = {"arm": name, "events": copy.deepcopy(events), "pooled_params_digest": srf.params_digest(p),
             "humidity_binding": {"season_levels_view": srf.season_levels_view(p)},
             "meta": {"tenant_sha256": "t" * 64}}
        d.update(over)
        return d

    cli.self_check(p, doc("before"), doc("after"), onsets, "t" * 64)
    cli.self_check(p, doc("before"), doc("after"), onsets, None)
    cases = [
        (dict(after=doc("after", pooled_params_digest="x" * 64)), "params digest"),
        (dict(after=doc("after", humidity_binding={"season_levels_view": srf.season_levels_view(params())})),
         "season levels view"),
        (dict(before=doc("before", meta={"tenant_sha256": "u" * 64})), "sha256 differs from the before"),
        (dict(onsets=onsets[:1]), "scheduled onsets"),
        (dict(after=doc("after", events=[e for e in events if e["day"] == 3])), "scheduled onsets"),
    ]
    for over, message in cases:
        kw = {"before": doc("before"), "after": doc("after"), "onsets": onsets, **over}
        with pytest.raises(cli.NotTheSameCalibration, match=message):
            cli.self_check(p, kw["before"], kw["after"], kw["onsets"], "t" * 64)


def test_cli_without_tenant_file_reports_blocked(arm_files, monkeypatch, tmp_path, capsys) -> None:
    out = tmp_path / "onset.json"
    monkeypatch.delenv(cli.TENANT_ENV, raising=False)
    assert cli.main(_argv(arm_files, out)) == 3
    monkeypatch.setenv(cli.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert cli.main(_argv(arm_files, out)) == 3
    assert not out.exists()
    assert capsys.readouterr().err.count("blocked: PASS1_TENANT_CSV is unset or names no file") == 2


def test_cli_exit_codes_on_arm_files(arm_files, tmp_path, capsys) -> None:
    out = tmp_path / "onset.json"
    assert cli.main(_argv(arm_files, out, before=tmp_path / "absent.json")) == 3
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert cli.main(_argv(arm_files, out, after=bad)) == 2
    bad.write_text(json.dumps({"arm": "after"}), encoding="utf-8")
    assert cli.main(_argv(arm_files, out, after=bad)) == 2
    swapped = {"before": arm_files["after"], "after": arm_files["before"]}
    assert cli.main(_argv(swapped, out)) == 2
    assert not out.exists()
    err = capsys.readouterr().err
    assert err.count("missing: ") == 1 and err.count("malformed: ") == 3


def test_no_clock_is_read() -> None:
    for module in (sro, cli):
        source = inspect.getsource(module)
        for name in ("datetime.now", "time.time", "time.monotonic"):
            assert name not in source, (module.__name__, name)
    pure = inspect.getsource(sro)
    for name in ("sqlalchemy", "open(", "read_text", "read_csv", "SiteRunDetector", "sqlite"):
        assert name not in pure, name
