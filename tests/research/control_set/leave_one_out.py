"""Leave-one-out of the control set: today's score with each detector left out once (ADR-102 D6).

Two methods, reported side by side and never mixed in one figure:

- **filter** (every source): drop today's episodes whose sources are ALL the
  left-out source (or whose table is the left-out table) and score again. Free,
  no upload. Limit (D6): it shows the list without the source's rows, not what
  the system would do without the detector.
- **switch** (the five arms of :mod:`switches`): a fresh child process applies
  the switch before any upload module is imported, runs both uploads of
  ``run.run_arm`` and scores. Afterwards the episodes that still carry the
  left-out source are counted: ``ok`` only when none remain, otherwise
  ``switch_incomplete`` with the count (the arm is then NOT the detector off).

No file under ``src/`` changes and no production flag is touched: every switch
lives only in the child process.

Command lines::

    # the report (PASS1_TENANT_CSV names the tenant file; needed for the switch arms)
    python -m tests.research.control_set.leave_one_out --score <control_set_score.json> \
        --episodes <episodes_today.json> --out-dir <dir outside the repository> [--no-switch-arms]

    # one switch arm (started by run_switch_arm, not by hand)
    python -m tests.research.control_set.leave_one_out --arm-child <name> --json-out <file> [--cases <path>]

Import rule: importing this module imports nothing under ``src`` (the child must
set its switch first); ``run``, ``schema``, ``score`` and ``switches`` import none.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import run, schema, score, switches

MODULE = "tests.research.control_set.leave_one_out"
REPO_ROOT = run.REPO_ROOT
REPORT_FILE = "control_set_leave_one_out.json"
WORK_DIR_NAME = "leave_one_out_work"
DROPPED_ENV = ("ANTHROPIC_API_KEY", "VOYAGE_API_KEY")

REAL, GENERATED = run.REAL, run.GENERATED
TABLE_SITE = switches.TABLE_SITE

STATUS_OK = switches.STATUS_OK
STATUS_UNAVAILABLE = switches.STATUS_UNAVAILABLE
STATUS_INCOMPLETE = "switch_incomplete"
STATUS_ERROR = "error"

LIMIT = (
    "The filter shows what today's episode list looks like without the source's rows, not what the system "
    "would do without the detector: it cannot show another rule taking the freed timestamp, drift watch no "
    "longer withheld by a stuck fault, the clean weeks the site detectors calibrate on changing when the old "
    "rules flag less, or the alert budget of a site binding moving."
)
REASON_SITE_KIND = (
    "no switch for one site kind alone: the upload calls run_site_detectors without its detectors argument, "
    "and an operator mute only moves a kind to shadow where it still writes episodes (ADR-102 D6)"
)
REASON_NO_SWITCH = "today's code has no switch for this source on the upload path"


# ---------------------------------------------------------------------------
# the filter (pure)
# ---------------------------------------------------------------------------


def filter_episodes(
    episodes: Sequence[Mapping[str, Any]], *, source: str | None = None, table: str | None = None
) -> list[Mapping[str, Any]]:
    """The episodes without those whose sources are ALL ``source`` or whose table is ``table``.

    An episode that also carries a second source stays: the filter removes the
    left-out source's own episodes, not every episode it took part in.
    """

    def dropped(e: Mapping[str, Any]) -> bool:
        if table is not None and e.get("table") == table:
            return True
        sources = set(e.get("sources") or [])
        return source is not None and bool(sources) and sources == {source}

    return [e for e in episodes if not dropped(e)]


def sources_seen(episodes: Sequence[Mapping[str, Any]]) -> list[str]:
    """The source names of the episodes, sorted, each once."""
    return sorted({s for e in episodes for s in (e.get("sources") or [])})


def _arm(arm: str | switches.SwitchArm) -> switches.SwitchArm:
    return arm if isinstance(arm, switches.SwitchArm) else switches.arm(arm)


def remaining(episodes: Sequence[Mapping[str, Any]], arm: str | switches.SwitchArm) -> int:
    """How many episodes still carry what the switch arm leaves out (its table, or its source among others)."""
    left_out = _arm(arm).left_out
    if "table" in left_out:
        return sum(1 for e in episodes if e.get("table") == left_out["table"])
    return sum(1 for e in episodes if left_out["source"] in (e.get("sources") or []))


def _passing(result: Mapping[str, Any]) -> dict[str, bool]:
    return {c["id"]: c["result"] == score.PASS for c in result["cases"]}


def compare(today: Mapping[str, Any], other: Mapping[str, Any]) -> dict[str, Any]:
    """``other``'s score beside today's: the case ids that pass only in ``other`` and only today."""
    a, b = _passing(today), _passing(other)
    order = [c["id"] for c in today["cases"]] + [c["id"] for c in other["cases"] if c["id"] not in a]
    return {
        "passed": other["total"]["passed"],
        "cases": other["total"]["cases"],
        "gained": [cid for cid in order if b.get(cid) and not a.get(cid)],
        "lost": [cid for cid in order if a.get(cid) and not b.get(cid)],
    }


def _errors(today: Mapping[str, Any]) -> dict[str, str]:
    """Today's error cases with their reasons; the filter changes neither the file nor the injection."""
    return {c["id"]: c["reason"] for c in today["cases"] if c["result"] == score.ERROR}


def _judged_spans(cases: Sequence[Mapping[str, Any]], errors: Mapping[str, str]) -> dict[str, tuple[str, str]]:
    """Per kind, the span of the periods of the cases today judged (error cases keep today's error).

    Used when the real file spans are not at hand (the score file holds no
    timestamps): a judged case's period lay inside the file, so this span gives
    the same verdicts as the file span.
    """
    spans: dict[str, tuple[str, str]] = {}
    for kind in (REAL, GENERATED):
        periods = [c["expected"]["period"] for c in cases if c["kind"] == kind and c["id"] not in errors]
        if periods:
            spans[kind] = (min((p["start"] for p in periods), key=score._ts),
                           max((p["end"] for p in periods), key=score._ts))
    return spans


def _score(
    cases: Sequence[Mapping[str, Any]],
    types: Mapping[str, Any],
    episodes_by_kind: Mapping[str, Sequence[Mapping[str, Any]]],
    spans: Mapping[str, Sequence[Any]],
    errors: Mapping[str, str],
) -> dict[str, Any]:
    parts = []
    for kind in (REAL, GENERATED):
        kind_cases = [c for c in cases if c["kind"] == kind]
        start, end = (list(spans.get(kind) or ()) + [None, None])[:2]
        parts.append(score.score_cases(kind_cases, episodes_by_kind.get(kind, []), types,
                                       file_start=start, file_end=end, errors=errors))
    return run._merge([c["id"] for c in cases], parts)


def filter_arms(
    cases: Sequence[Mapping[str, Any]],
    types: Mapping[str, Any],
    episodes_today: Mapping[str, Sequence[Mapping[str, Any]]],
    today_result: Mapping[str, Any],
    spans: Mapping[str, Sequence[Any]] | None = None,
) -> list[dict[str, Any]]:
    """One filter entry per switch arm (in the order of ``SWITCH_ARMS``), then one per other source seen.

    ``episodes_today`` is ``{'real': [...], 'generated': [...]}`` (``episodes_today.json``);
    ``spans`` is ``{'real': (file_start, file_end), 'generated': (...)}``, derived from
    the judged cases when ``None``. A source that is also a switch arm appears once.
    """
    errors = _errors(today_result)
    spans = dict(spans) if spans is not None else _judged_spans(cases, errors)

    def entry(name: str, *, source: str | None = None, table: str | None = None) -> dict[str, Any]:
        kept = {k: filter_episodes(list(v), source=source, table=table) for k, v in episodes_today.items()}
        return {"left_out": name, "filter": compare(today_result, _score(cases, types, kept, spans, errors))}

    entries = [entry(a.name, **a.left_out) for a in switches.SWITCH_ARMS]
    covered = set(switches.SWITCH_NAMES) | {a.left_out["source"] for a in switches.SWITCH_ARMS
                                            if "source" in a.left_out}
    every = [e for eps in episodes_today.values() for e in eps]
    entries += [entry(s, source=s) for s in sources_seen(every) if s not in covered]
    return entries


# ---------------------------------------------------------------------------
# the switch (one child process per arm)
# ---------------------------------------------------------------------------


def child_paths(name: str, work_dir: str | Path) -> tuple[Path, Path]:
    """The child's result file and its episode file (timestamps; outside the repository only)."""
    base = Path(work_dir)
    return base / f"switch_{name}.json", base / f"switch_{name}_episodes.json"


def child_env(tenant_csv: str | Path, base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The child's environment: this one without the API keys, with ``PASS1_TENANT_CSV`` set."""
    env = {k: v for k, v in (os.environ if base is None else base).items() if k not in DROPPED_ENV}
    env[run.TENANT_ENV] = str(tenant_csv)
    return env


def _launch(cmd: Sequence[str], *, env: Mapping[str, str], timeout: float | None) -> subprocess.CompletedProcess:
    return subprocess.run(list(cmd), cwd=REPO_ROOT, env=dict(env), capture_output=True, text=True,
                          timeout=timeout, check=False)


def _last_line(text: str | None) -> str:
    """The last non-empty line, numbers masked: no reading value or timestamp of the file can leak."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return re.sub(r"\d+", "#", lines[-1])[:300] if lines else ""


def _switch_entry(status: str, seconds: float, **values: Any) -> dict[str, Any]:
    out = {"status": status, "remaining": None, "passed": None, "cases": None, "gained": None, "lost": None,
           "seconds": int(round(seconds))}
    out.update(values)
    return out


def run_switch_arm(
    name: str,
    tenant_csv: str | Path,
    *,
    cases_path: str | Path,
    work_dir: str | Path,
    timeout: float | None = None,
    today: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Run switch arm ``name`` in a fresh child process; the switch entry of the report.

    ``today`` (today's score) is optional; with it the entry names the case ids
    gained and lost. A failing child gives status ``error`` with its exit code and
    the last line of its stderr, and no score.
    """
    switches.arm(name)
    work = run.refuse_inside_repository(work_dir, "the switch arm files")
    work.mkdir(parents=True, exist_ok=True)
    json_out, episodes_out = child_paths(name, work)
    for path in (json_out, episodes_out):
        path.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", MODULE, "--arm-child", name, "--json-out", str(json_out),
           "--cases", str(Path(cases_path).resolve())]
    t0 = time.monotonic()
    try:
        proc = _launch(cmd, env=child_env(Path(tenant_csv).resolve()), timeout=timeout)
    except subprocess.TimeoutExpired:
        return _switch_entry(STATUS_ERROR, time.monotonic() - t0, exit_code=None,
                             stderr_last=f"timeout after {timeout} s")
    seconds = time.monotonic() - t0
    if proc.returncode != 0:
        return _switch_entry(STATUS_ERROR, seconds, exit_code=proc.returncode, stderr_last=_last_line(proc.stderr))
    if not json_out.is_file():
        return _switch_entry(STATUS_ERROR, seconds, exit_code=proc.returncode,
                             stderr_last="the child wrote no result file")
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    if payload.get("status") == STATUS_UNAVAILABLE:
        return _switch_entry(STATUS_UNAVAILABLE, seconds)
    result = payload["result"]
    eps = json.loads(episodes_out.read_text(encoding="utf-8"))
    left = sum(remaining(eps.get(kind, []), name) for kind in (REAL, GENERATED))
    if today is not None:
        figures = compare(today, result)
    else:
        figures = {"passed": result["total"]["passed"], "cases": result["total"]["cases"]}
    return _switch_entry(STATUS_OK if left == 0 else STATUS_INCOMPLETE, seconds, remaining=left, **figures)


def _arm_child(name: str, json_out: Path, cases_path: Path) -> int:
    """Inside the child: the switch FIRST, then the arm; writes the result beside its episode file."""
    status = switches.apply_switch(name)
    payload: dict[str, Any] = {"arm": name, "status": status}
    if status == STATUS_OK:
        _, episodes_out = child_paths(name, json_out.parent)
        payload["result"] = run.run_arm(os.environ[run.TENANT_ENV], cases_path=cases_path,
                                        extra_env=switches.extra_env(name), episodes_out=episodes_out)
    json_out.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def _tallies(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = [dict(report["today"])]
    for a in report["arms"]:
        out.append({"passed": a["filter"]["passed"], "cases": a["filter"]["cases"]})
        if a["switch"] is not None:
            out.append({"passed": a["switch"]["passed"], "cases": a["switch"]["cases"]})
    return out


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds anything but ids, counts and names.

    Every score part (today, each filter, each switch) must pass
    ``score.assert_counts_only``; the whole report must hold no float and no
    timestamp text.
    """
    for tally in _tallies(report):
        score.assert_counts_only({"total": tally})
    score._check_value(dict(report), "$")


def _site_sources(episodes_today: Mapping[str, Sequence[Mapping[str, Any]]]) -> set[str]:
    return {s for eps in episodes_today.values() for e in eps if e.get("table") == TABLE_SITE
            for s in (e.get("sources") or [])}


def leave_one_out(
    tenant_csv: str | Path | None,
    today_result: Mapping[str, Any],
    episodes_today: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    cases_path: str | Path,
    work_dir: str | Path,
    switch_arms: bool = True,
    timeout: float | None = None,
) -> dict[str, Any]:
    """The leave-one-out report: today, then per arm the filter figure and the switch figure (or null)."""
    cases_path = Path(cases_path)
    types_path = cases_path.with_name("types.json")
    types = schema.load_types(types_path)
    doc = schema.load_cases(cases_path, types_path)
    cases_sha = schema.file_sha256(cases_path)
    if today_result.get("cases_sha256") not in (None, cases_sha):
        raise ValueError(f"today's score was taken on cases {today_result['cases_sha256']}, not on {cases_sha}")
    if switch_arms and tenant_csv is None:
        raise ValueError("the switch arms need the tenant file")

    arms = filter_arms(doc["cases"], types, episodes_today, today_result)
    for entry in arms:
        entry["switch"] = None
        if switch_arms and entry["left_out"] in switches.SWITCH_NAMES:
            entry["switch"] = run_switch_arm(entry["left_out"], tenant_csv, cases_path=cases_path,
                                             work_dir=work_dir, timeout=timeout, today=today_result)
    site = _site_sources(episodes_today)
    report = {
        "set_version": doc["set_version"],
        "cases_sha256": cases_sha,
        "today": {"passed": today_result["total"]["passed"], "cases": today_result["total"]["cases"]},
        "arms": arms,
        "limit": LIMIT,
        "no_switch_for": [
            {"source": a["left_out"], "reason": REASON_SITE_KIND if a["left_out"] in site else REASON_NO_SWITCH}
            for a in arms if a["left_out"] not in switches.SWITCH_NAMES
        ],
    }
    check_counts_only(report)
    return report


def _diff(value: int, today: int) -> str:
    return f"{value - today:+d}"


def _ids(ids: Sequence[str] | None) -> str:
    return ",".join(ids) if ids else "-"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """One line per arm: the filter figure and the switch figure (or its status), never mixed."""
    today = report["today"]
    head = f"control set v{report['set_version']} leave-one-out" if report.get("set_version") else "leave-one-out"
    lines = [f"{head}: today {today['passed']}/{today['cases']} passed"]
    t = today["passed"]
    for a in report["arms"]:
        f = a["filter"]
        line = (f"{a['left_out']}: filter {f['passed']}/{f['cases']} ({_diff(f['passed'], t)}) "
                f"gained={_ids(f['gained'])} lost={_ids(f['lost'])}")
        s = a["switch"]
        if s is None:
            if a["left_out"] in switches.SWITCH_NAMES:
                line += " | switch not run"
            else:
                line += " | switch none (filter only)"
        elif s["status"] == STATUS_OK:
            line += (f" | switch {s['passed']}/{s['cases']} ({_diff(s['passed'], t)}) "
                     f"gained={_ids(s['gained'])} lost={_ids(s['lost'])}")
        elif s["status"] == STATUS_INCOMPLETE:
            line += (f" | switch incomplete: {s['remaining']} episodes still carry it, so "
                     f"{s['passed']}/{s['cases']} ({_diff(s['passed'], t)}) is NOT the detector off "
                     f"gained={_ids(s['gained'])} lost={_ids(s['lost'])}")
        elif s["status"] == STATUS_UNAVAILABLE:
            line += " | switch unavailable (the switch is gone from today's code)"
        else:
            line += f" | switch error exit={s.get('exit_code')}: {s.get('stderr_last') or '-'}"
        lines.append(line)
    lines.append(f"filter limit: {report['limit']}")
    for item in report["no_switch_for"]:
        lines.append(f"no switch for {item['source']}: {item['reason']}")
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--arm-child", choices=switches.SWITCH_NAMES, default=None,
                        help="run one switch arm in this (fresh) process")
    parser.add_argument("--json-out", type=Path, default=None, help="the child's result file")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--score", type=Path, default=None, help="today's control_set_score.json")
    parser.add_argument("--episodes", type=Path, default=None, help="today's episodes_today.json")
    parser.add_argument("--out-dir", type=Path, default=None, help="directory outside the repository")
    parser.add_argument("--no-switch-arms", action="store_true", help="the filter figures only")
    args = parser.parse_args(argv)

    if args.arm_child is not None:
        if args.json_out is None:
            parser.error("--arm-child needs --json-out")
        return _arm_child(args.arm_child, args.json_out, args.cases)

    if args.score is None or args.episodes is None or args.out_dir is None:
        parser.error("--score, --episodes and --out-dir are required")
    tenant = os.environ.get(run.TENANT_ENV, "").strip() or None
    switch_arms = not args.no_switch_arms
    if switch_arms and (tenant is None or not Path(tenant).is_file()):
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if switch_arms and os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the leave-one-out report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    today = json.loads(args.score.read_text(encoding="utf-8"))
    episodes_today = json.loads(args.episodes.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        report = leave_one_out(tenant, today, episodes_today, cases_path=args.cases,
                               work_dir=out_dir / WORK_DIR_NAME, switch_arms=switch_arms)
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
