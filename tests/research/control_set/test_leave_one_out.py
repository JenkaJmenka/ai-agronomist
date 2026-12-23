"""Tests for the control set's leave-one-out: a filter for every source, a switch in a child process (ADR-102 D6; CS-6).

No tenant data. Three kinds of input:

- a hand-made episode list (``WORLD``) and a valid cases file over it, for the
  filter, the report and the parent's handling of a child (the child itself is
  replaced by ``FakeChild``, which writes what a child would write);
- ``tests/fixtures/native_dec_stuck_fault.csv`` (fixture A: four humidity freezes
  the upload reports as ``stuck_fault``) for the stuck_fault switch, run in a real
  child process;
- ``product_frame`` (CS-5's synthetic tenant file, which binds site detectors) for
  the site_detectors switch, run in a real child process.

Which arms are proven by an episode or binding that disappears in a real child:
``stuck_fault`` (fixture A's stuck_fault episodes) and ``site_detectors`` (the
site bindings of product_frame; it writes no site rows even with the switch on).
Every arm, those two included, is proven by the value the code reads in the
child (``test_each_switch_is_in_effect_in_the_child``).

The world (real kind unless noted; all in February 2026):

- e1 temperature day 2 ``[stuck_fault]``              -> R01 (``1+`` stuck_fault on temperature) passes
- e2 humidity day 4 ``[statistical, stuck_fault]``    -> R02 (``1+`` statistical on humidity) passes
- e3 temperature day 6 ``[noise]``                    -> R03 (``0`` of any type on temperature) fails
- e4 humidity day 8 ``[stuck_tolerant]``, site table   (no case)
- e5 humidity day 8 ``[drift_watch]``, drift table     (no case)
- e6 light day 8 ``[change_point]``                    (no case; a source with no switch, not a site kind)
- g1 (generated) temperature day 3 ``[stuck_fault]``  -> G01 (``1+`` stuck_fault on temperature) passes
"""

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.research.control_set import leave_one_out as lo
from tests.research.control_set import run, schema, score, switches
from tests.research.injection import corpus
from tests.research.product.conftest import product_frame

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
FIXTURE_A = REPO_ROOT / "tests" / "fixtures" / "native_dec_stuck_fault.csv"
PRODUCT_WEEKS = (0, 1, 2, 3, 4, 5, 6, 25)
SWITCH_ENV_VARS = ("SITE_DETECTORS_ENABLED", "DRIFT_WATCH_SHADOW_ENABLED")
_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# ---------------------------------------------------------------------------
# the hand-made world
# ---------------------------------------------------------------------------


def _p(day: int, h0: int = 6, h1: int = 12) -> dict:
    return {"start": f"2026-02-{day:02d}T{h0:02d}:00:00+00:00", "end": f"2026-02-{day:02d}T{h1:02d}:00:00+00:00"}


def _ep(channel, day, sources, table="anomaly_episodes"):
    p = _p(day)
    return {"channels": [channel], "start": p["start"], "end": p["end"], "sources": list(sources),
            "table": table, "mode": None, "ongoing": False}


def _case(cid, kind, ctype, *, channel, period, episodes, count_types, gen=None):
    return {
        "id": cid, "kind": kind, "type": ctype, "title": "Hand made case",
        "channels": [channel], "period": dict(period),
        "expected": {"episodes": episodes, "channels": [channel], "silent_channels": [],
                     "count_types": list(count_types), "period": dict(period),
                     "tolerance_start_hours": 1, "tolerance_end_hours": 1},
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None,
        "source_ref": "INJ", "note": "",
        "chart_panels": None if kind == "generated" else [[channel]],
        "generated": gen,
    }


E1 = _ep("temperature", 2, ["stuck_fault"])
E2 = _ep("humidity", 4, ["statistical", "stuck_fault"])
E3 = _ep("temperature", 6, ["noise"])
E4 = _ep("humidity", 8, ["stuck_tolerant"], table="site_detector_episodes")
E5 = _ep("humidity", 8, ["drift_watch"], table="drift_watch_episodes")
E6 = _ep("light", 8, ["change_point"])
G1 = _ep("temperature", 3, ["stuck_fault"])
WORLD = {"real": [E1, E2, E3, E4, E5, E6], "generated": [G1]}
SPANS = {"real": ("2026-02-01T00:00:00+00:00", "2026-02-10T00:00:00+00:00"),
         "generated": ("2026-02-01T00:00:00+00:00", "2026-02-10T00:00:00+00:00")}

CASES = [
    _case("R01", "real", "stuck_fault", channel="temperature", period=_p(2), episodes="1+",
          count_types=["stuck_fault"]),
    _case("R02", "real", "statistical", channel="humidity", period=_p(4), episodes="1+",
          count_types=["statistical"]),
    _case("R03", "real", "normal", channel="temperature", period=_p(6), episodes="0", count_types=["*"]),
    _case("G01", "generated", "temperature_stuck", channel="temperature", period=_p(3), episodes="1+",
          count_types=["stuck_fault"],
          gen={"family": "temperature_stuck", "variant": "default", "week": 5, "day": 3}),
]
CASE_IDS = [c["id"] for c in CASES]


def _types() -> dict:
    return schema.load_types(TYPES_SOURCE)


def _today(episodes=WORLD, cases=CASES, cases_sha=None) -> dict:
    """Today's score of the world, built with CS-1's score_cases and CS-5's merge (not with leave_one_out)."""
    types = _types()
    parts = [score.score_cases([c for c in cases if c["kind"] == k], episodes[k], types,
                               file_start=SPANS[k][0], file_end=SPANS[k][1]) for k in ("real", "generated")]
    out = {"set_version": 1, "cases_sha256": cases_sha, **run._merge([c["id"] for c in cases], parts)}
    return out


def _write_cases(root: Path, cases, set_version=1) -> Path:
    doc = {"set_version": set_version, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, _types())
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    (root / "types.json").write_text(TYPES_SOURCE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def _result(today: dict, failing: set[str] = frozenset()) -> dict:
    """A child's arm result: today's, with the named cases failing."""
    out = copy.deepcopy(today)
    for c in out["cases"]:
        if c["id"] in failing:
            c["result"], c["reason"] = "fail", "count"
    out["total"] = {"passed": sum(1 for c in out["cases"] if c["result"] == "pass"), "cases": len(out["cases"])}
    return out


class FakeChild:
    """Stands in for ``lo._launch``: writes what a child would write, records each start.

    ``specs[name]`` is ``'error'``, ``'unavailable'`` or ``(failing case ids, episodes file)``.
    """

    def __init__(self, monkeypatch, today, specs=None):
        self.today = today
        self.specs = dict(specs or {})
        self.calls: list[dict] = []
        monkeypatch.setattr(lo, "_launch", self)

    def __call__(self, cmd, *, env, timeout):
        name = cmd[cmd.index("--arm-child") + 1]
        json_out = Path(cmd[cmd.index("--json-out") + 1])
        self.calls.append({"name": name, "cmd": list(cmd), "env": dict(env), "timeout": timeout})
        spec = self.specs.get(name, (set(), {"real": [], "generated": []}))
        if spec == "error":
            return subprocess.CompletedProcess(
                cmd, 1, "", "Traceback (most recent call last):\nValueError: reading 23.5 at 2026-02-02 06:00\n")
        if spec == "unavailable":
            json_out.write_text(json.dumps({"arm": name, "status": "switch_unavailable"}), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        failing, episodes = spec
        _, episodes_out = lo.child_paths(name, json_out.parent)
        episodes_out.write_text(json.dumps(episodes), encoding="utf-8")
        json_out.write_text(json.dumps({"arm": name, "status": "ok", "result": _result(self.today, failing)}),
                            encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")


@pytest.fixture
def world(tmp_path):
    cases_path = _write_cases(tmp_path / "set", CASES)
    today = _today(cases_sha=schema.file_sha256(cases_path))
    return {"cases": cases_path, "today": today, "work": tmp_path / "work", "tenant": tmp_path / "tenant.csv"}


def _child_env_without_switches() -> dict:
    env = {k: v for k, v in os.environ.items() if k not in SWITCH_ENV_VARS + lo.DROPPED_ENV}
    return env


# ---------------------------------------------------------------------------
# the filter
# ---------------------------------------------------------------------------


def test_filter_drops_only_episodes_whose_sources_are_all_left_out():
    episodes = WORLD["real"]
    kept = lo.filter_episodes(episodes, source="stuck_fault")
    # e1 (stuck_fault alone) goes; e2 (statistical + stuck_fault) stays; the rest is untouched.
    assert kept == [E2, E3, E4, E5, E6]
    assert E1 not in kept and E2 in kept
    assert lo.filter_episodes(episodes, source="statistical") == episodes        # statistical only in e2, with a second source
    assert lo.filter_episodes(episodes, source="noise") == [E1, E2, E4, E5, E6]
    assert lo.filter_episodes(episodes, source="no_such_source") == episodes
    assert lo.filter_episodes(episodes) == episodes
    assert lo.sources_seen(episodes + WORLD["generated"]) == [
        "change_point", "drift_watch", "noise", "statistical", "stuck_fault", "stuck_tolerant"]


def test_filter_by_table_drops_the_site_rows():
    anomaly_twin = _ep("humidity", 8, ["stuck_tolerant"])           # same source, anomaly table: not a site row
    site_two = _ep("temperature", 9, ["pair_air_canopy"], table="site_detector_episodes")
    episodes = WORLD["real"] + [anomaly_twin, site_two]
    kept = lo.filter_episodes(episodes, table="site_detector_episodes")
    assert kept == [E1, E2, E3, E5, E6, anomaly_twin]
    assert not any(e["table"] == "site_detector_episodes" for e in kept)
    assert lo.remaining(episodes, "site_detectors") == 2
    assert lo.remaining(kept, "site_detectors") == 0
    assert lo.filter_episodes(episodes, table="drift_watch_episodes") == [e for e in episodes if e is not E5]


def test_compare_names_gained_and_lost_cases():
    def res(results):
        cases = [{"id": cid, "result": r} for cid, r in results.items()]
        return {"total": {"passed": sum(r == "pass" for r in results.values()), "cases": len(results)},
                "cases": cases}

    today = res({"R01": "pass", "R02": "fail", "R03": "pass", "G01": "error", "G02": "pass"})
    other = res({"R01": "fail", "R02": "pass", "R03": "pass", "G01": "pass", "G02": "error"})
    out = lo.compare(today, other)
    assert out == {"passed": 3, "cases": 5, "gained": ["R02", "G01"], "lost": ["R01", "G02"]}
    assert lo.compare(today, today) == {"passed": 3, "cases": 5, "gained": [], "lost": []}


def test_every_source_seen_gets_a_filter_entry_and_switch_arms_come_first():
    today = _today()
    entries = lo.filter_arms(CASES, _types(), WORLD, today, SPANS)
    names = [e["left_out"] for e in entries]
    assert names == ["site_detectors", "drift_watch", "statistical", "stuck_fault", "noise",
                     "change_point", "stuck_tolerant"]
    assert names[:5] == list(switches.SWITCH_NAMES)
    assert len(names) == len(set(names))
    # every source seen has an entry (drift_watch through its arm)
    assert set(lo.sources_seen(WORLD["real"] + WORLD["generated"])) <= set(names)
    by = {e["left_out"]: e["filter"] for e in entries}
    assert today["total"] == {"passed": 3, "cases": 4}
    assert by["stuck_fault"] == {"passed": 1, "cases": 4, "gained": [], "lost": ["R01", "G01"]}
    assert by["noise"] == {"passed": 4, "cases": 4, "gained": ["R03"], "lost": []}
    assert by["statistical"] == {"passed": 3, "cases": 4, "gained": [], "lost": []}   # e2 keeps stuck_fault
    # the spans derived from the judged cases give the same figures as the file spans
    assert lo.filter_arms(CASES, _types(), WORLD, today) == entries


def test_filter_score_of_a_source_without_episodes_equals_today():
    without_noise = {"real": [E1, E2, E4, E5, E6], "generated": [G1]}
    today = _today(without_noise)
    assert today["total"] == {"passed": 4, "cases": 4}
    by = {e["left_out"]: e["filter"] for e in lo.filter_arms(CASES, _types(), without_noise, today, SPANS)}
    assert by["noise"] == {"passed": 4, "cases": 4, "gained": [], "lost": []}
    assert by["site_detectors"] == {"passed": 4, "cases": 4, "gained": [], "lost": []}   # e4 matches no case
    # control: a source that has episodes in a case does move the figure
    assert by["stuck_fault"]["passed"] == 2 and by["stuck_fault"]["lost"] == ["R01", "G01"]


# ---------------------------------------------------------------------------
# the switch, in real child processes
# ---------------------------------------------------------------------------


def _uploads(child_json: Path) -> dict:
    return json.loads(child_json.read_text(encoding="utf-8"))["result"]["meta"]["uploads"]


def test_stuck_fault_switch_really_stops_the_detector(tmp_path):
    freeze = {"start": "2026-12-15T11:05:00+00:00", "end": "2026-12-15T23:00:00+00:00"}
    cases_path = _write_cases(tmp_path / "set", [
        _case("R01", "real", "humidity_stuck", channel="humidity", period=freeze, episodes="1+",
              count_types=["stuck_fault"]),
    ])

    plain = run.run_arm(FIXTURE_A, cases_path=cases_path)
    plain_up = plain["meta"]["uploads"]
    assert plain_up["real"]["episodes_by_source"].get("stuck_fault", 0) > 0
    assert plain_up["generated"]["episodes_by_source"].get("stuck_fault", 0) > 0
    assert plain["cases"][0]["result"] == "pass"

    work = tmp_path / "work"
    entry = lo.run_switch_arm("stuck_fault", FIXTURE_A, cases_path=cases_path, work_dir=work, today=plain)
    assert entry["status"] == "ok", entry
    assert entry["remaining"] == 0
    child = _uploads(lo.child_paths("stuck_fault", work)[0])
    for kind in ("real", "generated"):
        assert child[kind]["raw_rows"] == plain_up[kind]["raw_rows"] > 0          # the child did upload the file
        assert child[kind]["episodes_by_source"].get("stuck_fault", 0) == 0
        assert child[kind]["rows_by_table"]["anomaly_episodes"] > 0                # other rules still ran
    assert (entry["passed"], entry["cases"], entry["lost"], entry["gained"]) == (0, 1, ["R01"], [])


@pytest.fixture(scope="module")
def product_file(tmp_path_factory):
    root = tmp_path_factory.mktemp("cs6_product")
    return Path(corpus.write_raw_csv(product_frame(weeks=PRODUCT_WEEKS), root / "tenant.csv"))


def test_site_detectors_switch_leaves_the_site_table_empty(tmp_path, product_file):
    from tests.research.control_set import episodes as ep_mod

    cases_path = _write_cases(tmp_path / "set", [
        _case("R01", "real", "stuck_fault", channel="temperature",
              period={"start": "2026-06-28T06:00:00+00:00", "end": "2026-06-28T12:00:00+00:00"},
              episodes="0", count_types=["stuck_fault"]),
    ])
    control = ep_mod.run_upload(product_file)
    assert control["meta"]["site_detector_bindings"] > 0                     # the file binds site detectors

    work = tmp_path / "work"
    entry = lo.run_switch_arm("site_detectors", product_file, cases_path=cases_path, work_dir=work)
    assert entry["status"] == "ok", entry
    assert entry["remaining"] == 0
    child = _uploads(lo.child_paths("site_detectors", work)[0])
    for kind in ("real", "generated"):
        assert child[kind]["raw_rows"] == control["meta"]["raw_rows"]
        assert child[kind]["site_detector_bindings"] == 0
        assert child[kind]["rows_by_table"]["site_detector_episodes"] == 0
    assert (entry["passed"], entry["cases"]) == (1, 1)


_IN_EFFECT = """
import json, sys
from tests.research.control_set import switches
name = sys.argv[1]
status = switches.apply_switch(name) if name else None
import tests.research.control_set.episodes  # the upload modules (cold_run_upload, the profiles)
from src import config
from src.api.services.site_detection_settings import SiteDetectionSettings
from src.models.scoring.profiles import BATCH_PROFILE
print(json.dumps({
    "status": status,
    "site_detectors": SiteDetectionSettings.from_env().enabled,
    "drift_watch": config.DRIFT_WATCH_SHADOW_ENABLED,
    "statistical": BATCH_PROFILE.legacy_rolling_z_enabled,
    "stuck_fault": BATCH_PROFILE.legacy_duration_stuck_enabled,
    "noise": BATCH_PROFILE.legacy_noise_rule_enabled,
}))
"""


def test_each_switch_is_in_effect_in_the_child():
    env = _child_env_without_switches()

    def child(name: str) -> dict:
        proc = subprocess.run([sys.executable, "-c", _IN_EFFECT, name], cwd=REPO_ROOT, env=env,
                              capture_output=True, text=True, check=False)
        assert proc.returncode == 0, proc.stderr[-2000:]
        return json.loads(proc.stdout.strip().splitlines()[-1])

    control = child("")
    assert control == {"status": None, **{n: True for n in switches.SWITCH_NAMES}}
    for name in switches.SWITCH_NAMES:
        read = child(name)
        assert read["status"] == "ok"
        assert read[name] is False, (name, read)
        assert all(read[other] is True for other in switches.SWITCH_NAMES if other != name), (name, read)
    # the env arms are also handed to the upload, which otherwise forces SITE_DETECTORS_ENABLED on
    assert switches.extra_env("site_detectors") == {"SITE_DETECTORS_ENABLED": "false"}
    assert switches.extra_env("stuck_fault") is None


def test_config_switch_after_the_profiles_import_is_refused(monkeypatch):
    from src import config
    from src.models.scoring import profiles

    assert switches.PROFILES_MODULE in sys.modules
    monkeypatch.setitem(config.LEGACY_DURATION_STUCK_ENABLED, "batch", True)
    with pytest.raises(switches.SwitchTooLate, match="already imported"):
        switches.apply_switch("stuck_fault")
    assert config.LEGACY_DURATION_STUCK_ENABLED["batch"] is True
    assert profiles.BATCH_PROFILE.legacy_duration_stuck_enabled is True

    # drift watch is read once at the import of src.config: too late as well, and the env is left alone
    monkeypatch.delenv("DRIFT_WATCH_SHADOW_ENABLED", raising=False)
    with pytest.raises(switches.SwitchTooLate):
        switches.apply_switch("drift_watch")
    assert "DRIFT_WATCH_SHADOW_ENABLED" not in os.environ


def test_missing_config_dict_gives_switch_unavailable(monkeypatch, world):
    from src import config

    monkeypatch.delitem(sys.modules, switches.PROFILES_MODULE, raising=False)   # as in a fresh child
    monkeypatch.delattr(config, "LEGACY_NOISE_RULE_ENABLED")
    assert switches.apply_switch("noise") == "switch_unavailable"
    monkeypatch.setattr(config, "LEGACY_ROLLING_Z_ENABLED", {"stream": False, "api": False})   # no 'batch' key
    assert switches.apply_switch("statistical") == "switch_unavailable"
    # control: a dict with its 'batch' key is switched
    stand_in = {"batch": True, "stream": False}
    monkeypatch.setattr(config, "LEGACY_DURATION_STUCK_ENABLED", stand_in)
    assert switches.apply_switch("stuck_fault") == "ok"
    assert stand_in["batch"] is False

    # the parent reports a child's switch_unavailable as such, with no score
    FakeChild(monkeypatch, world["today"], {"noise": "unavailable"})
    entry = lo.run_switch_arm("noise", world["tenant"], cases_path=world["cases"], work_dir=world["work"],
                              today=world["today"])
    assert entry["status"] == "switch_unavailable"
    assert entry["passed"] is None and entry["remaining"] is None


def test_remaining_episodes_make_the_arm_switch_incomplete(monkeypatch, world):
    still = {"real": [E1, E2, E3], "generated": []}          # e1 and e2 still carry stuck_fault
    FakeChild(monkeypatch, world["today"], {"stuck_fault": ({"R01"}, still)})
    entry = lo.run_switch_arm("stuck_fault", world["tenant"], cases_path=world["cases"], work_dir=world["work"],
                              today=world["today"])
    assert entry["status"] == "switch_incomplete"
    assert entry["remaining"] == 2
    assert entry["lost"] == ["R01"]

    report = lo.leave_one_out(world["tenant"], world["today"], WORLD, cases_path=world["cases"],
                              work_dir=world["work"])
    line = next(ln for ln in lo.render_text(report) if ln.startswith("stuck_fault: "))
    assert "switch incomplete: 2 episodes still carry it" in line and "NOT the detector off" in line

    # control: the same child without the left-out source is ok
    FakeChild(monkeypatch, world["today"], {"stuck_fault": ({"R01"}, {"real": [E3], "generated": []})})
    ok = lo.run_switch_arm("stuck_fault", world["tenant"], cases_path=world["cases"], work_dir=world["work"],
                           today=world["today"])
    assert ok["status"] == "ok" and ok["remaining"] == 0


def test_child_error_is_reported_without_stopping_the_other_arms(monkeypatch, world):
    fake = FakeChild(monkeypatch, world["today"], {"statistical": "error", "noise": ({"R02"}, WORLD | {"real": []})})
    report = lo.leave_one_out(world["tenant"], world["today"], WORLD, cases_path=world["cases"],
                              work_dir=world["work"])
    assert [c["name"] for c in fake.calls] == list(switches.SWITCH_NAMES)
    sw = {a["left_out"]: a["switch"] for a in report["arms"]}
    err = sw["statistical"]
    assert err["status"] == "error"
    assert err["exit_code"] == 1
    assert err["stderr_last"].startswith("ValueError: reading")
    assert not re.search(r"\d", err["stderr_last"])                    # no reading value, no timestamp
    assert err["passed"] is None and err["cases"] is None and err["remaining"] is None
    for name in ("site_detectors", "drift_watch", "stuck_fault"):
        assert sw[name]["status"] == "ok" and sw[name]["passed"] == 3
    assert sw["noise"]["status"] == "ok" and sw["noise"]["lost"] == ["R02"]
    assert sw["stuck_tolerant"] is None and sw["change_point"] is None
    line = next(ln for ln in lo.render_text(report) if ln.startswith("statistical: "))
    assert "| switch error exit=1: ValueError: reading" in line


def test_child_environment_has_no_api_keys(monkeypatch, world):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-anthropic")
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-test-voyage")
    monkeypatch.setenv("CS6_MARKER", "kept")
    fake = FakeChild(monkeypatch, world["today"])
    lo.run_switch_arm("drift_watch", world["tenant"], cases_path=world["cases"], work_dir=world["work"])
    (call,) = fake.calls
    env = call["env"]
    assert "ANTHROPIC_API_KEY" not in env and "VOYAGE_API_KEY" not in env
    assert env["CS6_MARKER"] == "kept"
    assert env[run.TENANT_ENV] == str(world["tenant"].resolve())
    assert call["cmd"][:5] == [sys.executable, "-m", lo.MODULE, "--arm-child", "drift_watch"]
    assert Path(call["cmd"][call["cmd"].index("--json-out") + 1]).parent == world["work"].resolve()
    # the parent's own environment is untouched
    assert os.environ["ANTHROPIC_API_KEY"] == "sk-test-anthropic"


def test_report_is_counts_only_and_names_the_filter_limit(monkeypatch, world):
    FakeChild(monkeypatch, world["today"], {
        "site_detectors": "unavailable",
        "drift_watch": "error",
        "stuck_fault": ({"R01", "G01"}, {"real": [E3], "generated": []}),
        "noise": ({"R02"}, {"real": [E3], "generated": []}),            # noise remains: incomplete
    })
    report = lo.leave_one_out(world["tenant"], world["today"], WORLD, cases_path=world["cases"],
                              work_dir=world["work"])
    assert report["set_version"] == 1 and report["cases_sha256"] == schema.file_sha256(world["cases"])
    assert report["today"] == {"passed": 3, "cases": 4}

    # counts only: every score part passes score.assert_counts_only; no float, no timestamp anywhere
    lo.check_counts_only(report)
    parts = [report["today"]] + [{"passed": a["filter"]["passed"], "cases": a["filter"]["cases"]}
                                 for a in report["arms"]]
    parts += [{"passed": a["switch"]["passed"], "cases": a["switch"]["cases"]} for a in report["arms"] if a["switch"]]
    assert len(parts) == 1 + 7 + 5
    for part in parts:
        score.assert_counts_only({"total": part})
    text = json.dumps(report)
    assert not _TS_RE.search(text)
    assert not re.search(r"\d\.\d", text)
    # the check can fail
    with pytest.raises(ValueError):
        lo.check_counts_only({**report, "arms": [{**report["arms"][0], "filter": {
            **report["arms"][0]["filter"], "gained": ["2026-02-02T06:00:00"]}}]})
    with pytest.raises(ValueError):
        lo.check_counts_only({**report, "today": {"passed": 0.5, "cases": 4}})

    # the filter limit and the sources without a switch, with the reason
    assert report["limit"] == lo.LIMIT
    assert "not what the system would do without the detector" in report["limit"]
    assert report["no_switch_for"] == [
        {"source": "change_point", "reason": lo.REASON_NO_SWITCH},
        {"source": "stuck_tolerant", "reason": lo.REASON_SITE_KIND},
    ]
    assert "run_site_detectors without its detectors argument" in lo.REASON_SITE_KIND

    # the text: one line per arm, filter and switch named separately
    lines = lo.render_text(report)
    assert lines[0] == "control set v1 leave-one-out: today 3/4 passed"
    arm_lines = lines[1:1 + len(report["arms"])]
    assert [ln.split(":")[0] for ln in arm_lines] == [a["left_out"] for a in report["arms"]]
    for ln in arm_lines:
        assert ln.count(" filter ") == 1 and ln.count(" | switch ") == 1
        assert ln.index(" filter ") < ln.index(" | switch ")
    by = {ln.split(":")[0]: ln for ln in arm_lines}
    assert by["stuck_fault"] == ("stuck_fault: filter 1/4 (-2) gained=- lost=R01,G01 "
                                 "| switch 1/4 (-2) gained=- lost=R01,G01")
    assert by["noise"].startswith("noise: filter 4/4 (+1) gained=R03 lost=- | switch incomplete: 1 episodes")
    assert by["site_detectors"].endswith("| switch unavailable (the switch is gone from today's code)")
    assert "| switch error exit=1" in by["drift_watch"]
    assert by["statistical"].endswith("| switch 3/4 (+0) gained=- lost=-")
    assert by["stuck_tolerant"].endswith("| switch none (filter only)")
    assert by["change_point"].endswith("| switch none (filter only)")
    assert f"filter limit: {lo.LIMIT}" in lines
    assert f"no switch for stuck_tolerant: {lo.REASON_SITE_KIND}" in lines
    assert f"no switch for change_point: {lo.REASON_NO_SWITCH}" in lines
    assert not any(_TS_RE.search(ln) for ln in lines)


# ---------------------------------------------------------------------------
# beyond the 14 of the spec: the command line, the child's order and the error paths (coverage, no upload)
# ---------------------------------------------------------------------------


def test_arm_child_applies_the_switch_before_the_arm(monkeypatch, tmp_path):
    order: list = []
    monkeypatch.setattr(switches, "apply_switch", lambda name: order.append(("switch", name)) or "ok")

    def fake_arm(tenant, **kwargs):
        order.append(("arm", tenant, kwargs["extra_env"], Path(kwargs["episodes_out"]).name))
        return {"total": {"passed": 1, "cases": 1}, "cases": []}

    monkeypatch.setattr(run, "run_arm", fake_arm)
    monkeypatch.setenv(run.TENANT_ENV, "/data/tenant.csv")
    out = tmp_path / "switch_site_detectors.json"
    assert lo.main(["--arm-child", "site_detectors", "--json-out", str(out), "--cases", str(tmp_path / "c.json")]) == 0
    assert order == [("switch", "site_detectors"),
                     ("arm", "/data/tenant.csv", {"SITE_DETECTORS_ENABLED": "false"}, "switch_site_detectors_episodes.json")]
    assert json.loads(out.read_text())["result"]["total"] == {"passed": 1, "cases": 1}

    # an unavailable switch: no arm is run, the status is written
    order.clear()
    monkeypatch.setattr(switches, "apply_switch", lambda name: order.append(("switch", name)) or "switch_unavailable")
    out2 = tmp_path / "switch_noise.json"
    assert lo.main(["--arm-child", "noise", "--json-out", str(out2)]) == 0
    assert order == [("switch", "noise")]
    assert json.loads(out2.read_text()) == {"arm": "noise", "status": "switch_unavailable"}
    with pytest.raises(SystemExit):
        lo.main(["--arm-child", "noise"])                                   # no --json-out


def test_switch_arm_timeout_and_missing_result_are_errors(monkeypatch, world):
    def timeout(cmd, *, env, timeout):
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(lo, "_launch", timeout)
    entry = lo.run_switch_arm("noise", world["tenant"], cases_path=world["cases"], work_dir=world["work"], timeout=5)
    assert entry["status"] == "error" and entry["exit_code"] is None and "timeout" in entry["stderr_last"]

    monkeypatch.setattr(lo, "_launch", lambda cmd, *, env, timeout: subprocess.CompletedProcess(cmd, 0, "", ""))
    entry = lo.run_switch_arm("noise", world["tenant"], cases_path=world["cases"], work_dir=world["work"])
    assert entry["status"] == "error" and entry["stderr_last"] == "the child wrote no result file"

    # without today's score the entry carries the figures but no case ids
    FakeChild(monkeypatch, world["today"], {"noise": ({"R02"}, {"real": [], "generated": []})})
    entry = lo.run_switch_arm("noise", world["tenant"], cases_path=world["cases"], work_dir=world["work"])
    assert entry["status"] == "ok" and entry["passed"] == 2 and entry["gained"] is None

    with pytest.raises(KeyError):
        lo.run_switch_arm("lstm", world["tenant"], cases_path=world["cases"], work_dir=world["work"])
    with pytest.raises(ValueError, match="inside the repository"):
        lo.run_switch_arm("noise", world["tenant"], cases_path=world["cases"], work_dir=REPO_ROOT / "cs6_no")
    assert not (REPO_ROOT / "cs6_no").exists()


def test_leave_one_out_refuses_a_score_of_other_cases(world):
    with pytest.raises(ValueError, match="today's score was taken on cases"):
        lo.leave_one_out(None, {**world["today"], "cases_sha256": "0" * 64}, WORLD, cases_path=world["cases"],
                         work_dir=world["work"], switch_arms=False)
    with pytest.raises(ValueError, match="need the tenant file"):
        lo.leave_one_out(None, world["today"], WORLD, cases_path=world["cases"], work_dir=world["work"])
    report = lo.leave_one_out(None, world["today"], WORLD, cases_path=world["cases"], work_dir=world["work"],
                              switch_arms=False)
    assert all(a["switch"] is None for a in report["arms"])
    lines = lo.render_text(report)
    assert lines[1].endswith("| switch not run")
    assert lines[6].endswith("| switch none (filter only)")


def test_main_writes_the_report_and_prints_the_text(monkeypatch, world, tmp_path, capsys):
    score_path, episodes_path = tmp_path / "score.json", tmp_path / "episodes.json"
    score_path.write_text(json.dumps(world["today"]), encoding="utf-8")
    episodes_path.write_text(json.dumps(WORLD), encoding="utf-8")
    out_dir = tmp_path / "out"
    base = ["--score", str(score_path), "--episodes", str(episodes_path), "--cases", str(world["cases"])]

    # blocked: no tenant for the switch arms; an out-dir inside the repository; alerting forced off
    monkeypatch.delenv(run.TENANT_ENV, raising=False)
    monkeypatch.delenv(run.FORCE_OFF_ENV, raising=False)
    assert lo.main(base + ["--out-dir", str(out_dir)]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.strip() == run.BLOCKED_TENANT
    assert lo.main(base + ["--out-dir", str(REPO_ROOT / "cs6_no"), "--no-switch-arms"]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.startswith("blocked:") and not (REPO_ROOT / "cs6_no").exists()
    world["tenant"].write_text("x", encoding="utf-8")
    monkeypatch.setenv(run.TENANT_ENV, str(world["tenant"]))
    monkeypatch.setenv(run.FORCE_OFF_ENV, "1")
    assert lo.main(base + ["--out-dir", str(out_dir)]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.startswith(f"blocked: {run.FORCE_OFF_ENV}")
    monkeypatch.delenv(run.FORCE_OFF_ENV)
    assert not out_dir.exists()
    with pytest.raises(SystemExit):
        lo.main(["--out-dir", str(out_dir)])                               # no --score / --episodes

    # with the switch arms (children faked)
    fake = FakeChild(monkeypatch, world["today"])
    assert lo.main(base + ["--out-dir", str(out_dir)]) == 0
    printed = capsys.readouterr().out.splitlines()
    report = json.loads((out_dir / lo.REPORT_FILE).read_text(encoding="utf-8"))
    assert printed == lo.render_text(report) + [f"wrote {out_dir.resolve() / lo.REPORT_FILE}"]
    assert [c["name"] for c in fake.calls] == list(switches.SWITCH_NAMES)
    assert Path(fake.calls[0]["cmd"][fake.calls[0]["cmd"].index("--json-out") + 1]).parent == (
        out_dir.resolve() / lo.WORK_DIR_NAME)

    # a score of other cases is blocked
    score_path.write_text(json.dumps({**world["today"], "cases_sha256": "0" * 64}), encoding="utf-8")
    assert lo.main(base + ["--out-dir", str(out_dir), "--no-switch-arms"]) == run.EXIT_BLOCKED
    assert capsys.readouterr().out.startswith("blocked: today's score was taken on cases")
