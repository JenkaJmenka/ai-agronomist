"""The read of the humidity re-measure, fixed before the run (ADR-090 section 6, task HI-5).

Offline research only; nothing under ``src/`` imports this module. Pure
functions over three loaded JSON documents, no tenant file, no database, no
detector and no clock:

- ``reference`` ``R``: arm ``full`` of SN-11's committed recheck
  (``real_data_recheck_deficit_min_duration.json``);
- ``current`` ``C``: arm ``full`` of the HI-6 recheck of the build;
- ``inventory``: REAL-1's committed report (``real_data_check.json``), read only
  for ``channels``.

What it holds:

- ``humidity_key``: the one ``channel_key`` whose inventory ``quantity`` is
  ``relative_humidity``; none or more than one raises ``Blocked``;
- ``line_cleared``: ``f``, ``t``, ``u`` (reference false, true, unclear humidity
  ``stuck_tolerant`` episodes that no current episode overlaps) against the
  reference counts, with both Wilson 95 % intervals; ``met`` when the lower limit
  of ``f/n_false`` is strictly above the upper limit of ``t/n_true``;
- ``guard_no_new_span``: the current humidity episodes that overlap no
  reference humidity episode (idea B only clears);
- ``guard_others_unchanged``: every other ``stuck_tolerant`` binding and the
  ``pair_air_canopy`` episodes compared by (binding_key, onset, end); verdict
  changes on an equal span are listed and never fail the guard;
- ``beside``: facts shown and not read;
- ``build_read`` and ``render_markdown``: the JSON and the Markdown.

Every total is read from the documents; nothing here types a count. The
verdicts are the ones written in the files; nothing classifies an episode again.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from tests.research.injection.metrics import wilson_interval
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr

ARM = "full"
STUCK_ID = rr.STUCK_ID
PAIR_ID = rr.PAIR_ID
VERDICTS = rr.VERDICTS
HUMIDITY_QUANTITY = "relative_humidity"
ALERT_MODE = "alert"
ALERTING_STATE = "alerting"
VERDICT_FALSE = "false"
VERDICT_TRUE = "true"
VERDICT_UNCLEAR = "unclear"
MET = "met"
NOT_MET = "not met"

LINE_CLEARED = "cleared"
GUARD_NO_NEW_SPAN = "no_new_span"
GUARD_OTHERS_UNCHANGED = "others_unchanged"

REPORT_KEYS: tuple[str, ...] = ("meta", "word", "lines", "guards", "beside", "limits")

# ADR-090 section 6, "Limits of the read", one sentence per item, as written there.
# These are quoted text, not counts: no number here enters a computation.
LIMIT_ONE_SITE = "one site"
LIMIT_ONE_YEAR = "one year (2025 data shifted into 2026, §4)"
LIMIT_TRUE_EPISODES = "8 true episodes"
LIMIT_CIRCULAR = "verdicts by rules (circular, ADR-065 §1 finding 4)"
LIMIT_IN_SAMPLE = "in sample (§3 item 1)"
LIMITS: tuple[str, ...] = (LIMIT_ONE_SITE, LIMIT_ONE_YEAR, LIMIT_TRUE_EPISODES, LIMIT_CIRCULAR, LIMIT_IN_SAMPLE)

REASON_EMPTY_FALSE = "n_false is 0: the reference holds no false humidity episode"
REASON_EMPTY_TRUE = "n_true is 0: the reference holds no true humidity episode"
REASON_SEPARATED = "the lower Wilson 95 % limit of f/n_false is above the upper limit of t/n_true"
REASON_NOT_SEPARATED = "the lower Wilson 95 % limit of f/n_false is not above the upper limit of t/n_true"

SIDE_REFERENCE_ONLY = "reference only"
SIDE_CURRENT_ONLY = "current only"


class Blocked(Exception):
    """The read cannot run on these inputs (the CLI exits 3)."""


# ---------------------------------------------------------------------------
# inputs
# ---------------------------------------------------------------------------


def humidity_key(inventory: Mapping[str, Any]) -> str:
    """The one ``channel_key`` of ``inventory['channels']`` whose ``quantity`` is ``relative_humidity``."""
    keys = sorted({c["channel_key"] for c in inventory.get("channels") or []
                   if c.get("quantity") == HUMIDITY_QUANTITY})
    if len(keys) != 1:
        raise Blocked(f"blocked: expected one channel with quantity {HUMIDITY_QUANTITY!r} in the inventory's "
                      f"channels, found {len(keys)}: {keys}")
    return keys[0]


def arm_full(report: Mapping[str, Any]) -> Mapping[str, Any]:
    return report["arms"][ARM]


def episodes(report: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return list(arm_full(report).get("episodes") or [])


def of_binding(eps: Iterable[Mapping[str, Any]], detector: str, key: str) -> list[Mapping[str, Any]]:
    return [e for e in eps if e["detector"] == detector and e["binding_key"] == key]


def _span_key(e: Mapping[str, Any]) -> tuple[str, str, str]:
    return (e["binding_key"], rdc.iso(e["onset"]), rdc.iso(e["end"]))


def _span_item(e: Mapping[str, Any]) -> dict[str, Any]:
    return {"onset": rdc.iso(e["onset"]), "end": rdc.iso(e["end"])}


def _sorted_by_span(eps: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(eps, key=lambda e: (_span_key(e), str(e.get("verdict"))))


# ---------------------------------------------------------------------------
# line cleared
# ---------------------------------------------------------------------------


def uncovered(ref_eps: Sequence[Mapping[str, Any]], cur_eps: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Reference episodes that no current episode overlaps (``real_data_recheck.overlapping``)."""
    return [e for e in ref_eps if not rr.overlapping(e, cur_eps)]


def line_cleared(ref_hum: Sequence[Mapping[str, Any]], cur_hum: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Line ``cleared`` of ADR-090 section 6. Verdicts are the reference's; any current episode covers."""
    gone = uncovered(ref_hum, cur_hum)
    n = Counter(e.get("verdict") for e in ref_hum)
    cleared = Counter(e.get("verdict") for e in gone)
    f, n_false = cleared[VERDICT_FALSE], n[VERDICT_FALSE]
    t, n_true = cleared[VERDICT_TRUE], n[VERDICT_TRUE]
    u, n_unclear = cleared[VERDICT_UNCLEAR], n[VERDICT_UNCLEAR]
    lo_false, hi_false = wilson_interval(f, n_false)
    lo_true, hi_true = wilson_interval(t, n_true)
    if n_false == 0:
        word, reason = NOT_MET, REASON_EMPTY_FALSE
    elif n_true == 0:
        word, reason = NOT_MET, REASON_EMPTY_TRUE
    elif lo_false > hi_true:
        word, reason = MET, REASON_SEPARATED
    else:
        word, reason = NOT_MET, REASON_NOT_SEPARATED
    return {
        "f": f, "n_false": n_false,
        "t": t, "n_true": n_true,
        "u": u, "n_unclear": n_unclear,
        "interval_false": [lo_false, hi_false],
        "interval_true": [lo_true, hi_true],
        "word": word,
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# guards
# ---------------------------------------------------------------------------


def guard_no_new_span(ref_hum: Sequence[Mapping[str, Any]], cur_hum: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Current humidity episodes that overlap no reference humidity episode; holds when there are none."""
    new = uncovered(cur_hum, ref_hum)
    items = [_span_item(e) for e in _sorted_by_span(new)]
    return {"holds": not items, "count": len(items), "new_spans": items}


def _differences(detector: str, ref_eps: Sequence[Mapping[str, Any]],
                 cur_eps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    r = {_span_key(e) for e in ref_eps}
    c = {_span_key(e) for e in cur_eps}
    out = [{"detector": detector, "binding_key": k[0], "onset": k[1], "end": k[2], "side": SIDE_REFERENCE_ONLY}
           for k in r - c]
    out += [{"detector": detector, "binding_key": k[0], "onset": k[1], "end": k[2], "side": SIDE_CURRENT_ONLY}
            for k in c - r]
    return sorted(out, key=lambda d: (d["binding_key"], d["onset"], d["end"], d["side"]))


def _verdicts_by_span(eps: Iterable[Mapping[str, Any]]) -> dict[tuple[str, str, str], list[str]]:
    out: dict[tuple[str, str, str], list[str]] = {}
    for e in eps:
        out.setdefault(_span_key(e), []).append(str(e.get("verdict")))
    return {k: sorted(v) for k, v in out.items()}


def _verdict_changes(detector: str, ref_eps: Sequence[Mapping[str, Any]],
                     cur_eps: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    r, c = _verdicts_by_span(ref_eps), _verdicts_by_span(cur_eps)
    out = []
    for k in sorted(set(r) & set(c)):
        if r[k] != c[k]:
            out.append({"detector": detector, "binding_key": k[0], "onset": k[1], "end": k[2],
                        "reference_verdict": ", ".join(r[k]), "current_verdict": ", ".join(c[k])})
    return out


def guard_others_unchanged(ref_eps: Sequence[Mapping[str, Any]], cur_eps: Sequence[Mapping[str, Any]],
                           hum_key: str) -> dict[str, Any]:
    """Other stuck_tolerant bindings and pair_air_canopy: equal sets of (binding_key, onset, end)."""
    def others(eps: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        return [e for e in eps if e["detector"] == STUCK_ID and e["binding_key"] != hum_key]

    def pairs(eps: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
        return [e for e in eps if e["detector"] == PAIR_ID]

    stuck_diff = _differences(STUCK_ID, others(ref_eps), others(cur_eps))
    pair_diff = _differences(PAIR_ID, pairs(ref_eps), pairs(cur_eps))
    changes = (_verdict_changes(STUCK_ID, others(ref_eps), others(cur_eps))
               + _verdict_changes(PAIR_ID, pairs(ref_eps), pairs(cur_eps)))
    return {
        "holds": not stuck_diff and not pair_diff,
        "stuck_tolerant_differences": stuck_diff,
        "pair_air_canopy_differences": pair_diff,
        "verdict_changes_not_judged": changes,
    }


def word_of_read(cleared: Mapping[str, Any], no_new: Mapping[str, Any], others: Mapping[str, Any]) -> dict[str, Any]:
    """``met`` when line cleared is met and both guards hold; else ``not met`` with each failed part named."""
    failed = []
    if cleared["word"] != MET:
        failed.append(LINE_CLEARED)
    if not no_new["holds"]:
        failed.append(GUARD_NO_NEW_SPAN)
    if not others["holds"]:
        failed.append(GUARD_OTHERS_UNCHANGED)
    return {"word": NOT_MET if failed else MET, "failed": failed}


# ---------------------------------------------------------------------------
# beside, not read
# ---------------------------------------------------------------------------


def _verdict_counts(eps: Iterable[Mapping[str, Any]]) -> dict[str, int]:
    c = Counter(str(e.get("verdict")) for e in eps)
    out = {v: c.get(v, 0) for v in VERDICTS}
    for v in sorted(set(c) - set(VERDICTS)):
        out[v] = c[v]
    out["total"] = sum(c.values())
    return out


def beside(ref_hum: Sequence[Mapping[str, Any]], cur_hum: Sequence[Mapping[str, Any]],
           current: Mapping[str, Any]) -> dict[str, Any]:
    cur_stuck = [e for e in episodes(current) if e["detector"] == STUCK_ID]
    true_ref = _sorted_by_span(e for e in ref_hum if e.get("verdict") == VERDICT_TRUE)
    alerting = sorted(b["binding_key"] for b in arm_full(current).get("bindings") or []
                      if b.get("detector_id") == STUCK_ID and b.get("state") == ALERTING_STATE)
    return {
        "alerting_bindings": alerting,
        "alert_mode_episodes": sum(1 for e in cur_stuck if e.get("mode") == ALERT_MODE),
        "current_counts": {
            "humidity": _verdict_counts(cur_hum),
            "stuck_tolerant": _verdict_counts(cur_stuck),
        },
        "reference_true_humidity": [
            {**_span_item(e), "covered": "yes" if rr.overlapping(e, cur_hum) else "no"} for e in true_ref
        ],
    }


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def check_no_forbidden(report: Any) -> None:
    """Raise RuntimeError when the report holds a level or a calibrated value (``real_data_recheck.forbidden_keys``)."""
    found = rr.forbidden_keys(report)
    if found:
        raise RuntimeError(f"read would hold a level or calibrated value: {found[:5]}")


def build_read(reference: Mapping[str, Any], current: Mapping[str, Any], inventory: Mapping[str, Any],
               paths: Mapping[str, str]) -> dict[str, Any]:
    """The JSON of the read. ``paths`` holds ``reference``, ``current`` and ``inventory`` as given."""
    key = humidity_key(inventory)
    ref_eps, cur_eps = episodes(reference), episodes(current)
    ref_hum = of_binding(ref_eps, STUCK_ID, key)
    cur_hum = of_binding(cur_eps, STUCK_ID, key)
    cleared = line_cleared(ref_hum, cur_hum)
    no_new = guard_no_new_span(ref_hum, cur_hum)
    others = guard_others_unchanged(ref_eps, cur_eps, key)
    ref_meta, cur_meta = reference.get("meta") or {}, current.get("meta") or {}
    report = {
        "meta": {
            "inputs": {"reference": paths["reference"], "current": paths["current"],
                       "inventory": paths["inventory"]},
            "reference_commit": ref_meta.get("commit"),
            "current_commit": cur_meta.get("commit"),
            "current_config_source": cur_meta.get("config_source"),
            "humidity_key": key,
            "arm": ARM,
        },
        "word": word_of_read(cleared, no_new, others),
        "lines": {LINE_CLEARED: cleared},
        "guards": {GUARD_NO_NEW_SPAN: no_new, GUARD_OTHERS_UNCHANGED: others},
        "beside": beside(ref_hum, cur_hum, current),
        "limits": list(LIMITS),
    }
    assert tuple(report) == REPORT_KEYS
    check_no_forbidden(report)
    return report


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _num(x: float) -> str:
    return f"{x:.4f}"


def _yes(b: bool) -> str:
    return "yes" if b else "no"


def _span_rows(items: Sequence[Mapping[str, Any]], cols: Sequence[str]) -> list[str]:
    if not items:
        return ["none"]
    out = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    out += ["| " + " | ".join(_cell(i[c]) for c in cols) + " |" for i in items]
    return out


def _alerting_lines(b: Mapping[str, Any]) -> list[str]:
    names = ", ".join(b["alerting_bindings"]) or "none"
    return [f"- stuck_tolerant bindings of arm {ARM} in state `{ALERTING_STATE}`: {names}",
            f"- current stuck_tolerant episodes in mode `{ALERT_MODE}`: {b['alert_mode_episodes']}"]


def render_markdown(report: Mapping[str, Any]) -> str:
    meta, b = report["meta"], report["beside"]
    c = report["lines"][LINE_CLEARED]
    g_new = report["guards"][GUARD_NO_NEW_SPAN]
    g_oth = report["guards"][GUARD_OTHERS_UNCHANGED]
    out = ["# Season rest-level read (ADR-090 section 6)", ""]
    if b["alerting_bindings"] or b["alert_mode_episodes"]:
        out += ["## Alerting facts", ""] + _alerting_lines(b) + [""]
    w = report["word"]
    failed = ", ".join(w["failed"]) if w["failed"] else "none"
    out += ["## Word of the read", "", f"**{w['word']}** (failed parts: {failed})", "",
            f"Reference `{meta['inputs']['reference']}` (commit {meta['reference_commit']}), "
            f"current `{meta['inputs']['current']}` (commit {meta['current_commit']}, config source "
            f"{meta['current_config_source']}), inventory `{meta['inputs']['inventory']}`; arm `{meta['arm']}`, "
            f"humidity binding `{meta['humidity_key']}`.", ""]
    out += ["## Line cleared", "",
            "| side | cleared | reference count | Wilson 95 % low | Wilson 95 % high |",
            "|---|---|---|---|---|",
            f"| false | {c['f']} | {c['n_false']} | {_num(c['interval_false'][0])} | {_num(c['interval_false'][1])} |",
            f"| true | {c['t']} | {c['n_true']} | {_num(c['interval_true'][0])} | {_num(c['interval_true'][1])} |",
            f"| unclear (shown, not read) | {c['u']} | {c['n_unclear']} | | |",
            "", f"Line cleared: **{c['word']}**: {c['reason']}.", ""]
    out += ["## Guard no_new_span", "", f"Holds: **{_yes(g_new['holds'])}**; current humidity episodes that "
            f"overlap no reference humidity episode: {g_new['count']}.", ""]
    out += _span_rows(g_new["new_spans"], ("onset", "end")) + [""]
    out += ["## Guard others_unchanged", "", f"Holds: **{_yes(g_oth['holds'])}**.", "",
            "Differences of stuck_tolerant (bindings other than humidity):", ""]
    diff_cols = ("detector", "binding_key", "onset", "end", "side")
    out += _span_rows(g_oth["stuck_tolerant_differences"], diff_cols) + ["", "Differences of pair_air_canopy:", ""]
    out += _span_rows(g_oth["pair_air_canopy_differences"], diff_cols)
    out += ["", "Verdict changes on an equal span (listed, not judged; they do not fail the guard):", ""]
    out += _span_rows(g_oth["verdict_changes_not_judged"],
                      ("detector", "binding_key", "onset", "end", "reference_verdict", "current_verdict")) + [""]
    out += ["## Beside, not read", "", "Current counts by verdict:", "",
            "| episodes | " + " | ".join(b["current_counts"]["stuck_tolerant"]) + " |",
            "|---|" + "---|" * len(b["current_counts"]["stuck_tolerant"])]
    for name in ("humidity", "stuck_tolerant"):
        row = b["current_counts"][name]
        out.append(f"| {name} | " + " | ".join(str(row.get(k, 0)) for k in b["current_counts"]["stuck_tolerant"])
                   + " |")
    out += ["", "Reference true humidity episodes:", ""]
    out += _span_rows(b["reference_true_humidity"], ("onset", "end", "covered")) + ["", "Alerting:", ""]
    out += _alerting_lines(b) + ["", "## Limits of the read", ""]
    out += [f"- {s}" for s in report["limits"]]
    return "\n".join(out) + "\n"
