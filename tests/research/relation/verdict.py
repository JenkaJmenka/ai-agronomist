"""Selection of the one configuration, and the ADR-029 §6 stop rule (task RR-4).

Both functions read reports only (JSON-like dicts), never data.

**Selection** (ADR-029 §2.3 step 4): among the configurations of channel set
``S-roles`` that are not ablations, the one with the highest score

    sum over the four new families of (recall - clean coincidence rate)

on the **calibration-week** events. A family's recall and coincidence are pooled
over its variants (hits over events). Ties go to the first configuration in the
order ``FAMILY_ORDER`` then shorter window, a rule fixed before any result was
seen. A configuration without a report (no ``k`` met the budget) is not eligible.
Test-week figures are never read.

**Stop rule** (ADR-029 §6), on the **test weeks** of the selected configuration
only. It passes only if every condition holds:

1. ``budget``: episodes per clean test week, in total over its targets, median
   <= 1 and p90 <= 3.
2. ``beats_rules``: for at least one of ``decouple_temp_up``,
   ``decouple_light_down``, ``humidity_stuck`` with jitter (variants with
   sigma > 0) and ``humidity_offset``, pooled over the family's (selected)
   variants: the lower Wilson 95 % bound of the relation recall is above the
   upper Wilson bound of the rules' recall on the same events
   (``baseline_rules.json``) and above the upper Wilson bound of the relation
   layer's own clean coincidence.
3. ``no_ablation``: the selected configuration is a plain ``S-roles`` run: no
   optimistic predictor (humidity deficit), no target lags. Ablation runs are
   never read by conditions 1 and 2.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from tests.research.injection.faults import CROSS_SENSOR_FAMILIES, FAMILIES
from tests.research.injection.metrics import wilson_interval

SELECTION_CHANNEL_SET = "S-roles"
SELECTION_SPLIT = "calibration"
DECISION_SPLIT = "test"
FAMILY_ORDER: tuple[str, ...] = ("ridge", "boosted_trees")
NEW_FAMILIES: tuple[str, ...] = tuple(CROSS_SENSOR_FAMILIES)
BUDGET_MEDIAN = 1.0
BUDGET_P90 = 3.0
PASS = "pass"
FAIL = "fail"


def jitter_variants() -> tuple[str, ...]:
    """``humidity_stuck`` variants with jitter (sigma > 0)."""
    return tuple(v for v, spec in FAMILIES["humidity_stuck"].items() if spec.params.get("sigma", 0.0) > 0)


def stop_rule_variants() -> dict[str, tuple[str, ...]]:
    """The variants pooled per family by condition 2."""
    out = {f: tuple(FAMILIES[f]) for f in NEW_FAMILIES}
    out["humidity_stuck"] = jitter_variants()
    return out


def is_ablation(config: Mapping) -> bool:
    return bool(config.get("ablation")) or bool(config.get("include_related")) or bool(
        config.get("include_target_lags")
    )


def pooled(report: Mapping, family: str, split: str, variants: Sequence[str] | None = None) -> dict:
    """Hits, clean coincidence and events of ``family`` on ``split``, summed over ``variants``."""
    fam = report["families"][family]
    names = list(fam) if variants is None else list(variants)
    events = hits = clean = 0
    for v in names:
        block = fam[v][split]
        events += int(block["events"])
        hits += int(block["hits"])
        clean += int(block["clean_coincidence"])
    return {
        "variants": names,
        "events": events,
        "hits": hits,
        "clean_coincidence": clean,
        "recall": hits / events if events else None,
        "clean_coincidence_rate": clean / events if events else None,
        "recall_wilson95": list(wilson_interval(hits, events)),
        "clean_coincidence_wilson95": list(wilson_interval(clean, events)),
    }


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

def _order_key(config: Mapping) -> tuple:
    fam = config.get("family")
    rank = FAMILY_ORDER.index(fam) if fam in FAMILY_ORDER else len(FAMILY_ORDER)
    return (rank, float(config.get("window_minutes", 0)))


def selection_table(configurations: Mapping[str, Mapping]) -> list[dict]:
    """One row per eligible-looking configuration, in tie-break order, scored on calibration weeks."""
    rows = []
    candidates = [
        (cid, c) for cid, c in configurations.items()
        if c.get("channel_set") == SELECTION_CHANNEL_SET and not is_ablation(c)
    ]
    for cid, c in sorted(candidates, key=lambda item: _order_key(item[1])):
        report = c.get("report")
        row: dict = {
            "config_id": cid,
            "family": c.get("family"),
            "window_minutes": c.get("window_minutes"),
            "k": c.get("k"),
            "split": SELECTION_SPLIT,
        }
        if not report:
            row.update({"eligible": False, "score": None, "per_family": {},
                        "reason": c.get("error", "no report")})
            rows.append(row)
            continue
        per_family = {}
        score = 0.0
        for fam in NEW_FAMILIES:
            p = pooled(report, fam, SELECTION_SPLIT)
            diff = (p["recall"] or 0.0) - (p["clean_coincidence_rate"] or 0.0)
            per_family[fam] = {k: p[k] for k in ("events", "hits", "clean_coincidence", "recall",
                                                 "clean_coincidence_rate")}
            per_family[fam]["recall_minus_coincidence"] = diff
            score += diff
        row.update({"eligible": True, "score": score, "per_family": per_family})
        rows.append(row)
    return rows


def select_configuration(configurations: Mapping[str, Mapping]) -> tuple[str | None, list[dict]]:
    """``(selected config id, selection table)``; ``None`` when no configuration is eligible."""
    table = selection_table(configurations)
    best_id, best_score = None, None
    for row in table:  # table is in tie-break order: a later row must be strictly better
        if row["eligible"] and (best_score is None or row["score"] > best_score):
            best_id, best_score = row["config_id"], row["score"]
    return best_id, table


# ---------------------------------------------------------------------------
# Stop rule
# ---------------------------------------------------------------------------

def _fmt_ci(ci: Sequence[float]) -> str:
    return f"[{ci[0]:.3f}, {ci[1]:.3f}]"


def _budget_condition(report: Mapping) -> dict:
    total = report["budget"][DECISION_SPLIT]["total"]
    median, p90 = total.get("median"), total.get("p90")
    ok = median is not None and p90 is not None and median <= BUDGET_MEDIAN and p90 <= BUDGET_P90
    line = (
        f"budget: episodes per clean test week in total median {median} (<= {BUDGET_MEDIAN:g}), "
        f"p90 {p90} (<= {BUDGET_P90:g}), max {total.get('max')} over {total.get('weeks')} weeks "
        f"-> {'met' if ok else 'not met'}"
    )
    return {"condition": "budget", "passed": bool(ok), "line": line,
            "median": median, "p90": p90, "max": total.get("max"), "weeks": total.get("weeks")}


def _beats_rules_condition(baseline: Mapping, report: Mapping) -> dict:
    rows = []
    for fam, variants in stop_rule_variants().items():
        rel = pooled(report, fam, DECISION_SPLIT, variants)
        rules = pooled(baseline, fam, DECISION_SPLIT, variants)
        for v in variants:
            n_rel = report["families"][fam][v][DECISION_SPLIT]["events"]
            n_rules = baseline["families"][fam][v][DECISION_SPLIT]["events"]
            if n_rel != n_rules:
                raise ValueError(
                    f"{fam}/{v}: {n_rel} test events in the relation report, {n_rules} in the "
                    "baseline: not the same events"
                )
        lo = rel["recall_wilson95"][0]
        above_rules = lo > rules["recall_wilson95"][1]
        above_clean = lo > rel["clean_coincidence_wilson95"][1]
        rows.append({
            "family": fam,
            "variants": list(variants),
            "events": rel["events"],
            "relation_hits": rel["hits"],
            "relation_recall_wilson95": rel["recall_wilson95"],
            "relation_clean_coincidence": rel["clean_coincidence"],
            "relation_clean_coincidence_wilson95": rel["clean_coincidence_wilson95"],
            "rules_hits": rules["hits"],
            "rules_recall_wilson95": rules["recall_wilson95"],
            "above_rules": bool(above_rules),
            "above_own_coincidence": bool(above_clean),
            "passed": bool(above_rules and above_clean),
        })
    winners = [r["family"] for r in rows if r["passed"]]
    parts = [
        f"{r['family']} {r['relation_hits']}/{r['events']} {_fmt_ci(r['relation_recall_wilson95'])} vs rules "
        f"{r['rules_hits']}/{r['events']} {_fmt_ci(r['rules_recall_wilson95'])}, own coincidence "
        f"{r['relation_clean_coincidence']}/{r['events']} {_fmt_ci(r['relation_clean_coincidence_wilson95'])}"
        for r in rows
    ]
    line = (
        "beats the rules (test weeks, lower Wilson bound of relation recall above the rules' upper bound "
        "and above its own clean coincidence's upper bound): "
        + ("; ".join(parts))
        + f" -> {'met by ' + ', '.join(winners) if winners else 'met by no family'}"
    )
    return {"condition": "beats_rules", "passed": bool(winners), "line": line, "families": rows}


def _no_ablation_condition(config_id: str, config: Mapping) -> dict:
    ok = not is_ablation(config) and config.get("channel_set") == SELECTION_CHANNEL_SET
    line = (
        f"does not rest on an ablation: selected {config_id} (channel set {config.get('channel_set')}, "
        f"humidity deficit as predictor {bool(config.get('include_related'))}, target lags "
        f"{bool(config.get('include_target_lags'))}, ablation {config.get('ablation')}); the optimistic and "
        f"target-lag runs are not read -> {'met' if ok else 'not met'}"
    )
    return {"condition": "no_ablation", "passed": bool(ok), "line": line}


def stop_rule(baseline_report: Mapping, relation_report: Mapping) -> dict:
    """ADR-029 §6 on the test weeks of the selected configuration: ``pass`` or ``fail`` with its lines.

    ``relation_report`` is the spike report: ``configurations`` (id -> config with
    its RR-1 ``report``) and ``selected`` (``{"config_id": ...}``).
    """
    selected = relation_report.get("selected") or {}
    config_id = selected.get("config_id")
    configs = relation_report["configurations"]
    if config_id is None or config_id not in configs or not configs[config_id].get("report"):
        line = f"no selected configuration with a report ({config_id!r})"
        return {"result": FAIL, "config_id": config_id,
                "conditions": [{"condition": "selected", "passed": False, "line": line}]}
    config = configs[config_id]
    report = config["report"]
    conditions = [
        _budget_condition(report),
        _beats_rules_condition(baseline_report, report),
        _no_ablation_condition(config_id, config),
    ]
    result = PASS if all(c["passed"] for c in conditions) else FAIL
    return {"result": result, "config_id": config_id, "split": DECISION_SPLIT, "conditions": conditions}
