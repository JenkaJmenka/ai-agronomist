"""The real-data recheck after the heating-rest rule: pipe episodes and true coverage (ADR-055 4.6, task HR-2).

Offline research only; nothing under ``src/`` imports this module. Pure
functions over three loaded JSON reports, no tenant file and no detector:

- ``before``: REAL-1's committed report (``real_data_check.json``);
- ``previous``: CTX-7's committed recheck (``real_data_recheck_ctx7.json``);
- ``current``: the recheck after HR-1 (``real_data_recheck_heating_rest.json``).

What it holds:

- ``pipe_keys``: the channels of REAL-1's inventory whose (role, quantity) is a
  heating-rest channel of ``src.config.SITE_HEATING_REST_CHANNELS``;
- ``channel_table``: per pipe channel the stuck_tolerant true / false / unclear /
  total of REAL-1, and per arm of the previous and the current recheck;
- ``true_coverage``: per arm, how many REAL-1 true stuck_tolerant episodes a
  current stuck_tolerant episode of the same binding still overlaps;
- ``summary``: Eugene's success test, computed, not judged;
- ``build_report`` and ``render_report``: the JSON and the Markdown.

The verdicts are REAL-1's, as written in the three files; nothing here
classifies an episode again. Every baseline is read from the reports.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from src import config
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr

ARMS = rr.ARMS
STUCK_ID = rr.STUCK_ID
VERDICTS = rdc.VERDICTS
SIDES: tuple[str, ...] = ("before", "previous", "current")

REPORT_KEYS: tuple[str, ...] = ("meta", "summary", "channel_table", "true_coverage")
SUMMARY_KEYS: tuple[str, ...] = (
    "pipe_false_previous", "pipe_false_now", "pipe_false_dropped", "pipe_true_previous", "pipe_true_now",
    "stuck_true_before", "stuck_true_covered", "all_true_covered",
)

LIMIT_CODE_DEFAULT = "the code default document is not the greenhouse's saved config"
LIMIT_PIPE_REST = (
    "a pipe probe that freezes while heating is not demanded cannot be told from a resting pipe by these readings "
    "(ADR-055 4.5)"
)
LIMIT_SUCCESS = "the success test is computed and reported; whether the drop is clear is Eugene's judgement"
LIMIT_FOLLOWUP_MET = (
    "the follow-up's met counts a REAL-1 true episode lost to the heating-rest rule as explained because a reason "
    "is stated (CTX-7's definition); true covered here counts only overlap"
)
LIMITS: tuple[str, ...] = (
    LIMIT_CODE_DEFAULT, rr.LIMIT_NEIGHBOUR_DAYS, LIMIT_PIPE_REST, LIMIT_SUCCESS, LIMIT_FOLLOWUP_MET,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _stuck(episodes: Iterable[Mapping[str, Any]], keys: Iterable[str] | None = None) -> list[Mapping[str, Any]]:
    wanted = None if keys is None else set(keys)
    return [e for e in episodes
            if e["detector"] == STUCK_ID and (wanted is None or e["binding_key"] in wanted)]


def _verdict_counts(episodes: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    eps = list(episodes)
    row = {v: sum(1 for e in eps if e["verdict"] == v) for v in VERDICTS}
    row["total"] = len(eps)
    return row


def _arm_episodes(report: Mapping[str, Any], arm: str) -> list[Mapping[str, Any]]:
    return list(report["arms"][arm]["episodes"])


# ---------------------------------------------------------------------------
# the parts
# ---------------------------------------------------------------------------


def pipe_keys(before: Mapping[str, Any]) -> list[str]:
    """Channel keys of REAL-1's inventory whose (role, quantity) is in SITE_HEATING_REST_CHANNELS, in its order."""
    rest = {tuple(x) for x in config.SITE_HEATING_REST_CHANNELS}
    return [str(c["channel_key"]) for c in before["channels"] if (c.get("role"), c.get("quantity")) in rest]


def channel_table(before: Mapping[str, Any], previous: Mapping[str, Any],
                  current: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Per pipe channel: stuck_tolerant verdict counts of REAL-1, and per arm of previous and current (all modes)."""
    rows = []
    for key in pipe_keys(before):
        rows.append({
            "binding_key": key,
            "before": _verdict_counts(_stuck(before["episodes"], [key])),
            "arms": {
                arm: {
                    "previous": _verdict_counts(_stuck(_arm_episodes(previous, arm), [key])),
                    "current": _verdict_counts(_stuck(_arm_episodes(current, arm), [key])),
                }
                for arm in ARMS
            },
        })
    return rows


def _not_covered_entry(e: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "detector": e["detector"],
        "binding_key": e["binding_key"],
        "onset": e["onset"],
        "end": e["end"],
        "duration_hours": e.get("duration_hours"),
        "rule": e.get("rule"),
    }


def _coverage(trues: Sequence[Mapping[str, Any]], now: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    covered, not_covered = 0, []
    for e in trues:
        if rr.overlapping(e, now):
            covered += 1
        else:
            not_covered.append(_not_covered_entry(e))
    return {"true_before": len(trues), "covered": covered, "not_covered": not_covered}


def true_coverage(before: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Per arm: REAL-1 true stuck_tolerant episodes overlapped by a current stuck_tolerant episode, all and pipes."""
    pipes = pipe_keys(before)
    trues = sorted((e for e in _stuck(before["episodes"]) if e["verdict"] == "true"),
                   key=lambda e: (e["binding_key"], e["onset"], e["end"]))
    pipe_trues = [e for e in trues if e["binding_key"] in pipes]
    out: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        now = _stuck(_arm_episodes(current, arm))
        out[arm] = {**_coverage(trues, now), "pipe": _coverage(pipe_trues, now)}
    return out


def summary(before: Mapping[str, Any], previous: Mapping[str, Any],
            current: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Eugene's success test per arm, every number read from the three reports."""
    pipes = pipe_keys(before)
    cov = true_coverage(before, current)
    out: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        prev = _verdict_counts(_stuck(_arm_episodes(previous, arm), pipes))
        now = _verdict_counts(_stuck(_arm_episodes(current, arm), pipes))
        c = cov[arm]
        out[arm] = {
            "pipe_false_previous": prev["false"],
            "pipe_false_now": now["false"],
            "pipe_false_dropped": now["false"] < prev["false"],
            "pipe_true_previous": prev["true"],
            "pipe_true_now": now["true"],
            "stuck_true_before": c["true_before"],
            "stuck_true_covered": c["covered"],
            "all_true_covered": c["covered"] == c["true_before"],
        }
    return out


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def build_report(before: Mapping[str, Any], previous: Mapping[str, Any], current: Mapping[str, Any],
                 paths: Mapping[str, str]) -> dict[str, Any]:
    """The HR-2 JSON. Same three reports, same bytes: no run time, date or host."""
    reports = {"before": before, "previous": previous, "current": current}
    report = {
        "meta": {
            "paths": {side: str(paths[side]) for side in SIDES},
            "commits": {side: (reports[side].get("meta") or {}).get("commit") for side in SIDES},
            "config_source": {side: (reports[side].get("meta") or {}).get("config_source") for side in SIDES},
            "limits": list(LIMITS),
        },
        "summary": summary(before, previous, current),
        "channel_table": channel_table(before, previous, current),
        "true_coverage": true_coverage(before, current),
    }
    found = rr.forbidden_keys(report)
    if found:
        raise RuntimeError(f"heating-rest check would hold a level or calibrated value: {found[:5]}")
    return report


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _fmt(x: Any) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.2f}"
    return str(x)


def _counts_cells(c: Mapping[str, int]) -> str:
    return f"{c['true']} | {c['false']} | {c['unclear']} | {c['total']}"


def render_report(report: Mapping[str, Any]) -> str:
    """The four parts of HR-2 STEP 3, in order; no conclusion, no recommendation."""
    lines = [
        "## Summary per arm, stuck_tolerant (counts summed over modes)",
        "",
        ("| arm | pipe false CTX-7 | pipe false now | pipe_false_dropped | pipe true CTX-7 | pipe true now | "
         "true REAL-1 | true covered now | all_true_covered | pipe true REAL-1 | pipe true covered now |"),
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, s in report["summary"].items():
        pipe = report["true_coverage"][arm]["pipe"]
        lines.append(
            f"| {arm} | {s['pipe_false_previous']} | {s['pipe_false_now']} | {_fmt(s['pipe_false_dropped'])} | "
            f"{s['pipe_true_previous']} | {s['pipe_true_now']} | {s['stuck_true_before']} | "
            f"{s['stuck_true_covered']} | {_fmt(s['all_true_covered'])} | {pipe['true_before']} | "
            f"{pipe['covered']} |")
    lines += [
        "",
        "## Pipe channels, stuck_tolerant (counts summed over modes)",
        "",
        "| channel | arm | side | true | false | unclear | total |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report["channel_table"]:
        key = _cell(r["binding_key"])
        lines.append(f"| {key} | | REAL-1 | {_counts_cells(r['before'])} |")
        for arm, sides in r["arms"].items():
            lines.append(f"| {key} | {arm} | CTX-7 | {_counts_cells(sides['previous'])} |")
            lines.append(f"| {key} | {arm} | now | {_counts_cells(sides['current'])} |")
    if not report["channel_table"]:
        lines.append("| none | | | | | | |")
    lines += [
        "",
        "## REAL-1 true stuck_tolerant episodes not covered now",
        "",
        "| arm | detector | binding_key | onset | end | duration h | rule |",
        "|---|---|---|---|---|---|---|",
    ]
    for arm, c in report["true_coverage"].items():
        if not c["not_covered"]:
            lines.append(f"| {arm} | none | | | | | |")
        for e in c["not_covered"]:
            lines.append(f"| {arm} | {e['detector']} | {_cell(e['binding_key'])} | {e['onset']} | {e['end']} | "
                         f"{_fmt(e['duration_hours'])} | {_cell(e['rule'])} |")
    lines += ["", "## Limits", ""]
    lines += [f"- {_cell(x)}" for x in report["meta"]["limits"]]
    lines.append("")
    return "\n".join(lines)
