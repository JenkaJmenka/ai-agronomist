"""Tests for the control set on the product code: the product view made by the product's own function, the day
view of the RG2 probe, the row-for-row comparison, the verdict words and the counts-only report (ADR-101 section
11.23, D152 and D153; T-RGP-2).

No tenant file, no committed case set. Cases, types and episodes are hand-built with made-up channel keys
(``rh_a`` .. ``rh_h``); the types are the committed ``types.json`` (as the RG2 probe tests read it). Every
timestamp comes from a closed formula on :data:`E` and ``datetime.timedelta``; no random generator. THE PRODUCT
FUNCTION IS CALLED FOR REAL in every test of the view: nothing of ``src.api.services.limit_stay_grouping`` is
replaced, except ``lead_window`` in the one test of a window that is not the probe's day.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from src.api.services import limit_stay_grouping as g
from src.models.site_detection import setpoint_check
from tests.research.control_set import limit_group_product as lp
from tests.research.control_set import limit_group_rg2_probe as rg
from tests.research.control_set import run, schema

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
SITE, ANOMALY = "site_detector_episodes", "anomaly_episodes"
CHANNELS = ["rh_a", "rh_b", "rh_c", "rh_d", "rh_e", "rh_f", "rh_g", "rh_h"]
PINNED = g.ANCHOR_DETECTOR

UTC = dt.timezone.utc
E = dt.datetime(2026, 12, 25, 7, 15, tzinfo=UTC)     # the target's period end and the target stay's end
S = E - dt.timedelta(days=30)                        # the target's period start
A = S + dt.timedelta(hours=4)                        # the target's stay starts here
C0 = E - dt.timedelta(days=50)                       # a stay on rh_c, far from the target
D0 = E - dt.timedelta(days=60)                       # a stay on rh_d, far from the target
F0 = E - dt.timedelta(days=70)                       # an anchor-source row of the anomaly table on rh_f
W = g.lead_window()                                  # the product's own window
DAY_HOURS = setpoint_check.WINDOW_HOURS              # the probe's day, read from the same name as the product
US = dt.timedelta(microseconds=1)


def _h(hours: float) -> dt.timedelta:
    return dt.timedelta(hours=hours)


def _ep(channels: list[str] | str, start: dt.datetime, end: dt.datetime, sources: list[str] | str, *,
        table: str = SITE, mode: str | None = "shadow") -> dict[str, Any]:
    chans = [channels] if isinstance(channels, str) else list(channels)
    srcs = [sources] if isinstance(sources, str) else list(sources)
    return {"channels": chans, "start": start.isoformat(), "end": end.isoformat(), "sources": srcs,
            "table": table, "mode": mode if table == SITE else None, "ongoing": False}


def _stay(start: dt.datetime = A, end: dt.datetime = E, channel: str = "rh_a", mode: str | None = "alert") -> dict:
    return _ep(channel, start, end, PINNED, mode=mode)


def _case(cid: str, kind: str, ctype: str, *, channels: list[str], episodes: str, start: dt.datetime,
          end: dt.datetime, tol_start: float = 1, tol_end: float = 1,
          count_types: list[str] | None = None) -> dict[str, Any]:
    period = {"start": start.isoformat(), "end": end.isoformat()}
    return {"id": cid, "kind": kind, "type": ctype, "title": "Hand made case", "channels": list(channels),
            "period": dict(period),
            "expected": {"episodes": episodes, "channels": list(channels), "silent_channels": [],
                         "count_types": list(count_types or ["*"]), "period": dict(period),
                         "tolerance_start_hours": tol_start, "tolerance_end_hours": tol_end},
            "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "INJ",
            "note": "", "chart_panels": None if kind == "generated" else [list(channels)],
            "generated": {"family": "noise", "variant": "default", "week": 1, "day": 2}
            if kind == "generated" else None}


def _target() -> dict[str, Any]:
    """The target case: exactly one episode on rh_a, 6 h before the start, 0.1 h after the end."""
    return _case(lp.TARGET_ID, "real", PINNED, channels=["rh_a"], episodes="1", start=S, end=E, tol_start=6,
                 tol_end=0.1)


def _noise_only_case() -> dict[str, Any]:
    """R21 counts only the noise type on rh_c over the span of the rh_c stay."""
    return _case("R21", "real", "noise", channels=["rh_c"], episodes="1", start=C0, end=C0 + _h(10),
                 count_types=["noise"])


def _stuck_case() -> dict[str, Any]:
    """R22 counts only stuck_fault on rh_d, over the span of the stuck row inside the rh_d stay."""
    return _case("R22", "real", "stuck_fault", channels=["rh_d"], episodes="1", start=D0 + _h(2), end=D0 + _h(3),
                 tol_start=0.5, tol_end=0.5, count_types=["stuck_fault"])


def _write_cases(root: Path, cases: list[dict[str, Any]]) -> Path:
    doc = {"set_version": 4, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _upload(eps: list[dict[str, Any]]) -> dict[str, Any]:
    return {"episodes": copy.deepcopy(eps),
            "meta": {"file_start": (F0 - dt.timedelta(days=10)).isoformat(),
                     "file_end": (E + dt.timedelta(days=5)).isoformat()}}


def _raw(real_eps: list[dict[str, Any]] | None, gen_eps: list[dict[str, Any]] | None = None, *,
         day: Any = DAY_HOURS) -> dict[str, Any]:
    return {"tenant_sha256": "0" * 8, "channel_keys": list(CHANNELS), "injection": {},
            run.REAL: None if real_eps is None else _upload(real_eps),
            run.GENERATED: _upload(gen_eps or []), "errors": {}, "day_window_hours": day}


def _types() -> dict[str, Any]:
    return schema.load_types(TYPES_SOURCE)


def _case_entry(report: dict[str, Any], cid: str) -> dict[str, Any]:
    found = [c for c in report["cases"] if c["id"] == cid]
    assert len(found) == 1
    return found[0]


def _family_rows(channel: str = "rh_a", other: str = "rh_b") -> dict[str, dict[str, Any]]:
    """The rows around the target's stay: five that are members and four that are not."""
    return {
        "stuck_in": _ep(channel, A + _h(1), A + _h(4), "stuck_fault", table=ANOMALY),
        "tolerant_in": _ep(channel, A + _h(5), A + _h(8), "stuck_tolerant"),
        "noise_in": _ep(channel, A + _h(9), A + _h(10), "noise", table=ANOMALY),
        "noise_lead": _ep(channel, A - W + _h(1) - _h(2), A - W + _h(1), "noise", table=ANOMALY),
        "noise_exact": _ep(channel, A - W - _h(1), A - W, "noise", table=ANOMALY),
        "noise_early": _ep(channel, A - W - _h(3), A - W - US, "noise", table=ANOMALY),
        "statistical_in": _ep(channel, A + _h(11), A + _h(12), "statistical"),
        "noise_other": _ep(other, A + _h(2), A + _h(3), "noise", table=ANOMALY),
        "noise_far": _ep(channel, A - W - _h(30), A - W - _h(29), "noise", table=ANOMALY),
    }


MEMBERS = ("stuck_in", "tolerant_in", "noise_in", "noise_lead", "noise_exact")


def _target_scenario() -> list[dict[str, Any]]:
    """The target's alert stay with two stuck rows inside and one noise row 6 h before it."""
    return [_ep("rh_a", A - _h(7), A - _h(6), "noise", table=ANOMALY), _stay(),
            _ep("rh_a", A + _h(1), A + _h(4), "stuck_fault", table=ANOMALY),
            _ep("rh_a", A + _h(5), A + _h(8), "stuck_tolerant")]


def _noise_only_scenario() -> list[dict[str, Any]]:
    """The rh_c alert stay with one noise row inside it."""
    return [_stay(C0, C0 + _h(10), "rh_c"), _ep("rh_c", C0 + _h(2), C0 + _h(3), "noise", table=ANOMALY)]


def _stuck_scenario() -> list[dict[str, Any]]:
    """The rh_d alert stay with one stuck_fault row inside it."""
    return [_stay(D0, D0 + _h(10), "rh_d"), _ep("rh_d", D0 + _h(2), D0 + _h(3), "stuck_fault", table=ANOMALY)]


def _ids(rows: list[dict[str, Any]]) -> set[int]:
    return {id(r) for r in rows}


# ---------------------------------------------------------------------------
# the product view
# ---------------------------------------------------------------------------


def test_the_product_view_leaves_out_the_rows_the_product_function_names_and_keeps_the_stay_as_it_is() -> None:
    rows = _family_rows()
    stay = _stay()
    lone = _stay(C0, C0 + _h(10), "rh_c")                          # a stay with no row under it
    eps = [rows["noise_early"], rows["noise_exact"], rows["noise_lead"], stay, rows["stuck_in"],
           rows["tolerant_in"], rows["noise_in"], rows["statistical_in"], rows["noise_other"], lone]
    stay_before = copy.deepcopy(stay)
    out = lp.product_view(eps)
    assert set(out) == {"view", "removed", "anchors", "shadow_stays"}
    assert out["removed"] == [rows["noise_exact"], rows["noise_lead"], rows["stuck_in"], rows["tolerant_in"],
                              rows["noise_in"]]                   # the stored order
    assert _ids(out["removed"]) == {id(rows[k]) for k in MEMBERS}
    assert len(out["anchors"]) == 1 and out["anchors"][0] is stay
    assert out["shadow_stays"] == []
    assert [id(e) for e in out["view"]] == [id(e) for e in eps if id(e) not in _ids(out["removed"])]
    kept_stay = [e for e in out["view"] if e["sources"] == [PINNED] and e["channels"] == ["rh_a"]]
    assert len(kept_stay) == 1 and kept_stay[0] is stay and stay == stay_before
    assert stay["sources"] == [PINNED]                             # the product's stay keeps its own one source
    assert any(e is lone for e in out["view"])


def test_the_product_view_and_the_probe_day_view_leave_out_the_same_rows(tmp_path) -> None:
    rows = _family_rows()
    stay = _stay()
    eps = [rows["noise_early"], rows["noise_exact"], rows["noise_lead"], stay, rows["stuck_in"],
           rows["tolerant_in"], rows["noise_in"], rows["statistical_in"], rows["noise_other"], rows["noise_far"]]
    product = lp.product_view(eps)
    probe = lp.probe_view(eps, _types(), rg.day_window(DAY_HOURS))
    expected = {id(rows[k]) for k in MEMBERS}
    assert _ids(product["removed"]) == expected
    assert _ids(probe["removed"]) == expected
    counts = lp.row_counts(eps, product, probe, PINNED)
    assert counts["only_probe"] == 0 and counts["only_product"] == 0
    assert counts["probe_removed"] == counts["product_removed"] == len(MEMBERS)
    assert counts["stays"] == 1 and counts["shadow_stays"] == 0
    assert counts["probe_used_anchors"] == 1 and counts["product_anchors"] == 1
    assert counts["probe_used_shadow_anchors"] == 0
    assert counts["removed_by_source"] == {"noise": 3, "stuck_fault": 1, "stuck_tolerant": 1}
    # the probe's group carries all sources; the product's stay its own one
    (group,) = probe["grouped"]["groups"]
    assert group["anchor"] is stay
    assert group["episode"]["sources"] == sorted({"noise", "stuck_fault", "stuck_tolerant", PINNED})
    assert any(e is stay for e in product["view"]) and stay["sources"] == [PINNED]
    # the same reading through the report, on the real upload
    report = lp.build_report(_write_cases(tmp_path, [_target()]), _raw(eps))
    assert report["rows"]["real"]["only_probe"] == 0 and report["rows"]["real"]["only_product"] == 0
    assert report["rows"]["real"]["product_removed"] == len(MEMBERS)


def test_a_shadow_stay_is_not_given_to_the_product_and_reads_shadow_anchor(tmp_path) -> None:
    rows = _family_rows()
    stay = _stay(mode="shadow")
    eps = [rows["noise_exact"], rows["noise_lead"], stay, rows["stuck_in"], rows["tolerant_in"], rows["noise_in"]]
    product = lp.product_view(eps)
    assert product["removed"] == [] and product["anchors"] == []
    assert len(product["shadow_stays"]) == 1 and product["shadow_stays"][0] is stay
    assert [id(e) for e in product["view"]] == [id(e) for e in eps]
    probe = lp.probe_view(eps, _types(), rg.day_window(DAY_HOURS))
    assert _ids(probe["removed"]) == {id(rows[k]) for k in MEMBERS}
    report = lp.build_report(_write_cases(tmp_path, [_target()]), _raw(eps))
    real = report["rows"]["real"]
    assert real["shadow_stays"] == 1 and real["stays"] == 0
    assert real["probe_used_anchors"] == 1 and real["probe_used_shadow_anchors"] == 1
    assert real["product_removed"] == 0 and real["probe_removed"] == len(MEMBERS)
    assert real["only_probe"] == len(MEMBERS) and real["only_product"] == 0   # rows_differ holds as well
    assert report["verdict"] == "shadow_anchor"
    # a stay with no mode at all is a shadow stay too
    none_mode = _stay(mode=None)
    assert lp.product_view([none_mode, rows["noise_in"]])["removed"] == []


def test_a_shadow_stay_with_no_row_under_it_is_no_condition(tmp_path) -> None:
    shadow = _stay(C0, C0 + _h(10), "rh_e", mode="shadow")
    far = _ep("rh_e", C0 - W - _h(5), C0 - W - _h(4), "noise", table=ANOMALY)     # more than a day before it
    eps = [*_target_scenario(), far, shadow]
    product = lp.product_view(eps)
    assert len(product["shadow_stays"]) == 1 and product["shadow_stays"][0] is shadow
    assert any(e is shadow for e in product["view"]) and any(e is far for e in product["view"])
    report = lp.build_report(_write_cases(tmp_path, [_target()]), _raw(eps))
    real = report["rows"]["real"]
    assert real["shadow_stays"] == 1 and real["probe_used_shadow_anchors"] == 0
    assert real["probe_used_anchors"] == 1 and real["product_anchors"] == 1
    assert real["only_probe"] == 0 and real["only_product"] == 0 and real["product_removed"] == 3
    assert report["verdict"] == "confirmed"


# ---------------------------------------------------------------------------
# cases
# ---------------------------------------------------------------------------


def test_a_case_that_counts_named_types_and_matched_only_a_member_reads_case_differs(tmp_path) -> None:
    eps = [*_target_scenario(), *_noise_only_scenario()]
    report = lp.build_report(_write_cases(tmp_path, [_target(), _noise_only_case()]), _raw(eps))
    r21 = _case_entry(report, "R21")["views"]
    assert (r21["rg2_day"]["result"], r21["rg2_day"]["matched"]) == ("pass", 1)
    assert r21["rg2_day"]["by_source"] == {"noise": 1, PINNED: 1}              # through the group's sources
    assert (r21["product"]["result"], r21["product"]["reason"], r21["product"]["matched"]) == ("fail", "count", 0)
    assert r21["today"]["result"] == "fail"                                   # so it is not lost
    assert report["rows"]["real"]["only_probe"] == 0 and report["rows"]["real"]["only_product"] == 0
    assert report["compare"]["product_vs_probe"] == {"differs": ["R21"]}
    assert report["compare"]["product_vs_today"]["lost"] == []
    assert report["verdict"] == "case_differs"


def test_the_target_passes_in_the_product_view_when_the_row_before_the_stay_is_a_member(tmp_path) -> None:
    eps = _target_scenario()
    report = lp.build_report(_write_cases(tmp_path, [_target()]), _raw(eps))
    views = report["r01"]["views"]
    assert report["r01"]["in_set"] is True
    assert (views["today"]["result"], views["today"]["reason"], views["today"]["matched"]) == ("fail", "count", 4)
    assert (views["product"]["result"], views["product"]["reason"], views["product"]["matched"]) == ("pass", None, 1)
    assert views["rg2_day"]["result"] == "pass"
    assert report["rows"]["real"]["removed_by_source"] == {"noise": 1, "stuck_fault": 1, "stuck_tolerant": 1}
    assert report["compare"]["product_vs_today"] == {"gained": ["R01"], "lost": []}
    assert report["compare"]["product_vs_probe"] == {"differs": []}
    assert report["scores"] == {"today": {"passed": 0, "cases": 1}, "rg2_day": {"passed": 1, "cases": 1},
                                "product": {"passed": 1, "cases": 1}}
    assert report["product"]["window_minutes"] == report["product"]["probe_day_minutes"] > 0
    assert report["verdict"] == "confirmed"


def test_a_case_that_passes_today_and_fails_in_the_product_view_is_lost(tmp_path) -> None:
    eps = [*_target_scenario(), *_stuck_scenario()]
    report = lp.build_report(_write_cases(tmp_path, [_target(), _stuck_case()]), _raw(eps))
    r22 = _case_entry(report, "R22")["views"]
    assert (r22["today"]["result"], r22["today"]["matched"]) == ("pass", 1)
    assert (r22["product"]["result"], r22["product"]["matched"]) == ("fail", 0)
    assert r22["rg2_day"]["result"] == "fail"
    assert report["compare"]["product_vs_today"]["lost"] == ["R22"]
    assert report["compare"]["product_vs_probe"]["differs"] == []
    assert report["verdict"] == "lost_case"


# ---------------------------------------------------------------------------
# the verdict
# ---------------------------------------------------------------------------


def test_each_verdict_word_is_reached_in_order(tmp_path) -> None:
    rows = _family_rows()
    shadow_eps = [rows["noise_lead"], _stay(mode="shadow"), rows["stuck_in"]]
    product_only = [_ep("rh_f", F0, F0 + _h(10), PINNED, table=ANOMALY),       # an anchor for the product only
                    _ep("rh_f", F0 + _h(2), F0 + _h(3), "noise", table=ANOMALY)]
    all_cases = [_target(), _noise_only_case(), _stuck_case()]
    inputs: list[tuple[str, list[dict[str, Any]], dict[str, Any]]] = [
        # the real upload is missing; the generated one still holds a shadow stay with rows
        ("not_run", [_target()], {**_raw(shadow_eps), run.REAL: None, run.GENERATED: _upload(shadow_eps)}),
        # the target is not in the set, with a shadow stay under rows
        ("not_comparable", [_stuck_case()], _raw(shadow_eps)),
        # the probe's day is not a positive number
        ("not_comparable", [_target()], _raw(_target_scenario(), day=0)),
        ("not_comparable", [_target()], _raw(_target_scenario(), day=None)),
        # the probe groups under a shadow stay: also rows differ
        ("shadow_anchor", [_target()], _raw([*_target_scenario(), *shadow_eps[:1]], shadow_eps)),
        # the product leaves out a row the probe keeps; R22 is lost as well
        ("rows_differ", all_cases, _raw([*_target_scenario(), *_stuck_scenario(), *product_only])),
        # R21 differs from the probe; R22 is lost as well
        ("case_differs", all_cases, _raw([*_target_scenario(), *_noise_only_scenario(), *_stuck_scenario()])),
        # R22 is lost; the target fails as well (no row on rh_a)
        ("lost_case", [_target(), _stuck_case()], _raw(_stuck_scenario())),
        ("r01_fails", [_target()], _raw([])),
        ("confirmed", [_target()], _raw(_target_scenario())),
    ]
    reached = []
    for i, (word, cases, raw) in enumerate(inputs):
        report = lp.build_report(_write_cases(tmp_path / str(i), cases), raw)
        assert report["verdict"] == word, (i, word, report["verdict"])
        reached.append(word)
    assert [w for w in lp.VERDICTS if w in reached] == list(dict.fromkeys(reached))
    assert set(reached) == set(lp.VERDICTS)
    # the pure function reads the same order
    base = {"ran": True, "target_in_set": True, "probe_day_minutes": 60, "window_minutes": 60,
            "rows": {k: {"probe_used_shadow_anchors": 0, "only_probe": 0, "only_product": 0} for k in lp.KINDS},
            "compare": {"product_vs_today": {"gained": [], "lost": []}, "product_vs_probe": {"differs": []}},
            "r01_product": "pass"}
    assert lp.verdict_of(**base) == "confirmed"
    everything = copy.deepcopy(base)
    everything["rows"][lp.REAL] = {"probe_used_shadow_anchors": 1, "only_probe": 1, "only_product": 1}
    everything["compare"] = {"product_vs_today": {"gained": [], "lost": ["X"]}, "product_vs_probe": {"differs": ["X"]}}
    everything["r01_product"] = "fail"
    assert lp.verdict_of(**everything) == "shadow_anchor"
    assert lp.verdict_of(**{**everything, "window_minutes": 61}) == "not_comparable"
    assert lp.verdict_of(**{**everything, "ran": False}) == "not_run"


def test_a_product_window_that_is_not_the_probe_day_reads_not_comparable(tmp_path, monkeypatch) -> None:
    eps = _target_scenario()
    cases_path = _write_cases(tmp_path, [_target()])
    assert lp.build_report(cases_path, _raw(eps))["verdict"] == "confirmed"
    own = g.lead_window()
    monkeypatch.setattr(g, "lead_window", lambda: own + _h(1))
    report = lp.build_report(cases_path, _raw(eps))
    assert report["product"]["window_minutes"] == report["product"]["probe_day_minutes"] + 60
    assert report["rows"]["real"]["only_probe"] == 0 and report["rows"]["real"]["only_product"] == 0
    assert report["verdict"] == "not_comparable"


def test_the_input_episodes_are_not_changed(tmp_path) -> None:
    rows = _family_rows()
    eps = [*rows.values(), _stay(), _stay(C0, C0 + _h(10), "rh_e", mode="shadow")]
    before = copy.deepcopy(eps)
    ids = [id(e) for e in eps]
    product = lp.product_view(eps)
    lp.probe_view(eps, _types(), rg.day_window(DAY_HOURS))
    assert product["removed"]
    assert eps == before and [id(e) for e in eps] == ids
    raw = _raw(eps)
    raw_before = copy.deepcopy(raw)
    lp.build_report(_write_cases(tmp_path, [_target()]), raw)
    assert raw == raw_before


# ---------------------------------------------------------------------------
# the report and the command
# ---------------------------------------------------------------------------


def _full() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    gen_eps = [_stay(D0, D0 + _h(10), "rh_g"), _ep("rh_g", D0 - _h(3), D0 - _h(2), "noise", table=ANOMALY)]
    gen_case = _case("G01", "generated", "noise", channels=["rh_g"], episodes="1+", start=D0 - _h(3),
                     end=D0 - _h(2), count_types=["noise"])
    raw = _raw([*_target_scenario(), *_noise_only_scenario()], gen_eps)
    raw["injection"] = {"G01": {"samples": 12, "clipped": 0, "weakened": False, "not_injected": False}}
    return [_target(), _noise_only_case(), gen_case], raw


def test_report_is_counts_only(tmp_path) -> None:
    cases, raw = _full()
    report = lp.build_report(_write_cases(tmp_path, cases), raw)
    rg.check_counts_only(report)
    assert set(report) == {"rule", "set_version", "cases_sha256", "commit", "product", "verdict", "target",
                           "views", "scores", "compare", "rows", "r01", "cases"}
    assert report["rule"] == "RG2" and report["views"] == ["today", "rg2_day", "product"]
    assert report["product"]["file"] == lp.PRODUCT_FILE
    assert report["product"]["sha256"] == hashlib.sha256((REPO_ROOT / lp.PRODUCT_FILE).read_bytes()).hexdigest()
    assert report["rows"]["generated"]["product_removed"] == 1
    assert [c["id"] for c in report["cases"]] == ["R01", "R21", "G01"]
    text = json.dumps(report)
    assert str(E.year) + "-" not in text
    for put_in in (
        lambda r: r["cases"][0].__setitem__("start", raw["real"]["episodes"][1]["start"]),
        lambda r: r["rows"]["real"].__setitem__("start", raw["real"]["episodes"][0]["end"]),
        lambda r: r["product"].__setitem__("window_minutes", float(r["product"]["window_minutes"])),
        lambda r: r["rows"]["real"].__setitem__("stays", 1.0),
    ):
        bad = copy.deepcopy(report)
        put_in(bad)
        with pytest.raises(ValueError):
            rg.check_counts_only(bad)


def test_without_the_tenant_file_the_command_is_blocked(monkeypatch, tmp_path, capsys) -> None:
    def no_upload(*args, **kwargs):
        raise AssertionError("no upload may start")

    monkeypatch.setattr(lp, "measure", no_upload)
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert lp.main(["--out-dir", str(out)]) == run.EXIT_BLOCKED == 3
    assert capsys.readouterr().out.startswith("blocked:")
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "absent.csv"))
    assert lp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    assert lp.main(["--out-dir", str(REPO_ROOT / "product_out")]) == 3           # inside the repository
    assert capsys.readouterr().out.startswith("blocked:")
    assert not (REPO_ROOT / "product_out").exists()
    monkeypatch.setenv(run.FORCE_OFF_ENV, "all")
    assert lp.main(["--out-dir", str(out)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")
    assert not out.exists()


def test_the_command_writes_the_report_and_keeps_the_raw_file_in_the_work_directory(monkeypatch, tmp_path,
                                                                                    capsys) -> None:
    cases, raw = _full()
    cases_path = _write_cases(tmp_path / "set", cases)
    stored = cases_path.read_bytes()
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,x\n", encoding="utf-8")
    calls: list[tuple[str, str]] = []

    def fake_measure(tenant_csv, cases_arg):
        calls.append((str(tenant_csv), str(cases_arg)))
        return copy.deepcopy(raw)

    monkeypatch.setattr(lp, "measure", fake_measure)
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out = tmp_path / "out"
    assert lp.main(["--out-dir", str(out), "--cases", str(cases_path)]) == 0
    assert calls == [(str(tenant), str(cases_path))]
    assert cases_path.read_bytes() == stored
    text = (out / lp.REPORT_FILE).read_text(encoding="utf-8")
    assert text.endswith("}\n") and text.startswith("{\n \"rule\": \"RG2\"")
    written = json.loads(text)
    rg.check_counts_only(written)
    assert written["verdict"] == "case_differs"
    raw_path = out / lp.WORK_DIR_NAME / "raw.json"
    assert raw_path.is_file()
    year = str(E.year) + "-"
    assert year in raw_path.read_text(encoding="utf-8") and year not in text
    assert sorted(p.name for p in out.iterdir()) == sorted([lp.REPORT_FILE, lp.WORK_DIR_NAME])
    printed = capsys.readouterr().out.splitlines()
    assert printed[0].startswith("limit group product: verdict=case_differs rule=RG2 target=R01 ")
    # R01 fails today (four rows) and passes in both grouped views; R21 passes in rg2_day only; G01 (its only row
    # is a member) passes today only
    for word in (" today=1/3 ", " rg2_day=2/3 ", " product=1/3 ", "product_vs_today_gained=R01",
                 "product_vs_today_lost=G01",
                 "product_vs_probe_differs=R21", f"product_sha256={written['product']['sha256']}"):
        assert word in printed[0], word
    assert sum(line.startswith("rows ") for line in printed) == 2
    assert sum(line.startswith("r01 ") for line in printed) == 3
    assert sum(line.startswith("case ") for line in printed) == len(cases)
    assert not any(year in line for line in printed)
