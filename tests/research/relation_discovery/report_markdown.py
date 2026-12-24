"""The relation-discovery report as Markdown, in the order of ADR-092 §6.

1. The headline counts (line 1, then the section ``## Headline counts``), the null site beside the real site,
   with the sentence that names the BH family both sides are read under (ADR-092 §16.1).
2. Line 2: ``catalogue <version>: UNVERIFIED, <n> of <m> entries unreviewed`` (``REVIEWED on <date>`` when
   none is unreviewed), built from the report's ``catalogue`` block.
3. ``## Links``: one row per found link (as listed in the JSON: by grade, then strength).
4. ``## Catalogue hypotheses not found``, with ADR-064's status.
5. ``## Suggestive pairs``, each with its basis, ``pair_p`` and ``pair_q``.
6. ``## Found links per stratum``.
7. ``## Prep``: counts, the unit table, cleaning counts, samples and weeks per period and season.
8. ``## Limits``: the limits of ADR-092 §9 that apply.

Every figure is read from the report JSON and printed by ``fmt``; nothing is computed here. No conclusion
and no recommendation. A stratum id ``period|season|light`` is written ``period/season/light`` so that it
does not split a table cell. Research code: no LLM or HTTP client (ADR-092 D9).
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Sequence

SECTIONS: tuple[str, ...] = (
    "## Headline counts",
    "## Links",
    "## Catalogue hypotheses not found",
    "## Suggestive pairs",
    "## Found links per stratum",
    "## Prep",
    "## Limits",
)
LINK_COLUMNS: tuple[str, ...] = (
    "a", "b", "roles", "label (catalogue id)", "r_A", "r_B", "mi_A", "mi_B", "lag (min)", "direction", "confidence",
    "pair_q", "families", "replicated", "strata", "mediator", "suppressor",
)


def fmt(value: Any, digits: int = 3) -> str:
    """One figure as the report prints it: None as ``n/a``, floats with ``digits`` decimals, bools yes/no."""
    if value is None:
        return "n/a"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != 0.0 and abs(value) < 10 ** (-digits):
            return f"{value:.2e}"
        return f"{value:.{digits}f}"
    return str(value)


def stratum_text(stratum: str) -> str:
    return stratum.replace("|", "/")


def _row(cells: Iterable[Any]) -> str:
    return "| " + " | ".join(str(c).replace("|", "/") for c in cells) + " |"


def _table(header: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    out = [_row(header), "|" + "|".join("---" for _ in header) + "|"]
    out.extend(_row(r) for r in rows)
    return out


def catalogue_line(report: Mapping[str, Any]) -> str:
    cat = report["catalogue"]
    n, m = cat["unreviewed"], cat["bindable_entries"]
    if cat["unverified"]:
        return f"catalogue {cat['version']}: UNVERIFIED, {n} of {m} entries unreviewed"
    return f"catalogue {cat['version']}: REVIEWED on {cat['reviewed_on']}, {n} of {m} entries unreviewed"


def headline_line(report: Mapping[str, Any]) -> str:
    h = report["headline"]
    grades = ", ".join(f"{g} {n}" for g, n in h["links_per_grade"].items())
    real, null = h["null_site"]["real_site"], h["null_site"]["null_site"]
    return (
        f"Relation discovery (ADR-092), headline: links found {h['links_found']} ({grades}); "
        f"suggestive {h['suggestive']}; missed catalogue hypotheses {h['missed']}; "
        f"primary strata, {'/'.join(h['null_site']['methods'])}: real site {real['pairs_found']} pairs found, "
        f"{real['significant_cells']} significant cells; null site {null['pairs_found']} pairs found, "
        f"{null['significant_cells']} significant cells"
    )


def _headline(report: Mapping[str, Any]) -> list[str]:
    h = report["headline"]
    out = [SECTIONS[0], ""]
    out += _table(["grade", "links"], [(g, n) for g, n in h["links_per_grade"].items()]
                  + [("total", h["links_found"])])
    out.append("")
    grades = list(h["links_per_grade"])
    out += _table(["physics label", *grades],
                  [(label, *(per[g] for g in grades)) for label, per in h["links_per_label_and_grade"].items()])
    out.append("")
    out += _table(["suggestive basis", "pairs"], [(b, n) for b, n in h["suggestive_per_basis"].items()]
                  + [("total", h["suggestive"])])
    out.append("")
    ns = report["null_site"]
    out.append(f"Null site (shift rule `{ns['shift_rule']}` days), strata "
               f"{', '.join(stratum_text(s) for s in ns['strata'])}; {ns['note']}.")
    out.append("")
    out.append(ns["bh_family"])
    out.append("")
    rows = [
        ("pairs found (§5.1)", ns["real_site"]["pairs_found"], ns["null_site"]["pairs_found"]),
        ("pairs with any significant cell", ns["real_site"]["pairs_with_significant_cell"],
         ns["null_site"]["pairs_with_significant_cell"]),
        ("significant cells", ns["real_site"]["significant_cells"], ns["null_site"]["significant_cells"]),
        ("tested cells", ns["real_site"]["tested_cells"], ns["null_site"]["tested_cells"]),
    ]
    for m in ns["methods"]:
        rows.append((f"significant cells, {m}", ns["real_site"]["per_method"][m]["significant_cells"],
                     ns["null_site"]["per_method"][m]["significant_cells"]))
    out += _table(["reading", "real site", "null site"], rows)
    out.append("")
    periods = sorted({p for v in h["tests_per_method_and_period"].values() for p in v}
                     | {p for v in h["untestable_per_method_and_period"].values() for p in v})
    methods = sorted(set(h["tests_per_method_and_period"]) | set(h["untestable_per_method_and_period"]))
    header = ["method"] + [f"tested {p}" for p in periods] + [f"untestable {p}" for p in periods]
    out += _table(header, [
        (m, *(h["tests_per_method_and_period"].get(m, {}).get(p, 0) for p in periods),
         *(h["untestable_per_method_and_period"].get(m, {}).get(p, 0) for p in periods))
        for m in methods
    ])
    out.append("")
    out.append(f"Pairs tested: {h['pairs_tested']}.")
    return out


def _diag(link: Mapping[str, Any], which: str) -> str:
    diags = link.get("diagnostics") or {}
    parts = []
    for period in sorted(diags):
        d = diags[period] or {}
        item = d.get(which)
        if not item:
            parts.append(f"{period}: none")
        elif which == "mediator":
            parts.append(f"{period}: {item['channel']} ({fmt(item['share_removed'], 2)})")
        else:
            parts.append(f"{period}: {item['channel']} (+{fmt(item['rise'], 2)})")
    return "; ".join(parts) if parts else "n/a"


def link_row(link: Mapping[str, Any]) -> list[str]:
    phys = link["physics"]
    label = phys["label"]
    ids = list(phys["catalogue_ids"]) + ([phys["nearest_entry"]] if phys.get("nearest_entry") else [])
    s = link["strength"]
    lag = link["lag"]
    reps = link["replicated_cells"]
    return [
        link["a"],
        link["b"],
        f"{link['role_a']} / {link['role_b']}",
        f"{label} ({', '.join(ids)})" if ids else label,
        fmt(s["r_A"]),
        fmt(s["r_B"]),
        fmt(s["mi_A"]),
        fmt(s["mi_B"]),
        f"{fmt(lag['minutes'])} ({fmt(lag['period'])})",
        link["direction"],
        link["grade"],
        fmt(link["pair_q"], 4),
        ", ".join(link["families"]),
        f"{fmt(bool(link['replicated']))} ({len(reps)}: "
        + ", ".join(f"{r['method']} {stratum_text(r['stratum'])}" for r in reps) + ")",
        ", ".join(stratum_text(x) for x in link["strata"]),
        _diag(link, "mediator"),
        _diag(link, "suppressor"),
    ]


def _links(report: Mapping[str, Any]) -> list[str]:
    out = [SECTIONS[1], ""]
    if not report["links"]:
        return out + ["No link was found."]
    return out + _table(LINK_COLUMNS, [link_row(lk) for lk in report["links"]])


def _missed(report: Mapping[str, Any]) -> list[str]:
    out = [SECTIONS[2], ""]
    if not report["missed"]:
        return out + ["Every catalogue hypothesis of this site was found, or the catalogue binds none."]
    return out + _table(
        ["driver", "response", "relation_id", "kind", "best p_tail", "suggestive", "ADR-064 status", "ADR-064 reason"],
        [(m["driver"], m["response"], m["relation_id"], m["kind"], fmt(m["best_p_tail"], 4), fmt(m["suggestive"]),
          fmt(m["adr064_status"]), fmt(m["adr064_reason"])) for m in report["missed"]],
    )


def _suggestive(report: Mapping[str, Any]) -> list[str]:
    out = [SECTIONS[3], "", "Listed apart; never counted as found (ADR-092 §5.4).", ""]
    if not report["suggestive"]:
        return out + ["No suggestive pair."]
    return out + _table(
        ["a", "b", "basis", "pair_p", "pair_q", "families", "methods", "strata"],
        [(s["a"], s["b"], ", ".join(s["basis"]), fmt(s["pair_p"], 4), fmt(s["pair_q"], 4), ", ".join(s["families"]),
          ", ".join(s["methods"]), ", ".join(stratum_text(x) for x in s["strata"])) for s in report["suggestive"]],
    )


def _per_stratum(report: Mapping[str, Any]) -> list[str]:
    out = [SECTIONS[4], ""]
    return out + _table(
        ["stratum", "found links significant", "tested cells", "significant cells", "untestable"],
        [(stratum_text(sid), v["found_links_significant"], v["tested_cells"], v["significant_cells"],
          fmt(v["untestable_reason"])) for sid, v in report["per_stratum"].items()],
    )


def _prep(report: Mapping[str, Any]) -> list[str]:
    p = report["prep_counts"]
    out = [SECTIONS[5], ""]
    out += _table(["count", "n"], [(k, fmt(p.get(k))) for k in
                                   ("rows", "rows_without_timestamp", "duplicates", "grid_samples", "missing",
                                    "light_source_unit")])
    out.append("")
    out += _table(["key", "origin", "role", "quantity", "unit", "light source unit", "share outside range"],
                  [(r["key"], r["origin"], r["role"], fmt(r["quantity"]), fmt(r["unit"]),
                    fmt(r["light_source_unit"]), fmt(r["share_outside_range"], 4)) for r in p.get("unit_table") or []])
    out.append("")
    cleaning = p.get("cleaning") or {}
    keys = sorted(set(cleaning.get("range", {})) | set(cleaning.get("spike", {})) | set(cleaning.get("fill", {})))
    out += _table(["channel", "range", "spike", "fill"],
                  [(k, fmt(cleaning.get("range", {}).get(k)), fmt(cleaning.get("spike", {}).get(k)),
                    fmt(cleaning.get("fill", {}).get(k))) for k in keys])
    out.append("")
    out.append(f"Fill-artefact runs: {fmt(cleaning.get('fill_runs'))}, samples {fmt(cleaning.get('fill_samples'))}.")
    out.append("")
    out += _table(["period/season", "samples", "days"],
                  [(stratum_text(k), v["samples"], v["block_days"]) for k, v in (p.get("blocks") or {}).items()])
    out.append("")
    out += _table(["stratum", "samples", "weeks"],
                  [(stratum_text(k), v["samples"], fmt(v["weeks"])) for k, v in (p.get("strata") or {}).items()])
    return out


def _limits(report: Mapping[str, Any]) -> list[str]:
    return [SECTIONS[6], ""] + [f"- {item['text']}" for item in report["limits"]]


def render_markdown(report: Mapping[str, Any]) -> str:
    """The Markdown of a report built by ``run_discovery.build_report`` (ADR-092 §6 order)."""
    lines = [headline_line(report), catalogue_line(report), ""]
    for part in (_headline, _links, _missed, _suggestive, _per_stratum, _prep, _limits):
        lines += part(report)
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"
