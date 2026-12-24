"""Check a relation-discovery report against itself (ADR-092 §6, §7 step 3). No tenant file is needed.

    scripts/agents/venv-python.sh -m tests.research.relation_discovery.check_report FILE

* the top-level keys equal ``run_discovery.REPORT_KEYS`` (in that order);
* ``run_discovery.forbidden_keys`` finds nothing;
* every headline count equals a recount of the listed links, suggestive pairs and missed hypotheses, and
  every per-stratum count of found links equals a recount of the links' strata;
* every link's grade equals the grade read off the table of ADR-092 §5.4 as amended (§15, §16.2) from its
  listed families alone: ``high`` for two or more families, ``medium`` for one; a grade outside
  ``links.GRADES`` is a difference of its own, and so is a ``replicated`` that is not exactly true (every
  found link is replicated, §5.2); its ``pair_q`` is at most ``FDR_Q`` of the run (§5.1 as amended);
* the catalogue block agrees with its own review counts.

Exit 0 when everything agrees, else exit 1 with one line per difference. Research code: no LLM or HTTP
client (ADR-092 D9).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

from tests.research.relation_discovery import links, params
from tests.research.relation_discovery.run_discovery import REPORT_KEYS, forbidden_keys


def expected_grade(families: Iterable[str]) -> Optional[str]:
    """ADR-092 §5.4 as amended (§15, §16.2): ``high`` for 2 or more distinct families, ``medium`` for one,
    None for none. Replication is not an input of the grade: every found link is replicated."""
    n = len(set(families))
    if n == 0:
        return None
    return "high" if n >= 2 else "medium"


def _recount_grades(items: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    out = {g: 0 for g in links.GRADES}
    for lk in items:
        out[lk.get("grade")] = out.get(lk.get("grade"), 0) + 1
    return out


def _recount_labels(items: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    out = {lab: {g: 0 for g in links.GRADES} for lab in links.LABELS}
    for lk in items:
        label = lk.get("physics", {}).get("label")
        out.setdefault(label, {g: 0 for g in links.GRADES})
        out[label][lk.get("grade")] = out[label].get(lk.get("grade"), 0) + 1
    return out


def _diff(where: str, reported: Any, recount: Any) -> list[str]:
    return [] if reported == recount else [f"{where}: reported {reported!r}, recount {recount!r}"]


def check(report: Mapping[str, Any]) -> list[str]:
    """One line per difference; empty when the report agrees with itself."""
    problems: list[str] = []
    keys = tuple(report.keys()) if isinstance(report, Mapping) else ()
    if keys != REPORT_KEYS:
        problems.append(f"top-level keys: {list(keys)} differ from REPORT_KEYS {list(REPORT_KEYS)}")
        if not isinstance(report, Mapping) or not set(REPORT_KEYS) <= set(keys):
            return problems
    for path in forbidden_keys(report):
        problems.append(f"forbidden key: {path}")

    items = report["links"]
    sugg = report["suggestive"]
    missed = report["missed"]
    h = report["headline"]
    problems += _diff("headline.links_found", h.get("links_found"), len(items))
    problems += _diff("headline.links_per_grade", h.get("links_per_grade"), _recount_grades(items))
    problems += _diff("headline.links_per_label_and_grade", h.get("links_per_label_and_grade"),
                      _recount_labels(items))
    problems += _diff("headline.suggestive", h.get("suggestive"), len(sugg))
    problems += _diff("headline.suggestive_per_basis", h.get("suggestive_per_basis"),
                      {b: sum(1 for s in sugg if b in s.get("basis", [])) for b in links.BASES})
    problems += _diff("headline.missed", h.get("missed"), len(missed))

    ns = report["null_site"]
    for side in ("real_site", "null_site"):
        for k, v in (h.get("null_site", {}).get(side) or {}).items():
            problems += _diff(f"headline.null_site.{side}.{k}", v, ns.get(side, {}).get(k))

    per_stratum = report["per_stratum"]
    link_strata = [s for lk in items for s in lk.get("strata", [])]
    for sid, row in per_stratum.items():
        problems += _diff(f"per_stratum.{sid}.found_links_significant", row.get("found_links_significant"),
                          sum(1 for lk in items if sid in lk.get("strata", [])))
    for sid in sorted(set(link_strata) - set(per_stratum)):
        problems.append(f"per_stratum: stratum {sid} of a listed link is missing")

    fdr_q = (report.get("meta", {}).get("params") or {}).get("FDR_Q", params.FDR_Q)
    for i, lk in enumerate(items):
        where = f"links[{i}] {lk.get('a')}/{lk.get('b')}"
        grade = expected_grade(lk.get("families", []))
        if lk.get("grade") != grade:
            problems.append(f"{where}: grade {lk.get('grade')!r}, recomputed {grade!r} from families "
                            f"{lk.get('families')}")
        if lk.get("grade") not in links.GRADES:
            problems.append(f"{where}: grade {lk.get('grade')!r} is not one of {list(links.GRADES)}")
        if lk.get("replicated") is not True:
            problems.append(f"{where}: replicated is {lk.get('replicated')!r}, not true; every found link is "
                            "replicated (ADR-092 §5.2)")
        q = lk.get("pair_q")
        if q is None or not q <= fdr_q:
            problems.append(f"{where}: pair_q {q!r} is not at most FDR_Q {fdr_q}")

    cat = report["catalogue"]
    counts = cat.get("review_counts", {})
    problems += _diff("catalogue.unreviewed", cat.get("unreviewed"), counts.get("unreviewed", 0))
    problems += _diff("catalogue.bindable_entries", cat.get("bindable_entries"), sum(counts.values()))
    problems += _diff("catalogue.unverified", cat.get("unverified"), counts.get("unreviewed", 0) > 0)
    return problems


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="check_report", description=__doc__.split("\n\n")[0])
    parser.add_argument("file", type=Path)
    args = parser.parse_args(None if argv is None else list(argv))
    report = json.loads(args.file.read_text(encoding="utf-8"))
    problems = check(report)
    for line in problems:
        print(line)
    if problems:
        return 1
    print(f"check_report: {args.file.name} agrees with itself")
    return 0


if __name__ == "__main__":
    sys.exit(main())
