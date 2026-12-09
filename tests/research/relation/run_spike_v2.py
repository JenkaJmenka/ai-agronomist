"""Relation spike, second and last iteration (ADR-029 §9A; task RR-8).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation.run_spike_v2 \\
        --out tests/research/results/relation_spike_v2.json [--only <configuration id>] [--compare <json>]

What it does, one step after another:

1. For each model family (ridge, boosted trees) on S-roles: fit a
   ``spike_v2.ModelSetPair`` (RR-4's model set on the 13 calibration weeks and
   the forward model set on the early weeks). For each (L, m, D) of the grid
   (``rule_v2``; 96 configurations): ``k`` by both clean checks
   (``rule_v2.calibrate_k_v2_many``); if a ``k`` exists, RR-1's ``evaluate()``
   over every family variant and the clean budget per target. L, m, D and k
   are post-processing of the cached residuals.
2. Selection (``selection_v2.select_configuration_v2``) on calibration-week
   events, and the informational per-family reading (``selection_v2.family_reading``).
3. For the selected configuration: the ``optimistic`` and ``target_lags``
   ablations and the same (family, L, m, D) on S-interim, each with its own k by
   the same two checks.
4. The response test (``response_report``): the cause of ``undefined`` for
   RR-4's ``boosted_trees:S-roles:1h`` (k 4.5) and ``ridge:S-interim:1h``, and the
   ``undefined`` share before and after the fix for those and for the selected
   configuration. The response verdict never gates an alert.
5. ``verdict.stop_rule`` (unchanged) against ``baseline_rules.json`` on the
   selected configuration.

``--only`` runs the named configurations only (no selection, no ablation, no
response, no verdict); ``--compare <json>`` then checks their k, events, hits,
clean coincidence and budget against a committed report
(``run_spike.compare_configs``).

Output: the JSON report at ``--out`` and a Markdown report beside it (same stem,
``.md``). Both hold counts, rates, intervals, week numbers and model settings
only, never a reading value and never a row of the tenant file. Computation
runs single-threaded (``threadpoolctl``) so a rerun reproduces it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from tests.research.injection.faults import FAMILIES
from tests.research.injection.metrics import Alert, budget
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.relation.rule_v2 import (
    EARLY_WEEKS,
    K_GRID_V2,
    K_START_V2,
    K_STEP_V2,
    K_STOP_V2,
    LATE_WEEKS,
    MIN_EPISODE_MINUTES,
    SHARES_V2,
    WINDOWS_V2,
)
from tests.research.relation.run_spike import (
    ABLATIONS,
    BASELINE_JSON,
    CHANNEL_SETS,
    MODEL_FAMILIES,
    RESULTS_DIR,
    TENANT_CSV_ENV_VAR,
    _sha256,
    compare_configs,
    run_metadata,
)
from tests.research.relation.selection_v2 import SELECTION_RULE, family_reading, select_configuration_v2
from tests.research.relation.verdict import NEW_FAMILIES, SELECTION_CHANNEL_SET, stop_rule

RR4_JSON = RESULTS_DIR / "relation_spike.json"
RR4_CONFIG = "boosted_trees:S-roles:1h"
RR4_K = 4.5
DIAGNOSIS_CONFIGS: tuple[tuple[str, str, int], ...] = (
    ("boosted_trees", "S-roles", 60),
    ("ridge", "S-interim", 60),
)
WINDOW_LABELS_V2: dict[str, int] = {"1h": 60, "3h": 180, "6h": 360, "12h": 720}
SPLITS: dict[str, tuple[int, ...]] = {"test": CLEAN_WEEKS_TEST, "calibration": CLEAN_WEEKS_CALIBRATION}
FAMILY_TARGET: dict[str, str] = {
    "decouple_temp_up": "temperature",
    "decouple_light_down": "light",
    "humidity_stuck": "humidity",
    "humidity_offset": "humidity",
}

assert tuple(WINDOW_LABELS_V2.values()) == WINDOWS_V2


def _log(msg: str) -> None:
    print(f"[run_spike_v2 {datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Configuration ids
# ---------------------------------------------------------------------------

def window_label_v2(minutes: float) -> str:
    for label, m in WINDOW_LABELS_V2.items():
        if m == int(minutes):
            return label
    raise KeyError(f"no window label for {minutes} min")


def config_id_v2(family: str, channel_set: str, window_minutes: float, share: float, min_minutes: float,
                 ablation: str | None = None) -> str:
    base = f"{family}:{channel_set}:{window_label_v2(window_minutes)}:m{share:g}:d{int(min_minutes)}"
    return f"{base}:{ablation}" if ablation else base


def parse_config_id_v2(cid: str) -> tuple[str, str, int, float, int, str | None]:
    parts = cid.split(":")
    if len(parts) not in (5, 6):
        raise ValueError(f"configuration {cid!r}: expected family:set:L:m<m>:d<D>[:ablation]")
    family, channel_set, label, m_part, d_part = parts[:5]
    ablation = parts[5] if len(parts) == 6 else None
    if family not in MODEL_FAMILIES:
        raise ValueError(f"{cid!r}: unknown family {family!r}; known {MODEL_FAMILIES}")
    if channel_set not in CHANNEL_SETS:
        raise ValueError(f"{cid!r}: unknown channel set {channel_set!r}; known {tuple(CHANNEL_SETS)}")
    if label not in WINDOW_LABELS_V2:
        raise ValueError(f"{cid!r}: unknown window {label!r}; known {tuple(WINDOW_LABELS_V2)}")
    try:
        share = float(m_part[1:]) if m_part.startswith("m") else None
        minutes = int(d_part[1:]) if d_part.startswith("d") else None
    except ValueError:
        share = minutes = None
    if share not in SHARES_V2:
        raise ValueError(f"{cid!r}: share {m_part!r}; known m{SHARES_V2}")
    if minutes not in MIN_EPISODE_MINUTES:
        raise ValueError(f"{cid!r}: minimum episode length {d_part!r}; known d{MIN_EPISODE_MINUTES}")
    if ablation is not None and (ablation not in ABLATIONS or channel_set != SELECTION_CHANNEL_SET):
        raise ValueError(f"{cid!r}: ablations are {ABLATIONS} on {SELECTION_CHANNEL_SET} only")
    if config_id_v2(family, channel_set, WINDOW_LABELS_V2[label], share, minutes, ablation) != cid:
        raise ValueError(f"{cid!r}: not in canonical form")
    return family, channel_set, WINDOW_LABELS_V2[label], share, minutes, ablation


def main_config_ids_v2() -> list[str]:
    """The 96 configurations of §9A.5 in tie order (ridge first, then shorter L, smaller m, smaller D)."""
    return [config_id_v2(f, SELECTION_CHANNEL_SET, L, m, D)
            for f in MODEL_FAMILIES for L in WINDOWS_V2 for m in SHARES_V2 for D in MIN_EPISODE_MINUTES]


# ---------------------------------------------------------------------------
# Running configurations
# ---------------------------------------------------------------------------

def per_target_budget(alerts: Sequence[Alert]) -> dict:
    """Episodes per clean week per target (with the per-week counts), per split."""
    tagged = [Alert(a.channel, a.timestamp, a.channel) for a in alerts]
    targets = sorted({a.channel for a in tagged})
    out: dict = {}
    for split, weeks in SPLITS.items():
        out[split] = {}
        for t in targets:
            out[split][t] = budget([a for a in tagged if a.channel == t], weeks)["total"]
    return out


def fit_pair(raw_frame: pd.DataFrame, family: str, channel_set: str, ablation: str | None, seed: int):
    from tests.research.relation.channels import load_table
    from tests.research.relation.spike_v2 import ModelSetPair

    started = time.monotonic()
    pair = ModelSetPair(load_table(CHANNEL_SETS[channel_set]), family, include_related=ablation == "optimistic",
                        include_target_lags=ablation == "target_lags", seed=seed).fit(raw_frame)
    secs = round(time.monotonic() - started, 1)
    _log(f"fitted {family}:{channel_set}{':' + ablation if ablation else ''} (all + forward) in {secs} s")
    return pair, secs


def run_pair(raw_frame: pd.DataFrame, family: str, channel_set: str, ablation: str | None,
             combos: Sequence[tuple[int, float, int]], *, seed: int, pair=None) -> tuple[dict[str, dict], Any]:
    """Fit one pair (unless given) and evaluate the (L, m, D) combos on it. Returns config id -> record."""
    from tests.research.injection.detector_api import evaluate
    from tests.research.relation.spike_v2 import SpikeDetectorV2

    fit_seconds = None
    if pair is None:
        pair, fit_seconds = fit_pair(raw_frame, family, channel_set, ablation, seed)
    settings = pair.settings()
    by_lm: dict[tuple[int, float], list[int]] = {}
    for L, m, D in combos:
        by_lm.setdefault((int(L), float(m)), []).append(int(D))
    records: dict[str, dict] = {}
    for (L, m), Ds in by_lm.items():
        t0 = time.monotonic()
        checks = pair.calibrate(L, m, sorted(Ds))
        _log(f"{family}:{channel_set}:{window_label_v2(L)}:m{m:g}: k by D "
             f"{ {d: checks[d]['k'] for d in sorted(Ds)} } ({round(time.monotonic() - t0, 1)} s)")
        for D in sorted(Ds):
            cid = config_id_v2(family, channel_set, L, m, D, ablation)
            res = checks[D]
            record: dict[str, Any] = {
                "family": family, "channel_set": channel_set, "channel_table": CHANNEL_SETS[channel_set],
                "window_minutes": L, "share": m, "min_episode_minutes": D, "ablation": ablation,
                "include_related": ablation == "optimistic", "include_target_lags": ablation == "target_lags",
                "seed": int(seed), "fit_seconds": fit_seconds, **settings,
                "k": res["k"], "eligible": res["eligible"],
                "calibration_checks": {"first_k_all_weeks": res["first_k_all_weeks"],
                                       "first_k_forward": res["first_k_forward"],
                                       "all_weeks": _check_dict(res["all_weeks"], CLEAN_WEEKS_CALIBRATION),
                                       "forward": _check_dict(res["forward"], LATE_WEEKS)},
            }
            if not res["eligible"]:
                record.update({"report": None, "reason": res["reason"]})
                records[cid] = record
                _log(f"{cid}: not eligible ({res['reason']})")
                continue
            t1 = time.monotonic()
            det = SpikeDetectorV2(pair, L, m, D, res["k"], name=cid)
            record["report"] = evaluate(det, raw_frame, list(FAMILIES), seed=seed)
            record["clean_budget_by_target"] = per_target_budget(det.alerts(raw_frame))
            record["eval_seconds"] = round(time.monotonic() - t1, 1)
            records[cid] = record
            b = record["report"]["budget"]["test"]["total"]
            _log(f"{cid}: k={res['k']} evaluated in {record['eval_seconds']} s"
                 + ("" if channel_set == SELECTION_CHANNEL_SET and ablation is None
                    else f"; test budget median {b['median']} p90 {b['p90']}"))
    return records, pair


def _check_dict(res: dict, weeks: Sequence[int]) -> dict:
    out = {k: v for k, v in res.items() if k != "episodes_per_week"}
    out["episodes_per_week"] = dict(zip(map(str, weeks), map(int, res["episodes_per_week"])))
    return out


def run_configs(raw_frame: pd.DataFrame, ids: Sequence[str], *, seed: int, pairs: dict | None = None) -> dict:
    groups: dict[tuple, list[tuple[int, float, int]]] = {}
    for cid in ids:
        family, channel_set, L, m, D, ablation = parse_config_id_v2(cid)
        groups.setdefault((family, channel_set, ablation), []).append((L, m, D))
    out: dict[str, dict] = {}
    for key, combos in groups.items():
        recs, pair = run_pair(raw_frame, *key, combos, seed=seed, pair=(pairs or {}).get(key))
        if pairs is not None:
            pairs[key] = pair
        out.update(recs)
    return out


# ---------------------------------------------------------------------------
# Response: diagnosis and fix
# ---------------------------------------------------------------------------

def response_figures(raw_frame: pd.DataFrame, ms, mask_for, L: float, k: float, *, seed: int,
                     families: Sequence[str]) -> dict:
    """Before/after reading of every alert window of ``mask_for`` on model set ``ms`` (window L, level k)."""
    from tests.research.relation.response import fit_levels
    from tests.research.relation.response_report import AlertScorer, clean_window_causes, collect, summarize
    from tests.research.relation.response_v2 import choose_response_window

    targets = list(ms.plan.target_keys)
    t0 = time.monotonic()
    before = {t: fit_levels(ms.oof, t, L, ms.scale.centre) for t in targets}
    after, chosen, rows = choose_response_window(ms.oof, targets, ms.scale.centre, longer_than=L)
    _log(f"response window chosen on clean calibration windows: {chosen['response_minutes']} min, floor by hour "
         f"{chosen['noise_floor_by_hour']} ({round(time.monotonic() - t0, 1)} s)")

    def scorer_for(frame):
        obs, pred, mask = mask_for(frame)
        return AlertScorer(obs, pred, mask, ms.scale.centre, before, L, after)

    tally = collect(scorer_for, raw_frame, seed=seed, families=families)
    summary = summarize(tally, targets, families)
    summary["clean_calibration_windows"] = clean_window_causes(ms.oof, ms.scale.centre, before, L, after)
    summary["levels"] = {
        "before": {t: {"window_minutes": L, "noise_floor": lv.noise_floor, "rho": lv.rho, "gain_z": lv.gain_z,
                       "clean_windows": lv.clean_windows} for t, lv in before.items()},
        "after": {t: {"window_minutes": lv.response_minutes, "noise_floor": lv.base.noise_floor,
                      "noise_floor_by_hour": lv.floor_by_hour is not None, "rho": lv.base.rho,
                      "gain_z": lv.base.gain_z, "clean_windows": lv.base.clean_windows}
                  for t, lv in after.items()},
    }
    summary["response_window_choice"] = {"chosen": {k_: chosen[k_] for k_ in ("response_minutes",
                                                                             "noise_floor_by_hour",
                                                                             "undefined_share")},
                                         "rule": ("lowest undefined share on clean out-of-fold calibration "
                                                  "windows, pooled over targets, among R in 3/6/12/24 h longer "
                                                  "than L and global or per-hour floor; ties to shorter R, then "
                                                  "the global floor"),
                                         "candidates": rows}
    summary["window_minutes"] = L
    summary["k"] = k
    _log(f"response figures done ({round(time.monotonic() - t0, 1)} s)")
    return summary


def diagnosis_run(raw_frame: pd.DataFrame, family: str, channel_set: str, L: int, *, seed: int, ms=None) -> dict:
    """RR-4's configuration (its own model set, k by RR-4's calibrate_k, D 0, m 0.8) read before and after."""
    from tests.research.relation.channels import load_table
    from tests.research.relation.spike import SpikeDetector, SpikeModelSet

    if ms is None:
        ms = SpikeModelSet(load_table(CHANNEL_SETS[channel_set]), family, seed=seed).fit(raw_frame)
    det = SpikeDetector(ms, L).fit()
    cid = f"{family}:{channel_set}:{window_label_v2(L)}"
    _log(f"diagnosis {cid}: k={det.k_}")
    fams = list(FAMILIES)
    out = response_figures(raw_frame, ms, det.score, L, det.k_, seed=seed, families=fams)
    out["config_id"] = cid
    ms.clear_cache()
    return out


def selected_response(raw_frame: pd.DataFrame, pair, config: dict, *, seed: int) -> dict:
    from tests.research.relation.spike_v2 import SpikeDetectorV2

    det = SpikeDetectorV2(pair, config["window_minutes"], config["share"], config["min_episode_minutes"],
                          config["k"], name="selected")
    return response_figures(raw_frame, pair.all, det.score, config["window_minutes"], config["k"], seed=seed,
                            families=list(FAMILIES))


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def rr4_figures() -> dict:
    """RR-4's committed figures of boosted_trees:S-roles:1h (budget and the four new families)."""
    from tests.research.relation.verdict import pooled, stop_rule_variants

    rr4 = json.loads(RR4_JSON.read_text(encoding="utf-8"))
    c = rr4["configurations"][RR4_CONFIG]
    rep = c["report"]
    fams = {}
    for fam, variants in stop_rule_variants().items():
        fams[fam] = {split: {k: v for k, v in pooled(rep, fam, split, variants).items() if k != "variants"}
                     for split in SPLITS}
    return {"file": "tests/research/results/relation_spike.json", "config_id": RR4_CONFIG, "k": c["k"],
            "commit": rr4["meta"]["commit"], "verdict": rr4["verdict"]["result"],
            "budget": {s: rep["budget"][s]["total"] for s in SPLITS}, "families": fams}


def run_settings_v2(seed: int) -> dict:
    from tests.research.relation.response_v2 import RESPONSE_WINDOW_CHOICES
    from tests.research.relation.run_spike import run_settings

    s = run_settings(seed)
    s.pop("windows_minutes", None)
    s.pop("window_share", None)
    s.update({
        "channel_set": SELECTION_CHANNEL_SET,
        "windows_minutes": dict(WINDOW_LABELS_V2),
        "window_shares": list(SHARES_V2),
        "min_episode_minutes": list(MIN_EPISODE_MINUTES),
        "configurations": len(main_config_ids_v2()),
        "k_grid": {"start": K_START_V2, "stop": K_STOP_V2, "step": K_STEP_V2, "values": len(K_GRID_V2)},
        "k_checks": {"all_weeks": list(CLEAN_WEEKS_CALIBRATION), "forward_fit_weeks": list(EARLY_WEEKS),
                     "forward_scored_weeks": list(LATE_WEEKS)},
        "response_window_choices_minutes": list(RESPONSE_WINDOW_CHOICES),
        "calibration_scoring": s["calibration_scoring"],
    })
    return s


def build_report_v2(raw_frame: pd.DataFrame, *, seed: int = 0, only: Sequence[str] | None = None) -> dict:
    report: dict[str, Any] = {"settings": run_settings_v2(seed)}
    if only:
        report["configurations"] = run_configs(raw_frame, only, seed=seed)
        report["only"] = list(only)
        return report
    pairs: dict = {}
    configs = run_configs(raw_frame, main_config_ids_v2(), seed=seed, pairs=pairs)
    selected_id, table = select_configuration_v2(configs)
    baseline = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    report["selection"] = {
        "rule": SELECTION_RULE, "channel_set": SELECTION_CHANNEL_SET, "split": "calibration",
        "families": list(NEW_FAMILIES), "table": table, "selected": selected_id,
        "eligible": sum(1 for r in table if r["eligible"]),
        "ineligible": sum(1 for r in table if not r["eligible"]),
    }
    _log(f"selected {selected_id} ({report['selection']['eligible']} eligible of {len(table)})")
    report["family_reading"] = family_reading(configs, baseline)
    response: dict[str, Any] = {}
    if selected_id is not None:
        sel = configs[selected_id]
        report["selected"] = {"config_id": selected_id, "family": sel["family"], "channel_set": sel["channel_set"],
                              "window_minutes": sel["window_minutes"], "share": sel["share"],
                              "min_episode_minutes": sel["min_episode_minutes"], "k": sel["k"]}
        extra = [config_id_v2(sel["family"], SELECTION_CHANNEL_SET, sel["window_minutes"], sel["share"],
                              sel["min_episode_minutes"], a) for a in ABLATIONS]
        extra.append(config_id_v2(sel["family"], "S-interim", sel["window_minutes"], sel["share"],
                                  sel["min_episode_minutes"]))
        configs.update(run_configs(raw_frame, extra, seed=seed))
        response["selected"] = selected_response(raw_frame, pairs[(sel["family"], SELECTION_CHANNEL_SET, None)],
                                                 sel, seed=seed)
        response["selected"]["config_id"] = selected_id
    else:
        report["selected"] = None
    report["configurations"] = configs
    for family, channel_set, L in DIAGNOSIS_CONFIGS:
        reuse = pairs.get((family, channel_set, None))
        diag = diagnosis_run(raw_frame, family, channel_set, L, seed=seed, ms=reuse.all if reuse else None)
        response[f"{family}:{channel_set}:{window_label_v2(L)}"] = diag
    for pair in pairs.values():
        pair.clear_cache()
    report["response"] = response
    report["rr4"] = rr4_figures()
    report["baseline"] = {"file": "tests/research/results/baseline_rules.json",
                          "detector": baseline.get("detector"), "commit": baseline.get("meta", {}).get("commit")}
    report["verdict"] = stop_rule(baseline, report)
    return report


def write_outputs(report: dict, out: Path) -> tuple[Path, Path]:
    from tests.research.relation.spike_v2_markdown import render_markdown_v2

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    md = out.with_suffix(".md")
    md.write_text(render_markdown_v2(report), encoding="utf-8")
    return out, md


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="JSON report path; the .md goes beside it")
    parser.add_argument("--only", action="append",
                        help="configuration family:set:L:m<m>:d<D>[:ablation], e.g. ridge:S-roles:6h:m0.8:d180")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--compare", type=Path, help="committed report to compare the run's configurations with")
    args = parser.parse_args(argv)

    raw_path = os.environ.get(TENANT_CSV_ENV_VAR)
    if not raw_path or not Path(raw_path).expanduser().is_file():
        print(f"{TENANT_CSV_ENV_VAR} is unset or not a file: no tenant corpus, no figures.", file=sys.stderr)
        return 2
    if args.only:
        for cid in args.only:
            parse_config_id_v2(cid)
    tenant_csv = Path(raw_path).expanduser()

    from threadpoolctl import threadpool_limits

    from tests.research.injection.corpus import read_raw_csv

    meta = run_metadata()
    started = time.monotonic()
    with threadpool_limits(limits=1):
        raw_frame = read_raw_csv(tenant_csv)
        meta["tenant_rows"] = int(len(raw_frame))
        meta["tenant_sha256"] = _sha256(tenant_csv)
        report = build_report_v2(raw_frame, seed=args.seed, only=args.only)
    meta["duration_seconds"] = round(time.monotonic() - started, 1)
    report = {"meta": meta, **report}
    json_path, md_path = write_outputs(report, args.out)
    _log(f"wrote {json_path} and {md_path}")
    if args.compare:
        committed = json.loads(args.compare.read_text(encoding="utf-8"))
        diffs = compare_configs(report, committed)
        for d in diffs:
            print(f"[compare] {d}", file=sys.stderr)
        print(f"[compare] {len(report['configurations'])} configuration(s) against {args.compare}: "
              f"{'identical' if not diffs else str(len(diffs)) + ' difference(s)'}", file=sys.stderr)
        return 1 if diffs else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

