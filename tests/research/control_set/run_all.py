"""The control set in one command: checks, today's score, charts, leave-one-out (ADR-102 D9).

The command (ADR-102 D9), from the repository root::

    PASS1_TENANT_CSV="$HOME/Projects/ai-agronomist-data/2026_1d_english_clean_fixed.csv" \\
      "$HOME/Projects/grovsen-sn-venv/bin/python" -m tests.research.control_set.run_all \\
      --out-dir "$HOME/grovsen-control-set"

Options: ``--no-switch-arms`` (leave-one-out shows the filter figures only and
starts no switch arm), ``--no-charts`` (draws no chart; matplotlib is then not
needed).

What it does, in this order:

1. prints the interpreter path and the versions of sqlalchemy, aiosqlite,
   pandas and matplotlib;
2. checks the preconditions and lists EVERY problem at once (see "blocked");
3. TODAY: today's score of the code as it is, in a child process
   (``python -m tests.research.control_set.run``), so that it runs the same
   way as the switch arms; the child gets no ``ANTHROPIC_API_KEY`` and no
   ``VOYAGE_API_KEY``, so no paid call is possible;
4. CHARTS: one PNG per real case, with today's episodes as bars under the
   panels; when step 3 failed the charts are still drawn, without bars;
5. LEAVE-ONE-OUT: each detector left out once (filter, and the five switch
   arms unless ``--no-switch-arms``); its scratch files go to
   ``<out-dir>/work``, which is removed at the end, also on an error;
6. SUMMARY, printed last and written to ``<out-dir>/summary.txt``.

What appears where (everything under ``--out-dir``, which must lie outside
the repository; nothing is written inside the repository):

- ``control_set_score.json``: today's score (case ids, counts, names);
- ``episodes_today.json``: today's episodes, with their times (stays outside
  the repository; the charts read it);
- ``charts/``: one PNG per real case, for Eugene to confirm or correct;
- ``control_set_leave_one_out.json``: the leave-one-out table;
- ``summary.txt``: the score, the table, the wall time per step and per arm,
  the paths and the number of PNG files.

The printed text holds case ids, counts, names, paths and times only. Every
case label is a proposal until Eugene confirms it.

Exit codes: 0 when every step ran, whatever the score (the score is a measure,
not a gate); 1 when a step failed after the checks (the summary names it);
3 when blocked.

Blocked: the command prints ``blocked:`` and one line per problem, and exits 3
before any upload and before creating anything. The checks: PASS1_TENANT_CSV
is set and names a file; that file's sha256 equals ``meta.tenant.sha256`` of
``tests/research/results/real_data_check.json``; ``--out-dir`` lies outside the
repository; ``SITE_DETECTOR_ALERTING_FORCE_OFF`` is unset; sqlalchemy and
aiosqlite are importable and inside the bounds of ``requirements.txt``
(ADR-098); pandas is importable; matplotlib is importable (unless
``--no-charts``; the line names the ``pip install`` command to run).

Import rule (CS-5): importing this module imports nothing under ``src``;
``charts`` (which imports ``src`` through the injection corpus) is imported
inside the function that draws.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import leave_one_out as lo
from tests.research.control_set import run, schema, score

MODULE = "tests.research.control_set.run_all"
RUN_MODULE = "tests.research.control_set.run"
REPO_ROOT = run.REPO_ROOT
REAL_DATA_CHECK = REPO_ROOT / "tests" / "research" / "results" / "real_data_check.json"
REQUIREMENTS_FILE = "requirements.txt"

TENANT_ENV = run.TENANT_ENV
FORCE_OFF_ENV = run.FORCE_OFF_ENV
DROPPED_ENV = lo.DROPPED_ENV
BOUNDED = ("sqlalchemy", "aiosqlite")
VERSIONED = ("sqlalchemy", "aiosqlite", "pandas", "matplotlib")

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_BLOCKED = run.EXIT_BLOCKED

SCORE_FILE = run.SCORE_FILE
EPISODES_FILE = run.EPISODES_FILE
REPORT_FILE = lo.REPORT_FILE
CHARTS_DIR = "charts"
WORK_DIR = "work"
SUMMARY_FILE = "summary.txt"

STEP_TODAY = "today"
STEP_CHARTS = "charts"
STEP_LOO = "leave_one_out"
STEPS = (STEP_TODAY, STEP_CHARTS, STEP_LOO)

LABELS_LINE = "labels: every case label is a proposal until Eugene confirms it"


class StepFailed(Exception):
    """A step after the checks failed; the message is one line of plain words."""


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _short(sha: str | None) -> str:
    return (sha or "")[:12]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _masked(text: str | None) -> str:
    """One line of an error, numbers masked: no reading value or timestamp of the file can leak."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return re.sub(r"\d+", "#", lines[-1])[:300] if lines else ""


def _repository_roots(repo_root: str | Path) -> list[Path]:
    """``repo_root`` and, for a git worktree, the main checkout it belongs to."""
    root = Path(repo_root).resolve()
    roots = [root]
    git = root / ".git"
    if git.is_file():
        text = git.read_text(encoding="utf-8").strip()
        if text.startswith("gitdir:"):
            gitdir = Path(text.split(":", 1)[1].strip())
            if not gitdir.is_absolute():
                gitdir = (root / gitdir).resolve()
            if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
                roots.append(gitdir.parent.parent.parent.resolve())
    return roots


def _inside(path: str | Path, repo_root: str | Path) -> Path | None:
    """The repository root ``path`` lies in, or ``None``."""
    resolved = Path(path).expanduser().resolve()
    for root in _repository_roots(repo_root):
        if resolved == root or resolved.is_relative_to(root):
            return root
    return None


def _module(name: str) -> Any | None:
    """The imported module, or ``None`` when it cannot be imported."""
    try:
        return importlib.import_module(name)
    except Exception:  # noqa: BLE001 - any import failure means "not importable"
        return None


def _version(mod: Any, name: str) -> str | None:
    found = getattr(mod, "__version__", None)
    if found:
        return str(found)
    try:
        from importlib import metadata

        return metadata.version(name)
    except Exception:  # noqa: BLE001
        return None


def module_version(name: str) -> str | None:
    """The version of an importable module, ``None`` when it cannot be imported."""
    mod = _module(name)
    if mod is None:
        return None
    return _version(mod, name) or "unknown"


def requirement_bounds(repo_root: str | Path) -> dict[str, str]:
    """``{name: specifier}`` of the bounded packages, as ``requirements.txt`` writes them."""
    from packaging.requirements import InvalidRequirement, Requirement

    out: dict[str, str] = {}
    path = Path(repo_root) / REQUIREMENTS_FILE
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or line.startswith("-"):
            continue
        try:
            req = Requirement(line)
        except InvalidRequirement:
            continue
        name = req.name.lower()
        if name in BOUNDED:
            out[name] = str(req.specifier)
    return out


def expected_tenant_sha256(path: Path = REAL_DATA_CHECK) -> str:
    """``meta.tenant.sha256`` of ``real_data_check.json``."""
    return json.loads(Path(path).read_text(encoding="utf-8"))["meta"]["tenant"]["sha256"]


# ---------------------------------------------------------------------------
# the checks
# ---------------------------------------------------------------------------


def preflight(
    env: Mapping[str, str],
    out_dir: str | Path,
    *,
    expected_sha256: str,
    repo_root: str | Path,
    charts: bool = True,
) -> list[str]:
    """Every problem that blocks the run, one line of plain words each, in the order of ADR-102 D9.

    Nothing is created and nothing is uploaded. ``charts=False`` (``--no-charts``)
    drops the matplotlib check.
    """
    from packaging.specifiers import SpecifierSet
    from packaging.version import InvalidVersion, Version

    problems: list[str] = []

    # 1-2. the tenant file, and that it is the expected one
    tenant = (env.get(TENANT_ENV) or "").strip()
    if not tenant or not Path(tenant).is_file():
        problems.append(f"{TENANT_ENV} is unset or names no file")
    else:
        found = _sha256(Path(tenant))
        if found != expected_sha256:
            problems.append(
                f"{TENANT_ENV} names another file: its sha256 {_short(found)} differs from the expected "
                f"{_short(expected_sha256)} (meta.tenant.sha256 of real_data_check.json)"
            )

    # 3. the out-dir outside the repository
    root = _inside(out_dir, repo_root)
    if root is not None:
        problems.append(f"--out-dir lies inside the repository ({root}): {Path(out_dir).expanduser().resolve()}")

    # 4. the alerting switch as merged
    if (env.get(FORCE_OFF_ENV) or "").strip():
        problems.append(f"{FORCE_OFF_ENV} is set; this run measures the alerting switch as merged, unset it")

    # 5. sqlalchemy and aiosqlite inside the bounds of requirements.txt (ADR-098)
    bounds = requirement_bounds(repo_root)
    for name in BOUNDED:
        bound = bounds.get(name)
        found = module_version(name)
        if bound is None:
            problems.append(f"{REQUIREMENTS_FILE} names no bound for {name}")
        elif found is None:
            problems.append(f"{name} is not importable (bound {bound} of {REQUIREMENTS_FILE})")
        else:
            try:
                ok = SpecifierSet(bound).contains(Version(found), prereleases=True)
            except InvalidVersion:
                ok = False
            if not ok:
                problems.append(f"{name} {found} is outside the bound {bound} of {REQUIREMENTS_FILE}")

    # 6. pandas
    if module_version("pandas") is None:
        problems.append(f"pandas is not importable; run {sys.executable} -m pip install -r {REQUIREMENTS_FILE}")

    # 7. matplotlib (not in any requirements file, ADR-102 D7)
    if charts and module_version("matplotlib") is None:
        problems.append(f"matplotlib is not importable; run {sys.executable} -m pip install matplotlib")
    return problems


# ---------------------------------------------------------------------------
# the steps (module functions, so that tests can replace them)
# ---------------------------------------------------------------------------


def child_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment of a child: this one without the API keys."""
    return {k: v for k, v in (os.environ if base is None else base).items() if k not in DROPPED_ENV}


def _launch(cmd: Sequence[str], *, env: Mapping[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), cwd=REPO_ROOT, env=dict(env), capture_output=True, text=True, check=False)


def run_today(out_dir: Path, *, cases_path: Path | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Today's arm in a child process; ``(score, episodes)`` read back from the out-dir."""
    score_path, episodes_path = out_dir / SCORE_FILE, out_dir / EPISODES_FILE
    for path in (score_path, episodes_path):
        path.unlink(missing_ok=True)       # never read a score left by an earlier run
    cmd = [sys.executable, "-m", RUN_MODULE, "--out-dir", str(out_dir)]
    if cases_path is not None:
        cmd += ["--cases", str(Path(cases_path).resolve())]
    proc = _launch(cmd, env=child_env())
    if proc.returncode != 0:
        why = _masked(proc.stderr) or _masked(proc.stdout) or "no output"
        raise StepFailed(f"today's arm exited {proc.returncode}: {why}")
    if not score_path.is_file() or not episodes_path.is_file():
        raise StepFailed("today's arm wrote no score or no episode file")
    return (json.loads(score_path.read_text(encoding="utf-8")),
            json.loads(episodes_path.read_text(encoding="utf-8")))


def draw_charts(
    cases: Sequence[Mapping[str, Any]], tenant_csv: str | Path, charts_dir: Path,
    *, episodes: Sequence[Mapping[str, Any]] | None,
) -> list[Path]:
    """One PNG per real case into ``charts_dir``; ``episodes=None`` draws no episode bars."""
    # Imported here: charts imports the injection corpus, which imports src.
    from tests.research.control_set import charts
    from tests.research.injection import corpus

    frame = corpus.read_raw_csv(Path(tenant_csv))
    return charts.render_cases(list(cases), frame, charts_dir, episodes=list(episodes) if episodes else None)


def run_leave_one_out(
    tenant_csv: str | Path, today: Mapping[str, Any], episodes: Mapping[str, Any],
    *, cases_path: Path, work_dir: Path, switch_arms: bool,
) -> dict[str, Any]:
    """The leave-one-out report (``main`` removes ``work_dir`` afterwards, also on an error)."""
    return lo.leave_one_out(tenant_csv, today, episodes, cases_path=cases_path, work_dir=work_dir,
                            switch_arms=switch_arms)


# ---------------------------------------------------------------------------
# the summary
# ---------------------------------------------------------------------------


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f} s"


def summary_lines(
    *,
    out_dir: Path,
    today: Mapping[str, Any] | None,
    report: Mapping[str, Any] | None,
    status: Mapping[str, str],
    failures: Mapping[str, str],
    step_seconds: Mapping[str, float | None],
    charts_dir: Path,
    png_count: int,
    exit_code: int,
) -> list[str]:
    """The summary: score, table, times, paths, labels line, failures, exit code."""
    lines = ["== control set summary =="]
    if today is not None:
        lines += score.render_text(today)
    else:
        lines.append(f"today: {status[STEP_TODAY]}")
    if report is not None:
        lines += lo.render_text(report)
    else:
        lines.append(f"leave-one-out: {status[STEP_LOO]}")
    for step in STEPS:
        lines.append(f"time step {step}: {_seconds(step_seconds.get(step))} ({status[step]})")
    lines.append(f"time arm today: {_seconds(step_seconds.get(STEP_TODAY))}")
    for arm in (report or {}).get("arms", []):
        sw = arm.get("switch")
        if sw is not None and sw.get("seconds") is not None:
            lines.append(f"time arm {arm['left_out']}: {sw['seconds']} s ({sw['status']})")
    score_path, report_path = out_dir / SCORE_FILE, out_dir / REPORT_FILE
    lines.append(f"score: {score_path}" + ("" if score_path.is_file() else " (not written)"))
    lines.append(f"leave-one-out: {report_path}" + ("" if report_path.is_file() else " (not written)"))
    lines.append(f"charts: {charts_dir} ({png_count} PNG files written by this run)")
    lines.append(f"summary: {out_dir / SUMMARY_FILE}")
    lines.append(LABELS_LINE)
    for step in STEPS:
        if step in failures:
            lines.append(f"failed step {step}: {failures[step]}")
    lines.append(f"exit {exit_code}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(
    argv: Sequence[str] | None = None,
    *,
    expected_sha256: str | None = None,
    cases_path: str | Path | None = None,
) -> int:
    """The one command. ``expected_sha256`` defaults to ``meta.tenant.sha256`` of real_data_check.json;
    ``cases_path`` (tests only) defaults to the committed set."""
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=(__doc__ or "").split("\n")[0])
    parser.add_argument("--out-dir", required=True, type=Path, help="directory outside the repository")
    parser.add_argument("--no-switch-arms", action="store_true", help="leave-one-out: the filter figures only")
    parser.add_argument("--no-charts", action="store_true", help="draw no chart (matplotlib not needed)")
    args = parser.parse_args(argv)

    # (1) interpreter and versions
    print(f"interpreter: {sys.executable}")
    print("versions: " + " ".join(f"{name}={module_version(name) or 'not importable'}" for name in VERSIONED))

    # (2) the checks, all reported together, before anything is created
    if expected_sha256 is None:
        expected_sha256 = expected_tenant_sha256()
    problems = preflight(os.environ, args.out_dir, expected_sha256=expected_sha256, repo_root=REPO_ROOT,
                         charts=not args.no_charts)
    if problems:
        print("blocked:")
        for line in problems:
            print(f"  {line}")
        return EXIT_BLOCKED

    out_dir = args.out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    tenant = os.environ[TENANT_ENV].strip()
    cases = Path(cases_path).resolve() if cases_path is not None else schema.CASES_PATH
    charts_dir = out_dir / CHARTS_DIR
    work_dir = out_dir / WORK_DIR

    status = {step: "not run" for step in STEPS}
    failures: dict[str, str] = {}
    seconds: dict[str, float | None] = {step: None for step in STEPS}
    today: dict[str, Any] | None = None
    episodes: dict[str, Any] | None = None
    report: dict[str, Any] | None = None
    png_count = 0
    (out_dir / REPORT_FILE).unlink(missing_ok=True)   # never name a table left by an earlier run

    def failed(step: str, exc: BaseException) -> None:
        text = str(exc) if isinstance(exc, StepFailed) else f"{type(exc).__name__}: {_masked(str(exc))}"
        failures[step] = text
        status[step] = "failed"

    # (3) TODAY, in a child process
    t0 = time.monotonic()
    try:
        today, episodes = run_today(out_dir, cases_path=cases)
        status[STEP_TODAY] = "ran"
    except Exception as exc:  # noqa: BLE001 - reported in the summary
        failed(STEP_TODAY, exc)
    seconds[STEP_TODAY] = time.monotonic() - t0

    # (4) CHARTS, also when today failed (then without episode bars)
    if args.no_charts:
        status[STEP_CHARTS] = "skipped (--no-charts)"
    else:
        t0 = time.monotonic()
        try:
            bars = (episodes or {}).get(run.REAL) if episodes is not None else None
            doc = schema.load_cases(cases, cases.with_name("types.json"))
            written = draw_charts(doc["cases"], tenant, charts_dir, episodes=bars)
            png_count = sum(1 for p in written if Path(p).is_file() and Path(p).suffix == ".png")
            status[STEP_CHARTS] = "ran" if bars is not None else "ran without episode bars"
        except Exception as exc:  # noqa: BLE001
            failed(STEP_CHARTS, exc)
        seconds[STEP_CHARTS] = time.monotonic() - t0

    # (5) LEAVE-ONE-OUT (needs today's score)
    if today is None or episodes is None:
        failures[STEP_LOO] = "not run: it needs today's score"
        status[STEP_LOO] = "not run"
    else:
        t0 = time.monotonic()
        try:
            report = run_leave_one_out(tenant, today, episodes, cases_path=cases, work_dir=work_dir,
                                       switch_arms=not args.no_switch_arms)
            (out_dir / REPORT_FILE).write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n",
                                               encoding="utf-8")
            status[STEP_LOO] = "ran" if not args.no_switch_arms else "ran without switch arms (--no-switch-arms)"
        except Exception as exc:  # noqa: BLE001
            failed(STEP_LOO, exc)
        finally:
            shutil.rmtree(work_dir, ignore_errors=True)
        seconds[STEP_LOO] = time.monotonic() - t0

    # (6) SUMMARY, last
    code = EXIT_FAILED if failures else EXIT_OK
    lines = summary_lines(out_dir=out_dir, today=today, report=report, status=status, failures=failures,
                          step_seconds=seconds, charts_dir=charts_dir, png_count=png_count,
                          exit_code=code)
    (out_dir / SUMMARY_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")
    for line in lines:
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
