"""Tests for the one command of the control set (ADR-102 D9; task CS-7).

No tenant data. Every test but the last replaces the steps (today's arm, the
charts, leave-one-out) by fakes through monkeypatch; the "tenant file" of those
tests is a few bytes in tmp_path whose hash is passed as ``expected_sha256``.

The last test (``test_whole_command_on_a_synthetic_site``) is the one real run:
``product_frame`` (CS-5's synthetic site, weeks 0..6 and 25) as the tenant file,
a two-case cases file beside it, today's arm in a real child process (two
uploads), leave-one-out with ``--no-switch-arms`` (the switch arms are proven in
real children by CS-6's tests), and ``--no-charts`` when matplotlib is missing.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import types as pytypes
from pathlib import Path

import pytest

from tests.research.control_set import leave_one_out as lo
from tests.research.control_set import run, run_all, schema, score

REPO_ROOT = Path(__file__).resolve().parents[3]
TYPES_SOURCE = Path(__file__).resolve().with_name("types.json")
_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
PIP_MATPLOTLIB = f"{sys.executable} -m pip install matplotlib"
_REAL_LOO = lo.leave_one_out
_REAL_RUN_LOO = run_all.run_leave_one_out


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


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


def _write_cases(root: Path, cases, set_version: int = 5) -> Path:
    doc = {"set_version": set_version, "timezone": "UTC", "generated_seed": 0,
           "sources": {"INJ": "tests/research/injection/faults.py"}, "cases": cases}
    schema.validate_cases(doc, schema.load_types(TYPES_SOURCE))
    root.mkdir(parents=True, exist_ok=True)
    path = root / "cases.json"
    path.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    shutil.copyfile(TYPES_SOURCE, root / "types.json")
    return path


P1 = {"start": "2026-02-02T06:00:00+00:00", "end": "2026-02-02T12:00:00+00:00"}
P2 = {"start": "2026-02-04T06:00:00+00:00", "end": "2026-02-04T12:00:00+00:00"}
FAKE_CASES = [
    _case("R01", "real", "stuck_fault", channel="temperature", period=P1, episodes="1+", count_types=["stuck_fault"]),
    _case("R02", "real", "normal", channel="humidity", period=P2, episodes="0", count_types=["*"]),
]
EPISODE = {"channels": ["temperature"], "start": P1["start"], "end": P1["end"], "sources": ["stuck_fault"],
           "table": "anomaly_episodes", "mode": None, "ongoing": False}
FAKE_EPISODES = {"real": [EPISODE], "generated": []}


def _fake_today_score(cases_path: Path) -> dict:
    types = schema.load_types(TYPES_SOURCE)
    span = {"file_start": "2026-02-01T00:00:00+00:00", "file_end": "2026-02-10T00:00:00+00:00"}
    part = score.score_cases(FAKE_CASES, FAKE_EPISODES["real"], types, **span)
    gen = score.score_cases([], [], types, **span)
    return {"set_version": 5, "cases_sha256": schema.file_sha256(cases_path),
            **run._merge([c["id"] for c in FAKE_CASES], [part, gen])}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A tiny tenant file, its hash, a valid cases file and an out-dir, all in tmp_path; no API keys."""
    tenant = tmp_path / "tenant.csv"
    tenant.write_text("timestamp,temperature\n", encoding="utf-8")
    cases = _write_cases(tmp_path / "set", FAKE_CASES)
    monkeypatch.setenv(run_all.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run_all.FORCE_OFF_ENV, raising=False)
    return {"tenant": tenant, "sha": _sha(tenant), "cases": cases, "out": tmp_path / "out", "root": tmp_path}


class Steps:
    """Fakes for the three steps; each records its call in ``order``."""

    def __init__(self, monkeypatch, site, *, today_fails=False, loo_fails=False, preflight_ok=True):
        self.order: list[str] = []
        self.calls: dict[str, dict] = {}
        self.site = site
        self.today_fails = today_fails
        self.loo_fails = loo_fails
        monkeypatch.setattr(run_all, "run_today", self.today)
        monkeypatch.setattr(run_all, "draw_charts", self.charts)
        monkeypatch.setattr(run_all, "run_leave_one_out", self.loo)
        if preflight_ok:
            monkeypatch.setattr(run_all, "preflight", lambda *a, **k: [])

    def today(self, out_dir, *, cases_path=None):
        self.order.append("today")
        self.calls["today"] = {"out_dir": out_dir, "cases_path": cases_path}
        if self.today_fails:
            raise run_all.StepFailed("today's arm exited 2: boom")
        result = _fake_today_score(self.site["cases"])
        (out_dir / run_all.SCORE_FILE).write_text(json.dumps(result), encoding="utf-8")
        return result, json.loads(json.dumps(FAKE_EPISODES))

    def charts(self, cases, tenant_csv, charts_dir, *, episodes):
        self.order.append("charts")
        self.calls["charts"] = {"cases": [c["id"] for c in cases], "tenant": tenant_csv, "dir": charts_dir,
                                "episodes": episodes}
        charts_dir.mkdir(parents=True, exist_ok=True)
        out = []
        for c in cases:
            if c["kind"] == "real":
                p = charts_dir / f"{c['id']}.png"
                p.write_bytes(b"\x89PNG fake")
                out.append(p)
        return out

    def loo(self, tenant_csv, today, episodes, *, cases_path, work_dir, switch_arms):
        self.order.append("leave_one_out")
        self.calls["leave_one_out"] = {"today": today, "episodes": episodes, "work_dir": work_dir,
                                       "switch_arms": switch_arms, "cases_path": cases_path}
        work_dir.mkdir(parents=True, exist_ok=True)
        (work_dir / "switch_x.json").write_text("{}", encoding="utf-8")
        if self.loo_fails:
            raise RuntimeError("child broke")
        report = lo.leave_one_out(None, today, episodes, cases_path=cases_path, work_dir=work_dir,
                                  switch_arms=False)
        for arm in report["arms"]:
            if arm["left_out"] == "stuck_fault":
                arm["switch"] = {"status": "ok", "remaining": 0, "passed": 1, "cases": 2, "gained": [],
                                 "lost": ["R01"], "seconds": 42}
        return report


def _main(site, *extra, capsys):
    code = run_all.main(["--out-dir", str(site["out"]), *extra], expected_sha256=site["sha"],
                        cases_path=site["cases"])
    return code, capsys.readouterr().out.splitlines()


def _modules(monkeypatch, **mods):
    """Make ``import <name>`` give a stand-in (a version string) or fail (``None``)."""
    for name, version in mods.items():
        monkeypatch.setitem(sys.modules, name,
                            None if version is None else pytypes.SimpleNamespace(__version__=version))


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------


def test_preflight_reports_every_problem_at_once(site, monkeypatch):
    other = site["root"] / "other.csv"
    other.write_text("timestamp,humidity\n", encoding="utf-8")
    env = {run_all.TENANT_ENV: str(other), run_all.FORCE_OFF_ENV: "1"}
    _modules(monkeypatch, sqlalchemy="2.0.23", aiosqlite="0.22.1", pandas=None, matplotlib=None)
    problems = run_all.preflight(env, REPO_ROOT / "inside-out", expected_sha256=site["sha"], repo_root=REPO_ROOT)

    assert len(problems) == 7, problems
    keys = ["sha256", "inside the repository", run_all.FORCE_OFF_ENV, "sqlalchemy 2.0.23", "aiosqlite 0.22.1",
            "pandas", "matplotlib"]
    for line, key in zip(problems, keys):
        assert key in line, (key, line)
    assert all("\n" not in line and line.strip() for line in problems)

    # The first check in the order: an unset tenant variable, beside the others.
    problems = run_all.preflight({run_all.FORCE_OFF_ENV: "1"}, site["out"], expected_sha256=site["sha"],
                                 repo_root=REPO_ROOT)
    assert problems[0] == f"{run_all.TENANT_ENV} is unset or names no file"
    assert any(run_all.FORCE_OFF_ENV in p for p in problems[1:])


def test_preflight_names_the_pip_command_when_matplotlib_is_missing(site, monkeypatch):
    monkeypatch.setitem(sys.modules, "matplotlib", None)   # the import fails
    env = {run_all.TENANT_ENV: str(site["tenant"])}
    problems = run_all.preflight(env, site["out"], expected_sha256=site["sha"], repo_root=REPO_ROOT)
    mpl = [p for p in problems if "matplotlib" in p]
    assert len(mpl) == 1, problems
    assert mpl[0].endswith(PIP_MATPLOTLIB)
    # --no-charts does not need matplotlib
    assert not [p for p in run_all.preflight(env, site["out"], expected_sha256=site["sha"], repo_root=REPO_ROOT,
                                             charts=False) if "matplotlib" in p]


def test_preflight_rejects_versions_outside_the_requirements_bounds(site, monkeypatch):
    bounds = run_all.requirement_bounds(REPO_ROOT)
    # read from requirements.txt as it is (ADR-098)
    assert bounds == {"sqlalchemy": ">=2.0.44", "aiosqlite": "<0.22,>=0.19"}
    env = {run_all.TENANT_ENV: str(site["tenant"])}

    # the pair ADR-098 names as failing
    _modules(monkeypatch, sqlalchemy="2.0.23", aiosqlite="0.22.1", pandas="2.2.3", matplotlib="3.9.0")
    problems = run_all.preflight(env, site["out"], expected_sha256=site["sha"], repo_root=REPO_ROOT)
    assert problems == [
        "sqlalchemy 2.0.23 is outside the bound >=2.0.44 of requirements.txt",
        "aiosqlite 0.22.1 is outside the bound <0.22,>=0.19 of requirements.txt",
    ]

    # the pair ADR-098 names as passing
    _modules(monkeypatch, sqlalchemy="2.0.59", aiosqlite="0.21.0")
    assert run_all.preflight(env, site["out"], expected_sha256=site["sha"], repo_root=REPO_ROOT) == []

    # not importable: the line names the bound
    _modules(monkeypatch, aiosqlite=None)
    problems = run_all.preflight(env, site["out"], expected_sha256=site["sha"], repo_root=REPO_ROOT)
    assert problems == ["aiosqlite is not importable (bound <0.22,>=0.19 of requirements.txt)"]


def test_preflight_rejects_another_tenant_file_by_hash(site, monkeypatch):
    _modules(monkeypatch, sqlalchemy="2.0.59", aiosqlite="0.21.0", pandas="2.2.3", matplotlib="3.9.0")
    env = {run_all.TENANT_ENV: str(site["tenant"])}
    assert run_all.preflight(env, site["out"], expected_sha256=site["sha"], repo_root=REPO_ROOT) == []

    expected = "f" * 64
    problems = run_all.preflight(env, site["out"], expected_sha256=expected, repo_root=REPO_ROOT)
    assert len(problems) == 1, problems
    assert site["sha"][:12] in problems[0] and expected[:12] in problems[0]
    assert site["sha"] not in problems[0] and expected not in problems[0]
    # main reads the expected hash from real_data_check.json
    doc = json.loads(run_all.REAL_DATA_CHECK.read_text(encoding="utf-8"))
    assert run_all.expected_tenant_sha256() == doc["meta"]["tenant"]["sha256"]
    assert len(run_all.expected_tenant_sha256()) == 64


# ---------------------------------------------------------------------------
# main, with fake steps
# ---------------------------------------------------------------------------


def test_blocked_run_starts_no_upload_and_exits_three(site, monkeypatch, capsys):
    steps = Steps(monkeypatch, site, preflight_ok=False)
    launched: list = []
    monkeypatch.setattr(run_all, "_launch", lambda *a, **k: launched.append(a))
    from tests.research.control_set import episodes as ep_mod
    uploads: list = []
    monkeypatch.setattr(ep_mod, "run_upload", lambda *a, **k: uploads.append(a))
    monkeypatch.setattr(ep_mod, "run_upload_frame", lambda *a, **k: uploads.append(a))
    monkeypatch.delenv(run_all.TENANT_ENV)

    code, out = _main(site, capsys=capsys)
    assert code == 3
    assert out[0] == f"interpreter: {sys.executable}"
    assert out[1].startswith("versions: sqlalchemy=") and "matplotlib=" in out[1]
    assert "blocked:" in out
    blocked = out[out.index("blocked:") + 1:]
    assert any(run_all.TENANT_ENV in line for line in blocked)
    assert steps.order == [] and launched == [] and uploads == []
    assert not site["out"].exists()


def test_steps_run_in_order_today_charts_leave_one_out(site, monkeypatch, capsys):
    steps = Steps(monkeypatch, site)
    code, out = _main(site, capsys=capsys)
    assert code == 0, out
    assert steps.order == ["today", "charts", "leave_one_out"]
    out_dir = site["out"].resolve()
    assert steps.calls["today"]["out_dir"] == out_dir
    assert steps.calls["charts"]["episodes"] == FAKE_EPISODES["real"]
    assert steps.calls["charts"]["dir"] == out_dir / "charts"
    assert steps.calls["leave_one_out"]["work_dir"] == out_dir / "work"
    assert steps.calls["leave_one_out"]["switch_arms"] is True
    assert steps.calls["leave_one_out"]["today"]["total"] == {"passed": 2, "cases": 2}
    assert (out_dir / run_all.REPORT_FILE).is_file()
    # the summary is printed last and written to summary.txt
    summary = (out_dir / "summary.txt").read_text(encoding="utf-8").splitlines()
    assert out[-len(summary):] == summary
    assert summary[-1] == "exit 0"


def test_charts_are_drawn_without_bars_when_today_failed_and_exit_is_one(site, monkeypatch, capsys):
    steps = Steps(monkeypatch, site, today_fails=True)
    code, out = _main(site, capsys=capsys)
    assert code == 1
    assert steps.order == ["today", "charts"]          # leave-one-out needs today's score
    assert steps.calls["charts"]["episodes"] is None   # no episode bars
    assert steps.calls["charts"]["cases"] == ["R01", "R02"]
    assert "failed step today: today's arm exited 2: boom" in out
    assert any(line.startswith("charts: ") and "(2 PNG files" in line for line in out)
    assert out[-1] == "exit 1"


def test_no_switch_arms_and_no_charts_options_skip_their_steps(site, monkeypatch, capsys):
    steps = Steps(monkeypatch, site)
    code, out = _main(site, "--no-switch-arms", "--no-charts", capsys=capsys)
    assert code == 0, out
    assert steps.order == ["today", "leave_one_out"]
    assert steps.calls["leave_one_out"]["switch_arms"] is False
    assert any(line.startswith("time step charts:") and "--no-charts" in line for line in out)
    assert not (site["out"] / "charts").exists()


def test_child_environment_has_no_api_keys(site, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("VOYAGE_API_KEY", "vk-test")
    seen: dict = {}
    out_dir = site["out"]
    out_dir.mkdir()

    def fake_launch(cmd, *, env):
        seen["cmd"], seen["env"] = list(cmd), dict(env)
        (out_dir / run_all.SCORE_FILE).write_text(json.dumps({"total": {"passed": 0, "cases": 0}}), encoding="utf-8")
        (out_dir / run_all.EPISODES_FILE).write_text(json.dumps(FAKE_EPISODES), encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(run_all, "_launch", fake_launch)
    result, episodes = run_all.run_today(out_dir, cases_path=site["cases"])
    assert seen["cmd"][:5] == [sys.executable, "-m", "tests.research.control_set.run", "--out-dir", str(out_dir)]
    assert "ANTHROPIC_API_KEY" not in seen["env"] and "VOYAGE_API_KEY" not in seen["env"]
    assert seen["env"][run_all.TENANT_ENV] == str(site["tenant"])
    assert episodes == FAKE_EPISODES and result["total"] == {"passed": 0, "cases": 0}


def test_work_directory_is_removed_also_on_error(site, monkeypatch, capsys):
    # today and charts are fakes; run_all's own leave-one-out step runs, and leave_one_out
    # itself writes into the work directory and then fails
    steps = Steps(monkeypatch, site)
    monkeypatch.setattr(run_all, "run_leave_one_out", _REAL_RUN_LOO)
    seen: list[Path] = []

    def writes_then(fails: bool):
        def fake(tenant, today, episodes, *, cases_path, work_dir, switch_arms):
            Path(work_dir).mkdir(parents=True, exist_ok=True)
            (Path(work_dir) / "switch_noise.json").write_text("{}", encoding="utf-8")
            seen.append(Path(work_dir))
            if fails:
                raise RuntimeError("child broke")
            return _REAL_LOO(tenant, today, episodes, cases_path=cases_path, work_dir=work_dir, switch_arms=False)
        return fake

    monkeypatch.setattr(lo, "leave_one_out", writes_then(fails=True))
    code, out = _main(site, capsys=capsys)
    assert seen == [site["out"].resolve() / "work"]
    assert code == 1
    assert any(line.startswith("failed step leave_one_out: RuntimeError") for line in out)
    assert not seen[0].exists()
    assert site["out"].is_dir()
    assert steps.order == ["today", "charts"]

    # and after a run that succeeds
    monkeypatch.setattr(lo, "leave_one_out", writes_then(fails=False))
    code, _ = _main(site, capsys=capsys)
    assert code == 0
    assert len(seen) == 2 and not seen[1].exists()


def test_summary_holds_ids_counts_names_paths_and_times_only(site, monkeypatch, capsys):
    Steps(monkeypatch, site)
    code, out = _main(site, capsys=capsys)
    assert code == 0
    out_dir = site["out"].resolve()
    summary = (out_dir / "summary.txt").read_text(encoding="utf-8")
    text = "\n".join(out)
    assert summary.strip() in text
    # ids, counts and names
    assert "control set v5: 2/2 passed" in summary
    assert re.search(r"^R01: pass .*stuck_fault=1", summary, re.M)
    assert re.search(r"^R02: pass ", summary, re.M)
    assert "leave-one-out: today 2/2 passed" in summary
    assert re.search(r"^stuck_fault: filter 1/2 \(-1\) .*\| switch 1/2 \(-1\) .*lost=R01", summary, re.M)
    # paths and the PNG count
    assert f"score: {out_dir / run_all.SCORE_FILE}" in summary
    assert f"leave-one-out: {out_dir / run_all.REPORT_FILE}" in summary
    assert f"charts: {out_dir / 'charts'} (2 PNG files written by this run)" in summary
    # times per step and per arm
    for step in ("today", "charts", "leave_one_out"):
        assert re.search(rf"^time step {step}: \d+\.\d s \(ran", summary, re.M), step
    assert re.search(r"^time arm today: \d+\.\d s$", summary, re.M)
    assert "time arm stuck_fault: 42 s (ok)" in summary
    assert run_all.LABELS_LINE in summary
    # nothing else: no timestamp of an episode, no reading value, in what is printed
    assert not _TS_RE.search(text), [ln for ln in out if _TS_RE.search(ln)]
    assert EPISODE["start"] not in text and "T06:00" not in text


def test_importing_run_all_imports_nothing_from_src():
    code = (
        "import json, sys, tests.research.control_set.run_all\n"
        "mods = sorted(sys.modules)\n"
        "print(json.dumps({'src': [m for m in mods if m == 'src' or m.startswith('src.')],\n"
        "  'late': [m for m in mods if m in ('tests.research.control_set.charts',\n"
        "           'tests.research.control_set.episodes') or m.startswith('tests.research.injection')],\n"
        "  'loaded': 'tests.research.control_set.run_all' in mods}))\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout.strip().splitlines()[-1])
    assert report["loaded"] is True
    assert report["src"] == []
    assert report["late"] == []


# ---------------------------------------------------------------------------
# the one real run
# ---------------------------------------------------------------------------


def _git_status() -> str:
    return subprocess.run(["git", "status", "--short", "--untracked-files=all"], cwd=REPO_ROOT,
                          capture_output=True, text=True, check=True).stdout


def test_whole_command_on_a_synthetic_site(tmp_path, monkeypatch, capsys):
    from tests.research.control_set.generated import event_for
    from tests.research.injection import corpus
    from tests.research.product.conftest import product_frame

    spec = {"family": "temperature_stuck", "variant": "default", "week": 25, "day": 3}
    ev = event_for(spec)
    stuck = {"start": ev.onset.isoformat(), "end": ev.end.isoformat()}
    cases = [
        _case("R01", "real", "stuck_fault", channel="temperature", period=stuck, episodes="0",
              count_types=["stuck_fault"]),
        _case("G01", "generated", "temperature_stuck", channel="temperature", period=stuck, episodes="1+",
              count_types=["stuck_fault"], gen=spec),
    ]
    cases_path = _write_cases(tmp_path / "set", cases, set_version=9)
    tenant = Path(corpus.write_raw_csv(product_frame(weeks=(0, 1, 2, 3, 4, 5, 6, 25)), tmp_path / "tenant.csv"))
    out_dir = tmp_path / "out"
    monkeypatch.setenv(run_all.TENANT_ENV, str(tenant))
    monkeypatch.delenv(run_all.FORCE_OFF_ENV, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-not-used")

    argv = ["--out-dir", str(out_dir), "--no-switch-arms"]
    has_mpl = run_all.module_version("matplotlib") is not None
    if not has_mpl:
        argv.append("--no-charts")

    before = _git_status()
    code = run_all.main(argv, expected_sha256=_sha(tenant), cases_path=cases_path)
    out = capsys.readouterr().out.splitlines()
    after = _git_status()

    assert code == 0, out
    assert before == after
    score_path, report_path = out_dir / run_all.SCORE_FILE, out_dir / run_all.REPORT_FILE
    assert score_path.is_file() and report_path.is_file()
    result = json.loads(score_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    score.assert_counts_only(result)
    lo.check_counts_only(report)
    assert result["set_version"] == 9
    assert [c["id"] for c in result["cases"]] == ["R01", "G01"]
    assert report["today"] == result["total"]
    assert report["arms"] and all(a["switch"] is None for a in report["arms"])
    assert not (out_dir / "work").exists()
    assert (out_dir / "summary.txt").is_file()
    assert out[-1] == "exit 0"
    if has_mpl:
        assert len(list((out_dir / "charts").glob("*.png"))) == 1
    assert not _TS_RE.search("\n".join(out))
