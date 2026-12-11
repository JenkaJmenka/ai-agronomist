"""The CTX-5 recheck repeated after CTX-6: previous against current per arm (ADR-048 section 9.6, task CTX-7).

Offline research only; nothing under ``src/`` imports this module. Pure
functions over three loaded JSON reports, no tenant file and no detector:

- ``before``: REAL-1's committed report (``real_data_check.json``);
- ``previous``: CTX-5's committed recheck (``real_data_recheck.json``);
- ``current``: a recheck of this code (same runner, ``real_data_recheck_ctx7.json``).

What it holds:

- ``counts_side_by_side``: per arm, detector and mode the counts of both rechecks;
- ``stuck_season_ignored``: whether the stuck_tolerant episodes of the arms with a
  season map equal those of the arms without one (ADR-048 9.2 / 9.3);
- ``pair_unchanged_vs_previous``: whether the pair_air_canopy episodes of each arm
  equal CTX-5's (only when both runs used the same document);
- ``not_true_now``: every REAL-1 true episode that, in at least one arm, has no
  overlapping current episode with verdict true, with a kind and a reason per arm;
- ``success``: Eugene's test for stuck_tolerant, computed, not judged;
- ``build_followup`` and ``render_followup``: the JSON and the Markdown.

The verdicts are REAL-1's, as written in the three files; nothing here
classifies an episode again. A note (``NOTES``) is free text beside an entry and
never changes a count, a kind or a reason.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr

ARMS = rr.ARMS
STUCK_ID = rr.STUCK_ID
PAIR_ID = rr.PAIR_ID
DETECTOR_IDS = rr.DETECTOR_IDS
MODES = rr.MODES
VERDICTS = rr.VERDICTS

KIND_LOST = "lost"
KIND_SAME_SPAN = "same_span_verdict_changed"
KIND_OVERLAPPED = "overlapped_not_true"
KINDS: tuple[str, ...] = (KIND_LOST, KIND_SAME_SPAN, KIND_OVERLAPPED)

FOLLOWUP_KEYS: tuple[str, ...] = (
    "meta", "counts", "stuck_season_ignored", "pair_unchanged_vs_previous", "not_true_now", "success",
    "how_to_saved_config",
)
EPISODE_KEY_FIELDS: tuple[str, ...] = ("binding_key", "onset", "end", "mode")

LIMIT_SUCCESS_REASON = (
    "the success test counts a REAL-1 true episode as explained when a reason is stated; whether a reason is good "
    "enough is the reader's judgement"
)

HOW_TO_SAVED_CONFIG: tuple[str, ...] = (
    ("1. Export the stored row: the config_json of the operational_config row of the greenhouse (its tenant and "
    "greenhouse). The API's GET operational config returns that row merged with the code defaults and names the "
    "overridden keys in `sources`. If there is no row, or day_window and season_map are both `default` there, "
    "production behaves as arm no_config for those parts and no extra run is needed."),
    ("2. Save the exported JSON object to a file outside the repository (the runner refuses a path inside it). Never "
    "commit it."),
    "3. Run the recheck with it, then this follow-up on the result:",
    ("   `REAL_CHECK_OPERATIONAL_CONFIG=<file outside the repository> PASS1_TENANT_CSV=<tenant file> "
    "scripts/agents/venv-python.sh -m tests.research.product.run_real_data_recheck --out <recheck.json>`"),
    ("   `scripts/agents/venv-python.sh -m tests.research.product.run_recheck_followup --current <recheck.json> "
    "--out <followup.json>`"),
    ("4. The runs compared in part 1 used the document their config_source names: `code default` is "
    "default_operational_config(), not the greenhouse's saved config; `file` is the file named by "
    "REAL_CHECK_OPERATIONAL_CONFIG."),
)

# Engineer's notes on REAL-1 true episodes that are not true now, keyed by
# rdc.note_key(detector, binding_key, onset). Written after reading the
# committed follow-up; a note never changes a count, a kind or a reason.
def _note_ref_zero(channel: str, windows_before: int, windows_now: str) -> str:
    return (
        f"Same in all four arms. In REAL-1 only {windows_before} reference windows were valid: the multi-day "
        f"{channel} episodes from 2026-11-24 to 2026-12-25 covered the neighbouring days. Those episodes are gone "
        f"or cut to daytime parts now (CTX-5 attributes this to the light rule, ADR-048 D5), so {windows_now} "
        "reference windows count, and their median spread is 0: the same hours on the other days are as flat. "
        "flat_ratio is then null and S5 (no comparable days) applies before S6."
    )


_NOTE_HD_NOV21 = (
    "Same in all four arms. Reference windows went from 5 to 10 once the multi-day measured_hd episodes from "
    "2026-11-24 no longer cover the following days; flat_ratio went from 0.13 to 0.26, just above the S6 limit "
    "of 0.25, so S7 (flatter than usual, but not clearly) applies."
)
_PAIR_KEY = "temperature|measured_plant_temp"
_NOTE_PAIR_P2 = (
    "As in CTX-5, the same arms. The overlapping episode is longer than the REAL-1 one and fewer than 5 of its "
    "reference windows are valid, so excess_in_ref_sd is null and P2 (no comparable days) applies."
)
_PAIR_NEW: dict[str, str] = {
    "2026-02-26T12:10:00+00:00": (
        "As in CTX-5, the same arms. Same span; excess_in_ref_sd went from -5.8 to -2.9, between the P3 limit 2.0 "
        "and the P4 limit 3.0, so P5."
    ),
    "2026-05-23T20:45:00+00:00": (
        "As in CTX-5, the same arms. The episode now starts 65 min later and is shorter; its excess_in_ref_sd is "
        "-2.6 (REAL-1: -3.9), between the P3 and P4 limits, so P5."
    ),
    "2026-11-15T16:45:00+00:00": _NOTE_PAIR_P2,
    "2026-11-16T12:45:00+00:00": _NOTE_PAIR_P2,
    "2026-12-12T12:45:00+00:00": _NOTE_PAIR_P2,
}
NOTES: dict[str, str] = {
    # CTX-5's notes on pair_air_canopy episodes: the pair episodes are unchanged (pair_unchanged_vs_previous).
    **{k: v for k, v in rr.NOTES.items() if k.startswith(f"{PAIR_ID}|")},
    **{f"{PAIR_ID}|{_PAIR_KEY}|{onset}": text for onset, text in _PAIR_NEW.items()},
    f"{STUCK_ID}|humidity|2026-12-25T20:55:00+00:00": _note_ref_zero("humidity", 3, "10"),
    f"{STUCK_ID}|humidity|2026-12-25T23:35:00+00:00": _note_ref_zero("humidity", 3, "10"),
    f"{STUCK_ID}|humidity|2026-12-26T21:35:00+00:00": _note_ref_zero("humidity", 3, "9"),
    f"{STUCK_ID}|humidity|2026-12-26T23:55:00+00:00": _note_ref_zero("humidity", 3, "9"),
    f"{STUCK_ID}|humidity|2026-12-28T22:35:00+00:00": _note_ref_zero("humidity", 3, "7"),
    f"{STUCK_ID}|measured_hd|2026-11-21T21:05:00+00:00": _NOTE_HD_NOV21,
    f"{STUCK_ID}|measured_hd|2026-12-26T00:05:00+00:00": _note_ref_zero("measured_hd", 5, "12"),
    f"{STUCK_ID}|measured_hd|2026-12-26T04:50:00+00:00": _note_ref_zero("measured_hd", 5, "12"),
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def _arm_episodes(report: Mapping[str, Any], arm: str) -> list[Mapping[str, Any]]:
    return list(report["arms"][arm]["episodes"])


def _row_counts(rows: Iterable[Mapping[str, Any]], detector: str, mode: str) -> dict[str, int]:
    for r in rows:
        if r["detector"] == detector and r["mode"] == mode:
            return {v: int(r[v]) for v in (*VERDICTS, "total")}
    return {v: 0 for v in (*VERDICTS, "total")}


def _summed(rows: Iterable[Mapping[str, Any]], detector: str, verdict: str) -> int:
    return sum(int(r[verdict]) for r in rows if r["detector"] == detector)


def _key_dicts(keys: Iterable[tuple[str, str, str, str]]) -> list[dict[str, str]]:
    return [dict(zip(EPISODE_KEY_FIELDS, k)) for k in sorted(keys)]


# ---------------------------------------------------------------------------
# the parts
# ---------------------------------------------------------------------------


def counts_side_by_side(previous: Mapping[str, Any], current: Mapping[str, Any]) -> list[dict[str, Any]]:
    """One row per arm, detector and mode (rr.ARMS order) with the counts of both rechecks."""
    rows = []
    for arm in ARMS:
        prev_rows = previous["arms"][arm]["counts"]
        cur_rows = current["arms"][arm]["counts"]
        for det in DETECTOR_IDS:
            for mode in MODES:
                rows.append({
                    "arm": arm, "detector": det, "mode": mode,
                    "previous": _row_counts(prev_rows, det, mode),
                    "current": _row_counts(cur_rows, det, mode),
                })
    return rows


def episode_keys(arm_report: Mapping[str, Any], detector: str) -> set[tuple[str, str, str, str]]:
    """(binding_key, onset, end, mode) of every episode of ``detector`` in one arm."""
    return {(e["binding_key"], e["onset"], e["end"], e["mode"])
            for e in arm_report["episodes"] if e["detector"] == detector}


def _pair_diff(a_name: str, a: set, b_name: str, b: set) -> dict[str, list[dict[str, str]]]:
    return {f"only_{a_name}": _key_dicts(a - b), f"only_{b_name}": _key_dicts(b - a)}


def stuck_season_ignored(current: Mapping[str, Any]) -> dict[str, Any]:
    """Whether a season map changes stuck_tolerant: season_map_only vs no_config, full vs day_window_only."""
    arms = current["arms"]
    sm, nc = episode_keys(arms["season_map_only"], STUCK_ID), episode_keys(arms["no_config"], STUCK_ID)
    fu, dw = episode_keys(arms["full"], STUCK_ID), episode_keys(arms["day_window_only"], STUCK_ID)
    return {
        "season_map_only_equals_no_config": sm == nc,
        "full_equals_day_window_only": fu == dw,
        "season_map_only_vs_no_config": _pair_diff("season_map_only", sm, "no_config", nc),
        "full_vs_day_window_only": _pair_diff("full", fu, "day_window_only", dw),
    }


def comparable(previous: Mapping[str, Any], current: Mapping[str, Any]) -> bool:
    """Both rechecks stored the same document (config_source and document equal)."""
    pm, cm = previous.get("meta") or {}, current.get("meta") or {}
    return pm.get("config_source") == cm.get("config_source") and pm.get("document") == cm.get("document")


def pair_unchanged_vs_previous(previous: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any] | None:
    """Per arm, whether the pair_air_canopy episodes equal CTX-5's; None when the documents differ."""
    if not comparable(previous, current):
        return None
    out: dict[str, Any] = {}
    for arm in ARMS:
        p = episode_keys(previous["arms"][arm], PAIR_ID)
        c = episode_keys(current["arms"][arm], PAIR_ID)
        out[arm] = {"unchanged": p == c, **_pair_diff("previous", p, "current", c)}
    return out


def _true_lost_reason(current: Mapping[str, Any], e: Mapping[str, Any]) -> str:
    for x in current.get("true_lost") or []:
        if (x["detector"], x["binding_key"], x["onset"]) == (e["detector"], e["binding_key"], e["onset"]):
            return str(x.get("reason") or "")
    return "UNEXPECTED: no overlapping episode now, and no entry in the current report's true_lost"


def _binding_count(episodes: Iterable[Mapping[str, Any]], detector: str, binding_key: str) -> int:
    return sum(1 for x in episodes if x["detector"] == detector and x["binding_key"] == binding_key)


def _kind_and_reason(
    e: Mapping[str, Any], hits: Sequence[Mapping[str, Any]], arm: str, arm_episodes: Sequence[Mapping[str, Any]],
    before_episodes: Sequence[Mapping[str, Any]], current: Mapping[str, Any],
) -> tuple[str, str]:
    if not hits:
        return KIND_LOST, _true_lost_reason(current, e)
    same = [h for h in hits if h["onset"] == e["onset"] and h["end"] == e["end"]]
    if same:
        h = same[0]
        n_before = _binding_count(before_episodes, e["detector"], e["binding_key"])
        n_arm = _binding_count(arm_episodes, e["detector"], e["binding_key"])
        return KIND_SAME_SPAN, (
            f"same span, verdict now {h['verdict']} by {h.get('rule')} (REAL-1: true by {e.get('rule')}); "
            f"episodes of the binding: REAL-1 {n_before}, this arm {n_arm}"
        )
    parts = [f"{h['onset']} to {h['end']}: {h['verdict']} by {h.get('rule')}"
             for h in sorted(hits, key=lambda x: (x["onset"], x["end"]))]
    return KIND_OVERLAPPED, "overlapped only by " + "; ".join(parts)


def not_true_now(before: Mapping[str, Any], current: Mapping[str, Any],
                 notes: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """REAL-1 true episodes without an overlapping true current episode in at least one arm, kind and reason per arm."""
    notes = NOTES if notes is None else notes
    before_eps = list(before["episodes"])
    trues = sorted((e for e in before_eps if e["verdict"] == "true" and e["detector"] in DETECTOR_IDS),
                   key=lambda e: (DETECTOR_IDS.index(e["detector"]), e["binding_key"], e["onset"], e["end"]))
    out = []
    for e in trues:
        arms: list[str] = []
        per_arm: dict[str, dict[str, str]] = {}
        for arm in ARMS:
            arm_eps = _arm_episodes(current, arm)
            hits = rr.overlapping(e, arm_eps)
            if any(h["verdict"] == "true" for h in hits):
                continue
            kind, reason = _kind_and_reason(e, hits, arm, arm_eps, before_eps, current)
            arms.append(arm)
            per_arm[arm] = {"kind": kind, "reason": reason}
        if not arms:
            continue
        out.append({
            "detector": e["detector"],
            "binding_key": e["binding_key"],
            "channels": list(e.get("channels") or []),
            "onset": e["onset"],
            "end": e["end"],
            "duration_hours": e.get("duration_hours"),
            "mode_before": e.get("mode"),
            "rule": e.get("rule"),
            "deciding": rdc.deciding_numbers({"detector": e["detector"], "measures": e.get("measures") or {}}),
            "arms": arms,
            "per_arm": per_arm,
            "note": notes.get(rdc.note_key(e["detector"], e["binding_key"], e["onset"]), ""),
        })
    return out


def success(before: Mapping[str, Any], current: Mapping[str, Any],
            not_true: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Eugene's test per arm for stuck_tolerant, counts summed over modes; the baseline is read from ``before``."""
    false_before = _summed(before["counts"], STUCK_ID, "false")
    true_before = _summed(before["counts"], STUCK_ID, "true")
    out: dict[str, dict[str, Any]] = {}
    for arm in ARMS:
        rows = current["arms"][arm]["counts"]
        false_now = _summed(rows, STUCK_ID, "false")
        true_now = _summed(rows, STUCK_ID, "true")
        entries = [x for x in not_true if x["detector"] == STUCK_ID and arm in x["arms"]]
        with_reason = sum(1 for x in entries if str(x["per_arm"][arm].get("reason") or "").strip())
        false_ok = false_now <= false_before
        true_ok = true_now >= true_before - with_reason
        out[arm] = {
            "false_before": false_before, "true_before": true_before,
            "false_now": false_now, "true_now": true_now,
            "false_ok": false_ok,
            "not_true_now": len(entries), "with_reason": with_reason,
            "true_ok": true_ok,
            "met": bool(false_ok and true_ok),
        }
    return out


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------


def build_followup(before: Mapping[str, Any], previous: Mapping[str, Any], current: Mapping[str, Any],
                   paths: Mapping[str, str], notes: Mapping[str, str] | None = None) -> dict[str, Any]:
    """The follow-up JSON. Same three reports, same bytes: no run time, date or host."""
    is_comparable = comparable(previous, current)
    prev_source = (previous.get("meta") or {}).get("config_source")
    cur_source = (current.get("meta") or {}).get("config_source")
    limits = [rr.LIMIT_NEIGHBOUR_DAYS]
    for side, src in (("previous", prev_source), ("current", cur_source)):
        if src == "code default":
            limits.append(f"{side}: {rr.LIMIT_CODE_DEFAULT}")
    limits.append(LIMIT_SUCCESS_REASON)
    not_true = not_true_now(before, current, notes)
    followup = {
        "meta": {
            "paths": {side: str(paths[side]) for side in ("before", "previous", "current")},
            "commits": {
                "before": (before.get("meta") or {}).get("commit"),
                "previous": (previous.get("meta") or {}).get("commit"),
                "current": (current.get("meta") or {}).get("commit"),
            },
            "config_source": {"previous": prev_source, "current": cur_source},
            "comparable": is_comparable,
            "limits": limits,
        },
        "counts": {
            "before": [dict(r) for r in before["counts"]],
            "per_arm": counts_side_by_side(previous, current),
        },
        "stuck_season_ignored": stuck_season_ignored(current),
        "pair_unchanged_vs_previous": pair_unchanged_vs_previous(previous, current),
        "not_true_now": not_true,
        "success": success(before, current, not_true),
        "how_to_saved_config": list(HOW_TO_SAVED_CONFIG),
    }
    found = rr.forbidden_keys(followup)
    if found:
        raise RuntimeError(f"follow-up would hold a level or calibrated value: {found[:5]}")
    return followup


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


_SOURCE_GLOSS = " (code default: the stored document was default_operational_config(), not the greenhouse's saved config)"


def _cell(text: Any) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _yn(x: Any) -> str:
    if x is None:
        return "null"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.2f}"
    return str(x)


def _groups(entry: Mapping[str, Any]) -> list[tuple[list[str], str, str]]:
    """Arms grouped by equal (kind, reason), in arm order; one group when all listed arms agree."""
    groups: list[tuple[list[str], str, str]] = []
    for arm in entry["arms"]:
        k, r = entry["per_arm"][arm]["kind"], entry["per_arm"][arm]["reason"]
        for g in groups:
            if g[1] == k and g[2] == r:
                g[0].append(arm)
                break
        else:
            groups.append(([arm], k, r))
    return groups


def _not_true_table(entries: Iterable[Mapping[str, Any]], detector: str) -> list[str]:
    lines = ["| detector | channels | onset | duration h | arms | kind | reason | note |",
             "|---|---|---|---|---|---|---|---|"]
    n = 0
    for e in entries:
        if e["detector"] != detector:
            continue
        for arms, kind, reason in _groups(e):
            n += 1
            lines.append(f"| {e['detector']} | {_cell(','.join(e['channels']))} | {e['onset']} | "
                         f"{_yn(e['duration_hours'])} | {', '.join(arms)} | {kind} | {_cell(reason)} | "
                         f"{_cell(e.get('note') or '')} |")
    if not n:
        lines.append("| none | | | | | | | |")
    return lines


def render_followup(followup: Mapping[str, Any]) -> str:
    """The seven parts of CTX-7 STEP 2, in order; no conclusion, no recommendation."""
    meta = followup["meta"]
    ssi = followup["stuck_season_ignored"]
    puv = followup["pair_unchanged_vs_previous"]
    if puv is None:
        puv_text = "not compared: other document"
    else:
        changed = [a for a in ARMS if a in puv and not puv[a]["unchanged"]]
        puv_text = f"no ({', '.join(changed)})" if changed else "yes"
    lines = [
        (f"config_source: previous {meta['config_source']['previous']}, current {meta['config_source']['current']}"
        f"{_SOURCE_GLOSS if 'code default' in meta['config_source'].values() else ''}; "
        f"comparable: {_yn(meta['comparable'])}"),
        (f"stuck_season_ignored: season_map_only equals no_config: {_yn(ssi['season_map_only_equals_no_config'])}; "
        f"full equals day_window_only: {_yn(ssi['full_equals_day_window_only'])}"),
        f"pair_unchanged_vs_previous: {puv_text}",
        "",
        "## Success test, stuck_tolerant (counts summed over modes)",
        "",
        ("| arm | false REAL-1 | false now | false_ok | true REAL-1 | true now | not true now | with reason | "
        "true_ok | met |"),
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, s in followup["success"].items():
        lines.append(f"| {arm} | {s['false_before']} | {s['false_now']} | {_yn(s['false_ok'])} | {s['true_before']} | "
                     f"{s['true_now']} | {s['not_true_now']} | {s['with_reason']} | {_yn(s['true_ok'])} | "
                     f"{_yn(s['met'])} |")
    lines += [
        "",
        "## Counts per arm, detector and mode: previous next to current",
        "",
        ("| arm | detector | mode | true prev | true now | false prev | false now | unclear prev | unclear now | "
        "total prev | total now |"),
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    before_rows = followup["counts"]["before"]
    per_arm = followup["counts"]["per_arm"]
    for det in DETECTOR_IDS:
        for r in before_rows:
            if r["detector"] == det:
                lines.append(f"| REAL-1 | {det} | {r['mode']} | {r['true']} | {r['true']} | {r['false']} | "
                             f"{r['false']} | {r['unclear']} | {r['unclear']} | {r['total']} | {r['total']} |")
        for r in per_arm:
            if r["detector"] == det:
                p, c = r["previous"], r["current"]
                lines.append(f"| {r['arm']} | {det} | {r['mode']} | {p['true']} | {c['true']} | {p['false']} | "
                             f"{c['false']} | {p['unclear']} | {c['unclear']} | {p['total']} | {c['total']} |")
    lines += ["", "## REAL-1 true episodes not true now, stuck_tolerant", ""]
    lines += _not_true_table(followup["not_true_now"], STUCK_ID)
    lines += ["", "## REAL-1 true episodes not true now, pair_air_canopy", ""]
    lines += _not_true_table(followup["not_true_now"], PAIR_ID)
    lines += ["", "## How to run with the greenhouse's saved config", ""]
    lines += list(followup["how_to_saved_config"])
    lines += ["", "## Limits", ""]
    lines += [f"- {_cell(x)}" for x in meta["limits"]]
    lines.append("")
    return "\n".join(lines)
