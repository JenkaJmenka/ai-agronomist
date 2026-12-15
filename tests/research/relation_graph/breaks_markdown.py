"""The Markdown beside a breaks report (ADR-064 §1 item 2, §7, §12, §17; RG-7).

Order, fixed: the FIRST table is the not-testable shares per link, then per channel (with the one sentence on
``no_powered_link``); directly after it the block ``k and power``; then the three lines; the M5 tables; the
budget; the M4 tables; the limits; the run. Every figure is taken from the report; nothing is computed here that
the JSON does not hold.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tests.research.relation_graph.graph_markdown import fmt, fmt_interval

SPLITS = ("calibration", "test")
NOT_TESTABLE_HEADING = "## Not testable (M3, ADR-064 §1 item 2)"
POWER_HEADING = "## k and power"
LINK_SHARE_HEADER = (
    "| driver | response | relation id | kind | condition | state "
    "| calibration windows | calibration not testable | calibration driver_still | calibration coverage "
    "| test windows | test not testable | test driver_still | test coverage |"
)
CHANNEL_SHARE_HEADER = (
    "| channel | powered link | calibration windows | calibration not testable | calibration driver_still "
    "| calibration coverage | calibration no_powered_link | calibration broken | test windows | test not testable "
    "| test driver_still | test coverage | test no_powered_link | test broken |"
)
NO_POWERED_LINK_SENTENCE = (
    "The reason no_powered_link of a channel is all or nothing since RG-3's second pass (an unpowered link is "
    "silent, ADR-064 §17.3): a channel without a powered link reads it in every window, so the shares of "
    "driver_still and coverage above are shares of the windows of a channel that has a powered link."
)
POWERED_BY_K_HEADER = "| k | links powered |"
POWER_LINK_HEADER = "| driver | response | relation id | kind | state | power_reason | gain_windows | gain_windows_min |"
M5_HEADER = (
    "| verdict | broken | holds | not_testable: driver_still | not_testable: coverage "
    "| not_testable: no_powered_link | total |"
)
EPISODE_HEADER = (
    "| channel | onset | end | duration (h) | verdict | status | reason | windows read | testable windows |"
)
BUDGET_HEADER = "| weeks | split | median | p90 | max per week | episodes |"
M4_HEADER = (
    "| family | variant | graph recall | graph clean coincidence | rules recall | rules clean coincidence "
    "| spike v2 recall | spike v2 clean coincidence |"
)


def fk(k: Any) -> str:
    """A k of the grid (step 0.5) as the Markdown writes it."""
    return fmt(k, 1)


def _row(cells: Sequence[Any]) -> str:
    return "| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |"


def _sep(header: str) -> str:
    return "|" + "---|" * len(header.strip("|").split("|"))


def link_share_cells(link: Mapping[str, Any]) -> list[str]:
    cells = [link["driver"], link["response"], link["relation_id"] or "novel", link["kind"], link["condition"],
             link["state"]]
    for s in SPLITS:
        sh = link["shares"][s]
        cells += [str(sh["windows"]), fmt(sh["not_testable"]), fmt(sh["driver_still"]), fmt(sh["coverage"])]
    return cells


def channel_share_cells(ch: Mapping[str, Any]) -> list[str]:
    cells = [ch["channel"], fmt(ch["has_powered_link"])]
    for s in SPLITS:
        sh = ch["shares"][s]
        cells += [str(sh["windows"]), fmt(sh["not_testable"]), fmt(sh["driver_still"]), fmt(sh["coverage"]),
                  fmt(sh["no_powered_link"]), fmt(sh["broken"])]
    return cells


def power_link_cells(link: Mapping[str, Any]) -> list[str]:
    return [link["driver"], link["response"], link["relation_id"] or "novel", link["kind"], link["state"],
            link["power_reason"] or "—", str(link["gain_windows"]), str(link["gain_windows_min"])]


def power_lines(report: Mapping[str, Any]) -> list[str]:
    kp = report["m3"]["k_and_power"]
    p = kp["power"]
    without = ", ".join(p["channels_without_powered_link"]) or "none"
    return [
        (
            f"- k: {fk(kp['k'])}; usable: {fmt(kp['usable'])}; reason: {kp['reason'] or '—'}; "
            f"first k on both checks: {fk(kp['first_k_both_checks'])} (all weeks {fk(kp['first_k_all_weeks'])}, "
            f"forward {fk(kp['first_k_forward'])}); power judged at k {fk(p['judged_at_k'])}"
        ),
        f"- links powered at k: {p['links_powered']} of {p['links']} voting links",
        f"- channels with a powered link: {p['channels_with_powered_link']} of {p['channels']}",
        (
            "- channels without a powered link (they can never read broken; every episode on them reads "
            f"not_testable, no_powered_link): {without}"
        ),
    ]


def line_text(report: Mapping[str, Any], name: str) -> str:
    """One line with its word, counts and intervals."""
    line = report["lines"][name]
    if name == "humidity_link_stable":
        text = (
            f"humidity_link_stable: {line['word']} — {line['powered_and_stable']} of {line['confirmed_humidity_links']} "
            f"confirmed links touching a relative_humidity node are non-identity, powered and stable on the test "
            f"weeks (non-identity {line['non_identity']}, powered {line['powered']})"
        )
    elif name == "separates_humidity_episodes":
        t, f, u = line["true"], line["false"], line["not_read"]["unclear"]
        text = (
            f"separates_humidity_episodes: {line['word']} — true {t['broken']} of {t['n']} broken, Wilson 95 % "
            f"{fmt_interval(t['wilson95'])}; false {f['broken']} of {f['n']} broken, Wilson 95 % "
            f"{fmt_interval(f['wilson95'])}; unclear {u['broken']} of {u['n']} broken (shown, not read)"
        )
    elif name == "budget":
        text = (
            f"budget: {line['word']} — episodes per clean test week median {fmt(line['median'])} "
            f"(<= {fmt(line['budget_median'])}), p90 {fmt(line['p90'])} (<= {fmt(line['budget_p90'])}), max "
            f"{fmt(line['max_per_week'])} over {fmt(line['weeks'])} weeks; k {fk(line['k'])}, links powered at k "
            f"{line['links_powered']} of {line['links']}, channels with a powered link "
            f"{line['channels_with_powered_link']} of {line['channels']}"
        )
    else:
        raise KeyError(name)
    if line.get("why"):
        text += f" ({line['why']})"
    return text


def m5_cells(verdict: str, row: Mapping[str, int], keys: Sequence[str]) -> list[str]:
    return [verdict, *[str(row[k]) for k in keys], str(row["total"])]


def _m5_table(table: Mapping[str, Mapping[str, int]], keys: Sequence[str]) -> list[str]:
    out = [M5_HEADER, _sep(M5_HEADER)]
    out += [_row(m5_cells(v, table[v], keys)) for v in ("true", "false", "unclear")]
    return out


def episode_cells(e: Mapping[str, Any]) -> list[str]:
    return [e["channel"], e["onset"], e["end"], fmt(e["duration_hours"]), e["verdict"], e["status"],
            e["reason"] or "—", str(e["windows_read"]), str(e["testable_windows"])]


def _figure(block: Mapping[str, Any] | None, hits: str, rate_ci: str) -> str:
    if block is None:
        return "—"
    return f"{block[hits]}/{block['events']} {fmt_interval(block[rate_ci])}"


def m4_cells(family: str, variant: str, entry: Mapping[str, Any], split: str) -> list[str]:
    cells = [family, variant]
    for name in ("relation_graph", "rules", "relation_spike_v2"):
        src = entry.get(name)
        block = src.get(split) if src is not None else None
        cells += [_figure(block, "hits", "recall_wilson95"), _figure(block, "clean_coincidence", "clean_coincidence_wilson95")]
    return cells


def limits(report: Mapping[str, Any]) -> list[str]:
    n_true = report["m5"]["table"]["true"]["total"]
    m4 = report["m4"]
    n_variants = sum(len(v) for v in m4["families"].values())
    return [
        f"REAL-1's verdicts are rules, not ground truth; {n_true} true episodes is a small number (ADR-064 §7, §12).",
        (
            "The levels are typed: the factor 2 of testability, the 120-minute window, the 7-day profile, 0.3, 80 % "
            "and the k grid were fixed in ADR-064 §5 and §6 without the data; a second run with other values is a "
            "new, in-sample decision."
        ),
        (
            "One site, one vendor, one year: the calibration and test weeks are the ones every earlier study used "
            "(ADR-029 §9A.9)."
        ),
        (
            "k does two jobs: it is the level of |z| and the width of the power band, so a higher k also switches "
            "links off (ADR-064 §17.1); the powered counts stand beside k for this reason."
        ),
        (
            "A frozen response can still read holds: its anomaly is the held value minus a trailing profile, which "
            "can move with the driver (ADR-064 §12)."
        ),
        (
            f"M4 evaluated the detector once per family variant on the year: {n_variants} variant(s) in "
            f"{fmt(m4['seconds'], 1)} s."
        ),
    ]


def render_markdown(report: Mapping[str, Any]) -> str:
    m3 = report["m3"]
    out: list[str] = [f"# Relation graph breaks ({report['report_kind']})", "", NOT_TESTABLE_HEADING, ""]
    out += [LINK_SHARE_HEADER, _sep(LINK_SHARE_HEADER)]
    out += [_row(link_share_cells(lk)) for lk in m3["links"]]
    out.append("")
    out += [CHANNEL_SHARE_HEADER, _sep(CHANNEL_SHARE_HEADER)]
    out += [_row(channel_share_cells(ch)) for ch in m3["channels"]]
    out += ["", NO_POWERED_LINK_SENTENCE, ""]
    if m3["nodes_without_confirmed_link"]:
        out += [f"Nodes without a confirmed link (not scored): {', '.join(m3['nodes_without_confirmed_link'])}.", ""]

    out += [POWER_HEADING, ""]
    out += power_lines(report)
    out += ["", POWERED_BY_K_HEADER, _sep(POWERED_BY_K_HEADER)]
    out += [_row([fk(r["k"]), str(r["links_powered"])]) for r in m3["k_and_power"]["power"]["powered_links_by_k"]]
    out += ["", POWER_LINK_HEADER, _sep(POWER_LINK_HEADER)]
    out += [_row(power_link_cells(lk)) for lk in m3["links"]]
    out.append("")

    out += ["## Lines", ""]
    out += [line_text(report, name) for name in ("humidity_link_stable", "separates_humidity_episodes", "budget")]
    out.append("")

    m5 = report["m5"]
    keys = m5["status_keys"]
    src = m5["source"]
    out += ["## M5: stuck_tolerant humidity episodes (BACKLOG-36)", ""]
    out.append(f"From {src['path']} (commit {src['commit']}), arm {src['arm']}, detector {src['detector']}; channels "
               f"with quantity relative_humidity by the inventory: {', '.join(m5['relative_humidity_nodes']) or 'none'}.")
    out.append("")
    out += _m5_table(m5["table"], keys)
    out.append("")
    for lk in m5["links"]:
        out.append(f"Link {lk['driver']} -> {lk['response']} ({lk['relation_id'] or 'novel'}; "
                   f"powered: {fmt(lk['powered'])}):")
        out.append("")
        out += _m5_table(lk["table"], keys)
        out.append("")
    out += [EPISODE_HEADER, _sep(EPISODE_HEADER)]
    out += [_row(episode_cells(e)) for e in m5["episodes"]]
    out.append("")

    out += ["## Budget (M3, the graph's alerts on the clean frame)", "", BUDGET_HEADER, _sep(BUDGET_HEADER)]
    for split in ("test", "calibration"):
        t = m3["budget"][split]["total"]
        out.append(_row([str(t["weeks"]), split, fmt(t["median"]), fmt(t["p90"]), fmt(t["max_per_week"]), str(t["sum"])]))
    out.append("")

    m4 = report["m4"]
    out += ["## M4: injected faults (RR-1 harness)", ""]
    for name, s in m4["copied_from"].items():
        extra = s.get("config_id") or s.get("detector")
        out.append(f"- {name}: copied from {s['path']} ({extra}), source commit {s['commit']}")
    out.append("")
    for split in ("test", "calibration"):
        out += [f"Split {split}:", "", M4_HEADER, _sep(M4_HEADER)]
        for family, vs in m4["families"].items():
            for variant, entry in vs.items():
                out.append(_row(m4_cells(family, variant, entry, split)))
        out.append("")

    out += ["## Limits", ""]
    out += [f"- {t}" for t in limits(report)]
    out.append("")

    meta = report["meta"]
    tenant = meta.get("tenant") or {}
    fr = meta["frame"]
    light = meta.get("light_channel")
    out += ["## Run", ""]
    out.append(f"- commit: {meta.get('commit')} ({meta.get('commit_date')}); tracked changes at run: "
               f"{fmt(meta.get('tracked_changes_at_run'))}; run started {meta.get('run_started_utc')}; "
               f"{fmt(meta.get('duration_seconds'), 1)} s")
    out.append(f"- tenant file sha256 {tenant.get('sha256')}, {tenant.get('data_lines')} data lines")
    out.append(f"- frame: interval {fr['sample_interval_minutes']:g} min, {fr['rows']} rows, {fr['missing_samples']} "
               f"missing, {fr['off_grid_timestamps']} off grid, {fr['samples_per_window']} samples per window, "
               f"one dense window array {fr['dense_window_array_mb']:.1f} MB")
    hf = meta["hypothesis_file"]
    out.append(f"- hypothesis file {hf['path']}: source {hf['source']}, variant {hf['variant']} (first answer read)")
    out.append(f"- light channel: {light['key'] + ' (' + light['role'] + ')' if light else 'none'}")
    out.append(f"- calibration weeks {meta['weeks']['calibration']} (decide); test weeks {meta['weeks']['test']} "
               "(scored only)")
    out.append("")
    return "\n".join(out)
