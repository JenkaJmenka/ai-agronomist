"""The rolling-z arms of the control set: today, ``statistical`` off and ``statistical`` narrow (ADR-101 section 11.7.9).

Three arms, each in a fresh child process (as ``leave_one_out.run_switch_arm``). Each arm
sets only the rolling-z ALERT allow-list ``src.config.ROLLING_Z_ALERT_COLUMNS`` (task
T-ST-6), in the child, before any other module under ``src`` is imported:

- ``today``: sets nothing (the list stays as merged; ``None``: every scored column may alert);
- ``statistical_off``: the empty tuple (no rolling-z hit becomes an alert);
- ``statistical_narrow``: ``("temperature", "humidity")`` (only the two air columns alert;
  the pair marker row ``psychrometric`` is kept when both are allowed, ADR-101 section 11.7.6).

Rolling z SCORES the same columns in all three arms, and the weeks it flags stay the
calibration screen of the site detectors (T-ST-3b): only the alerts differ. So the
calibration of every site detector should be the same in all three arms; the report
field ``calibration_equal_today`` says per arm and upload whether it is. On a commit
whose ``src.config`` has no ``ROLLING_Z_ALERT_COLUMNS``, the two arms set nothing and
report ``switch_unavailable``.

Each child runs ``run.run_arm(..., calibration=True)``: both uploads carry the
counts-only calibration view of the site detectors (``episodes.read_calibration``)
and the integer weeks of each case's expected window. The report says per arm its
status, score, the case ids gained and lost against ``today``, the ``statistical``
episodes per channel, the calibration views and ``calibration_equal_today``
(``{"real": bool or null, "generated": bool or null}``: the whole view list equals
arm ``today``'s; null when the arm or ``today`` has no result); then ``coupling``: for
every real case that passes today and every arm, whether one of the case's weeks lies
in the calibration weeks of each ``stuck_tolerant`` binding on its channels, and which
``params_view`` names moved (hypothesis H1 of section 11.7.1). The text output adds one
``differs`` line per binding whose view differs from ``today``'s (names and booleans only).

No file under ``src/`` changes and no production flag is touched. The score is a
measure, not a gate: ``main`` exits 0 whatever it reads.

Command lines::

    # the report (PASS1_TENANT_CSV names the tenant file)
    python -m tests.research.control_set.statistical_arms --out-dir <dir outside the repository> [--cases <path>]

    # one arm (started by run_child, not by hand)
    python -m tests.research.control_set.statistical_arms --arm-child <name> --json-out <file> [--cases <path>]

Import rule: importing this module imports nothing under ``src`` (the child must
set the allow-list first); ``leave_one_out``, ``run``, ``schema``, ``score`` and
``switches`` import none.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.research.control_set import leave_one_out, run, schema, score, switches

MODULE = "tests.research.control_set.statistical_arms"
REPORT_FILE = "control_set_statistical_arms.json"
WORK_DIR_NAME = "statistical_arms_work"

REAL, GENERATED = run.REAL, run.GENERATED
ARM_TODAY = "today"
ARM_OFF = "statistical_off"
ARM_NARROW = "statistical_narrow"
ARMS: tuple[str, ...] = (ARM_TODAY, ARM_OFF, ARM_NARROW)

STATISTICAL = "statistical"
# The channels a statistical episode may lie on in the narrow arm: the two allowed air
# columns and the pair marker row, kept when both alert (ADR-101 section 11.7.6).
NARROW_CHANNELS = frozenset({"temperature", "humidity", "psychrometric"})
CONFIG_MODULE = switches.CONFIG_MODULE
ALERT_ATTR = "ROLLING_Z_ALERT_COLUMNS"
# The allow-list each arm sets; arm ``today`` sets nothing.
ARM_ALERT_COLUMNS: dict[str, tuple[str, ...]] = {
    ARM_OFF: (),
    ARM_NARROW: ("temperature", "humidity"),
}

STUCK_TOLERANT = "stuck_tolerant"
# The keys of ``episodes.params_view`` (spelled out: importing episodes imports src).
PARAMS_VIEW_KEYS: tuple[str, ...] = (
    "usable", "min_hours_minutes", "tolerance_factor_x100", "dwell_values_count", "min_samples",
)

STATUS_OK = switches.STATUS_OK
STATUS_UNAVAILABLE = switches.STATUS_UNAVAILABLE
STATUS_ERROR = leave_one_out.STATUS_ERROR
STATUS_INCOMPLETE = leave_one_out.STATUS_INCOMPLETE
STATUS_NOT_NARROW = "not_narrow"


# ---------------------------------------------------------------------------
# the switches (applied inside the child only)
# ---------------------------------------------------------------------------


def apply_arm(name: str) -> str:
    """Apply arm ``name`` in THIS process; ``'ok'`` or ``'switch_unavailable'``.

    ``today`` sets nothing. The other two set ``src.config.ROLLING_Z_ALERT_COLUMNS`` to
    their tuple of :data:`ARM_ALERT_COLUMNS` and nothing else. The predicate reads the
    list at call time, but the child sets it before any other module under ``src`` is
    imported all the same. A ``src.config`` without the attribute (a commit before
    T-ST-6) gives ``switch_unavailable`` and is left untouched.
    """
    if name not in ARMS:
        raise KeyError(f"no arm {name!r}; the arms are {list(ARMS)}")
    if name == ARM_TODAY:
        return STATUS_OK
    config = importlib.import_module(CONFIG_MODULE)
    if not hasattr(config, ALERT_ATTR):
        return STATUS_UNAVAILABLE
    setattr(config, ALERT_ATTR, ARM_ALERT_COLUMNS[name])
    return STATUS_OK


# ---------------------------------------------------------------------------
# one child per arm
# ---------------------------------------------------------------------------


def child_paths(name: str, work_dir: str | Path) -> tuple[Path, Path]:
    """The child's result file and its episode file (timestamps; outside the repository only)."""
    base = Path(work_dir)
    return base / f"arm_{name}.json", base / f"arm_{name}_episodes.json"


def run_child(
    name: str,
    tenant_csv: str | Path,
    *,
    cases_path: str | Path,
    work_dir: str | Path,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Run arm ``name`` in a fresh child process.

    Returns ``{'status', 'result', 'episodes', 'exit_code', 'stderr_last', 'seconds'}``;
    a failing child gives status ``error`` with its exit code and the masked last
    line of its stderr, and no result.
    """
    if name not in ARMS:
        raise KeyError(f"no arm {name!r}; the arms are {list(ARMS)}")
    work = run.refuse_inside_repository(work_dir, "the arm files")
    work.mkdir(parents=True, exist_ok=True)
    json_out, episodes_out = child_paths(name, work)
    for path in (json_out, episodes_out):
        path.unlink(missing_ok=True)
    cmd = [sys.executable, "-m", MODULE, "--arm-child", name, "--json-out", str(json_out),
           "--cases", str(Path(cases_path).resolve())]
    t0 = time.monotonic()

    def failed(exit_code: int | None, why: str) -> dict[str, Any]:
        return {"status": STATUS_ERROR, "result": None, "episodes": None, "exit_code": exit_code,
                "stderr_last": why, "seconds": round(time.monotonic() - t0)}

    try:
        proc = leave_one_out._launch(cmd, env=leave_one_out.child_env(Path(tenant_csv).resolve()), timeout=timeout)
    except subprocess.TimeoutExpired:
        return failed(None, f"timeout after {timeout} s")
    if proc.returncode != 0:
        return failed(proc.returncode, leave_one_out._last_line(proc.stderr))
    if not json_out.is_file():
        return failed(proc.returncode, "the child wrote no result file")
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    status = payload.get("status")
    seconds = round(time.monotonic() - t0)
    if status != STATUS_OK:
        return {"status": status, "result": None, "episodes": None, "exit_code": 0, "stderr_last": None,
                "seconds": seconds}
    eps = json.loads(episodes_out.read_text(encoding="utf-8"))
    return {"status": STATUS_OK, "result": payload["result"], "episodes": eps, "exit_code": 0,
            "stderr_last": None, "seconds": seconds}


def _arm_child(name: str, json_out: Path, cases_path: Path) -> int:
    """Inside the child: the allow-list FIRST, then the arm with the calibration view."""
    status = apply_arm(name)
    payload: dict[str, Any] = {"arm": name, "status": status}
    if status == STATUS_OK:
        _, episodes_out = child_paths(name, json_out.parent)
        payload["result"] = run.run_arm(os.environ[run.TENANT_ENV], cases_path=cases_path, calibration=True,
                                        episodes_out=episodes_out)
    json_out.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


# ---------------------------------------------------------------------------
# the report (pure)
# ---------------------------------------------------------------------------


def statistical_by_channel(episodes: Mapping[str, Sequence[Mapping[str, Any]]] | None) -> dict[str, dict[str, int]]:
    """Per upload kind, ``{channel: count}`` of the episodes that carry the source ``statistical``."""
    out: dict[str, dict[str, int]] = {}
    for kind in (REAL, GENERATED):
        counts: Counter[str] = Counter(
            str(c) for e in (episodes or {}).get(kind, []) if STATISTICAL in (e.get("sources") or [])
            for c in (e.get("channels") or [])
        )
        out[kind] = dict(sorted(counts.items()))
    return out


def arm_status(name: str, raw: Mapping[str, Any]) -> str:
    """``error`` / ``switch_unavailable`` as the child said; else ``switch_incomplete`` (off, a
    ``statistical`` episode remains), ``not_narrow`` (narrow, one lies on a channel outside
    :data:`NARROW_CHANNELS`) or ``ok``."""
    if raw.get("status") != STATUS_OK:
        return str(raw.get("status") or STATUS_ERROR)
    by_channel = statistical_by_channel(raw.get("episodes"))
    channels = {c for kind in by_channel.values() for c in kind}
    if name == ARM_OFF and channels:
        return STATUS_INCOMPLETE
    if name == ARM_NARROW and channels - NARROW_CHANNELS:
        return STATUS_NOT_NARROW
    return STATUS_OK


def _calibration(result: Mapping[str, Any] | None) -> dict[str, list[dict[str, Any]]] | None:
    if result is None:
        return None
    uploads = result.get("meta", {}).get("uploads", {})
    return {kind: list((uploads.get(kind) or {}).get("calibration") or []) for kind in (REAL, GENERATED)}


def calibration_equal_today(
    name: str, result: Mapping[str, Any] | None, today: Mapping[str, Any] | None
) -> dict[str, bool | None]:
    """``{"real": ..., "generated": ...}``: does the arm's calibration view of each upload equal arm ``today``'s?

    The whole list of :func:`_calibration` is compared, every entry with all its keys
    (detector_id, channels, state, reason, clean_weeks_used, weeks, params_view): false
    when any entry or the length differs. ``None`` when the arm or ``today`` has no
    result. For arm ``today`` it is true by definition when it has a result.
    """
    if result is None:
        return {REAL: None, GENERATED: None}
    if name == ARM_TODAY:
        return {REAL: True, GENERATED: True}
    if today is None:
        return {REAL: None, GENERATED: None}
    arm_views, today_views = _calibration(result) or {}, _calibration(today) or {}
    return {kind: arm_views.get(kind, []) == today_views.get(kind, []) for kind in (REAL, GENERATED)}


_MISSING = object()


def _keyed_views(views: Sequence[Mapping[str, Any]]) -> dict[tuple[str, tuple[str, ...], int], Mapping[str, Any]]:
    """The views keyed by (detector_id, channels, occurrence), in list order."""
    out: dict[tuple[str, tuple[str, ...], int], Mapping[str, Any]] = {}
    seen: Counter[tuple[str, tuple[str, ...]]] = Counter()
    for view in views:
        base = (str(view.get("detector_id")), tuple(str(c) for c in view.get("channels") or []))
        out[(*base, seen[base])] = view
        seen[base] += 1
    return out


def differing_bindings(
    arm_views: Sequence[Mapping[str, Any]] | None, today_views: Sequence[Mapping[str, Any]] | None
) -> list[dict[str, Any]]:
    """Per binding whose view differs from ``today``'s (or exists in one list only): its detector id,
    channels, whether the weeks and the state changed, and the ``params_view`` names whose value
    changed. Names and booleans only, never a value. Order: today's bindings, then the arm's own."""
    t_keyed, a_keyed = _keyed_views(today_views or []), _keyed_views(arm_views or [])
    out: list[dict[str, Any]] = []
    for key in list(t_keyed) + [k for k in a_keyed if k not in t_keyed]:
        t_view, a_view = t_keyed.get(key), a_keyed.get(key)
        if t_view == a_view:
            continue
        t_params = dict((t_view or {}).get("params_view") or {})
        a_params = dict((a_view or {}).get("params_view") or {})
        names = list(t_params) + [k for k in a_params if k not in t_params]
        out.append({
            "detector_id": key[0],
            "channels": list(key[1]),
            "weeks_changed": t_view is None or a_view is None or t_view.get("weeks") != a_view.get("weeks"),
            "state_changed": t_view is None or a_view is None or t_view.get("state") != a_view.get("state"),
            "params_changed": [k for k in names if t_params.get(k, _MISSING) != a_params.get(k, _MISSING)],
        })
    return out



def arm_entry(name: str, raw: Mapping[str, Any], today: Mapping[str, Any] | None) -> dict[str, Any]:
    """The report entry of one arm; ``today`` is the result of arm ``today`` (None when it failed)."""
    result = raw.get("result")
    entry: dict[str, Any] = {"status": arm_status(name, raw), "passed": None, "cases": None,
                             "gained": None, "lost": None}
    if result is not None:
        if today is not None:
            entry.update(leave_one_out.compare(today, result))
        else:
            entry.update(passed=result["total"]["passed"], cases=result["total"]["cases"])
    entry["statistical_episodes_by_channel"] = statistical_by_channel(raw.get("episodes")) if result else None
    entry["calibration"] = _calibration(result)
    entry["calibration_equal_today"] = calibration_equal_today(name, result, today)
    if entry["status"] == STATUS_ERROR:
        entry["exit_code"] = raw.get("exit_code")
        entry["stderr_last"] = raw.get("stderr_last")
    return entry


def _stuck_bindings(result: Mapping[str, Any] | None, channels: set[str]) -> dict[tuple[tuple[str, ...], int], Any]:
    """The real upload's ``stuck_tolerant`` views on one of ``channels``, keyed by (channels, occurrence)."""
    out: dict[tuple[tuple[str, ...], int], Any] = {}
    seen: Counter[tuple[str, ...]] = Counter()
    for view in (_calibration(result) or {}).get(REAL, []):
        if view.get("detector_id") != STUCK_TOLERANT or not set(view.get("channels") or []) & channels:
            continue
        key = tuple(view.get("channels") or [])
        out[(key, seen[key])] = view
        seen[key] += 1
    return out


def _binding_coupling(weeks: set[int], today_view: Any, arm_view: Any) -> dict[str, Any]:
    t_weeks = list(today_view["weeks"]) if today_view is not None else None
    a_weeks = list(arm_view["weeks"]) if arm_view is not None else None
    t_params = (today_view or {}).get("params_view") or {}
    a_params = (arm_view or {}).get("params_view") or {}
    return {
        "in_calibration_today": bool(weeks & set(t_weeks or [])),
        "in_calibration_arm": bool(weeks & set(a_weeks or [])),
        "weeks_changed": t_weeks != a_weeks,
        "params_changed": [k for k in PARAMS_VIEW_KEYS if t_params.get(k) != a_params.get(k)],
    }


def coupling(cases: Sequence[Mapping[str, Any]], results: Mapping[str, Mapping[str, Any] | None]) -> list[dict[str, Any]]:
    """Per real case that passes in arm ``today``: its weeks and, per arm, per ``stuck_tolerant``
    binding on one of its expected channels, whether a week of the case is in that binding's
    calibration weeks today and in the arm, whether the weeks moved, and which params names moved.

    ``results`` maps each arm name to its ``run_arm`` result (None for an arm that gave none).
    An arm without a result has ``null``; a binding missing in one arm counts as moved.
    """
    today = results.get(ARM_TODAY)
    if today is None:
        return []
    case_weeks = today.get("meta", {}).get("uploads", {}).get(REAL, {}).get("case_weeks") or {}
    passing = {c["id"] for c in today["cases"] if c["result"] == score.PASS}
    out: list[dict[str, Any]] = []
    for case in cases:
        cid = case["id"]
        if case.get("kind") != REAL or cid not in passing:
            continue
        weeks = [int(w) for w in case_weeks.get(cid, [])]
        channels = set(case["expected"].get("channels") or [])
        today_views = _stuck_bindings(today, channels)
        arms: dict[str, Any] = {}
        for name in ARMS:
            result = results.get(name)
            if result is None:
                arms[name] = None
                continue
            arm_views = _stuck_bindings(result, channels)
            arms[name] = [
                {"channels": list(key[0]),
                 **_binding_coupling(set(weeks), today_views.get(key), arm_views.get(key))}
                for key in sorted(set(today_views) | set(arm_views))
            ]
        out.append({"case": cid, "weeks": weeks, "arms": arms})
    return out


def check_counts_only(report: Mapping[str, Any]) -> None:
    """Raise ``ValueError`` when the report holds anything but ids, counts, names and booleans."""
    for entry in (report.get("arms") or {}).values():
        if entry.get("passed") is not None:
            score.assert_counts_only({"total": {"passed": entry["passed"], "cases": entry["cases"]}})
    score._check_value(dict(report), "$")


def build_report(cases_path: str | Path, raws: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The report of the arms in ``raws`` (``run_child`` outputs keyed by arm name)."""
    cases_path = Path(cases_path)
    doc = schema.load_cases(cases_path, cases_path.with_name("types.json"))
    results = {name: (raws.get(name) or {}).get("result") for name in ARMS}
    today = results[ARM_TODAY]
    report = {
        "set_version": doc["set_version"],
        "cases_sha256": schema.file_sha256(cases_path),
        "commit": run._git("rev-parse", "HEAD"),
        "arms": {name: arm_entry(name, raws.get(name) or {"status": STATUS_ERROR}, today) for name in ARMS},
        "coupling": coupling(doc["cases"], results),
    }
    check_counts_only(report)
    return report


def _ids(ids: Sequence[str] | None) -> str:
    return ",".join(ids) if ids else "-"


def render_text(report: Mapping[str, Any]) -> list[str]:
    """One line per arm, then one line per binding whose calibration view differs from ``today``'s
    (arms where ``calibration_equal_today`` is false), then one line per lost case and
    stuck_tolerant binding with its coupling booleans."""
    lines: list[str] = []
    for name, a in report["arms"].items():
        stat = a.get("statistical_episodes_by_channel") or {}
        line = (f"{name}: {a['status']} {a['passed']}/{a['cases']} gained={_ids(a['gained'])} "
                f"lost={_ids(a['lost'])}")
        for kind in (REAL, GENERATED):
            counts = stat.get(kind) or {}
            line += f" statistical[{kind}]=" + (",".join(f"{c}:{n}" for c, n in counts.items()) or "-")
        equal = a.get("calibration_equal_today") or {}
        for kind in (REAL, GENERATED):
            line += f" calibration_equal[{kind}]={equal.get(kind)}"
        if a["status"] == STATUS_ERROR:
            line += f" exit={a.get('exit_code')}: {a.get('stderr_last') or '-'}"
        lines.append(line)
    today_calibration = (report["arms"].get(ARM_TODAY) or {}).get("calibration") or {}
    for name, a in report["arms"].items():
        equal = a.get("calibration_equal_today") or {}
        for kind in (REAL, GENERATED):
            if equal.get(kind) is not False:
                continue
            for b in differing_bindings((a.get("calibration") or {}).get(kind), today_calibration.get(kind)):
                lines.append(
                    f"differs {name} {kind} {b['detector_id']}[{'+'.join(b['channels'])}]: "
                    f"weeks_changed={b['weeks_changed']} state_changed={b['state_changed']} "
                    f"params_changed={_ids(b['params_changed'])}"
                )
    by_case = {c["case"]: c for c in report["coupling"]}
    for name, a in report["arms"].items():
        for cid in a.get("lost") or []:
            c = by_case.get(cid)
            bindings = (c["arms"].get(name) if c else None) or []
            weeks = ",".join(str(w) for w in c["weeks"]) if c else "-"
            if not bindings:
                lines.append(f"lost {name} {cid}: weeks={weeks or '-'} no stuck_tolerant binding on its channels")
            for b in bindings:
                lines.append(
                    f"lost {name} {cid}: weeks={weeks or '-'} stuck_tolerant[{'+'.join(b['channels'])}] "
                    f"in_calibration_today={b['in_calibration_today']} in_calibration_arm={b['in_calibration_arm']} "
                    f"weeks_changed={b['weeks_changed']} params_changed={_ids(b['params_changed'])}"
                )
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog=f"python -m {MODULE}", description=__doc__.split("\n")[0])
    parser.add_argument("--arm-child", choices=ARMS, default=None, help="run one arm in this (fresh) process")
    parser.add_argument("--json-out", type=Path, default=None, help="the child's result file")
    parser.add_argument("--cases", type=Path, default=schema.CASES_PATH, help="cases.json (default: the set)")
    parser.add_argument("--out-dir", type=Path, default=None, help="directory outside the repository")
    parser.add_argument("--timeout", type=float, default=None, help="seconds per arm (default: none)")
    args = parser.parse_args(argv)

    if args.arm_child is not None:
        if args.json_out is None:
            parser.error("--arm-child needs --json-out")
        return _arm_child(args.arm_child, args.json_out, args.cases)

    if args.out_dir is None:
        parser.error("--out-dir is required")
    tenant = os.environ.get(run.TENANT_ENV, "").strip()
    if not tenant or not Path(tenant).is_file():
        print(run.BLOCKED_TENANT)
        return run.EXIT_BLOCKED
    if os.environ.get(run.FORCE_OFF_ENV, "").strip():
        print(f"blocked: {run.FORCE_OFF_ENV} is set; this run measures the alerting switch as merged")
        return run.EXIT_BLOCKED
    try:
        out_dir = run.refuse_inside_repository(args.out_dir, "the statistical arms report")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return run.EXIT_BLOCKED

    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / WORK_DIR_NAME
    raws = {name: run_child(name, tenant, cases_path=args.cases, work_dir=work, timeout=args.timeout)
            for name in ARMS}
    report = build_report(args.cases, raws)
    path = out_dir / REPORT_FILE
    path.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(report):
        print(line)
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
