"""Tests for the rolling-z arms of the control set (ADR-101 sections 11.7 and 11.7.9; tasks T-ST-1, T-ST-7).

No tenant data. The child-process tests run on a fresh interpreter; the report
tests use hand-built arm results; one test runs the ``statistical_narrow`` arm
end to end in a real child on the synthetic tenant file of ``test_run`` (the
product frame), and asserts the shape of what it gives, never a score.
"""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import types as pytypes
from pathlib import Path

import pytest

from tests.research.control_set import leave_one_out, run, schema, score, switches
from tests.research.control_set import statistical_arms as sa
from tests.research.control_set.test_run import (  # noqa: F401  (files is a fixture)
    CASES,
    SET_VERSION,
    files,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
ALERT_PROBE = ("temperature", "humidity", "measured_pipe_1_temp")
PARAMS = {"usable": True, "min_hours_minutes": 360, "tolerance_factor_x100": 150, "dwell_values_count": 2,
          "min_samples": 55}


def _child(code: str, *args: str) -> dict:
    proc = subprocess.run([sys.executable, "-c", code, *args], cwd=REPO_ROOT, capture_output=True, text=True,
                          check=False)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ---------------------------------------------------------------------------
# import rule and the narrow patch (fresh child processes)
# ---------------------------------------------------------------------------


def test_importing_statistical_arms_imports_nothing_from_src():
    report = _child(
        "import json, sys, tests.research.control_set.statistical_arms as m\n"
        "print(json.dumps({'loaded': bool(m.main), "
        "'src': sorted(x for x in sys.modules if x == 'src' or x.startswith('src.'))}))\n"
    )
    assert report == {"loaded": True, "src": []}


# The child of the allow-list tests: optionally delete the attribute from src.config first, then
# apply_arm (as _arm_child does), then read what the product predicates say.
_ALLOW = (
    "import json, sys\n"
    "from tests.research.control_set import statistical_arms as sa\n"
    "arm, drop = sys.argv[1], sys.argv[2] == 'drop'\n"
    "if drop:\n"
    "    from src import config as c0\n"
    "    del c0.ROLLING_Z_ALERT_COLUMNS\n"
    "before = sorted(m for m in sys.modules if m.startswith('src.models'))\n"
    "status = sa.apply_arm(arm)\n"
    "loaded = sorted(m for m in sys.modules if m.startswith('src.models'))\n"
    "from src import config\n"
    "has = hasattr(config, 'ROLLING_Z_ALERT_COLUMNS')\n"
    "value = config.ROLLING_Z_ALERT_COLUMNS if has else 'absent'\n"
    "out = {'status': status, 'has': has, 'value': list(value) if isinstance(value, tuple) else value,\n"
    "       'is_tuple': isinstance(value, tuple), 'models_loaded_by_arm': [m for m in loaded if m not in before],\n"
    "       'legacy_batch': config.LEGACY_ROLLING_Z_ENABLED['batch']}\n"
    "if has:\n"
    "    from src.models.cold_run_detector import is_cold_run_stat_column, is_rolling_z_alert_column\n"
    "    out['alert'] = {c: is_rolling_z_alert_column(c) for c in sys.argv[3].split(',')}\n"
    "    out['pipe_scored'] = is_cold_run_stat_column('measured_pipe_1_temp')\n"
    "print(json.dumps(out))\n"
)


def _allow(arm: str, drop: bool = False) -> dict:
    return _child(_ALLOW, arm, "drop" if drop else "keep", ",".join(ALERT_PROBE))


def test_narrow_arm_sets_the_allow_list_to_the_two_air_columns():
    out = _allow(sa.ARM_NARROW)
    assert out["status"] == "ok"
    assert out["is_tuple"] is True and out["value"] == ["temperature", "humidity"]
    assert out["alert"] == {"temperature": True, "humidity": True, "measured_pipe_1_temp": False}
    # The scoring is not cut: the pipe column is still scored and the rolling-z switch is still on.
    assert out["pipe_scored"] is True
    assert out["legacy_batch"] is True
    # The arm itself loads no detector module (it sets the list before any other src module).
    assert out["models_loaded_by_arm"] == []


def test_off_arm_sets_an_empty_allow_list():
    out = _allow(sa.ARM_OFF)
    assert out["status"] == "ok"
    assert out["is_tuple"] is True and out["value"] == []
    assert out["alert"] == {c: False for c in ALERT_PROBE}
    assert out["pipe_scored"] is True
    assert out["legacy_batch"] is True
    assert out["models_loaded_by_arm"] == []


def test_today_arm_sets_nothing(monkeypatch):
    out = _allow(sa.ARM_TODAY)
    assert out["status"] == "ok"
    # Since T-ST-3 (ADR-101 section 11.7.9) the product default is the two air
    # columns: only temperature and humidity may alert, and the scoring is as today.
    assert out["is_tuple"] is True and out["value"] == ["temperature", "humidity"]
    assert out["alert"] == {c: c in ("temperature", "humidity") for c in ALERT_PROBE}
    assert out["pipe_scored"] is True and out["legacy_batch"] is True
    # In this process, on a stand-in config holding a value: arm today leaves it as it is.
    fake = pytypes.ModuleType(sa.CONFIG_MODULE)
    fake.ROLLING_Z_ALERT_COLUMNS = ("marker",)
    monkeypatch.setitem(sys.modules, sa.CONFIG_MODULE, fake)
    assert sa.apply_arm(sa.ARM_TODAY) == "ok"
    assert fake.ROLLING_Z_ALERT_COLUMNS == ("marker",)
    with pytest.raises(KeyError):
        sa.apply_arm("statistical")


def test_arms_are_unavailable_without_the_allow_list():
    for arm in (sa.ARM_OFF, sa.ARM_NARROW):
        out = _allow(arm, drop=True)
        assert out["status"] == "switch_unavailable", arm
        # Nothing was set: the attribute is still absent.
        assert out["has"] is False and out["value"] == "absent", arm
    # Control: with the attribute in place the same arms are applied.
    assert _allow(sa.ARM_NARROW)["status"] == "ok"


def test_apply_arm_sets_only_the_allow_list(monkeypatch):
    fake = pytypes.ModuleType(sa.CONFIG_MODULE)
    fake.ROLLING_Z_ALERT_COLUMNS, fake.OTHER = None, 1
    monkeypatch.setitem(sys.modules, sa.CONFIG_MODULE, fake)
    before = dict(vars(fake))
    assert sa.apply_arm(sa.ARM_NARROW) == "ok"
    changed = {k for k in set(before) | set(vars(fake)) if before.get(k) != vars(fake).get(k)}
    assert changed == {"ROLLING_Z_ALERT_COLUMNS"}
    assert fake.ROLLING_Z_ALERT_COLUMNS == ("temperature", "humidity")
    assert sa.apply_arm(sa.ARM_OFF) == "ok" and fake.ROLLING_Z_ALERT_COLUMNS == ()
    # The narrow arm is not a leave-one-out switch arm; the names stay.
    assert sa.ARM_NARROW not in switches.SWITCH_NAMES
    assert sa.ARMS == ("today", "statistical_off", "statistical_narrow")


# ---------------------------------------------------------------------------
# hand-built arm results
# ---------------------------------------------------------------------------


def _view(detector_id, channels, weeks, params=None):
    v = {"detector_id": detector_id, "channels": list(channels), "state": "alerting", "reason": None,
         "clean_weeks_used": len(weeks), "weeks": list(weeks)}
    if detector_id == "stuck_tolerant":
        v["params_view"] = dict(params or PARAMS)
    return v


def _result(passing: dict[str, bool], views: list[dict], case_weeks: dict[str, list[int]]) -> dict:
    cases = [{"id": cid, "result": "pass" if ok else "fail", "reason": None if ok else "count",
              "expected": "1+", "matched": int(ok), "matched_by_source": {}, "silent_matched": 0,
              "silent_by_source": {}} for cid, ok in passing.items()]
    return {
        "set_version": SET_VERSION, "cases_sha256": "0" * 64,
        "total": {"passed": sum(passing.values()), "cases": len(passing)},
        "confirmed": {"passed": 0, "cases": 0}, "by_type": [], "cases": cases, "unmapped_sources": [],
        "meta": {"uploads": {"real": {"calibration": views, "case_weeks": case_weeks, "seconds": 1.5},
                             "generated": {"calibration": [], "case_weeks": {}, "seconds": 1.5}}},
    }


def _ep(channels, *sources):
    return {"channels": list(channels), "start": "2026-01-05T00:00:00+00:00", "end": "2026-01-05T01:00:00+00:00",
            "sources": list(sources), "table": "anomaly_episodes", "mode": None, "ongoing": False}


def _raw(result, real=(), generated=(), status="ok"):
    return {"status": status, "result": result, "episodes": {"real": list(real), "generated": list(generated)},
            "exit_code": 0, "stderr_last": None, "seconds": 3}


HAND_CASES = [
    {"id": "R01", "kind": "real", "expected": {"channels": ["humidity"]}},
    {"id": "R02", "kind": "real", "expected": {"channels": ["temperature"]}},
    {"id": "R03", "kind": "real", "expected": {"channels": ["humidity"]}},
    {"id": "G01", "kind": "generated", "expected": {"channels": ["humidity"]}},
]
PASSING_TODAY = {"R01": True, "R02": True, "R03": False, "G01": True}
CASE_WEEKS = {"R01": [5], "R02": [9], "R03": [5]}


def _today():
    return _result(PASSING_TODAY, [_view("pair_air_canopy", ["temperature", "humidity"], [5]),
                                   _view("stuck_tolerant", ["humidity"], [1, 2, 3, 4]),
                                   _view("stuck_tolerant", ["temperature"], [6, 7, 8, 9])], CASE_WEEKS)


def _off():
    moved = {**PARAMS, "min_hours_minutes": 480, "dwell_values_count": 3}
    return _result({"R01": False, "R02": True, "R03": False, "G01": True},
                   [_view("pair_air_canopy", ["temperature", "humidity"], [9]),
                    _view("stuck_tolerant", ["humidity"], [2, 3, 4, 5], moved),
                    _view("stuck_tolerant", ["temperature"], [6, 7, 8, 9])], CASE_WEEKS)


def test_coupling_shows_a_case_week_entering_the_calibration():
    out = sa.coupling(HAND_CASES, {"today": _today(), "statistical_off": _off(), "statistical_narrow": None})
    # Only the real cases that pass today, in case order.
    assert [c["case"] for c in out] == ["R01", "R02"]
    r01, r02 = out
    assert r01["weeks"] == [5]
    # R01's week 5 is not learned from today and is learned from with rolling z off; the params moved.
    assert r01["arms"]["statistical_off"] == [{
        "channels": ["humidity"], "in_calibration_today": False, "in_calibration_arm": True,
        "weeks_changed": True, "params_changed": ["min_hours_minutes", "dwell_values_count"]}]
    # Arm today against itself: nothing moved. An arm without a result is null.
    assert r01["arms"]["today"] == [{
        "channels": ["humidity"], "in_calibration_today": False, "in_calibration_arm": False,
        "weeks_changed": False, "params_changed": []}]
    assert r01["arms"]["statistical_narrow"] is None
    # R02 (temperature): its week is learned from in both arms, nothing moved; the pair binding is not read.
    assert r02["arms"]["statistical_off"] == [{
        "channels": ["temperature"], "in_calibration_today": True, "in_calibration_arm": True,
        "weeks_changed": False, "params_changed": []}]


def test_coupling_counts_a_binding_missing_in_one_arm_as_moved():
    off = _off()
    off["meta"]["uploads"]["real"]["calibration"] = [v for v in off["meta"]["uploads"]["real"]["calibration"]
                                                     if v["channels"] != ["humidity"]]
    out = sa.coupling(HAND_CASES, {"today": _today(), "statistical_off": off})
    assert out[0]["arms"]["statistical_off"] == [{
        "channels": ["humidity"], "in_calibration_today": False, "in_calibration_arm": False,
        "weeks_changed": True, "params_changed": list(sa.PARAMS_VIEW_KEYS)}]
    assert sa.coupling(HAND_CASES, {"today": None}) == []


def test_status_names_an_incomplete_switch_and_a_rule_that_is_not_narrow():
    today = _today()
    on_air = [_ep(["temperature"], "statistical"), _ep(["humidity"], "statistical", "stuck_fault")]
    on_pipe = [_ep(["measured_pipe_1_temp"], "statistical")]
    # statistical_narrow: rows on temperature / humidity only are ok; one on a pipe channel is not_narrow,
    # also when it lies in the generated upload only.
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, real=on_air)) == "ok"
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, real=on_air + on_pipe)) == "not_narrow"
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, generated=on_pipe)) == "not_narrow"
    # statistical_off: any statistical row left is switch_incomplete; other sources are fine.
    assert sa.arm_status(sa.ARM_OFF, _raw(today, real=[_ep(["humidity"], "stuck_fault")])) == "ok"
    assert sa.arm_status(sa.ARM_OFF, _raw(today, generated=on_air[:1])) == "switch_incomplete"
    # today has no such rule; a child's own status passes through.
    assert sa.arm_status(sa.ARM_TODAY, _raw(today, real=on_pipe)) == "ok"
    assert sa.arm_status(sa.ARM_OFF, {"status": "switch_unavailable"}) == "switch_unavailable"
    assert sa.arm_status(sa.ARM_OFF, {"status": "error"}) == "error"

    entry = sa.arm_entry(sa.ARM_NARROW, _raw(_off(), real=on_air + on_pipe, generated=on_air[:1]), today)
    assert entry["status"] == "not_narrow"
    assert entry["statistical_episodes_by_channel"] == {
        "real": {"humidity": 1, "measured_pipe_1_temp": 1, "temperature": 1}, "generated": {"temperature": 1}}
    assert (entry["passed"], entry["cases"], entry["gained"], entry["lost"]) == (2, 4, [], ["R01"])
    assert entry["calibration"]["real"] == _off()["meta"]["uploads"]["real"]["calibration"]


def test_narrow_status_allows_the_pair_marker_channel():
    today = _today()
    air_and_marker = [_ep(["temperature"], "statistical"), _ep(["humidity"], "statistical"),
                      _ep(["psychrometric"], "statistical")]
    hd = [_ep(["measured_hd"], "statistical")]
    # The pair marker row is kept when both air columns alert (ADR-101 section 11.7.6): ok.
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, real=air_and_marker)) == "ok"
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, generated=air_and_marker[2:])) == "ok"
    # A statistical episode on the deficit column is not narrow, in either upload.
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, real=air_and_marker + hd)) == "not_narrow"
    assert sa.arm_status(sa.ARM_NARROW, _raw(today, real=air_and_marker, generated=hd)) == "not_narrow"


def test_off_status_is_incomplete_when_a_statistical_episode_remains():
    today = _today()
    assert sa.arm_status(sa.ARM_OFF, _raw(today, real=[_ep(["psychrometric"], "statistical")])) == "switch_incomplete"
    assert sa.arm_status(sa.ARM_OFF, _raw(today, generated=[_ep(["temperature"], "stuck_fault", "statistical")])) \
        == "switch_incomplete"
    # Control: no statistical episode (other sources only, or none at all) is ok.
    assert sa.arm_status(sa.ARM_OFF, _raw(today, real=[_ep(["humidity"], "stuck_fault")])) == "ok"
    assert sa.arm_status(sa.ARM_OFF, _raw(today)) == "ok"


def _gen_views():
    return [_view("pair_air_canopy", ["temperature", "humidity"], [3]),
            _view("stuck_tolerant", ["humidity"], [1, 2, 3, 4])]


def _with_views(real, generated):
    r = _today()
    r["meta"]["uploads"]["real"]["calibration"] = copy.deepcopy(real)
    r["meta"]["uploads"]["generated"]["calibration"] = copy.deepcopy(generated)
    return r


def test_calibration_equal_today_compares_whole_views():
    real = _today()["meta"]["uploads"]["real"]["calibration"]
    today = _with_views(real, _gen_views())
    same = _with_views(real, _gen_views())
    f = sa.calibration_equal_today

    out = f(sa.ARM_NARROW, same, today)
    assert out == {"real": True, "generated": True}
    assert list(out) == ["real", "generated"]

    def poked(kind, poke):
        r = copy.deepcopy(same)
        poke(r["meta"]["uploads"][kind]["calibration"])
        return r

    # One moved week.
    assert f(sa.ARM_OFF, poked("real", lambda v: v[1].__setitem__("weeks", [2, 3, 4, 5])), today) == {
        "real": False, "generated": True}
    # One changed params_view value, weeks equal.
    assert f(sa.ARM_NARROW, poked("generated", lambda v: v[1]["params_view"].__setitem__(
        "tolerance_factor_x100", 151)), today) == {"real": True, "generated": False}
    # One changed state, weeks equal.
    assert f(sa.ARM_NARROW, poked("real", lambda v: v[0].__setitem__("state", "learning")), today) == {
        "real": False, "generated": True}
    # Another key (reason) changed, weeks equal.
    assert f(sa.ARM_OFF, poked("generated", lambda v: v[0].__setitem__("reason", "too_few_weeks")), today) == {
        "real": True, "generated": False}
    # A missing binding, and an extra one.
    assert f(sa.ARM_OFF, poked("generated", lambda v: v.pop()), today) == {"real": True, "generated": False}
    assert f(sa.ARM_OFF, poked("real", lambda v: v.append(dict(v[0]))), today) == {"real": False, "generated": True}
    # No result in the arm or in today: null for both uploads.
    assert f(sa.ARM_OFF, None, today) == {"real": None, "generated": None}
    assert f(sa.ARM_NARROW, same, None) == {"real": None, "generated": None}
    # Arm today: true by definition with a result, null without.
    assert f(sa.ARM_TODAY, today, today) == {"real": True, "generated": True}
    assert f(sa.ARM_TODAY, None, None) == {"real": None, "generated": None}
    # arm_entry carries the field.
    moved = poked("real", lambda v: v[1].__setitem__("weeks", [2, 3, 4, 5]))
    assert sa.arm_entry(sa.ARM_OFF, _raw(moved), today)["calibration_equal_today"] == {
        "real": False, "generated": True}
    assert sa.arm_entry(sa.ARM_OFF, {"status": "error"}, today)["calibration_equal_today"] == {
        "real": None, "generated": None}


def test_differing_bindings_are_printed_without_values(tmp_path):
    today_views = [_view("pair_air_canopy", ["temperature", "humidity"], [5]),
                   _view("stuck_tolerant", ["humidity"], [1, 2, 3, 4])]
    arm_views = [{**today_views[0], "state": "learning"},
                 _view("stuck_tolerant", ["humidity"], [1, 2, 3, 4], {**PARAMS, "min_samples": 77}),
                 _view("stuck_tolerant", ["temperature"], [6])]
    assert sa.differing_bindings(arm_views, today_views) == [
        {"detector_id": "pair_air_canopy", "channels": ["temperature", "humidity"], "weeks_changed": False,
         "state_changed": True, "params_changed": []},
        {"detector_id": "stuck_tolerant", "channels": ["humidity"], "weeks_changed": False,
         "state_changed": False, "params_changed": ["min_samples"]},
        {"detector_id": "stuck_tolerant", "channels": ["temperature"], "weeks_changed": True,
         "state_changed": True, "params_changed": list(PARAMS)},
    ]
    assert sa.differing_bindings(today_views, copy.deepcopy(today_views)) == []

    today = _with_views([], today_views)
    narrow = _with_views([], arm_views)
    report = {"arms": {sa.ARM_TODAY: sa.arm_entry(sa.ARM_TODAY, _raw(today), today),
                       sa.ARM_OFF: sa.arm_entry(sa.ARM_OFF, {"status": "error"}, today),
                       sa.ARM_NARROW: sa.arm_entry(sa.ARM_NARROW, _raw(narrow), today)},
              "coupling": []}
    lines = sa.render_text(report)
    assert lines[0].endswith(" calibration_equal[real]=True calibration_equal[generated]=True")
    assert " calibration_equal[real]=None calibration_equal[generated]=None" in lines[1]
    assert lines[2].endswith(" calibration_equal[real]=True calibration_equal[generated]=False")
    assert lines[3:] == [
        ("differs statistical_narrow generated pair_air_canopy[temperature+humidity]: weeks_changed=False "
         "state_changed=True params_changed=-"),
        ("differs statistical_narrow generated stuck_tolerant[humidity]: weeks_changed=False state_changed=False "
         "params_changed=min_samples"),
        ("differs statistical_narrow generated stuck_tolerant[temperature]: weeks_changed=True state_changed=True "
         "params_changed=" + ",".join(PARAMS)),
    ]
    # Names and booleans only: no week, no params value and no state text.
    for ln in lines[3:]:
        for value in ("77", "55", "360", "learning", "alerting", "[6]", "1,2,3,4"):
            assert value not in ln, (value, ln)


def test_report_with_the_new_field_is_counts_only(tmp_path):
    report = sa.build_report(_cases_file(tmp_path), _fake_raws())
    sa.check_counts_only(report)
    assert {name: report["arms"][name]["calibration_equal_today"] for name in sa.ARMS} == {
        "today": {"real": True, "generated": True},
        "statistical_off": {"real": False, "generated": True},
        "statistical_narrow": {"real": None, "generated": None},
    }
    assert set(report) == {"set_version", "cases_sha256", "commit", "arms", "coupling"}
    for poke in (
        lambda r: r["arms"]["statistical_off"]["calibration"]["real"][0]["params_view"].__setitem__(
            "tolerance_factor_x100", 2.0),
        lambda r: r["arms"]["statistical_off"]["calibration"]["real"][0]["weeks"].append(26.5),
        lambda r: r["arms"]["today"]["calibration_equal_today"].__setitem__("real", 1.0),
    ):
        bad = copy.deepcopy(report)
        poke(bad)
        with pytest.raises(ValueError):
            sa.check_counts_only(bad)


def _cases_file(tmp_path: Path) -> Path:
    doc = {"set_version": SET_VERSION, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": CASES}
    types_source = Path(sa.__file__).with_name("types.json")
    schema.validate_cases(doc, schema.load_types(types_source))
    path = tmp_path / "cases.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    (tmp_path / "types.json").write_text(types_source.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _fake_raws() -> dict:
    ids = [c["id"] for c in CASES]
    weeks = {c["id"]: [26] for c in CASES if c["kind"] == "real"}
    views_today = [_view("stuck_tolerant", ["temperature"], [1, 2, 3, 4])]
    views_off = [_view("stuck_tolerant", ["temperature"], [2, 3, 4, 26], {**PARAMS, "tolerance_factor_x100": 200})]
    today = _result({cid: True for cid in ids}, views_today, weeks)
    off = _result({cid: cid != "R01" for cid in ids}, views_off, weeks)
    return {
        "today": _raw(today, real=[_ep(["measured_pipe_1_temp"], "statistical")]),
        "statistical_off": _raw(off),
        "statistical_narrow": {"status": "error", "result": None, "episodes": None, "exit_code": 1,
                               "stderr_last": "RuntimeError: boom at row #", "seconds": 2},
    }


def test_report_is_counts_only_and_rejects_a_float(tmp_path):
    cases_path = _cases_file(tmp_path)
    report = sa.build_report(cases_path, _fake_raws())
    sa.check_counts_only(report)
    assert set(report) == {"set_version", "cases_sha256", "commit", "arms", "coupling"}
    assert report["set_version"] == SET_VERSION and report["cases_sha256"] == schema.file_sha256(cases_path)
    assert list(report["arms"]) == list(sa.ARMS)
    assert report["arms"]["statistical_narrow"]["status"] == "error"
    assert report["arms"]["statistical_narrow"]["exit_code"] == 1
    assert report["arms"]["statistical_off"]["lost"] == ["R01"]
    assert report["arms"]["today"]["statistical_episodes_by_channel"]["real"] == {"measured_pipe_1_temp": 1}
    r01 = next(c for c in report["coupling"] if c["case"] == "R01")
    assert r01["arms"]["statistical_off"][0]["in_calibration_arm"] is True
    assert r01["arms"]["statistical_off"][0]["params_changed"] == ["tolerance_factor_x100"]
    # The upload seconds (floats of the child's meta) never reach the report.
    assert "seconds" not in json.dumps(report)

    for poke in (
        lambda r: r["arms"]["today"]["calibration"]["real"][0].__setitem__("clean_weeks_used", 0.5),
        lambda r: r["arms"]["today"]["calibration"]["real"][0]["params_view"].__setitem__("tolerance", 0.42),
        lambda r: r["arms"]["statistical_off"].__setitem__("passed", 3.0),
        lambda r: r["coupling"][0].__setitem__("start", "2026-01-05T00:00:00+00:00"),
    ):
        bad = copy.deepcopy(report)
        poke(bad)
        with pytest.raises(ValueError):
            sa.check_counts_only(bad)


def test_render_text_prints_one_line_per_arm_and_per_lost_case(tmp_path):
    report = sa.build_report(_cases_file(tmp_path), _fake_raws())
    lines = sa.render_text(report)
    assert [ln.split(":")[0] for ln in lines[:3]] == list(sa.ARMS)
    assert lines[0].endswith("statistical[real]=measured_pipe_1_temp:1 statistical[generated]=- "
                             "calibration_equal[real]=True calibration_equal[generated]=True")
    assert "exit=1: RuntimeError: boom at row #" in lines[2]
    assert lines[3:] == [
        ("differs statistical_off real stuck_tolerant[temperature]: weeks_changed=True state_changed=False "
         "params_changed=tolerance_factor_x100"),
        ("lost statistical_off R01: weeks=26 stuck_tolerant[temperature] in_calibration_today=False "
         "in_calibration_arm=True weeks_changed=True params_changed=tolerance_factor_x100")]


# ---------------------------------------------------------------------------
# the child and the command line
# ---------------------------------------------------------------------------


def test_arm_child_applies_the_arm_before_the_run_with_calibration(monkeypatch, tmp_path):
    order: list = []
    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "tenant.csv"))
    monkeypatch.setattr(sa, "apply_arm", lambda name: order.append(("arm", name)) or "ok")
    monkeypatch.setattr(run, "run_arm", lambda *a, **k: order.append(("run", a, k)) or {"total": {}})
    json_out = tmp_path / "arm_statistical_narrow.json"
    assert sa._arm_child(sa.ARM_NARROW, json_out, tmp_path / "cases.json") == 0
    assert order[0] == ("arm", "statistical_narrow")
    _, args, kwargs = order[1]
    assert args == (str(tmp_path / "tenant.csv"),)
    assert kwargs == {"cases_path": tmp_path / "cases.json", "calibration": True,
                      "episodes_out": tmp_path / "arm_statistical_narrow_episodes.json"}
    assert json.loads(json_out.read_text())["status"] == "ok"

    # An arm that is unavailable writes its status and runs nothing.
    order.clear()
    monkeypatch.setattr(sa, "apply_arm", lambda name: order.append(("arm", name)) or "switch_unavailable")
    sa._arm_child(sa.ARM_OFF, tmp_path / "arm_statistical_off.json", tmp_path / "cases.json")
    assert order == [("arm", "statistical_off")]
    assert json.loads((tmp_path / "arm_statistical_off.json").read_text()) == {
        "arm": "statistical_off", "status": "switch_unavailable"}


def test_run_child_drops_the_api_keys_and_reports_a_failed_child(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("VOYAGE_API_KEY", "vk-test")
    seen: list = []

    def fake_launch(cmd, *, env, timeout):
        seen.append((list(cmd), dict(env)))
        out = Path(cmd[cmd.index("--json-out") + 1])
        payload = {"arm": cmd[cmd.index("--arm-child") + 1], "status": "ok", "result": _today()}
        out.write_text(json.dumps(payload))
        sa.child_paths(payload["arm"], out.parent)[1].write_text(json.dumps({"real": [], "generated": []}))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(leave_one_out, "_launch", fake_launch)
    tenant = tmp_path / "tenant.csv"
    raw = sa.run_child(sa.ARM_OFF, tenant, cases_path=tmp_path / "cases.json", work_dir=tmp_path / "work")
    cmd, env = seen[0]
    assert cmd[1:5] == ["-m", sa.MODULE, "--arm-child", "statistical_off"]
    assert "ANTHROPIC_API_KEY" not in env and "VOYAGE_API_KEY" not in env
    assert env[run.TENANT_ENV] == str(tenant.resolve())
    assert raw["status"] == "ok" and raw["result"]["cases"] and raw["episodes"] == {"real": [], "generated": []}

    monkeypatch.setattr(leave_one_out, "_launch", lambda cmd, *, env, timeout: subprocess.CompletedProcess(
        cmd, 2, "", "Traceback\nValueError: 2026-01-05 reading 21.5 out of range\n"))
    failed = sa.run_child(sa.ARM_NARROW, tenant, cases_path=tmp_path / "cases.json", work_dir=tmp_path / "work")
    assert failed["status"] == "error" and failed["result"] is None and failed["exit_code"] == 2
    assert failed["stderr_last"] == "ValueError: #-#-# reading #.# out of range"

    with pytest.raises(ValueError, match="inside the repository"):
        sa.run_child(sa.ARM_TODAY, tenant, cases_path=tmp_path / "cases.json", work_dir=REPO_ROOT / "must_not")
    assert not (REPO_ROOT / "must_not").exists()


def test_main_is_blocked_before_any_arm(monkeypatch, tmp_path, capsys):
    called: list = []
    monkeypatch.setattr(sa, "run_child", lambda *a, **k: called.append(1))
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("x\n")
    out_dir = tmp_path / "out"

    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    assert sa.main(["--out-dir", str(out_dir)]) == 3
    assert capsys.readouterr().out.splitlines() == [run.BLOCKED_TENANT]

    monkeypatch.setenv(run.TENANT_ENV, str(tmp_path / "no_such.csv"))
    assert sa.main(["--out-dir", str(out_dir)]) == 3
    assert capsys.readouterr().out.startswith("blocked:")

    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    for root in run._repository_roots():
        assert sa.main(["--out-dir", str(root / "t_st_1_out_must_not_exist")]) == 3
        assert capsys.readouterr().out.startswith("blocked:")
        assert not (root / "t_st_1_out_must_not_exist").exists()

    monkeypatch.setenv(run.FORCE_OFF_ENV, "1")
    assert sa.main(["--out-dir", str(out_dir)]) == 3
    assert capsys.readouterr().out.startswith(f"blocked: {run.FORCE_OFF_ENV}")
    assert called == [] and not out_dir.exists()


def test_main_writes_the_report_and_exits_zero_with_lost_cases(monkeypatch, tmp_path, capsys):
    cases_path = _cases_file(tmp_path)
    raws = _fake_raws()
    calls: list = []

    def fake_child(name, tenant, *, cases_path, work_dir, timeout):
        calls.append((name, Path(work_dir)))
        return raws[name]

    monkeypatch.setattr(sa, "run_child", fake_child)
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("x\n")
    monkeypatch.setenv(run.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    out_dir = tmp_path / "out"
    assert sa.main(["--out-dir", str(out_dir), "--cases", str(cases_path)]) == 0
    assert [c[0] for c in calls] == list(sa.ARMS)
    assert all(c[1] == out_dir / sa.WORK_DIR_NAME for c in calls)
    written = json.loads((out_dir / sa.REPORT_FILE).read_text(encoding="utf-8"))
    assert written == sa.build_report(cases_path, raws) | {"commit": written["commit"]}
    lines = capsys.readouterr().out.splitlines()
    assert lines == sa.render_text(written) + [f"wrote {out_dir / sa.REPORT_FILE}"]
    assert any(ln.startswith("lost statistical_off R01:") for ln in lines)


def test_narrow_arm_end_to_end_in_a_real_child(files, tmp_path):  # noqa: F811  (files is the fixture)
    raw = sa.run_child(sa.ARM_NARROW, files["tenant"], cases_path=files["cases"], work_dir=tmp_path / "work")
    assert raw["status"] == "ok", raw.get("stderr_last")
    result = raw["result"]
    assert [c["id"] for c in result["cases"]] == [c["id"] for c in CASES]
    score.assert_counts_only(result)
    for kind in ("real", "generated"):
        up = result["meta"]["uploads"][kind]
        assert up["calibration"], f"the {kind} upload of the product frame binds site detectors"
        assert len(up["calibration"]) == up["site_detector_bindings"]
        assert set(up["case_weeks"]) == {c["id"] for c in CASES if c["kind"] == kind}
    entry = sa.arm_entry(sa.ARM_NARROW, raw, result)
    assert entry["status"] in ("ok", "not_narrow")
    channels = {c for k in entry["statistical_episodes_by_channel"].values() for c in k}
    assert (entry["status"] == "not_narrow") == bool(channels - sa.NARROW_CHANNELS)
    assert entry["gained"] == [] and entry["lost"] == []
    sa.check_counts_only({"arms": {sa.ARM_NARROW: entry}})
