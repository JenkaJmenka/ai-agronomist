"""stuck_tolerant noise per channel and true episodes kept, from committed recheck files (ADR-061 section 6, SN-5).

Offline research only; nothing under ``src/`` imports this module. Pure
functions over loaded JSON reports, no tenant file and no detector:

- ``before``: REAL-1's committed report (``real_data_check.json``): its
  ``episodes`` and ``channels``;
- ``references``: an ordered mapping name -> recheck report (by default
  ``ctx7`` = CTX-7's recheck and ``heating_rest`` = the result of pull
  request 296);
- ``current``: the recheck being read.

Only ``stuck_tolerant`` is read. What it holds:

- ``stuck_keys``: every binding key with a stuck_tolerant episode on any side
  and arm;
- ``min_duration_by_key``: per channel of REAL-1's inventory, the minimum
  duration of ``src.config.SITE_STUCK_MIN_DURATION_HOURS`` for its declared
  quantity (ADR-061 D2), None when it has none;
- ``channel_table``: per stuck key the true / false / unclear / total of REAL-1
  and, per arm, of each reference and of current;
- ``true_kept``: per arm and side, how many of the side's true episodes a
  current episode of the same binding overlaps, per channel, and every one not
  covered with its duration against its minimum;
- ``binding_states``: per arm the state of each current stuck_tolerant binding
  and its episodes per mode;
- ``summary``, ``build_report`` and ``render_report``: the JSON and Markdown.

The verdicts are REAL-1's, as written in the files; nothing here classifies an
episode again. Every baseline is read from the reports.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from src import config
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr

ARMS = rr.ARMS
MODES = rr.MODES
STUCK_ID = rr.STUCK_ID
VERDICTS = rdc.VERDICTS
BEFORE = "before"
CURRENT = "current"
ALERT_MODE_EPISODES = "alert_mode_episodes"
# Names a reference cannot take: they are the other sides and the summary's own key.
RESERVED_NAMES: frozenset[str] = frozenset({BEFORE, CURRENT, ALERT_MODE_EPISODES})

REPORT_KEYS: tuple[str, ...] = ("meta", "summary", "channel_table", "true_kept", "binding_states")

LIMIT_CODE_DEFAULT = "the code default document is not the greenhouse's saved config"
LIMIT_OVERLAP = "true kept counts overlap by a current episode of the same binding, whatever that episode's verdict"
LIMIT_IN_SAMPLE = (
    "the minimum duration of ADR-061 D2 was chosen on this tenant file, so this measurement is in-sample for it"
)
LIMIT_PHYSICAL = "a moisture probe stuck at exactly its physical limit is not flagged by stuck_tolerant since ADR-061 D1"
LIMIT_JUDGEMENT = "the figures are reported; whether the trade is acceptable is Eugene's judgement"
LIMITS: tuple[str, ...] = (
    LIMIT_CODE_DEFAULT, rr.LIMIT_NEIGHBOUR_DAYS, LIMIT_OVERLAP, LIMIT_IN_SAMPLE, LIMIT_PHYSICAL, LIMIT_JUDGEMENT,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _check_names(references: Mapping[str, Any]) -> list[str]:
    names = list(references)
    clash = sorted(set(names) & RESERVED_NAMES)
    if clash:
        raise ValueError(f"reference names {clash} are reserved")
    return names


def _stuck(episodes: Iterable[Mapping[str, Any]], key: str | None = None) -> list[Mapping[str, Any]]:
    return [e for e in episodes if e["detector"] == STUCK_ID and (key is None or e["binding_key"] == key)]


def _arm_stuck(report: Mapping[str, Any], arm: str, key: str | None = None) -> list[Mapping[str, Any]]:
    return _stuck(report["arms"][arm]["episodes"], key)


def _verdict_counts(episodes: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    eps = list(episodes)
    row = {v: sum(1 for e in eps if e["verdict"] == v) for v in VERDICTS}
    row["total"] = len(eps)
    return row


def _sorted(episodes: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(episodes, key=lambda e: (e["binding_key"], e["onset"], e["end"]))


def _true(episodes: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return _sorted(e for e in _stuck(episodes) if e["verdict"] == "true")


# ---------------------------------------------------------------------------
# the parts
# ---------------------------------------------------------------------------


def stuck_keys(before: Mapping[str, Any], references: Mapping[str, Mapping[str, Any]],
               current: Mapping[str, Any]) -> list[str]:
    """Sorted union of binding_key over the stuck_tolerant episodes of every side and arm."""
    keys = {e["binding_key"] for e in _stuck(before["episodes"])}
    for rep in [*references.values(), current]:
        for arm in ARMS:
            keys |= {e["binding_key"] for e in _arm_stuck(rep, arm)}
    return sorted(keys)


def min_duration_by_key(before: Mapping[str, Any]) -> dict[str, float | None]:
    """Per channel of REAL-1's inventory: SITE_STUCK_MIN_DURATION_HOURS of its declared quantity, else None."""
    table = config.SITE_STUCK_MIN_DURATION_HOURS
    return {str(c["channel_key"]): table.get(c.get("quantity")) for c in before["channels"]}


def channel_table(before: Mapping[str, Any], references: Mapping[str, Mapping[str, Any]],
                  current: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Per stuck key: REAL-1's verdict counts, and per arm each reference's and current's (modes summed)."""
    names = _check_names(references)
    rows = []
    for key in stuck_keys(before, references, current):
        rows.append({
            "binding_key": key,
            BEFORE: _verdict_counts(_stuck(before["episodes"], key)),
            "arms": {
                arm: {
                    "references": {n: _verdict_counts(_arm_stuck(references[n], arm, key)) for n in names},
                    CURRENT: _verdict_counts(_arm_stuck(current, arm, key)),
                }
                for arm in ARMS
            },
        })
    return rows


def _shorter(duration: Any, minimum: Any) -> bool | None:
    if minimum is None:
        return None
    return bool(duration < minimum)


def _not_covered_entry(e: Mapping[str, Any], minimum: float | None) -> dict[str, Any]:
    return {
        "binding_key": e["binding_key"],
        "onset": e["onset"],
        "end": e["end"],
        "duration_hours": e.get("duration_hours"),
        "rule": e.get("rule"),
        "level_position": (e.get("measures") or {}).get("level_position"),
        "min_duration_hours": minimum,
        "shorter_than_min_duration": _shorter(e.get("duration_hours"), minimum),
    }


def _kept(trues: Sequence[Mapping[str, Any]], now: Sequence[Mapping[str, Any]], keys: Sequence[str],
          minimum: Mapping[str, float | None]) -> dict[str, Any]:
    by_channel = {k: {"true": 0, "covered": 0} for k in keys}
    covered, not_covered = 0, []
    for e in trues:
        row = by_channel.setdefault(e["binding_key"], {"true": 0, "covered": 0})
        row["true"] += 1
        if rr.overlapping(e, now):
            covered += 1
            row["covered"] += 1
        else:
            not_covered.append(_not_covered_entry(e, minimum.get(e["binding_key"])))
    return {"true": len(trues), "covered": covered, "by_channel": by_channel, "not_covered": not_covered}


def true_kept(before: Mapping[str, Any], references: Mapping[str, Mapping[str, Any]],
              current: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Per arm and side (before, then each reference): the side's true episodes a current one still overlaps."""
    names = _check_names(references)
    keys = stuck_keys(before, references, current)
    minimum = min_duration_by_key(before)
    before_trues = _true(before["episodes"])
    out: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        now = _arm_stuck(current, arm)
        sides = {BEFORE: _kept(before_trues, now, keys, minimum)}
        for n in names:
            sides[n] = _kept(_true(references[n]["arms"][arm]["episodes"]), now, keys, minimum)
        out[arm] = sides
    return out


def binding_states(current: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Per arm: each stuck_tolerant binding of current with its state, the two ADR-061 facts and episodes per mode."""
    out: dict[str, list[dict[str, Any]]] = {}
    for arm in ARMS:
        a = current["arms"][arm]
        eps = _stuck(a["episodes"])
        rows = []
        for b in a.get("bindings") or []:
            if b.get("detector_id") != STUCK_ID:
                continue
            key = b["binding_key"]
            rows.append({
                "binding_key": key,
                "state": b.get("state"),
                "state_reason": b.get("state_reason"),
                "params_has_limit_always": b.get("params_has_limit_always"),
                "params_has_min_duration": b.get("params_has_min_duration"),
                "episodes_per_mode": {
                    m: sum(1 for e in eps if e["binding_key"] == key and e.get("mode") == m) for m in MODES
                },
            })
        out[arm] = rows
    return out


def summary(before: Mapping[str, Any], references: Mapping[str, Mapping[str, Any]],
            current: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Per arm: stuck_tolerant counts of every side, true and covered of before and each reference, alert episodes."""
    names = _check_names(references)
    kept = true_kept(before, references, current)
    before_counts = _verdict_counts(_stuck(before["episodes"]))
    out: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        k = kept[arm]
        row: dict[str, Any] = {BEFORE: {**before_counts, "true": k[BEFORE]["true"], "covered": k[BEFORE]["covered"]}}
        for n in names:
            row[n] = {**_verdict_counts(_arm_stuck(references[n], arm)), "true": k[n]["true"], "covered": k[n]["covered"]}
        now = _arm_stuck(current, arm)
        row[CURRENT] = _verdict_counts(now)
        row[ALERT_MODE_EPISODES] = sum(1 for e in now if e.get("mode") == "alert")
        out[arm] = row
    return out


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def build_report(before: Mapping[str, Any], references: Mapping[str, Mapping[str, Any]],
                 current: Mapping[str, Any], paths: Mapping[str, str]) -> dict[str, Any]:
    """The SN-5 JSON. Same reports, same bytes: no run time, date or host."""
    names = _check_names(references)
    reports: dict[str, Mapping[str, Any]] = {BEFORE: before, **{n: references[n] for n in names}, CURRENT: current}
    sides = list(reports)
    minimum = min_duration_by_key(before)
    report = {
        "meta": {
            "paths": {s: str(paths[s]) for s in sides},
            "commits": {s: (reports[s].get("meta") or {}).get("commit") for s in sides},
            "config_source": {s: (reports[s].get("meta") or {}).get("config_source") for s in sides},
            "references": names,
            "min_duration_by_key": {k: minimum.get(k) for k in stuck_keys(before, references, current)},
            "limits": list(LIMITS),
        },
        "summary": summary(before, references, current),
        "channel_table": channel_table(before, references, current),
        "true_kept": true_kept(before, references, current),
        "binding_states": binding_states(current),
    }
    found = rr.forbidden_keys(report)
    if found:
        raise RuntimeError(f"stuck noise check would hold a level or calibrated value: {found[:5]}")
    return report


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _cell(text: Any) -> str:
    return _fmt(text).replace("|", "\\|").replace("\n", " ")


def _fmt(x: Any) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "yes" if x else "no"
    return str(x)


def _label(side: str) -> str:
    return {BEFORE: "REAL-1", CURRENT: "now"}.get(side, side)


def _counts_cells(c: Mapping[str, int]) -> str:
    return f"{c['true']} | {c['false']} | {c['unclear']} | {c['total']}"


def _table(header: Sequence[str]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]


def render_report(report: Mapping[str, Any]) -> str:
    """The seven parts of SN-5 STEP 1, in order; no conclusion, no recommendation."""
    names = list(report["meta"]["references"])
    sides = [BEFORE, *names]
    lines = ["## Summary per arm, stuck_tolerant (counts summed over modes)", ""]
    lines += _table(["arm", "side", "true", "false", "unclear", "total", "true covered now", "alert-mode episodes"])
    for arm, s in report["summary"].items():
        for side in sides:
            lines.append(f"| {arm} | {_cell(_label(side))} | {_counts_cells(s[side])} | {s[side]['covered']} | |")
        lines.append(f"| {arm} | now | {_counts_cells(s[CURRENT])} | | {s[ALERT_MODE_EPISODES]} |")

    lines += ["", "## False episodes per channel, stuck_tolerant (counts summed over modes)", ""]
    lines += _table(["channel", "arm", "REAL-1", *names, "now"])
    for r in report["channel_table"]:
        for arm, a in r["arms"].items():
            refs = " | ".join(str(a["references"][n]["false"]) for n in names)
            refs = f" {refs} |" if names else ""
            lines.append(f"| {_cell(r['binding_key'])} | {arm} | {r[BEFORE]['false']} |{refs} {a[CURRENT]['false']} |")
    if not report["channel_table"]:
        lines.append("| none |" + " |" * (len(names) + 3))

    lines += ["", "## Channel table, stuck_tolerant (counts summed over modes)", ""]
    lines += _table(["channel", "arm", "side", "true", "false", "unclear", "total"])
    for r in report["channel_table"]:
        key = _cell(r["binding_key"])
        lines.append(f"| {key} | | REAL-1 | {_counts_cells(r[BEFORE])} |")
        for arm, a in r["arms"].items():
            for n in names:
                lines.append(f"| {key} | {arm} | {_cell(n)} | {_counts_cells(a['references'][n])} |")
            lines.append(f"| {key} | {arm} | now | {_counts_cells(a[CURRENT])} |")
    if not report["channel_table"]:
        lines.append("| none | | | | | | |")

    lines += ["", "## True episodes kept now, per arm, side and channel", ""]
    lines += _table(["arm", "side", "channel", "true", "covered"])
    for arm, by_side in report["true_kept"].items():
        for side, k in by_side.items():
            lines.append(f"| {arm} | {_cell(_label(side))} | all | {k['true']} | {k['covered']} |")
            for key, c in k["by_channel"].items():
                lines.append(f"| {arm} | {_cell(_label(side))} | {_cell(key)} | {c['true']} | {c['covered']} |")

    lines += ["", "## True episodes not covered now", ""]
    lines += _table(["arm", "side", "channel", "onset", "end", "duration h", "rule", "level_position",
                     "min duration h", "shorter than min"])
    for arm, by_side in report["true_kept"].items():
        for side, k in by_side.items():
            if not k["not_covered"]:
                lines.append(f"| {arm} | {_cell(_label(side))} | none | | | | | | | |")
            for e in k["not_covered"]:
                lines.append(
                    f"| {arm} | {_cell(_label(side))} | {_cell(e['binding_key'])} | {e['onset']} | {e['end']} | "
                    f"{_cell(e['duration_hours'])} | {_cell(e['rule'])} | {_cell(e['level_position'])} | "
                    f"{_cell(e['min_duration_hours'])} | {_cell(e['shorter_than_min_duration'])} |")

    lines += ["", "## Binding states now, stuck_tolerant", ""]
    lines += _table(["arm", "channel", "state", "state_reason", "params_has_limit_always", "params_has_min_duration",
                     *(f"{m} episodes" for m in MODES)])
    for arm, rows in report["binding_states"].items():
        if not rows:
            lines.append(f"| {arm} | none |" + " |" * (4 + len(MODES)))
        for b in rows:
            per_mode = " | ".join(str(b["episodes_per_mode"][m]) for m in MODES)
            lines.append(
                f"| {arm} | {_cell(b['binding_key'])} | {_cell(b['state'])} | {_cell(b['state_reason'])} | "
                f"{_cell(b['params_has_limit_always'])} | {_cell(b['params_has_min_duration'])} | {per_mode} |")

    lines += ["", "## Limits", ""]
    lines += [f"- {_cell(x)}" for x in report["meta"]["limits"]]
    lines.append("")
    return "\n".join(lines)
