"""The comparison of two span blocks (ADR-101 section 11.12.10, M16; T-MG-3). Reports built by hand."""

from __future__ import annotations

import copy
import json
import subprocess
import sys

import pytest

from tests.research.control_set import stuck_probe
from tests.research.product import pair_span_compare as psc

AC, RD = "pair_air_canopy", "pair_redundant"
IDS = [AC, RD]
SHA_MAIN, SHA_BRANCH = "a" * 64, "b" * 64


def m(point: bool, span: bool, row: str = "in_window", lead: str | None = "under_1_h") -> dict:
    if not span:
        row, lead = "none", None
    return {"point": point, "span": span, "row": row, "lead": lead}


HIT = m(True, True)
MISS = m(False, False)


def ev(week: int, slot: int, split: str = "test", flag: bool = False, ac: dict = HIT, rd: dict = MISS) -> dict:
    total = ac if ac["point"] or ac["span"] else rd
    return {"week": week, "slot": slot, "split": split, "one_cycle_after_previous": flag,
            "by_detector": {AC: ac, RD: rd, "total": total}}


def report(variants: dict, sha: str = SHA_MAIN, commit: str = "c" * 40) -> dict:
    """A report with ``variants``: {(family, variant): [entries]}."""
    block: dict = {}
    for (family, variant), events in variants.items():
        block.setdefault(family, {})[variant] = {"events": events, "summary": {}}
    return {
        "meta": {"commit": commit, "tenant_sha256": "0" * 64, "tenant_rows": 1000},
        "seed": 0,
        "detector_ids": list(IDS),
        "checks": {AC: {"window_minutes": 60.0, "k": 4.0}, RD: {"window_minutes": None, "k": None}},
        "span_match": {"cycle_hours": 24, "consistent": True, "product_sha256": {psc.PAIR_CHECKS_PATH: sha},
                       "variants": block},
    }


def pair(after_events: list[dict], before_events: list[dict] | None = None) -> tuple[dict, dict]:
    before_events = before_events or [ev(e["week"], e["slot"], e["split"], e["one_cycle_after_previous"])
                                      for e in after_events]
    key = ("canopy_offset", "plus_3")
    return report({key: before_events}), report({key: after_events}, sha=SHA_BRANCH, commit="d" * 40)


def test_each_verdict_word_is_reached_in_order() -> None:
    no_loss = pair([ev(10, 1), ev(10, 2, flag=True)])
    injected = pair([ev(10, 1), ev(10, 2, flag=True, ac=m(False, True, "earlier_injected", "1_to_2_days"))])
    other = pair([ev(10, 1, ac=m(False, True, "earlier_other", "over_7_days")),
                  ev(10, 2, flag=True, ac=m(False, True, "earlier_injected", "1_to_2_days"))])
    covered = pair([ev(10, 1), ev(10, 2, flag=True, ac=MISS)])
    same_file = pair([ev(10, 1)])
    same_file[1]["span_match"]["product_sha256"] = dict(same_file[0]["span_match"]["product_sha256"])
    expected = {
        "no_loss": no_loss, "absorbed_injected_only": injected, "absorbed_other": other,
        "covered_lost": covered, "not_comparable": same_file,
    }
    for word, (before, after) in expected.items():
        assert psc.compare(before, after)["verdict"] == word, word
    assert set(expected) == set(psc.VERDICTS)
    # A pair holding a covered_lost event and an absorbed_other event reads covered_lost.
    both = pair([ev(10, 1, ac=m(False, True, "earlier_other", "2_to_7_days")), ev(10, 2, ac=MISS)])
    assert psc.compare(*both)["verdict"] == "covered_lost"
    # A loss on `total` only (no detector id) is not read; a fault missed before is never lost.
    total_only = pair([ev(10, 1)])
    total_only[1]["span_match"]["variants"]["canopy_offset"]["plus_3"]["events"][0]["by_detector"]["total"] = MISS
    assert psc.compare(*total_only)["verdict"] == "no_loss"
    missed_before = pair([ev(10, 1, ac=MISS)], before_events=[ev(10, 1, ac=m(False, True, "earlier_other"))])
    result = psc.compare(*missed_before)
    assert result["verdict"] == "no_loss" and result["totals"]["test"][AC]["covered_lost"] == 0


def test_another_file_seed_event_list_or_calibration_is_not_comparable() -> None:
    base = pair([ev(10, 1), ev(10, 2, flag=True), ev(3, 1, split="calibration")])
    assert psc.compare(*base)["reasons"] == []

    def changed(edit) -> dict:
        before, after = copy.deepcopy(base[0]), copy.deepcopy(base[1])
        edit(after)
        result = psc.compare(before, after)
        assert result["verdict"] == "not_comparable"
        return result

    events = lambda r: r["span_match"]["variants"]["canopy_offset"]["plus_3"]["events"]  # noqa: E731
    cases = {
        "tenant_sha256": lambda r: r["meta"].__setitem__("tenant_sha256", "1" * 64),
        "tenant_rows": lambda r: r["meta"].__setitem__("tenant_rows", 999),
        "seed": lambda r: r.__setitem__("seed", 1),
        "detector_ids": lambda r: r.__setitem__("detector_ids", [AC]),
        "variants": lambda r: r["span_match"]["variants"]["canopy_offset"].__setitem__("plus_2", {"events": []}),
        "events": lambda r: events(r)[1].__setitem__("one_cycle_after_previous", False),
        "window_minutes": lambda r: r["checks"][AC].__setitem__("window_minutes", 180.0),
        "k": lambda r: r["checks"][AC].__setitem__("k", 4.5),
        "consistent": lambda r: r["span_match"].__setitem__("consistent", False),
        "span_match": lambda r: r.pop("span_match"),
    }
    for reason, edit in cases.items():
        assert changed(edit)["reasons"] == [reason], reason
    for edit in (lambda r: events(r).pop(), lambda r: events(r)[0].__setitem__("slot", 2),
                 lambda r: events(r)[2].__setitem__("split", "test"), lambda r: events(r)[0].__setitem__("week", 11)):
        assert changed(edit)["reasons"] == ["events"]


def test_the_same_product_file_in_both_reports_is_not_comparable() -> None:
    before, after = pair([ev(10, 1), ev(10, 2, ac=MISS)])
    assert psc.compare(before, after)["verdict"] == "covered_lost"
    after["span_match"]["product_sha256"] = {psc.PAIR_CHECKS_PATH: SHA_MAIN}
    result = psc.compare(before, after)
    assert result["verdict"] == "not_comparable" and result["reasons"] == ["product_sha256"]
    assert result["product_sha256_before"] == result["product_sha256_after"] == SHA_MAIN
    # The counts are still reported beside the word.
    assert result["totals"]["test"][AC]["covered_lost"] == 1


def test_lost_events_are_counted_by_row_word_cycle_flag_and_lead_band() -> None:
    key_a, key_b = ("canopy_offset", "plus_3"), ("level_shift", "default")
    before_a = [ev(10, 1), ev(10, 2, flag=True), ev(11, 1), ev(11, 2), ev(3, 1, split="calibration"),
                ev(3, 2, split="calibration", flag=True, ac=MISS)]
    after_a = [
        ev(10, 1),
        ev(10, 2, flag=True, ac=m(False, True, "earlier_injected", "1_to_2_days")),
        ev(11, 1, ac=m(False, True, "earlier_other", "over_7_days")),
        ev(11, 2, ac=m(False, True, "earlier_injected", "1_to_2_days")),
        ev(3, 1, split="calibration", ac=m(False, True, "earlier_injected", "1_to_2_days")),
        ev(3, 2, split="calibration", flag=True, ac=HIT),
    ]
    before_b = [ev(10, 1), ev(10, 2, flag=True, rd=HIT)]
    after_b = [ev(10, 1), ev(10, 2, flag=True, ac=m(False, True, "earlier_injected", "6_to_24_h"),
                              rd=m(False, True, "earlier_other", "2_to_7_days"))]
    before = report({key_a: before_a, key_b: before_b})
    after = report({key_a: after_a, key_b: after_b}, sha=SHA_BRANCH)
    result = psc.compare(before, after)
    assert result["verdict"] == "absorbed_other"
    t = result["variants"]["canopy_offset"]["plus_3"]["test"][AC]
    assert t == {
        "events": 4, "point_before": 4, "point_after": 1, "span_before": 4, "span_after": 4,
        "lost": 3, "gained": 0, "covered_lost": 0,
        "lost_rows": {"earlier_injected": 2, "earlier_other": 1},
        "lost_leads": {"1_to_2_days": 2, "over_7_days": 1},
        "lost_one_cycle_after_previous": 1,
        "lost_events": [{"week": 10, "slot": 2}, {"week": 11, "slot": 1}, {"week": 11, "slot": 2}],
    }
    c = result["variants"]["canopy_offset"]["plus_3"]["calibration"][AC]
    assert (c["events"], c["lost"], c["gained"], c["lost_one_cycle_after_previous"]) == (2, 1, 1, 0)
    assert c["lost_events"] == [{"week": 3, "slot": 1}]
    rd = result["variants"]["level_shift"]["default"]["test"][RD]
    assert rd["lost"] == 1 and rd["lost_rows"] == {"earlier_other": 1} and rd["lost_one_cycle_after_previous"] == 1
    tot = result["totals"]["test"][AC]
    assert tot["events"] == 6 and tot["lost"] == 4
    assert tot["lost_rows"] == {"earlier_injected": 3, "earlier_other": 1}
    assert tot["lost_leads"] == {"1_to_2_days": 2, "over_7_days": 1, "6_to_24_h": 1}
    assert tot["lost_one_cycle_after_previous"] == 2
    assert result["totals"]["test"][RD]["lost"] == 1
    assert "total" not in result["totals"]["test"]
    lines = psc.lost_lines(result)
    assert len(lines) == 4
    assert lines[0].startswith("canopy_offset plus_3 calibration pair_air_canopy: lost=1 of 2")


def test_the_comparison_is_counts_only() -> None:
    before, after = pair([ev(10, 1), ev(10, 2, flag=True, ac=m(False, True, "earlier_injected", "1_to_2_days"))])
    result = psc.compare(before, after)
    stuck_probe.check_counts_only(result)

    def leaves(v):
        if isinstance(v, dict):
            for k, x in v.items():
                yield k
                yield from leaves(x)
        elif isinstance(v, list):
            for x in v:
                yield from leaves(x)
        else:
            yield v

    assert all(x is None or type(x) in (bool, int, str) for x in leaves(result))
    assert result["before_commit"] == "c" * 40 and result["after_commit"] == "d" * 40
    # A timestamp text reaching the output is rejected before anything is returned or written.
    dated = copy.deepcopy(after)
    dated["meta"]["commit"] = "2027-01-01T10:00"
    with pytest.raises(ValueError):
        psc.compare(before, dated)


def test_the_command_is_blocked_without_two_readable_reports_or_with_out_inside_the_repository(tmp_path, capsys) -> None:
    before, after = pair([ev(10, 1), ev(10, 2, flag=True, ac=m(False, True, "earlier_injected", "1_to_2_days"))])
    b, a, bad = tmp_path / "before.json", tmp_path / "after.json", tmp_path / "bad.json"
    b.write_text(json.dumps(before))
    a.write_text(json.dumps(after))
    bad.write_text("{not json")
    out = tmp_path / "out" / "compare.json"
    for argv in (["--before", str(tmp_path / "none.json"), "--after", str(a)],
                 ["--before", str(b), "--after", str(bad)],
                 ["--before", str(b), "--after", str(tmp_path)]):
        assert psc.main([*argv, "--out", str(out)]) == psc.EXIT_BLOCKED
        assert capsys.readouterr().out.startswith("blocked:")
    inside = psc.REPO_ROOT / "tests" / "research" / "results" / "t_mg_3_never.json"
    assert psc.main(["--before", str(b), "--after", str(a), "--out", str(inside)]) == psc.EXIT_BLOCKED
    assert capsys.readouterr().out.startswith("blocked:")
    assert not inside.exists() and not out.exists()

    assert psc.main(["--before", str(b), "--after", str(a), "--out", str(out)]) == 0
    printed = capsys.readouterr().out.splitlines()
    assert printed[0] == "pair span compare: verdict=absorbed_injected_only"
    assert printed[1].startswith("canopy_offset plus_3 test pair_air_canopy: lost=1 of 2")
    text = out.read_text()
    assert text.endswith("}\n") and text == json.dumps(psc.compare(before, after), indent=1) + "\n"
    # The module command: a missing file is blocked with exit 3.
    proc = subprocess.run([sys.executable, "-m", "tests.research.product.pair_span_compare",
                           "--before", str(tmp_path / "x.json"), "--after", str(a), "--out", str(out)],
                          cwd=psc.REPO_ROOT, capture_output=True, text=True)
    assert proc.returncode == 3 and proc.stdout.startswith("blocked:")
