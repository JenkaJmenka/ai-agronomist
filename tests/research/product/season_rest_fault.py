"""The injected-fault check of the season rest levels: event outcomes and the read (ADR-090 section 9.3).

Pure: no database, no clock, no file read. ``run_season_rest_fault`` writes one
arm file per arm (``before``: the detector without the build, ``after``: the
build); ``run_season_rest_fault_read`` calls ``read`` on the two.

The rule is ADR-090 section 9.3 (d), fixed before any run:

* per event and arm X: ``hit_X`` (an alert of the fault run on the humidity
  channel in the event window), ``clean_X`` (the same window on the arm's clean
  run), ``found_X = hit_X and not clean_X``;
* paired set ``P``: the kept test events with ``clean_before`` false;
* ``F_X`` = found over ``P``; ``L`` = found before and not after; ``G`` = not
  found before and found after (beside); ``C_X`` = clean over every kept test
  event of arm X; ``B_X`` = the clean-run humidity episodes summed over the
  test weeks;
* ``not readable`` when any of the eight checks fails; otherwise ``met`` when
  all five conditions hold, else ``not met``. Each failing check or condition
  is named in ``reasons``.

Every interval is ``tests.research.injection.metrics.wilson_interval``; the
per-variant found rule is ``run_product_stuck.detected``. Nothing here holds a
reading value or a rest level: ``season_levels_view`` keeps counts only.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import pandas as pd

from src.models.site_detection.site_context import season_of
from tests.research.injection import faults
from tests.research.injection.metrics import Alert, recall_and_coincidence, wilson_interval
from tests.research.injection.weeks import CLEAN_WEEKS_TEST, split_of, week_start
from tests.research.product import real_data_recheck
from tests.research.product.run_product_stuck import detected

FAMILY = "humidity_stuck"
CHANNEL = "humidity"
TAU = 0.10
ARMS: tuple[str, ...] = ("before", "after")
SPLITS: tuple[str, ...] = ("test", "calibration")

WORD_MET = "met"
WORD_NOT_MET = "not met"
WORD_NOT_READABLE = "not readable"

# The eight checks of section 9.3 (d), in the order of the ADR.
CHECKS: tuple[str, ...] = (
    "build_active", "before_without_build", "same_run_inputs", "same_events",
    "pooled_params_equal", "other_channels_equal", "one_humidity_binding", "enough_found_before",
)
# The five conditions of section 9.3 (d), in the order of the ADR.
CONDITIONS: tuple[str, ...] = ("loss", "recall_intervals", "clean_coincidence", "budget", "variants_found")

REPORT_KEYS: tuple[str, ...] = (
    "meta", "word", "reasons", "readable", "counts", "intervals", "conditions", "build", "beside", "limits",
)
ARM_KEYS: tuple[str, ...] = (
    "arm", "seed", "family", "channel", "season_map", "rest_level_quantities", "humidity_bindings",
    "humidity_binding", "pooled_params_digest", "other_channels_clean_digest", "events_scheduled",
    "events_outside_frame", "events", "budget_humidity", "meta",
)
EVENT_KEYS: tuple[str, ...] = ("key", "variant", "week", "day", "split", "season", "hit", "clean")
BINDING_KEYS: tuple[str, ...] = ("binding_key", "quantity", "state", "state_reason", "season_levels_view")
COUNT_KEYS: tuple[str, ...] = (
    "n_test_expected", "n_test_kept", "n_paired", "F_before", "F_after", "L", "G",
    "C_before", "C_after", "B_before", "B_after",
)
META_FIELDS: tuple[str, ...] = (
    "commit", "commit_date", "tenant_sha256", "tenant_rows", "run_started_utc", "tracked_changes_at_run",
)
SEASON_VIEW_KEYS: tuple[str, ...] = ("weeks", "count", "over_limit")

FORBIDDEN_KEYS: frozenset[str] = real_data_recheck.FORBIDDEN_KEYS | {"dwell_values_by_season", "levels"}
# Left out of the pooled params digest (section 9.3 (d) check 5).
_DIGEST_EXCLUDED: tuple[str, ...] = ("dwell_values_by_season", "site_context_signature")
_SEASON_REST_KEY = "dwell_values_by_season"
_REST_QUANTITY = "relative_humidity"

# "Limits of the rule", ADR-090 section 9.3 (d), word for word.
LIMIT_NOT_INDEPENDENT = (
    "The 8 variants share their 24 onsets and hold the same onset value, so the 192 events are not 192 "
    "independent trials. The Wilson interval is narrower than the truth, which `variants_found` and the "
    "per-onset table beside partly offset."
)
LIMIT_ONE_SITE = "One site, one seed, out-of-sample levels from 13 weeks: a lower bound for production (b)."
LIMIT_TAU = "τ is a judgement, not a measured value."
LIMITS: tuple[str, ...] = (LIMIT_NOT_INDEPENDENT, LIMIT_ONE_SITE, LIMIT_TAU)
PRODUCT_STUCK_NOTE = (
    "humidity_stuck test hits and events per variant of tests/research/results/product_stuck.json "
    "(2026-12-10), from before ADR-061; shown beside, not part of the read"
)


# ---------------------------------------------------------------------------
# The thresholds of the rule
# ---------------------------------------------------------------------------


def _check_tau(tau: float) -> None:
    if not 0.0 < tau < 1.0:
        raise ValueError(f"tau must lie in (0, 1), got {tau!r}")


def min_found_before(tau: float = TAU) -> int:
    """``m_min``: the smallest m with ``wilson_interval(0, m)[1] <= tau``."""
    _check_tau(tau)
    m = 1
    while wilson_interval(0, m)[1] > tau:
        m += 1
    return m


def smallest_detectable_loss(found_before: int, tau: float = TAU) -> int | None:
    """``L*``: the smallest L whose upper Wilson limit over ``found_before`` exceeds ``tau``.

    None when ``found_before`` is below ``min_found_before(tau)``: then even
    ``L = 0`` does not meet the loss condition, and the read is not readable.
    """
    _check_tau(tau)
    if found_before < min_found_before(tau):
        return None
    for lost in range(found_before + 1):
        if wilson_interval(lost, found_before)[1] > tau:
            return lost
    return None  # pragma: no cover - wilson_interval(n, n)[1] is 1


def n_test_expected() -> int:
    """Test events per arm before the frame is known: variants x test weeks x event days."""
    return len(faults.FAMILIES[FAMILY]) * len(CLEAN_WEEKS_TEST) * len(faults.EVENT_DAYS)


# ---------------------------------------------------------------------------
# Event outcomes and per-variant blocks
# ---------------------------------------------------------------------------


def event_day(event: faults.FaultEvent) -> int:
    """The event's day of its week (1-based, ``faults.schedule_events``)."""
    return int((pd.Timestamp(event.onset) - week_start(event.week)) // pd.Timedelta(days=1)) + 1


def event_key(variant: str, week: int, day: int) -> str:
    """The event identity (variant, week, day), equal in both arms."""
    return f"{variant}|{int(week)}|{int(day)}"


def event_outcomes(
    events: Iterable[faults.FaultEvent],
    fault_alerts: Sequence[Alert],
    clean_alerts: Sequence[Alert],
    season_map: Mapping[Any, Any] | None,
) -> list[dict[str, Any]]:
    """One dict per event: identity, split, season of its onset (UTC month), ``hit`` and ``clean``.

    ``hit`` and ``clean`` come from ``metrics.recall_and_coincidence`` on the
    one event, so they follow the definitions of ``metrics.py``.
    """
    fault_alerts = list(fault_alerts)
    clean_alerts = list(clean_alerts)
    out: list[dict[str, Any]] = []
    for event in events:
        r = recall_and_coincidence([event], fault_alerts, clean_alerts)
        day = event_day(event)
        season = None
        if season_map is not None:
            season = str(season_of([pd.Timestamp(event.onset)], season_map)[0])
        out.append({
            "key": event_key(event.variant, event.week, day),
            "variant": event.variant,
            "week": int(event.week),
            "day": day,
            "split": split_of(event.week),
            "season": season,
            "hit": bool(r.hits),
            "clean": bool(r.clean_hits),
        })
    return out


def variant_blocks(outcomes: Iterable[Mapping[str, Any]], split: str) -> dict[str, dict[str, Any]]:
    """Per variant, over its outcomes of ``split``: events, hits, clean coincidence and ``detected``."""
    by_variant: dict[str, list[Mapping[str, Any]]] = {}
    for o in outcomes:
        if o["split"] == split:
            by_variant.setdefault(o["variant"], []).append(o)
    out: dict[str, dict[str, Any]] = {}
    for variant in sorted(by_variant):
        rows = by_variant[variant]
        n = len(rows)
        hits = sum(bool(o["hit"]) for o in rows)
        clean = sum(bool(o["clean"]) for o in rows)
        block: dict[str, Any] = {
            "events": n,
            "hits": hits,
            "clean_coincidence": clean,
            "clean_coincidence_rate": clean / n if n else None,
            "recall_wilson95": list(wilson_interval(hits, n)),
        }
        block["detected"] = detected({"test": block})
        out[variant] = block
    return out


# ---------------------------------------------------------------------------
# Digests and the season view
# ---------------------------------------------------------------------------


def _sha256_json(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def params_digest(params: Mapping[str, Any]) -> str:
    """sha256 of the sorted-key JSON of ``params`` without the season rest levels and the context signature."""
    kept = {k: v for k, v in dict(params).items() if k not in _DIGEST_EXCLUDED}
    return _sha256_json(kept)


def alerts_digest(alerts: Iterable[Alert], exclude_channel: str) -> str:
    """sha256 of the sorted (channel, timestamp, detector) of every alert not on ``exclude_channel``."""
    rows = sorted(
        (a.channel, pd.Timestamp(a.timestamp).isoformat(), a.detector)
        for a in alerts if a.channel != exclude_channel
    )
    return _sha256_json([list(r) for r in rows])


def season_levels_view(params: Mapping[str, Any] | None) -> dict[str, Any]:
    """Whether the params hold rest levels per season, and per season counts only (never a level)."""
    block = (params or {}).get(_SEASON_REST_KEY)
    if not isinstance(block, Mapping):
        return {"season_levels_present": False, "seasons": {}}
    seasons: dict[str, dict[str, Any]] = {}
    for name, entry in sorted((block.get("seasons") or {}).items()):
        entry = entry if isinstance(entry, Mapping) else {}
        view = {k: entry.get(k) for k in SEASON_VIEW_KEYS}
        view["levels_count"] = len(entry.get("levels") or [])
        seasons[str(name)] = view
    return {"season_levels_present": True, "seasons": seasons}


def forbidden_keys(obj: Any, path: str = "$") -> list[str]:
    """Paths of every key of ``FORBIDDEN_KEYS`` in ``obj``, at any depth."""
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if k in FORBIDDEN_KEYS:
                found.append(p)
            found.extend(forbidden_keys(v, p))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(forbidden_keys(v, f"{path}[{i}]"))
    return found


# ---------------------------------------------------------------------------
# The read
# ---------------------------------------------------------------------------


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise ValueError(f"malformed arm file: {message}")


def _validate_arm(doc: Any, arm: str) -> None:
    _require(isinstance(doc, Mapping), f"the {arm} arm is not an object")
    missing = [k for k in ARM_KEYS if k not in doc]
    _require(not missing, f"the {arm} arm lacks {missing}")
    _require(doc["arm"] == arm, f"the {arm} arm file says arm {doc['arm']!r}")
    _require(isinstance(doc["events"], list), f"{arm}.events is not a list")
    keys: set[str] = set()
    for e in doc["events"]:
        _require(isinstance(e, Mapping) and all(k in e for k in EVENT_KEYS), f"an event of {arm} lacks {EVENT_KEYS}")
        _require(isinstance(e["hit"], bool) and isinstance(e["clean"], bool), f"{arm} event {e['key']}: hit/clean")
        _require(e["split"] in (*SPLITS, "other"), f"{arm} event {e['key']}: split {e['split']!r}")
        _require(e["key"] not in keys, f"{arm} event {e['key']} appears twice")
        keys.add(e["key"])
    _require(isinstance(doc["meta"], Mapping), f"{arm}.meta is not an object")
    budget = doc["budget_humidity"]
    _require(isinstance(budget, Mapping) and isinstance(budget.get("test"), Mapping)
             and type(budget["test"].get("sum")) is int, f"{arm}.budget_humidity.test.sum is not a count")
    binding = doc["humidity_binding"]
    _require(binding is None or (isinstance(binding, Mapping) and all(k in binding for k in BINDING_KEYS)),
             f"{arm}.humidity_binding lacks {BINDING_KEYS}")
    _require(type(doc["humidity_bindings"]) is int, f"{arm}.humidity_bindings is not a count")


def _view(doc: Mapping[str, Any]) -> Mapping[str, Any]:
    binding = doc["humidity_binding"]
    view = binding.get("season_levels_view") if binding else None
    return view if isinstance(view, Mapping) else {"season_levels_present": False, "seasons": {}}


def _levels_counts(view: Mapping[str, Any]) -> list[int]:
    return [int((s or {}).get("levels_count") or 0) for s in (view.get("seasons") or {}).values()]


def _found(event: Mapping[str, Any]) -> bool:
    return bool(event["hit"]) and not bool(event["clean"])


def _test_events(doc: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    return [e for e in doc["events"] if e["split"] == "test"]


def _identity(e: Mapping[str, Any]) -> tuple[str, str, int, int, str, str | None]:
    return (e["key"], e["variant"], e["week"], e["day"], e["split"], e["season"])


def _arm_meta(doc: Mapping[str, Any]) -> dict[str, Any]:
    meta = doc["meta"]
    return {k: meta.get(k) for k in META_FIELDS}


def _checks(before: Mapping[str, Any], after: Mapping[str, Any], f_before: int, m_min: int) -> dict[str, bool]:
    view_b, view_a = _view(before), _view(after)
    mb, ma = before["meta"], after["meta"]
    same_inputs = (
        mb.get("commit") == ma.get("commit")
        and mb.get("tenant_sha256") == ma.get("tenant_sha256")
        and before["seed"] == after["seed"]
        and before["season_map"] == after["season_map"]
        and mb.get("tracked_changes_at_run") is not True
        and ma.get("tracked_changes_at_run") is not True
    )
    ids_b = sorted(_identity(e) for e in before["events"])
    ids_a = sorted(_identity(e) for e in after["events"])
    return {
        "build_active": bool(view_a.get("season_levels_present")) and any(n > 0 for n in _levels_counts(view_a)),
        "before_without_build": (
            not view_b.get("season_levels_present")
            and list(before["rest_level_quantities"]) == []
            and _REST_QUANTITY in list(after["rest_level_quantities"])
        ),
        "same_run_inputs": same_inputs,
        "same_events": ids_b == ids_a and bool(_test_events(before)),
        "pooled_params_equal": (
            before["pooled_params_digest"] is not None
            and before["pooled_params_digest"] == after["pooled_params_digest"]
        ),
        "other_channels_equal": before["other_channels_clean_digest"] == after["other_channels_clean_digest"],
        "one_humidity_binding": before["humidity_bindings"] == 1 and after["humidity_bindings"] == 1,
        "enough_found_before": f_before >= m_min,
    }


def _beside(before: Mapping[str, Any], after: Mapping[str, Any], paired: Sequence[str],
            ev_b: Mapping[str, Mapping[str, Any]], ev_a: Mapping[str, Mapping[str, Any]],
            gained: int, f_before: int, product_stuck: Mapping[str, Any] | None) -> dict[str, Any]:
    per_variant = {
        arm: {split: variant_blocks(doc["events"], split) for split in SPLITS}
        for arm, doc in (("before", before), ("after", after))
    }
    onsets: dict[tuple[int, int], dict[str, Any]] = {}
    seasons: dict[str, dict[str, int]] = {}
    for k in paired:
        e = ev_b[k]
        lost = _found(e) and not _found(ev_a[k])
        o = onsets.setdefault((e["week"], e["day"]), {"week": e["week"], "day": e["day"], "paired": 0,
                                                       "found_before": 0, "lost_variants": 0})
        o["paired"] += 1
        o["found_before"] += _found(e)
        o["lost_variants"] += lost
        s = seasons.setdefault(str(e["season"]), {"paired": 0, "F_before": 0, "L": 0})
        s["paired"] += 1
        s["F_before"] += _found(e)
        s["L"] += lost
    binding_state = {}
    for arm, doc in (("before", before), ("after", after)):
        b = doc["humidity_binding"]
        binding_state[arm] = None if b is None else {k: b[k] for k in BINDING_KEYS if k != "season_levels_view"}
    out: dict[str, Any] = {
        "per_variant": per_variant,
        "per_onset": [onsets[k] for k in sorted(onsets)],
        "per_season": {k: seasons[k] for k in sorted(seasons)},
        "G": gained,
        "humidity_binding": binding_state,
        "after_season_view": copy.deepcopy(dict(_view(after))),
        "L_star_at_F_before": smallest_detectable_loss(f_before, TAU),
        "events_scheduled": {arm: doc["events_scheduled"] for arm, doc in (("before", before), ("after", after))},
        "events_outside_frame": {arm: doc["events_outside_frame"]
                                 for arm, doc in (("before", before), ("after", after))},
        "budget_humidity": {arm: doc["budget_humidity"] for arm, doc in (("before", before), ("after", after))},
        "product_stuck_before_adr061": None,
    }
    if product_stuck is not None:
        variants = (product_stuck.get("families") or {}).get(FAMILY) or {}
        out["product_stuck_before_adr061"] = {
            "note": PRODUCT_STUCK_NOTE,
            "commit": (product_stuck.get("meta") or {}).get("commit"),
            "variants": {
                v: {"test_hits": b["test"]["hits"], "test_events": b["test"]["events"]}
                for v, b in sorted(variants.items())
            },
        }
    return out


def read(before: Mapping[str, Any], after: Mapping[str, Any], *,
         product_stuck: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """The read of ADR-090 section 9.3 (d) over the two arm documents (module docstring).

    Raises ``ValueError`` on a malformed arm document and ``RuntimeError`` when
    the output would hold a key of ``FORBIDDEN_KEYS``.
    """
    _validate_arm(before, "before")
    _validate_arm(after, "after")
    m_min = min_found_before(TAU)

    test_b = _test_events(before)
    test_a = _test_events(after)
    ev_b = {e["key"]: e for e in test_b}
    ev_a = {e["key"]: e for e in test_a}
    common = sorted(set(ev_b) & set(ev_a))
    paired = [k for k in common if not ev_b[k]["clean"]]
    f_before = sum(_found(ev_b[k]) for k in paired)
    f_after = sum(_found(ev_a[k]) for k in paired)
    lost = sum(_found(ev_b[k]) and not _found(ev_a[k]) for k in paired)
    gained = sum(not _found(ev_b[k]) and _found(ev_a[k]) for k in paired)
    c_before = sum(bool(e["clean"]) for e in test_b)
    c_after = sum(bool(e["clean"]) for e in test_a)
    b_before = int(before["budget_humidity"]["test"]["sum"])
    b_after = int(after["budget_humidity"]["test"]["sum"])
    n_paired = len(paired)

    readable = _checks(before, after, f_before, m_min)

    recall_before = list(wilson_interval(f_before, n_paired))
    recall_after = list(wilson_interval(f_after, n_paired))
    loss = list(wilson_interval(lost, f_before))
    blocks_b = variant_blocks(before["events"], "test")
    blocks_a = variant_blocks(after["events"], "test")
    found_before_variants = [v for v, b in blocks_b.items() if b["detected"]]
    missed_after = [v for v in found_before_variants if not (blocks_a.get(v) or {}).get("detected", False)]
    conditions = {
        "loss": {"holds": loss[1] <= TAU, "upper": loss[1], "tau": TAU},
        "recall_intervals": {"holds": recall_after[1] >= recall_before[0],
                             "after_upper": recall_after[1], "before_lower": recall_before[0]},
        "clean_coincidence": {"holds": c_after <= c_before, "C_before": c_before, "C_after": c_after},
        "budget": {"holds": b_after <= b_before, "B_before": b_before, "B_after": b_after},
        "variants_found": {"holds": not missed_after, "found_before": found_before_variants,
                           "not_found_after": missed_after},
    }

    failed_checks = [c for c in CHECKS if not readable[c]]
    failed_conditions = [c for c in CONDITIONS if not conditions[c]["holds"]]
    if failed_checks:
        word, reasons = WORD_NOT_READABLE, failed_checks
    elif failed_conditions:
        word, reasons = WORD_NOT_MET, failed_conditions
    else:
        word, reasons = WORD_MET, []

    view_b, view_a = _view(before), _view(after)
    report: dict[str, Any] = {
        "meta": {
            "rule": "ADR-090 section 9.3 (d)",
            "family": FAMILY,
            "channel": CHANNEL,
            "tau": TAU,
            "m_min": m_min,
            "seed": {"before": before["seed"], "after": after["seed"]},
            "season_map_equal": before["season_map"] == after["season_map"],
            "arms": {"before": _arm_meta(before), "after": _arm_meta(after)},
            "product_stuck_given": product_stuck is not None,
        },
        "word": word,
        "reasons": reasons,
        "readable": readable,
        "counts": {
            "n_test_expected": n_test_expected(),
            "n_test_kept": len(test_b),
            "n_paired": n_paired,
            "F_before": f_before,
            "F_after": f_after,
            "L": lost,
            "G": gained,
            "C_before": c_before,
            "C_after": c_after,
            "B_before": b_before,
            "B_after": b_after,
        },
        "intervals": {"recall_before": recall_before, "recall_after": recall_after, "loss": loss},
        "conditions": conditions,
        "build": {
            "active": readable["build_active"],
            "before": {"season_levels_present": bool(view_b.get("season_levels_present")),
                       "rest_level_quantities": list(before["rest_level_quantities"])},
            "after": {"season_levels_present": bool(view_a.get("season_levels_present")),
                      "rest_level_quantities": list(after["rest_level_quantities"]),
                      "seasons_with_levels": sorted(
                          str(n) for n, s in (view_a.get("seasons") or {}).items()
                          if int((s or {}).get("levels_count") or 0) > 0)},
        },
        "beside": _beside(before, after, paired, ev_b, ev_a, gained, f_before, product_stuck),
        "limits": list(LIMITS),
    }
    bad = forbidden_keys(report)
    if bad:
        raise RuntimeError(f"the read would hold forbidden keys: {bad}")
    return report


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.1f} %"


def _interval(w: Sequence[float]) -> str:
    return f"[{100 * w[0]:.1f}, {100 * w[1]:.1f}] %"


def _yes(b: Any) -> str:
    return "yes" if b else "no"


def render_markdown(report: Mapping[str, Any]) -> str:
    """The read as Markdown: word and reasons, build, counts, intervals, conditions, beside, limits."""
    meta, counts, cond, build, beside = (report[k] for k in ("meta", "counts", "conditions", "build", "beside"))
    lines = [
        "# Injected-fault check of the season rest levels (ADR-090 section 9)",
        "",
        f"**Word: {report['word']}**",
        "",
        "Reasons: " + (", ".join(f"`{r}`" for r in report["reasons"]) if report["reasons"] else "none") + ".",
        "",
        f"Rule: {meta['rule']}, τ = {meta['tau']:g}, m_min = {meta['m_min']}. Family `{meta['family']}`, "
        f"channel `{meta['channel']}`. Seed before {meta['seed']['before']}, after {meta['seed']['after']}.",
        "",
        "| arm | commit | tenant sha256 | rows | tracked changes at run |",
        "|---|---|---|---|---|",
    ]
    for arm in ARMS:
        m = meta["arms"][arm]
        sha = m.get("tenant_sha256")
        lines.append(f"| {arm} | `{m.get('commit')}` | {'–' if not sha else '`' + str(sha)[:16] + '…`'} | "
                     f"{m.get('tenant_rows')} | {m.get('tracked_changes_at_run')} |")
    lines += [
        "",
        "## Build",
        "",
        f"Build active in the after arm: {_yes(build['active'])}. Seasons with levels after: "
        f"{', '.join(build['after']['seasons_with_levels']) or 'none'}.",
        "",
        "| arm | season levels in params | rest-level table |",
        "|---|---|---|",
    ]
    for arm in ARMS:
        b = build[arm]
        lines.append(f"| {arm} | {_yes(b['season_levels_present'])} | "
                     f"{', '.join(b['rest_level_quantities']) or '()'} |")
    lines += ["", "## Readable", "", "| check | holds |", "|---|---|"]
    for name in CHECKS:
        lines.append(f"| `{name}` | {_yes(report['readable'][name])} |")
    lines += ["", "## Counts and intervals", "", "| count | value |", "|---|---|"]
    for name in COUNT_KEYS:
        lines.append(f"| {name} | {counts[name]} |")
    iv = report["intervals"]
    lines += [
        "",
        f"- recall before F_before/|P|: {counts['F_before']}/{counts['n_paired']} {_interval(iv['recall_before'])}",
        f"- recall after F_after/|P|: {counts['F_after']}/{counts['n_paired']} {_interval(iv['recall_after'])}",
        f"- loss L/F_before: {counts['L']}/{counts['F_before']} {_interval(iv['loss'])}",
        "",
        "## Conditions",
        "",
        "| condition | holds |",
        "|---|---|",
    ]
    for name in CONDITIONS:
        lines.append(f"| `{name}` | {_yes(cond[name]['holds'])} |")
    lines += ["", "## Beside, not read", "", f"G (not found before, found after): {beside['G']}. "
              f"L* at the measured F_before: {beside['L_star_at_F_before'] if beside['L_star_at_F_before'] is not None else '–'}.",
              "", "### Per variant (test | calibration)", "",
              "| arm | variant | test events | test hits | test clean | detected | calibration events | "
              "calibration hits | calibration clean |", "|---|---|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        pv = beside["per_variant"][arm]
        for v in sorted(set(pv["test"]) | set(pv["calibration"])):
            t, c = pv["test"].get(v, {}), pv["calibration"].get(v, {})
            lines.append(f"| {arm} | {v} | {t.get('events', 0)} | {t.get('hits', 0)} | "
                         f"{t.get('clean_coincidence', 0)} | {_yes(t.get('detected'))} | {c.get('events', 0)} | "
                         f"{c.get('hits', 0)} | {c.get('clean_coincidence', 0)} |")
    lines += ["", "### Per onset (paired events)", "", "| week | day | paired | found before | lost (variants) |",
              "|---|---|---|---|---|"]
    for o in beside["per_onset"]:
        lines.append(f"| {o['week']} | {o['day']} | {o['paired']} | {o['found_before']} | {o['lost_variants']} |")
    lines += ["", "### Per season (paired events)", "", "| season | paired | F_before | L |", "|---|---|---|---|"]
    for name, s in beside["per_season"].items():
        lines.append(f"| {name} | {s['paired']} | {s['F_before']} | {s['L']} |")
    lines += ["", "### Humidity binding per arm", "", "| arm | binding | quantity | state | reason |",
              "|---|---|---|---|---|"]
    for arm in ARMS:
        b = beside["humidity_binding"][arm]
        if b is None:
            lines.append(f"| {arm} | none or not unique | – | – | – |")
        else:
            lines.append(f"| {arm} | {b['binding_key']} | {b['quantity']} | {b['state']} | "
                         f"{b['state_reason'] or '–'} |")
    view = beside["after_season_view"]
    lines += ["", "### After arm, per season (counts only)", "",
              "| season | weeks | count | over limit | levels kept |", "|---|---|---|---|---|"]
    for name, s in (view.get("seasons") or {}).items():
        lines.append(f"| {name} | {s.get('weeks')} | {s.get('count')} | {_yes(s.get('over_limit'))} | "
                     f"{s.get('levels_count')} |")
    ps = beside["product_stuck_before_adr061"]
    lines += ["", "### product_stuck.json, from before ADR-061", ""]
    if ps is None:
        lines.append("Not given.")
    else:
        lines += [ps["note"] + ".", "", "| variant | test hits | test events |", "|---|---|---|"]
        for v, b in ps["variants"].items():
            lines.append(f"| {v} | {b['test_hits']} | {b['test_events']} |")
    lines += ["", "## Limits of the rule", ""]
    lines += [f"- {text}" for text in report["limits"]]
    lines.append("")
    return "\n".join(lines)
