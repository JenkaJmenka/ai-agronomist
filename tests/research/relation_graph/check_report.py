"""Recompute a committed relation-graph report from its own figures, without the tenant file (ADR-064 §7; RG-6).

    scripts/agents/venv-python.sh -m tests.research.relation_graph.check_report FILE

The report kind is read from the file (``report_kind``); ``CHECKERS`` holds two kinds. For a
``relation_graph`` report it checks: the top-level keys against ``graph.REPORT_KEYS``; that
``graph.forbidden_keys`` is empty; that ``catalogue.unverified`` follows its review counts; that every count,
stratum, stability count, confirmed-edge list, ``answer_read``, ``strata_note`` and llm comparison equals what
the listed hypotheses give; that each row's ``kind`` (catalogue source), ``group`` and ``review_status``
follow from its ``relation_id`` when the file's catalogue version is the module's (review N3); and it
recomputes every line. For a ``relation_graph_breaks`` report (RG-7): the top-level keys against
``breaks.REPORT_KEYS``; ``graph.forbidden_keys`` empty; that every M5 table equals the count of the episodes
listed under it; that the powered counts beside k and the channels without a powered link equal a recount of the
listed links' states (``breaks.power_recount``); and it recomputes the three lines. A file that is not JSON or
lacks a field is one line, not a traceback (review N4). Exit 0 when all agree, else exit 1 with one line per
difference.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from src.models.site_detection import relation_catalogue as rc
from tests.research.relation_graph import breaks, episode_table, graph

EXIT_OK = 0
EXIT_DIFFERENT = 1
BLOCK_FIELDS: tuple[str, ...] = ("source", "hypotheses")
ROW_FIELDS: tuple[str, ...] = ("driver", "response", "relation_id", "kind", "status")


def diff(expected: Any, found: Any, path: str) -> list[str]:
    """One line per leaf where the file's value differs from the recomputed one."""
    if isinstance(expected, Mapping) and isinstance(found, Mapping):
        out: list[str] = []
        for k in sorted(set(expected) | set(found), key=str):
            if k not in found:
                out.append(f"{path}.{k}: missing in the file, expected {json.dumps(expected[k])}")
            elif k not in expected:
                out.append(f"{path}.{k}: unexpected in the file")
            else:
                out.extend(diff(expected[k], found[k], f"{path}.{k}"))
        return out
    if isinstance(expected, list) and isinstance(found, list) and len(expected) == len(found):
        out = []
        for i, (e, f) in enumerate(zip(expected, found)):
            out.extend(diff(e, f, f"{path}[{i}]"))
        return out
    if expected != found:
        return [f"{path}: file has {json.dumps(found)}, recomputed {json.dumps(expected)}"]
    return []


def check_relation_graph(report: Mapping[str, Any]) -> list[str]:
    problems: list[str] = []
    keys = set(report)
    want = set(graph.REPORT_KEYS)
    for k in sorted(want - keys):
        problems.append(f"$.{k}: top-level key missing")
    for k in sorted(keys - want):
        problems.append(f"$.{k}: top-level key not in REPORT_KEYS")
    for p in graph.forbidden_keys(report):
        problems.append(f"{p}: forbidden key (a level or a series)")
    if problems:
        return problems
    problems += _structure(report)
    if problems:
        return problems

    cat = report["catalogue"]
    unverified = cat.get("review_counts", {}).get("unreviewed", 0) > 0
    problems += diff(unverified, cat.get("unverified"), "$.catalogue.unverified")

    sources = report["sources"]
    cat_rows = sources.get(graph.CATALOGUE_LABEL, {}).get("hypotheses")
    pairs = {(h["driver"], h["response"]) for h in cat_rows} if cat_rows is not None else set()
    strata_note = None if cat_rows is not None else graph.NO_CATALOGUE_NOTE
    same_catalogue = cat.get("version") == rc.CATALOGUE_VERSION
    for label, block in sources.items():
        rows = block["hypotheses"]
        at = f"$.sources.{label}"
        problems += diff(1, block.get("answer_read"), f"{at}.answer_read")
        if same_catalogue:
            problems += _catalogue_fields(rows, block["source"], at)
        problems += diff(graph.source_counts(rows), block.get("counts"), f"{at}.counts")
        problems += diff(graph.stability_counts(rows), block.get("stability"), f"{at}.stability")
        problems += diff(graph.confirmed_edges(rows), block.get("confirmed_edges"), f"{at}.confirmed_edges")
        if block["source"] == graph.CONTROL_LABEL:
            for i, h in enumerate(rows):
                problems += diff(graph.stratum_of(h["driver"], h["response"], pairs), h.get("stratum"),
                                 f"{at}.hypotheses[{i}].stratum")
            problems += diff(graph.strata_counts(rows), block.get("strata"), f"{at}.strata")
            problems += diff(strata_note, block.get("strata_note"), f"{at}.strata_note")
        if block["source"] == graph.LLM_SOURCE:
            if not isinstance(block.get("first_answer"), Mapping):
                problems.append(f"{at}.first_answer: missing in an llm source")
                continue
            problems += diff(graph.llm_comparison(rows, cat_rows, block["first_answer"]), block.get("comparison"),
                             f"{at}.comparison")
    problems += diff(graph.lines_of(sources), report["lines"], "$.lines")
    return problems


def check_relation_graph_breaks(report: Mapping[str, Any]) -> list[str]:
    """Keys, forbidden keys, the M5 tables against the listed episodes, the powered counts beside k against a
    recount of the listed links' states, and the three lines recomputed from the file's own figures."""
    problems: list[str] = []
    keys = set(report)
    want = set(breaks.REPORT_KEYS)
    for k in sorted(want - keys):
        problems.append(f"$.{k}: top-level key missing")
    for k in sorted(keys - want):
        problems.append(f"$.{k}: top-level key not in REPORT_KEYS")
    for p in graph.forbidden_keys(report):
        problems.append(f"{p}: forbidden key (a level or a series)")
    if problems:
        return problems

    m5 = report["m5"]
    problems += diff(episode_table.table_of(m5["episodes"]), m5["table"], "$.m5.table")
    for i, lk in enumerate(m5["links"]):
        problems += diff(episode_table.table_of(lk["episodes"]), lk["table"], f"$.m5.links[{i}].table")

    m3 = report["m3"]
    power = m3["k_and_power"]["power"]
    recount = breaks.power_recount(m3["links"])
    for name, value in recount.items():
        problems += diff(value, power.get(name), f"$.m3.k_and_power.power.{name}")
    flags = {c["channel"]: c["has_powered_link"] for c in m3["channels"]}
    for i, ch in enumerate(m3["channels"]):
        problems += diff(ch["channel"] not in recount["channels_without_powered_link"], flags[ch["channel"]],
                         f"$.m3.channels[{i}].has_powered_link")
    problems += diff(breaks.lines_of(report), report["lines"], "$.lines")
    return problems


def _structure(report: Mapping[str, Any]) -> list[str]:
    """One line per missing or mistyped field the checks below read."""
    out: list[str] = []
    if not isinstance(report["catalogue"], Mapping):
        out.append("$.catalogue: not an object")
    if not isinstance(report["sources"], Mapping):
        return out + ["$.sources: not an object"]
    for label, block in report["sources"].items():
        at = f"$.sources.{label}"
        if not isinstance(block, Mapping):
            out.append(f"{at}: not an object")
            continue
        out += [f"{at}.{k}: missing" for k in BLOCK_FIELDS if k not in block]
        rows = block.get("hypotheses")
        if not isinstance(rows, list):
            if "hypotheses" in block:
                out.append(f"{at}.hypotheses: not a list")
            continue
        for i, h in enumerate(rows):
            if not isinstance(h, Mapping):
                out.append(f"{at}.hypotheses[{i}]: not an object")
                continue
            out += [f"{at}.hypotheses[{i}].{k}: missing" for k in ROW_FIELDS if k not in h]
            if h.get("status") not in graph.STATUSES:
                out.append(f"{at}.hypotheses[{i}].status: {h.get('status')!r} is not a status")
            if h.get("reason") is not None and h.get("reason") not in graph.REASONS:
                out.append(f"{at}.hypotheses[{i}].reason: {h.get('reason')!r} is not a reason")
    return out


def _catalogue_fields(rows: list[Mapping[str, Any]], source: str, at: str) -> list[str]:
    """Each row's group and review status, and for the catalogue source its kind, against its entry (N3)."""
    out: list[str] = []
    for i, h in enumerate(rows):
        rid = h.get("relation_id")
        try:
            entry = rc.entry_by_id(rid) if rid is not None else None
        except KeyError:
            entry = None
        if rid is not None and entry is None and source == graph.CATALOGUE_LABEL:
            out.append(f"{at}.hypotheses[{i}].relation_id: {rid!r} is not an entry of {rc.CATALOGUE_VERSION}")
            continue
        out += diff(entry.group if entry else None, h.get("group"), f"{at}.hypotheses[{i}].group")
        out += diff(entry.review_status if entry else None, h.get("review_status"),
                    f"{at}.hypotheses[{i}].review_status")
        if source == graph.CATALOGUE_LABEL and entry is not None:
            out += diff(entry.kind, h.get("kind"), f"{at}.hypotheses[{i}].kind")
    return out


CHECKERS: dict[str, Callable[[Mapping[str, Any]], list[str]]] = {
    graph.REPORT_KIND: check_relation_graph,
    breaks.REPORT_KIND: check_relation_graph_breaks,
}


def check(report: Mapping[str, Any]) -> list[str]:
    """Every difference of one report, as lines; empty when the file agrees with itself."""
    kind = report.get("report_kind") if isinstance(report, Mapping) else None
    checker = CHECKERS.get(kind) if isinstance(kind, str) else None
    if checker is None:
        return [f"$.report_kind: unknown report kind {kind!r}; known: {sorted(CHECKERS)}"]
    return checker(report)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: check_report FILE", file=sys.stderr)
        return 2
    try:
        report = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"{args[0]}: not a readable JSON report ({type(exc).__name__}: {exc})")
        return EXIT_DIFFERENT
    try:
        problems = check(report)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        print(f"{args[0]}: malformed report ({type(exc).__name__}: {exc})")
        return EXIT_DIFFERENT
    for line in problems:
        print(line)
    if problems:
        return EXIT_DIFFERENT
    print(f"{args[0]}: {report['report_kind']} report agrees with its own figures")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
