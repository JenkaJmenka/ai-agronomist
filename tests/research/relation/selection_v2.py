"""Selection of the one configuration of RR-8 and the per-family reading (ADR-029 §9A.6, §9A.7).

Both read reports only (JSON-like dicts), never data.

**Selection** (§9A.6): among the eligible configurations (channel set S-roles,
not an ablation, a ``k`` met both clean checks, an RR-1 report present), the
highest RR-4 score

    sum over the four new families of (recall - clean coincidence rate)

on the **calibration-week** events, each family pooled over its variants
(``verdict.pooled``). Ties go to the first in the order: ridge before boosted
trees, then shorter ``L``, then smaller ``m``, then smaller ``D``. No test-week
figure is read. No eligible configuration: no selection (the stop rule fails).

**Per-family reading** (§9A.7): for each of the four new families, the
eligible configuration with the highest (recall - clean coincidence) of that
family alone on the calibration-week events, same tie order. Each entry is
marked ``informational``: it is not the verdict, and it is not corrected for the
four extra looks at the test weeks. ``decouple_light_down`` edits a covariate,
so its recall on the fault channel is 0 by construction (every configuration
ties at 0 and the first in the tie order is named).
"""

from __future__ import annotations

from collections.abc import Mapping

from tests.research.relation.verdict import (
    FAMILY_ORDER,
    NEW_FAMILIES,
    SELECTION_CHANNEL_SET,
    SELECTION_SPLIT,
    is_ablation,
    pooled,
    stop_rule,
)

INFORMATIONAL = "informational"
COVARIATE_FAMILY = "decouple_light_down"
SELECTION_RULE = (
    "highest sum over the four new families of (recall - clean coincidence rate), pooled over each family's "
    "variants, on the calibration-week events; eligible = S-roles, no ablation, k met both clean checks "
    "(all calibration weeks and forward); ties to the first in the order ridge, boosted_trees, then shorter "
    "L, smaller m, smaller D; no test-week figure is read (ADR-029 §9A.6)"
)


def order_key(config: Mapping) -> tuple:
    fam = config.get("family")
    rank = FAMILY_ORDER.index(fam) if fam in FAMILY_ORDER else len(FAMILY_ORDER)
    return (rank, float(config.get("window_minutes", 0)), float(config.get("share", 0)),
            float(config.get("min_episode_minutes", 0)))


def is_candidate(config: Mapping) -> bool:
    return config.get("channel_set") == SELECTION_CHANNEL_SET and not is_ablation(config)


def is_eligible(config: Mapping) -> bool:
    return bool(config.get("eligible")) and config.get("k") is not None and bool(config.get("report"))


def _family_figures(report: Mapping, family: str) -> dict:
    p = pooled(report, family, SELECTION_SPLIT)
    out = {k: p[k] for k in ("events", "hits", "clean_coincidence", "recall", "clean_coincidence_rate")}
    out["recall_minus_coincidence"] = (p["recall"] or 0.0) - (p["clean_coincidence_rate"] or 0.0)
    return out


def selection_table_v2(configurations: Mapping[str, Mapping]) -> list[dict]:
    """One row per S-roles non-ablation configuration in tie order; eligible ones scored on calibration weeks."""
    rows = []
    candidates = [(cid, c) for cid, c in configurations.items() if is_candidate(c)]
    for cid, c in sorted(candidates, key=lambda item: order_key(item[1])):
        checks = c.get("calibration_checks") or {}
        row: dict = {
            "config_id": cid,
            "family": c.get("family"),
            "window_minutes": c.get("window_minutes"),
            "share": c.get("share"),
            "min_episode_minutes": c.get("min_episode_minutes"),
            "k": c.get("k"),
            "split": SELECTION_SPLIT,
            "all_weeks": {k: checks.get("all_weeks", {}).get(k) for k in ("median", "p90", "meets_budget")},
            "forward": {k: checks.get("forward", {}).get(k) for k in ("median", "p90", "meets_budget")},
        }
        if not is_eligible(c):
            row.update({"eligible": False, "score": None, "per_family": {},
                        "reason": c.get("reason") or c.get("error") or "no report"})
            rows.append(row)
            continue
        per_family = {fam: _family_figures(c["report"], fam) for fam in NEW_FAMILIES}
        row.update({"eligible": True, "score": sum(f["recall_minus_coincidence"] for f in per_family.values()),
                    "per_family": per_family})
        rows.append(row)
    return rows


def _best(table: list[dict], score) -> str | None:
    best_id, best = None, None
    for row in table:  # tie order: a later row must be strictly better
        if row["eligible"]:
            s = score(row)
            if best is None or s > best:
                best_id, best = row["config_id"], s
    return best_id


def select_configuration_v2(configurations: Mapping[str, Mapping]) -> tuple[str | None, list[dict]]:
    """``(selected config id, selection table)``; ``None`` when no configuration is eligible."""
    table = selection_table_v2(configurations)
    return _best(table, lambda row: row["score"]), table


def family_reading(configurations: Mapping[str, Mapping], baseline: Mapping | None = None) -> dict[str, dict]:
    """Per new family: the eligible configuration best for that family alone on calibration weeks.

    With ``baseline`` each entry also carries the three §6 lines of
    ``verdict.stop_rule`` on that configuration's test weeks. Every entry is
    marked informational; none is the verdict.
    """
    table = selection_table_v2(configurations)
    out: dict[str, dict] = {}
    for fam in NEW_FAMILIES:
        cid = _best(table, lambda row, fam=fam: row["per_family"][fam]["recall_minus_coincidence"])
        entry: dict = {
            INFORMATIONAL: True,
            "note": "informational, not the verdict: one of four extra looks at the test weeks, no "
                    "multiplicity correction (ADR-029 §9A.7)",
            "family": fam,
            "config_id": cid,
        }
        if fam == COVARIATE_FAMILY:
            entry["by_construction"] = ("the fault edits the light covariate, which is not a target: recall on "
                                        "the fault channel is 0 by construction")
        if cid is not None:
            row = next(r for r in table if r["config_id"] == cid)
            entry["calibration"] = row["per_family"][fam]
            if baseline is not None:
                v = stop_rule(baseline, {"configurations": configurations, "selected": {"config_id": cid}})
                entry["stop_rule_test_weeks"] = {"result": v["result"],
                                                 "conditions": [{"condition": c["condition"],
                                                                 "passed": c["passed"], "line": c["line"]}
                                                                for c in v["conditions"]]}
        out[fam] = entry
    return out
