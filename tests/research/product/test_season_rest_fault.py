"""The injected-fault check of the season rest levels, ADR-090 section 9.3 (task HI-9).

The read (``season_rest_fault.read``) is tested on small arm documents built
here; the harness (``SiteRunDetector(stored_config=...)``, ``arm_table`` and
the arm CLI) on ``conftest.product_frame()``. No tenant file is read.
"""

from __future__ import annotations

import copy
import io
import json
import tokenize
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import func, select

from src.api.services import cold_run_upload as upload_mod
from src.api.services import site_detection_runner as runner_mod
from src.config import SITE_DETECTOR_MIN_CLEAN_WEEKS
from src.db.models import OperationalConfig
from src.models.operational_config_store import default_operational_config
from src.models.site_detection import stuck_tolerant
from src.models.site_detection.site_context import build_site_context
from tests.research.injection import detector_api, faults
from tests.research.injection.metrics import Alert, wilson_interval
from tests.research.injection.weeks import CLEAN_WEEKS_TEST
from tests.research.product import real_data_recheck
from tests.research.product import run_season_rest_fault as arm_cli
from tests.research.product import run_season_rest_fault_read as read_cli
from tests.research.product import run_season_rest_snapshot as snapshot
from tests.research.product import season_rest_fault as srf
from tests.research.product import site_run_detector as srd
from tests.research.product.conftest import PRODUCT_WEEKS, SMALL_WEEKS, product_frame

VARIANTS: tuple[str, ...] = tuple(faults.FAMILIES[srf.FAMILY])


# ---------------------------------------------------------------------------
# Arm documents built in the test
# ---------------------------------------------------------------------------


def ev(variant: str, week: int, day: int, *, hit: bool = True, clean: bool = False, split: str = "test",
       season: str = "summer") -> dict:
    return {"key": srf.event_key(variant, week, day), "variant": variant, "week": week, "day": day,
            "split": split, "season": season, "hit": hit, "clean": clean}


def full_events(variants=VARIANTS) -> list[dict]:
    """Every expected test event, hit and without clean coincidence; ordered by (week, day, variant)."""
    out = []
    for week in CLEAN_WEEKS_TEST:
        for day in faults.EVENT_DAYS:
            for v in variants:
                out.append(ev(v, week, day, season="winter" if week >= 40 else "summer"))
    return out


def view(levels=(("summer", 3), ("winter", 2)), present: bool = True) -> dict:
    if not present:
        return {"season_levels_present": False, "seasons": {}}
    return {"season_levels_present": True,
            "seasons": {name: {"weeks": 5, "count": n, "over_limit": False, "levels_count": n}
                        for name, n in levels}}


def arm(name: str, events: list[dict], **over) -> dict:
    doc = {
        "arm": name,
        "seed": 0,
        "family": srf.FAMILY,
        "channel": srf.CHANNEL,
        "season_map": dict(default_operational_config()["season_map"]),
        "rest_level_quantities": [] if name == "before" else ["relative_humidity"],
        "humidity_bindings": 1,
        "humidity_binding": {"binding_key": "humidity", "quantity": "relative_humidity", "state": "active",
                             "state_reason": None,
                             "season_levels_view": view(present=False) if name == "before" else view()},
        "pooled_params_digest": "p" * 64,
        "other_channels_clean_digest": "o" * 64,
        "events_scheduled": {v: 50 for v in VARIANTS},
        "events_outside_frame": {v: 0 for v in VARIANTS},
        "events": copy.deepcopy(events),
        "budget_humidity": {"test": {"weeks": len(CLEAN_WEEKS_TEST), "median": 1.0, "p90": 2.0, "max": 3, "sum": 10},
                            "calibration": {"weeks": 13, "median": 1.0, "p90": 2.0, "max": 3, "sum": 9}},
        "meta": {"commit": "c" * 40, "commit_date": "2026-12-22T00:00:00+00:00", "tenant_sha256": "t" * 64,
                 "tenant_rows": 1000, "run_started_utc": "2026-12-22T00:00:00+00:00",
                 "tracked_changes_at_run": False},
    }
    doc.update(over)
    return doc


def after_with(events: list[dict], changes: dict[str, dict]) -> list[dict]:
    """``events`` with the fields of ``changes`` (by key) replaced."""
    out = copy.deepcopy(events)
    for e in out:
        e.update(changes.get(e["key"], {}))
    return out


def run_read(before_events, after_events=None, *, before=None, after=None, **kw) -> dict:
    after_events = before_events if after_events is None else after_events
    b = arm("before", before_events, **(before or {}))
    a = arm("after", after_events, **(after or {}))
    return srf.read(b, a, **kw)


# ---------------------------------------------------------------------------
# not readable
# ---------------------------------------------------------------------------


def test_inert_build_is_not_readable() -> None:
    events = full_events()
    assert run_read(events)["word"] == srf.WORD_MET  # the same documents with an active build

    no_key = {**arm("after", events)["humidity_binding"], "season_levels_view": view(present=False)}
    r = run_read(events, after={"humidity_binding": no_key})
    assert r["counts"]["L"] == 0 and r["counts"]["F_before"] == srf.n_test_expected()
    assert r["word"] == srf.WORD_NOT_READABLE and r["reasons"] == ["build_active"]
    assert r["readable"]["build_active"] is False and r["build"]["active"] is False
    assert all(c["holds"] for c in r["conditions"].values()), "L = 0 and every condition holds, still not met"

    empty = {**no_key, "season_levels_view": view(levels=(("summer", 0), ("winter", 0)))}
    r = run_read(events, after={"humidity_binding": empty})
    assert r["word"] == srf.WORD_NOT_READABLE and r["reasons"] == ["build_active"]
    assert r["build"]["after"]["season_levels_present"] is True and r["build"]["after"]["seasons_with_levels"] == []


def test_before_arm_with_season_levels_is_not_readable() -> None:
    events = full_events()
    leaked = {**arm("before", events)["humidity_binding"], "season_levels_view": view()}
    for before, after in (
        ({"humidity_binding": leaked}, None),
        ({"rest_level_quantities": ["relative_humidity"]}, None),
        (None, {"rest_level_quantities": []}),
    ):
        r = run_read(events, before=before, after=after)
        assert r["word"] == srf.WORD_NOT_READABLE
        assert r["reasons"] == ["before_without_build"]


def test_arms_of_different_runs_are_not_readable() -> None:
    events = full_events()
    base_meta = arm("after", events)["meta"]
    other_map = {**default_operational_config()["season_map"], "4": "summer"}
    for after in (
        {"meta": {**base_meta, "commit": "d" * 40}},
        {"meta": {**base_meta, "tenant_sha256": "u" * 64}},
        {"seed": 1},
        {"season_map": other_map},
        {"meta": {**base_meta, "tracked_changes_at_run": True}},
    ):
        r = run_read(events, after=after)
        assert r["word"] == srf.WORD_NOT_READABLE, after
        assert r["reasons"] == ["same_run_inputs"], after
    r = run_read(events, before={"meta": {**base_meta, "tracked_changes_at_run": True}})
    assert r["reasons"] == ["same_run_inputs"]


def test_different_event_sets_are_not_readable() -> None:
    events = full_events()
    r = run_read(events, events[1:])
    assert r["word"] == srf.WORD_NOT_READABLE and "same_events" in r["reasons"]
    moved = after_with(events, {events[0]["key"]: {"season": "winter"}})
    assert run_read(events, moved)["reasons"] == ["same_events"]
    calibration_only = [ev(v, 0, 3, split="calibration", season="winter") for v in VARIANTS]
    r = run_read(calibration_only)
    assert r["counts"]["n_test_kept"] == 0
    assert r["word"] == srf.WORD_NOT_READABLE and "same_events" in r["reasons"]


def test_changed_pooled_params_are_not_readable() -> None:
    events = full_events()
    r = run_read(events, after={"pooled_params_digest": "q" * 64})
    assert r["word"] == srf.WORD_NOT_READABLE and r["reasons"] == ["pooled_params_equal"]
    r = run_read(events, before={"pooled_params_digest": None}, after={"pooled_params_digest": None})
    assert "pooled_params_equal" in r["reasons"]

    params = {"usable": True, "min_hours": 6.0, "tolerance": 0.2, "site_context_signature": "a"}
    with_build = {**params, "site_context_signature": "b",
                  "dwell_values_by_season": {"season_map": {}, "seasons": {"winter": {"levels": [70.0]}}}}
    assert srf.params_digest(params) == srf.params_digest(with_build)
    assert srf.params_digest(params) != srf.params_digest({**params, "tolerance": 0.3})


def test_changed_other_channels_are_not_readable() -> None:
    events = full_events()
    r = run_read(events, after={"other_channels_clean_digest": "x" * 64})
    assert r["word"] == srf.WORD_NOT_READABLE and r["reasons"] == ["other_channels_equal"]

    t = pd.Timestamp("2026-07-01T00:00Z")
    alerts = [Alert("temperature", t, "stuck_tolerant"), Alert("humidity", t, "stuck_tolerant")]
    d = srf.alerts_digest(alerts, "humidity")
    assert d == srf.alerts_digest(alerts[:1], "humidity"), "humidity alerts are excluded"
    assert d == srf.alerts_digest(list(reversed(alerts)), "humidity"), "order does not matter"
    assert d != srf.alerts_digest([Alert("temperature", t + pd.Timedelta(minutes=5), "stuck_tolerant")], "humidity")


def test_humidity_binding_must_be_unique() -> None:
    events = full_events()
    for n in (0, 2):
        r = run_read(events, after={"humidity_bindings": n})
        assert r["word"] == srf.WORD_NOT_READABLE and r["reasons"] == ["one_humidity_binding"]
    r = run_read(events, before={"humidity_bindings": 2})
    assert r["reasons"] == ["one_humidity_binding"]


def test_too_few_found_before_is_not_readable() -> None:
    m = srf.min_found_before(srf.TAU)
    events = full_events()
    r = run_read(events[: m - 1])
    assert r["counts"]["F_before"] == m - 1
    assert r["word"] == srf.WORD_NOT_READABLE and r["reasons"] == ["enough_found_before"]
    r = run_read(events[:m])
    assert r["counts"]["F_before"] == m and r["counts"]["L"] == 0
    assert r["word"] == srf.WORD_MET and r["reasons"] == []


# ---------------------------------------------------------------------------
# the thresholds
# ---------------------------------------------------------------------------


def test_min_found_before_follows_from_tau() -> None:
    assert srf.min_found_before(0.10) == 35  # ADR-090 section 9.3 (d): m_min = 35 at tau = 0.10
    assert wilson_interval(0, 35)[1] == pytest.approx(3.8415 / 38.8415, abs=1e-4)
    assert wilson_interval(0, 34)[1] == pytest.approx(0.1015, abs=1e-4)
    for tau in (0.05, 0.10, 0.20):
        m = srf.min_found_before(tau)
        assert wilson_interval(0, m)[1] <= tau < wilson_interval(0, m - 1)[1]
    # The table of section 9.3 (d): F_before -> L*, upper limit at L* - 1 and at L*.
    table = {192: (12, 0.0997, 0.1061), 144: (8, 0.0969, 0.1058), 96: (4, 0.0879, 0.1023), 35: (1, 0.0989, 0.1453)}
    for f, (l_star, below, at) in table.items():
        assert srf.smallest_detectable_loss(f, 0.10) == l_star, f
        assert wilson_interval(l_star - 1, f)[1] == pytest.approx(below, abs=1e-4)
        assert wilson_interval(l_star, f)[1] == pytest.approx(at, abs=1e-4)
    assert srf.smallest_detectable_loss(34, 0.10) is None
    with pytest.raises(ValueError):
        srf.min_found_before(0.0)


# ---------------------------------------------------------------------------
# met and not met
# ---------------------------------------------------------------------------


def test_no_loss_is_met() -> None:
    r = run_read(full_events())
    assert set(r) == set(srf.REPORT_KEYS)
    assert r["word"] == srf.WORD_MET and r["reasons"] == []
    assert all(r["readable"][c] for c in srf.CHECKS) and all(r["conditions"][c]["holds"] for c in srf.CONDITIONS)
    n = srf.n_test_expected()
    c = r["counts"]
    assert (c["n_test_kept"], c["n_paired"], c["F_before"], c["F_after"], c["L"], c["G"]) == (n, n, n, n, 0, 0)
    assert r["build"]["active"] is True and r["build"]["after"]["seasons_with_levels"] == ["summer", "winter"]
    assert r["beside"]["L_star_at_F_before"] == srf.smallest_detectable_loss(n)
    assert r["limits"] == list(srf.LIMITS)


def _gains(count: int) -> tuple[list[dict], list[dict]]:
    """``count`` extra test events, not found before and found after (variant 'gained')."""
    slots = [(w, d) for w in CLEAN_WEEKS_TEST for d in faults.EVENT_DAYS]
    assert count <= len(slots)
    before = [ev("gained", w, d, hit=False) for w, d in slots[:count]]
    after = [ev("gained", w, d, hit=True) for w, d in slots[:count]]
    return before, after


def test_loss_rule_flips_at_smallest_detectable_loss() -> None:
    n = srf.n_test_expected()
    l_star = srf.smallest_detectable_loss(n, srf.TAU)
    assert l_star is not None and l_star > 1
    events = full_events()
    # Gained events keep F_after at or above F_before, so only `loss` can flip.
    gain_before, gain_after = _gains(l_star)
    for lost, word in ((l_star - 1, srf.WORD_MET), (l_star, srf.WORD_NOT_MET)):
        after = after_with(events, {e["key"]: {"hit": False} for e in events[:lost]})
        r = run_read(events + gain_before, after + gain_after)
        assert r["counts"]["F_before"] == n and r["counts"]["L"] == lost
        assert r["word"] == word, (lost, r["reasons"])
        assert r["reasons"] == ([] if word == srf.WORD_MET else ["loss"])


def test_events_with_clean_coincidence_before_are_not_paired() -> None:
    events = full_events()
    n = len(events)
    cleared_before = [ev("cleared", w, 3, hit=True, clean=True) for w in CLEAN_WEEKS_TEST]
    cleared_after = [ev("cleared", w, 3, hit=True, clean=False) for w in CLEAN_WEEKS_TEST]
    r = run_read(events + cleared_before, events + cleared_after)
    c = r["counts"]
    assert c["n_test_kept"] == n + len(cleared_before)
    assert c["n_paired"] == n, "events with a clean coincidence before are not in P"
    assert (c["F_before"], c["F_after"], c["G"], c["L"]) == (n, n, 0, 0)
    assert (c["C_before"], c["C_after"]) == (len(cleared_before), 0)
    assert r["word"] == srf.WORD_MET


def test_found_after_only_through_a_clean_alert_counts_as_lost() -> None:
    events = full_events()
    key = events[0]["key"]
    after = after_with(events, {key: {"hit": True, "clean": True}})
    r = run_read(events, after)
    c = r["counts"]
    assert c["L"] == 1 and c["F_after"] == c["F_before"] - 1
    assert c["C_after"] == 1 and c["C_before"] == 0
    assert r["word"] == srf.WORD_NOT_MET and "clean_coincidence" in r["reasons"]
    assert r["beside"]["per_onset"][0]["lost_variants"] == 1


def test_more_clean_coincidence_after_is_not_met() -> None:
    events = full_events()
    extra_before = [ev("unfound", CLEAN_WEEKS_TEST[0], 3, hit=False, clean=False)]
    extra_after = [ev("unfound", CLEAN_WEEKS_TEST[0], 3, hit=False, clean=True)]
    r = run_read(events + extra_before, events + extra_after)
    assert r["counts"]["L"] == 0 and (r["counts"]["C_before"], r["counts"]["C_after"]) == (0, 1)
    assert r["word"] == srf.WORD_NOT_MET and r["reasons"] == ["clean_coincidence"]


def test_higher_budget_after_is_not_met() -> None:
    events = full_events()
    b = arm("before", events)["budget_humidity"]
    higher = copy.deepcopy(b)
    higher["test"]["sum"] += 1
    r = run_read(events, after={"budget_humidity": higher})
    assert (r["counts"]["B_before"], r["counts"]["B_after"]) == (b["test"]["sum"], b["test"]["sum"] + 1)
    assert r["word"] == srf.WORD_NOT_MET and r["reasons"] == ["budget"]
    lower = copy.deepcopy(b)
    lower["test"]["sum"] -= 1
    assert run_read(events, after={"budget_humidity": lower})["word"] == srf.WORD_MET


def test_variant_found_before_and_not_after_is_not_met() -> None:
    events = full_events()
    short_before = [ev("short", w, 3, hit=True) for w in CLEAN_WEEKS_TEST[:3]]
    short_after = [ev("short", w, 3, hit=False) for w in CLEAN_WEEKS_TEST[:3]]
    r = run_read(events + short_before, events + short_after)
    assert r["counts"]["L"] == len(short_before)
    assert r["conditions"]["loss"]["holds"] and r["conditions"]["recall_intervals"]["holds"]
    assert r["word"] == srf.WORD_NOT_MET and r["reasons"] == ["variants_found"]
    assert r["conditions"]["variants_found"]["not_found_after"] == ["short"]
    assert r["beside"]["per_variant"]["before"]["test"]["short"]["detected"] is True
    assert r["beside"]["per_variant"]["after"]["test"]["short"]["detected"] is False


def test_recall_intervals_apart_is_not_met() -> None:
    variants = tuple(f"v{i:02d}" for i in range(50))
    events = full_events(variants)
    lost = len(events) * 6 // 100
    after = after_with(events, {e["key"]: {"hit": False} for e in events[:lost]})
    r = run_read(events, after)
    assert r["counts"]["L"] == lost
    assert r["conditions"]["loss"]["holds"], "the loss alone is tolerated"
    assert r["intervals"]["recall_after"][1] < r["intervals"]["recall_before"][0]
    assert r["word"] == srf.WORD_NOT_MET and r["reasons"] == ["recall_intervals"]


# ---------------------------------------------------------------------------
# outputs: bytes, forbidden keys, typed counts
# ---------------------------------------------------------------------------


def _write_arms(tmp_path: Path) -> tuple[Path, Path]:
    events = full_events()
    after = after_with(events, {events[0]["key"]: {"hit": False}})
    b, a = tmp_path / "before.json", tmp_path / "after.json"
    b.write_text(json.dumps(arm("before", events)), encoding="utf-8")
    a.write_text(json.dumps(arm("after", after)), encoding="utf-8")
    return b, a


def test_read_is_byte_identical_on_a_second_run(tmp_path, capsys) -> None:
    b, a = _write_arms(tmp_path)
    out = tmp_path / "read.json"
    argv = ["--before", str(b), "--after", str(a), "--out", str(out)]
    assert read_cli.PRODUCT_STUCK_JSON.is_file()
    assert read_cli.main(argv) == 0
    first = (out.read_bytes(), out.with_suffix(".md").read_bytes())
    assert capsys.readouterr().out.count("wrote ") == 2
    assert read_cli.main(argv) == 0
    assert (out.read_bytes(), out.with_suffix(".md").read_bytes()) == first
    report = json.loads(first[0])
    assert set(report) == set(srf.REPORT_KEYS) and report["counts"]["L"] == 1
    ps = report["beside"]["product_stuck_before_adr061"]
    assert set(ps["variants"]) == set(VARIANTS) and "before ADR-061" in ps["note"]
    md = first[1].decode("utf-8")
    assert md.splitlines()[2] == f"**Word: {report['word']}**"
    assert "## Limits of the rule" in md and "from before ADR-061" in md


def test_read_cli_exit_codes(tmp_path, capsys) -> None:
    b, a = _write_arms(tmp_path)
    out = tmp_path / "read.json"
    assert read_cli.main(["--before", str(tmp_path / "absent.json"), "--after", str(a), "--out", str(out)]) == 3
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert read_cli.main(["--before", str(bad), "--after", str(a), "--out", str(out)]) == 2
    bad.write_text(json.dumps({"arm": "before"}), encoding="utf-8")
    assert read_cli.main(["--before", str(bad), "--after", str(a), "--out", str(out)]) == 2
    assert read_cli.main(["--before", str(a), "--after", str(b), "--out", str(out)]) == 2  # arms swapped
    assert not out.exists()
    assert read_cli.main(["--before", str(b), "--after", str(a), "--out", str(out)], product_stuck_path=None) == 0
    assert json.loads(out.read_text())["beside"]["product_stuck_before_adr061"] is None


def test_a_bool_is_not_a_count(tmp_path, capsys) -> None:
    # Review note N3 (docs/review/agent-HI-9.md): isinstance(x, int) also accepts True and False.
    events = full_events()
    before, after = arm("before", events), arm("after", events)
    assert srf.read(before, after)["counts"]["n_paired"] > 0  # the ints are read: not a reader that refuses all
    b, a = tmp_path / "before.json", tmp_path / "after.json"
    b.write_text(json.dumps(before), encoding="utf-8")
    a.write_text(json.dumps(after), encoding="utf-8")
    out = tmp_path / "read.json"
    assert read_cli.main(["--before", str(b), "--after", str(a), "--out", str(out)], product_stuck_path=None) == 0
    assert out.is_file() and out.with_suffix(".md").is_file()
    out.unlink()
    out.with_suffix(".md").unlink()
    capsys.readouterr()

    def with_budget_sum(doc: dict, value) -> dict:
        doc = copy.deepcopy(doc)
        doc["budget_humidity"]["test"]["sum"] = value
        return doc

    def with_bindings(doc: dict, value) -> dict:
        return {**copy.deepcopy(doc), "humidity_bindings": value}

    for field, change in (("budget_humidity.test.sum", with_budget_sum), ("humidity_bindings", with_bindings)):
        for value in (True, False):
            for side in ("before", "after"):
                bad_b = change(before, value) if side == "before" else before
                bad_a = change(after, value) if side == "after" else after
                with pytest.raises(ValueError, match="malformed arm file") as info:
                    srf.read(bad_b, bad_a)
                assert field in str(info.value) and "is not a count" in str(info.value)
                b.write_text(json.dumps(bad_b), encoding="utf-8")
                a.write_text(json.dumps(bad_a), encoding="utf-8")
                argv = ["--before", str(b), "--after", str(a), "--out", str(out)]
                assert read_cli.main(argv, product_stuck_path=None) == 2, (field, value, side)
                assert not out.exists()
                assert "malformed arm file" in capsys.readouterr().err


def test_forbidden_key_raises() -> None:
    events = full_events()
    smuggled = view()
    smuggled["seasons"]["winter"]["levels"] = [71.5]
    binding = {**arm("after", events)["humidity_binding"], "season_levels_view": smuggled}
    with pytest.raises(RuntimeError, match="forbidden"):
        run_read(events, after={"humidity_binding": binding})
    assert srf.forbidden_keys({"a": [{"dwell_values_by_season": {}}], "noise_floor": 1}) == [
        "$.a[0].dwell_values_by_season", "$.noise_floor"]
    assert srf.FORBIDDEN_KEYS >= real_data_recheck.FORBIDDEN_KEYS | {"dwell_values_by_season", "levels"}
    params = {"dwell_values_by_season": {"season_map": {}, "seasons": {
        "winter": {"weeks": 8, "count": 2, "over_limit": False, "levels": [70.0, 95.5]}}}}
    v = srf.season_levels_view(params)
    assert v["seasons"]["winter"] == {"weeks": 8, "count": 2, "over_limit": False, "levels_count": 2}
    assert srf.forbidden_keys(v) == []


_TYPED = {"192", "24", "35", "12"}


def test_no_count_is_typed(monkeypatch) -> None:
    for module in (srf, arm_cli, read_cli):
        src = Path(module.__file__).read_text(encoding="utf-8")
        numbers = [t.string for t in tokenize.generate_tokens(io.StringIO(src).readline) if t.type == tokenize.NUMBER]
        assert not _TYPED & set(numbers), (module.__name__, sorted(_TYPED & set(numbers)))
    expected = len(faults.FAMILIES[srf.FAMILY]) * len(CLEAN_WEEKS_TEST) * len(faults.EVENT_DAYS)
    assert srf.n_test_expected() == expected
    assert run_read(full_events())["counts"]["n_test_expected"] == expected
    monkeypatch.setattr(faults, "EVENT_DAYS", faults.EVENT_DAYS[:1])
    monkeypatch.setattr(srf, "CLEAN_WEEKS_TEST", CLEAN_WEEKS_TEST[:2])
    assert srf.n_test_expected() == len(VARIANTS) * 2


# ---------------------------------------------------------------------------
# event outcomes against RR-1's evaluate
# ---------------------------------------------------------------------------


class _StubDetector:
    """Alerts on the humidity samples that differ from the clean frame on even dates, plus fixed ones."""

    name = "stub"

    def __init__(self, clean: pd.DataFrame) -> None:
        self.clean = clean
        self.col = faults.column_for(clean, "humidity")
        ts = faults.timestamps(clean)
        fixed = [ts.iloc[i] for i in range(0, len(ts), 997)]
        self.base = [Alert("humidity", t, "stub") for t in fixed] + [Alert("temperature", fixed[1], "stub")]

    def alerts(self, frame: pd.DataFrame) -> list[Alert]:
        ts = faults.timestamps(frame).reset_index(drop=True)
        a = frame[self.col].to_numpy(dtype="float64")
        b = self.clean[self.col].to_numpy(dtype="float64")
        changed = [ts.iloc[i] for i in range(len(ts)) if a[i] != b[i] and ts.iloc[i].day % 2 == 0]
        return self.base + [Alert("humidity", t, "stub") for t in changed]


def test_event_outcomes_sum_to_evaluate_counts() -> None:
    raw = product_frame(weeks=(0, 1, 25, 26))
    det = _StubDetector(raw)
    items = [(srf.FAMILY, VARIANTS[0]), (srf.FAMILY, VARIANTS[-1])]
    result = detector_api.evaluate(det, raw, items, seed=0)
    clean = det.alerts(raw)
    season_map = default_operational_config()["season_map"]
    seen_hits = seen_clean = 0
    every: list[dict] = []
    for family, variant in items:
        planned = faults.schedule_events(family, variant)
        edited, report = faults.inject(raw, planned, seed=0)
        kept = [r.event for r in report.events if r.samples > 0]
        outcomes = srf.event_outcomes(kept, det.alerts(edited), clean, season_map)
        every.extend(outcomes)
        assert [o["key"] for o in outcomes] == [srf.event_key(e.variant, e.week, srf.event_day(e)) for e in kept]
        assert {o["day"] for o in outcomes} == set(faults.EVENT_DAYS)
        for split in ("test", "calibration"):
            block = result["families"][family][variant][split]
            rows = [o for o in outcomes if o["split"] == split]
            assert block["events"] == len(rows) > 0
            assert block["hits"] == sum(o["hit"] for o in rows)
            assert block["clean_coincidence"] == sum(o["clean"] for o in rows)
            seen_hits += block["hits"]
            seen_clean += block["clean_coincidence"]
            vb = srf.variant_blocks(outcomes, split)[variant]
            assert (vb["events"], vb["hits"], vb["clean_coincidence"]) == (
                block["events"], block["hits"], block["clean_coincidence"])
            assert vb["recall_wilson95"] == block["recall_wilson95"]
        assert {o["season"] for o in outcomes if o["split"] == "calibration"} == {"winter"}
        assert {o["season"] for o in outcomes if o["split"] == "test"} == {"summer"}
    assert seen_hits > 0 and seen_clean > 0, "the stub must give hits and clean coincidences"
    assert any(not o["hit"] for o in every), "and misses"


# ---------------------------------------------------------------------------
# the harness
# ---------------------------------------------------------------------------


def test_before_arm_patches_the_rest_level_table_and_restores_it(monkeypatch, tmp_path, capsys) -> None:
    original = stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES
    assert original == ("relative_humidity",)
    with arm_cli.arm_table("before") as table:
        assert table == () and stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES == ()
    assert stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES is original
    with pytest.raises(KeyError):
        with arm_cli.arm_table("before"):
            raise KeyError("inside the arm")
    assert stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES is original
    with arm_cli.arm_table("after") as table:
        assert table == original and stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES is original
    with pytest.raises(ValueError):
        with arm_cli.arm_table("between"):
            pass

    monkeypatch.setattr(stuck_tolerant.StuckTolerantDetector, "rest_levels_per_season", False)
    with pytest.raises(arm_cli.NotTheBuild):
        with arm_cli.arm_table("after"):
            pass
    monkeypatch.undo()
    monkeypatch.delattr(stuck_tolerant, "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES")
    with pytest.raises(arm_cli.NotTheBuild):
        with arm_cli.arm_table("before"):
            pass
    out = tmp_path / "arm.json"
    assert arm_cli.main(["--arm", "before", "--out", str(out)], frame=product_frame(weeks=SMALL_WEEKS)) == 4
    assert "not the build:" in capsys.readouterr().err and not out.exists()
    monkeypatch.undo()
    assert stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES is original


def _prepare(stored_config, mp: pytest.MonkeyPatch):
    rows_at_upload: list[int] = []
    rows_at_calibration: list[int] = []
    real_upload = upload_mod.run_cold_run_upload
    real_calibrate = runner_mod.calibrate_site_detectors

    async def upload_spy(**kw):
        db = kw["persist_db"]
        rows_at_upload.append((await db.execute(select(func.count()).select_from(OperationalConfig))).scalar_one())
        return await real_upload(**kw)

    async def calibrate_spy(db, **kw):
        rows_at_calibration.append(
            (await db.execute(select(func.count()).select_from(OperationalConfig))).scalar_one()
        )
        return await real_calibrate(db, **kw)

    mp.setattr(upload_mod, "run_cold_run_upload", upload_spy)
    mp.setattr(runner_mod, "calibrate_site_detectors", calibrate_spy)
    det = srd.SiteRunDetector() if stored_config is None else srd.SiteRunDetector(stored_config=stored_config)
    try:
        det.prepare(product_frame(weeks=SMALL_WEEKS))

        async def stored():
            async with det._sessions() as db:
                return [(r.tenant_id, r.greenhouse_id, r.config_json)
                        for r in (await db.execute(select(OperationalConfig))).scalars()]

        return det._run(stored()), rows_at_upload, rows_at_calibration
    finally:
        det.close()
        mp.undo()


def test_prepare_stores_the_season_map_only_when_given(monkeypatch) -> None:
    document = copy.deepcopy(arm_cli.SEASON_DOCUMENT)
    rows, at_upload, at_calibration = _prepare(document, monkeypatch)
    assert at_upload == [0], "the upload runs without the row (ADR-090 section 9.4)"
    assert at_calibration == [1], "the row is committed before the frozen calibration"
    assert len(rows) == 1
    tenant, greenhouse, config_json = rows[0]
    assert (tenant, greenhouse) == (srd.TENANT_ID, srd.GREENHOUSE_ID)
    assert config_json == arm_cli.SEASON_DOCUMENT
    ctx = build_site_context(config_json, [])
    assert ctx.season_map == default_operational_config()["season_map"]
    assert ctx.day_window is None and ctx.setpoints is None
    assert document == arm_cli.SEASON_DOCUMENT, "the given document is not changed"

    rows, at_upload, at_calibration = _prepare(None, monkeypatch)
    assert rows == [] and at_upload == [0] and at_calibration == [0]


def test_season_document_is_the_default_documents_map() -> None:
    doc = arm_cli.SEASON_DOCUMENT
    assert doc == real_data_recheck.config_arms(default_operational_config())["season_map_only"]
    assert set(doc) == {"season_map"}
    assert doc["season_map"] == default_operational_config()["season_map"]
    assert {doc["season_map"][str(m)] for m in (1, 4, 10, 12)} == {"winter"}
    assert {doc["season_map"][str(m)] for m in (5, 9)} == {"summer"}


@pytest.fixture(scope="module")
def season_gate_frame() -> pd.DataFrame:
    return snapshot.two_season_frame()


def test_row_before_the_upload_keeps_the_upload_calibration_and_the_guard_raises(season_gate_frame) -> None:
    # The order of agent/HI-9, built by hand: the row is stored before prepare uploads.
    det = srd.SiteRunDetector()
    try:
        det._open()

        async def store_row() -> None:
            async with det._sessions() as db:
                db.add(OperationalConfig(
                    tenant_id=srd.TENANT_ID,
                    greenhouse_id=srd.GREENHOUSE_ID,
                    config_json=copy.deepcopy(arm_cli.SEASON_DOCUMENT),
                ))
                await db.commit()

        det._run(store_row())
        with pytest.raises(RuntimeError, match=r"pair_air_canopy/.* is not calibrated on the"):
            det.prepare(season_gate_frame)
        kept = [r for r in det.detector_rows("pair_air_canopy") if r["params"] is not None]
        assert len(kept) == 1
        assert kept[0]["clean_weeks_used"] + SITE_DETECTOR_MIN_CLEAN_WEEKS > len(srd.CALIBRATION_SPANS)
    finally:
        det.close()


def test_prepare_with_stored_config_freezes_every_kind_on_the_calibration_weeks(season_gate_frame) -> None:
    expected = (
        min(s for s, _ in srd.CALIBRATION_SPANS),
        max(e for _, e in srd.CALIBRATION_SPANS),
        len(srd.CALIBRATION_SPANS),
    )
    with srd.SiteRunDetector(stored_config=arm_cli.SEASON_DOCUMENT) as det:
        det.prepare(season_gate_frame)
        with_params = [r for r in det.detector_rows() if r["params"] is not None]
        assert with_params
        for r in with_params:
            got = (r["calibrated_from"], r["calibrated_to"], r["clean_weeks_used"])
            assert got == expected, (r["detector_id"], r["binding_key"], got)
        assert "pair_air_canopy" in {r["detector_id"] for r in with_params}

        async def stored():
            async with det._sessions() as db:
                return [r.config_json for r in (await db.execute(select(OperationalConfig))).scalars()]

        configs = det._run(stored())
        assert len(configs) == 1
        assert build_site_context(configs[0], []).season_map == default_operational_config()["season_map"]

        assert stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES == ("relative_humidity",)
        humidity = [r for r in with_params if r["detector_id"] == srd.STUCK_DETECTOR_ID
                    and r["channels"] == ["humidity"]]
        assert len(humidity) == 1
        assert srf.season_levels_view(humidity[0]["params"])["season_levels_present"] is True


@pytest.fixture(scope="module")
def synthetic_arms(tmp_path_factory):
    out = tmp_path_factory.mktemp("season_rest_fault")
    frame = product_frame()
    codes, docs = {}, {}
    for name in srf.ARMS:
        path = out / f"{name}.json"
        codes[name] = arm_cli.main(["--arm", name, "--out", str(path)], frame=frame)
        docs[name] = json.loads(path.read_text(encoding="utf-8"))
    return {"codes": codes, "docs": docs,
            "table_after": stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES}


def test_arm_on_synthetic_frame(synthetic_arms) -> None:
    assert synthetic_arms["codes"] == {"before": 0, "after": 0}
    assert synthetic_arms["table_after"] == ("relative_humidity",)
    test_weeks = [w for w in PRODUCT_WEEKS if w in CLEAN_WEEKS_TEST]
    per_variant = len(faults.EVENT_DAYS) * len(test_weeks)
    docs = synthetic_arms["docs"]
    for name, doc in docs.items():
        assert set(doc) == set(srf.ARM_KEYS), name
        assert srf.forbidden_keys(doc) == []
        assert doc["arm"] == name and doc["seed"] == 0 and doc["family"] == srf.FAMILY
        assert doc["season_map"] == arm_cli.SEASON_DOCUMENT["season_map"]
        assert doc["humidity_bindings"] == 1
        assert doc["humidity_binding"]["quantity"] == "relative_humidity"
        assert doc["events_scheduled"] == {v: len(faults.schedule_events(srf.FAMILY, v)) for v in VARIANTS}
        blocks = srf.variant_blocks(doc["events"], "test")
        assert set(blocks) == set(VARIANTS)
        assert all(b["events"] == per_variant for b in blocks.values())
        assert sum(b["hits"] for b in blocks.values()) > 0
        assert {e["season"] for e in doc["events"] if e["split"] == "test"} == {"summer"}
        assert doc["meta"]["tenant_sha256"] is None and len(doc["meta"]["commit"]) == 40
    before, after = docs["before"], docs["after"]
    assert before["rest_level_quantities"] == [] and after["rest_level_quantities"] == ["relative_humidity"]
    assert before["humidity_binding"]["season_levels_view"]["season_levels_present"] is False
    assert after["humidity_binding"]["season_levels_view"]["season_levels_present"] is True
    assert before["pooled_params_digest"] == after["pooled_params_digest"] is not None
    assert before["other_channels_clean_digest"] == after["other_channels_clean_digest"]
    assert [e["key"] for e in before["events"]] == [e["key"] for e in after["events"]]
    r = srf.read(before, after)
    assert r["readable"]["build_active"] is True, "the stored season map makes the build act in the harness"
    assert r["readable"]["before_without_build"] and r["readable"]["same_events"]
    assert r["readable"]["enough_found_before"] is False
    assert r["word"] == srf.WORD_NOT_READABLE


def test_without_tenant_file_arm_reports_blocked(monkeypatch, tmp_path, capsys) -> None:
    monkeypatch.delenv(arm_cli.TENANT_ENV, raising=False)
    out = tmp_path / "arm.json"
    assert arm_cli.main(["--arm", "before", "--out", str(out)]) == 3
    monkeypatch.setenv(arm_cli.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert arm_cli.main(["--arm", "after", "--out", str(out)]) == 3
    assert not out.exists()
    err = capsys.readouterr().err
    assert err.count("blocked: PASS1_TENANT_CSV is unset or names no file") == 2
