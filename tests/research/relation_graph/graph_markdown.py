"""The Markdown beside a graph report (ADR-064 §3.1, §7, §12; RG-6).

Order, fixed: line ``prior_informative`` with its counts; directly under it the catalogue line
(``catalogue adr-064.1: UNVERIFIED, 26 of 26 entries unreviewed (review sheet: ...)``, from the report's
catalogue block); the groups the line does not read; one line per llm source whose first answer is not
usable (review N1); then per source the table of hypotheses; counts per
catalogue entry and per control stratum; stability; the llm comparison; the limits of ADR-064 §12 that apply.
Every figure is taken from the report; nothing is computed here that the JSON does not hold.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

TABLE_HEADER = (
    "| driver | response | relation id | kind | review status / stratum | expected sign | status | reason "
    "| lag* (min) | r | sign share | margin over null | stable on test weeks |"
)


def fmt(x: Any, digits: int = 3) -> str:
    """One figure as the Markdown writes it."""
    if x is None:
        return "—"
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return f"{x:.{digits}f}"
    return str(x)


def fmt_interval(ci: list[float]) -> str:
    return f"[{fmt(ci[0])}, {fmt(ci[1])}]"


def _side(name: str, side: Mapping[str, Any]) -> str:
    return f"{name} {side['confirmed']} of {side['n']} confirmed, Wilson 95 % {fmt_interval(side['wilson95'])}"


def prior_line(report: Mapping[str, Any]) -> str:
    """The first line: the word and both counts and intervals."""
    line = report["lines"]["prior_informative"]
    text = (
        f"prior_informative: {line['word']} — "
        f"{_side('catalogue (kind not identity)', line['catalogue_non_identity'])}; "
        f"{_side('control_other', line['control_other'])}"
    )
    if line["why"]:
        text += f" ({line['why']})"
    return text


def catalogue_line(report: Mapping[str, Any]) -> str:
    """The second line, from the report's catalogue block (ADR-064 §3.1)."""
    cat = report["catalogue"]
    counts = cat["review_counts"]
    total = sum(counts.values())
    unreviewed = counts.get("unreviewed", 0)
    word = "UNVERIFIED" if cat["unverified"] else f"REVIEWED on {cat['reviewed_on']}"
    return (
        f"catalogue {cat['version']}: {word}, {unreviewed} of {total} entries unreviewed "
        f"(review sheet: {cat['review_sheet']})"
    )


def not_read_line(report: Mapping[str, Any]) -> str:
    nr = report["lines"]["prior_informative"]["not_read"] or {}
    ident = nr.get("catalogue_identity", {"confirmed": 0, "n": 0})
    rev = nr.get("control_reverse", {"confirmed": 0, "n": 0})
    return (
        f"Shown, not read by the line: catalogue identity {ident['confirmed']} of {ident['n']} confirmed; "
        f"control_reverse {rev['confirmed']} of {rev['n']} confirmed."
    )


def unusable_lines(report: Mapping[str, Any]) -> list[str]:
    """One line per llm source whose first answer is not usable (its comparison note says why)."""
    out = []
    for label, block in report["sources"].items():
        comp = block.get("comparison") or {}
        note = comp.get("note")
        if note and note.startswith("first answer not usable"):
            out.append(f"Source {label}: {note}; its graph is empty for that reason, not because no edge was "
                       "proposed, and it is not compared with the catalogue.")
    return out


def _label_cell(h: Mapping[str, Any]) -> str:
    if h.get("stratum") is not None:
        return h["stratum"]
    return h.get("review_status") or "—"


def _stable_cell(h: Mapping[str, Any]) -> str:
    st = h.get("stability")
    if st is None:
        return "—"
    status = st.get("status")
    return "yes" if status == "confirmed" else f"no ({status}{', ' + st['reason'] if st.get('reason') else ''})"


def hypothesis_cells(h: Mapping[str, Any]) -> list[str]:
    """The cells of one table row, in the order of ``TABLE_HEADER``."""
    return [
        h["driver"], h["response"], h.get("relation_id") or "novel", h["kind"], _label_cell(h), h["sign"],
        h["status"], h.get("reason") or "—", fmt(h.get("lag_star_minutes")), fmt(h.get("r")),
        fmt(h.get("sign_share")), fmt(h.get("margin_over_null")), _stable_cell(h),
    ]


def _row(cells: list[str]) -> str:
    return "| " + " | ".join(str(c).replace("|", "\\|") for c in cells) + " |"


def _status_reason(counts: Mapping[str, Any]) -> str:
    st = ", ".join(f"{k} {v}" for k, v in counts["by_status"].items())
    rs = ", ".join(f"{k} {v}" for k, v in counts["by_reason"].items())
    return f"{counts['total']} hypotheses: {st}; reasons: {rs}"


def limits(report: Mapping[str, Any]) -> list[str]:
    """The limits of ADR-064 §12 that apply to this report."""
    n_tested = sum(b["counts"]["total"] for b in report["sources"].values())
    out = [
        "One site, one vendor, one year: the calibration and test weeks are the ones every earlier study used; "
        "the test weeks are no longer unseen in general (ADR-029 §9A.9), though this method has not read them "
        "to decide.",
        "Typed levels: 0.3, 80 %, the 7-day profile and the lag grid were fixed in ADR-064 §5 without the data; "
        "a second run with other values is a new, in-sample decision.",
        f"Multiplicity: {n_tested} hypotheses were tested in this report; the day-shift null gives each about a "
        "1 in 15 chance of passing its null check by accident, before the other checks. Line 1 exists for this.",
        "The control searches the whole lag grid, a catalogue hypothesis only its own range: this works against "
        "line 1, never for it.",
    ]
    if report["catalogue"]["unverified"]:
        out.append(
            "The catalogue is unverified (ADR-064 §3.1): a lag range that is too narrow rejects a true link as "
            "weak or below_null."
        )
    if report["meta"].get("light_channel") is None:
        out.append("No light channel: day and night hypotheses were tested as always (condition_unavailable).")
    return out


def render_markdown(report: Mapping[str, Any]) -> str:
    meta = report["meta"]
    out: list[str] = [prior_line(report), catalogue_line(report), "", not_read_line(report), ""]
    unusable = unusable_lines(report)
    if unusable:
        out.extend(unusable + [""])
    out.append(f"# Relation graph ({report['report_kind']})")
    out.append("")
    light = meta.get("light_channel")
    out.append(f"- commit: {meta.get('commit')} ({meta.get('commit_date')}); tracked changes at run: "
               f"{fmt(meta.get('tracked_changes_at_run'))}; run started {meta.get('run_started_utc')}")
    tenant = meta.get("tenant") or {}
    out.append(f"- tenant file sha256 {tenant.get('sha256')}, {tenant.get('data_lines')} data lines")
    out.append(f"- light channel: {light['key'] + ' (' + light['role'] + ')' if light else 'none'}")
    out.append(f"- calibration weeks {meta['weeks']['calibration']}; test weeks {meta['weeks']['test']} "
               "(the test weeks are reported, never decide)")
    for f in meta.get("hypothesis_files", []):
        out.append(f"- hypothesis file {f['path']}: source {f['source']}, variant {f['variant']}")
    out.append("")
    for label, block in report["sources"].items():
        out.append(f"## Source {label}")
        out.append("")
        first = block.get("first_answer")
        if first is not None:
            out.append(f"First answer read: error {fmt(first.get('error'))}, rule {fmt(first.get('rule'))}, "
                       f"output at cap {fmt(first.get('output_at_cap'))}.")
            out.append("")
        out.append(TABLE_HEADER)
        out.append("|" + "---|" * len(TABLE_HEADER.strip("|").split("|")))
        for h in block["hypotheses"]:
            out.append(_row(hypothesis_cells(h)))
        out.append("")
        out.append(f"Counts: {_status_reason(block['counts'])}.")
        out.append("")
        if block["counts"]["by_relation"]:
            out.append("| catalogue entry | total | confirmed | rejected | untestable |")
            out.append("|---|---|---|---|---|")
            for rid, row in block["counts"]["by_relation"].items():
                out.append(_row([rid, row["total"], row["confirmed"], row["rejected"], row["untestable"]]))
            out.append("")
        if "strata" in block:
            for name, counts in block["strata"].items():
                out.append(f"- {name}: {_status_reason(counts)}")
            if block.get("strata_note"):
                out.append(f"- note: {block['strata_note']}")
            out.append("")
        st = block["stability"]
        out.append(f"Stability (M2): {st['stable']} of {st['confirmed']} confirmed links pass the same checks on "
                   f"the test weeks.")
        out.append("")
        comp = block.get("comparison")
        if comp is not None:
            if comp.get("note"):
                out.append(f"Comparison with the catalogue: {comp['note']}.")
            else:
                lo, left = comp["llm_only"], comp["left_out"]
                out.append(f"Edges only the llm proposed: {lo['confirmed']} of {lo['total']} confirmed.")
                out.append(f"Catalogue hypotheses the llm left out: {left['confirmed']} of {left['total']} "
                           "confirmed (catalogue source).")
            out.append("")
    out.append("## Limits (ADR-064 §12)")
    out.append("")
    out.extend(f"- {text}" for text in limits(report))
    out.append("")
    return "\n".join(out)
