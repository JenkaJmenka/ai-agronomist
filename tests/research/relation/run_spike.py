"""Relation spike on the tenant year, selection and stop rule (ADR-029 §2.5, §3, §6; task RR-4).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation.run_spike \\
        --out tests/research/results/relation_spike.json [--only <family>:<set>:<L>[:<ablation>]] ...

What it does, one step after another:

1. For each model family (ridge, boosted trees) and channel set (S-interim,
   S-roles): fit a ``SpikeModelSet`` on the 13 calibration weeks
   (leave-one-week-out models, per-hour scale from their clean residuals, final
   model). For each window L (1 h, 3 h, 6 h): ``k`` and the response levels from
   the same out-of-fold residuals, then RR-1's ``evaluate()`` over every family
   variant (``tests/research/injection/detector_api.py``). From the same alerts:
   per event, which targets alert and the response verdict
   (``tests/research/relation/response.py``).
2. Selection (``verdict.select_configuration``): the family and L of S-roles with
   the highest sum over the four new families of (recall - clean coincidence) on
   the calibration-week events.
3. The two ablations on S-roles with the selected family and L: ``optimistic``
   (the humidity deficit allowed as a predictor) and ``target_lags``.
4. ``verdict.stop_rule`` against ``tests/research/results/baseline_rules.json``.

``--only`` runs the named configurations only (no selection, no ablation, no
verdict); ``--compare <json>`` then checks their events, hits, clean
coincidence and budget against a committed report.

Output: the JSON report at ``--out`` and a Markdown report beside it (same stem,
``.md``). Both hold counts, rates, intervals, week numbers, event times and model
settings only, never a reading value and never a row of the tenant file.
Computation runs single-threaded (``threadpoolctl``) so a rerun reproduces it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from tests.research.injection.faults import FAMILIES, inject, schedule_events
from tests.research.injection.metrics import Alert, budget, hit_window
from tests.research.injection.weeks import (
    CLEAN_WEEKS_CALIBRATION,
    CLEAN_WEEKS_TEST,
    split_of,
    week_of,
)
from tests.research.relation.response import UNDEFINED, VERDICTS, response
from tests.research.relation.rule import DEFAULT_WINDOW_SHARE, K_GRID, K_START, K_STEP, K_STOP
from tests.research.relation.verdict import (
    NEW_FAMILIES,
    SELECTION_CHANNEL_SET,
    select_configuration,
    stop_rule,
)

TENANT_CSV_ENV_VAR = "PASS1_TENANT_CSV"
RESULTS_DIR = Path(__file__).resolve().parents[1] / "results"
BASELINE_JSON = RESULTS_DIR / "baseline_rules.json"

MODEL_FAMILIES: tuple[str, ...] = ("ridge", "boosted_trees")
CHANNEL_SETS: dict[str, str] = {"S-roles": "tenant_1_s_roles", "S-interim": "tenant_1_s_interim"}
WINDOWS: dict[str, int] = {"1h": 60, "3h": 180, "6h": 360}
ABLATIONS: tuple[str, ...] = ("optimistic", "target_lags")
SPLITS: tuple[str, ...] = ("test", "calibration")
NONE_TARGET = "none"


def window_label(minutes: float) -> str:
    for label, m in WINDOWS.items():
        if m == int(minutes):
            return label
    raise KeyError(f"no window label for {minutes} min")


def config_id(family: str, channel_set: str, window_minutes: float, ablation: str | None = None) -> str:
    base = f"{family}:{channel_set}:{window_label(window_minutes)}"
    return f"{base}:{ablation}" if ablation else base


def parse_config_id(cid: str) -> tuple[str, str, int, str | None]:
    parts = cid.split(":")
    if len(parts) not in (3, 4):
        raise ValueError(f"configuration {cid!r}: expected family:set:L[:ablation]")
    family, channel_set, label = parts[:3]
    ablation = parts[3] if len(parts) == 4 else None
    if family not in MODEL_FAMILIES:
        raise ValueError(f"{cid!r}: unknown family {family!r}; known {MODEL_FAMILIES}")
    if channel_set not in CHANNEL_SETS:
        raise ValueError(f"{cid!r}: unknown channel set {channel_set!r}; known {tuple(CHANNEL_SETS)}")
    if label not in WINDOWS:
        raise ValueError(f"{cid!r}: unknown window {label!r}; known {tuple(WINDOWS)}")
    if ablation is not None and (ablation not in ABLATIONS or channel_set != SELECTION_CHANNEL_SET):
        raise ValueError(f"{cid!r}: ablations are {ABLATIONS} on {SELECTION_CHANNEL_SET} only")
    return family, channel_set, WINDOWS[label], ablation


def main_config_ids() -> list[str]:
    return [config_id(f, s, m) for s in CHANNEL_SETS for f in MODEL_FAMILIES for m in WINDOWS.values()]


def _log(msg: str) -> None:
    print(f"[run_spike {datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Per-event details: targets that alert, response verdicts
# ---------------------------------------------------------------------------

class _Scored:
    """Alert positions and response verdicts of one scored frame, computed lazily."""

    def __init__(self, det, frame: pd.DataFrame) -> None:
        obs, pred, mask = det.score(frame)
        self.det = det
        self.index = mask.index
        self.targets = list(mask.columns)
        self.flags = {t: mask[t].to_numpy(dtype=bool) for t in self.targets}
        self.obs = {t: obs[t].to_numpy(dtype="float64") for t in self.targets}
        self.pred = {t: pred[t].to_numpy(dtype="float64") for t in self.targets}
        self.centre = {t: det.model_set.scale.centre(t, self.index) for t in self.targets}
        self.window = pd.Timedelta(minutes=det.window_minutes)
        self._verdicts: dict[tuple[str, int], str] = {}

    def verdict(self, target: str, pos: int) -> str:
        key = (target, pos)
        if key not in self._verdicts:
            lo = int(self.index.searchsorted(self.index[pos] - self.window, side="right"))
            sl = slice(lo, pos + 1)
            res = response(self.obs[target][sl], self.pred[target][sl], self.det.levels_[target],
                           self.centre[target][sl])
            self._verdicts[key] = res.verdict
        return self._verdicts[key]

    def positions(self, target: str, lo: int, hi: int) -> np.ndarray:
        return lo + np.flatnonzero(self.flags[target][lo:hi])


def event_rows(det, raw_frame: pd.DataFrame, family: str, variant: str, seed: int) -> list[dict]:
    """One row per event inside the frame: targets alerting in the hit window, first alerts, verdicts."""
    scheduled = schedule_events(family, variant)
    edited, rep = inject(raw_frame, scheduled, seed=seed)
    kept = [r.event for r in rep.events if r.samples > 0]
    sc = _Scored(det, edited)
    rows = []
    for ev in kept:
        lo_ts, hi_ts = hit_window(ev)
        lo = int(sc.index.searchsorted(lo_ts, side="left"))
        hi = int(sc.index.searchsorted(hi_ts, side="right"))
        first: dict[str, dict] = {}
        verdict_counts: Counter = Counter()
        for t in sc.targets:
            pos = sc.positions(t, lo, hi)
            if pos.size == 0:
                continue
            first[t] = {
                "minutes_after_onset": float((sc.index[pos[0]] - lo_ts) / pd.Timedelta(minutes=1)),
                "verdict": sc.verdict(t, int(pos[0])),
            }
            for p in pos:
                verdict_counts[sc.verdict(t, int(p))] += 1
        on_fault = [t for t in ev.channels if t in first]
        hit_target = min(on_fault, key=lambda t: first[t]["minutes_after_onset"]) if on_fault else None
        rows.append({
            "family": family,
            "variant": variant,
            "week": int(ev.week),
            "split": split_of(ev.week),
            "onset": ev.onset.isoformat(),
            "end": ev.end.isoformat(),
            "fault_channels": list(ev.channels),
            "targets_alerting": sorted(first),
            "hit": hit_target is not None,
            "first_alert": first,
            "hit_verdict": first[hit_target]["verdict"] if hit_target else None,
            "alert_windows": int(sum(verdict_counts.values())),
            "alert_window_verdicts": {v: int(verdict_counts.get(v, 0)) for v in VERDICTS},
        })
    return rows


def clean_details(det, raw_frame: pd.DataFrame) -> dict:
    """Clean run: episodes per target and response verdicts of the clean alert windows, per split."""
    sc = _Scored(det, raw_frame)
    alerts_by_target = [
        Alert(t, sc.index[p], t) for t in sc.targets for p in np.flatnonzero(sc.flags[t])
    ]
    out: dict = {}
    for split, weeks in (("test", CLEAN_WEEKS_TEST), ("calibration", CLEAN_WEEKS_CALIBRATION)):
        per_target = budget(alerts_by_target, weeks)["per_detector"]
        counts: Counter = Counter()
        for t in sc.targets:
            for p in np.flatnonzero(sc.flags[t]):
                if week_of(sc.index[p]) in weeks:
                    counts[sc.verdict(t, int(p))] += 1
        n = int(sum(counts.values()))
        out[split] = {
            "episodes_by_target": per_target,
            "alert_windows": n,
            "alert_window_verdicts": {v: int(counts.get(v, 0)) for v in VERDICTS},
            "undefined_share": counts.get(UNDEFINED, 0) / n if n else None,
        }
    return out


def summarize_events(rows: Sequence[Mapping]) -> dict:
    """Per family and split: hit verdicts, target sets, undefined share of the alert windows."""
    out: dict = {}
    for family in dict.fromkeys(r["family"] for r in rows):
        out[family] = {}
        for split in SPLITS:
            sel = [r for r in rows if r["family"] == family and r["split"] == split]
            hit_verdicts = Counter(r["hit_verdict"] for r in sel if r["hit"])
            target_sets = Counter("+".join(r["targets_alerting"]) or NONE_TARGET for r in sel)
            win = Counter()
            for r in sel:
                win.update(r["alert_window_verdicts"])
            n_win = int(sum(win.values()))
            out[family][split] = {
                "events": len(sel),
                "hits": sum(1 for r in sel if r["hit"]),
                "hit_verdicts": {v: int(hit_verdicts.get(v, 0)) for v in VERDICTS},
                "target_sets": dict(sorted(target_sets.items(), key=lambda kv: (-kv[1], kv[0]))),
                "alert_windows": n_win,
                "alert_window_verdicts": {v: int(win.get(v, 0)) for v in VERDICTS},
                "undefined_share": win.get(UNDEFINED, 0) / n_win if n_win else None,
            }
    return out


# ---------------------------------------------------------------------------
# Running configurations
# ---------------------------------------------------------------------------

def run_model_set(raw_frame: pd.DataFrame, family: str, channel_set: str, windows: Sequence[int],
                  ablation: str | None, *, seed: int, alpha_check: bool = False) -> dict[str, dict]:
    """Fit one model set and evaluate one detector per window. Returns config id -> record."""
    from tests.research.injection.detector_api import evaluate
    from tests.research.relation.channels import load_table
    from tests.research.relation.spike import SpikeDetector, SpikeModelSet

    table = load_table(CHANNEL_SETS[channel_set])
    include_related = ablation == "optimistic"
    include_target_lags = ablation == "target_lags"
    started = time.monotonic()
    ms = SpikeModelSet(table, family, include_related=include_related,
                       include_target_lags=include_target_lags, seed=seed).fit(raw_frame)
    fit_seconds = round(time.monotonic() - started, 1)
    _log(f"fitted {family}:{channel_set}{':' + ablation if ablation else ''} in {fit_seconds} s")
    settings = ms.settings()
    if alpha_check and family == "ridge":
        settings["ridge_alpha_check"] = ridge_alpha_check(ms, raw_frame)
        _log(f"ridge alpha check: {settings['ridge_alpha_check']}")

    records: dict[str, dict] = {}
    for minutes in windows:
        cid = config_id(family, channel_set, minutes, ablation)
        record: dict[str, Any] = {
            "family": family,
            "channel_set": channel_set,
            "channel_table": CHANNEL_SETS[channel_set],
            "window_minutes": int(minutes),
            "share": DEFAULT_WINDOW_SHARE,
            "ablation": ablation,
            "include_related": include_related,
            "include_target_lags": include_target_lags,
            "seed": int(seed),
            "fit_seconds": fit_seconds,
            **settings,
        }
        t0 = time.monotonic()
        det = SpikeDetector(ms, minutes, name=cid)
        try:
            det.fit()
        except ValueError as exc:
            record.update({"k": None, "report": None, "error": str(exc)})
            records[cid] = record
            _log(f"{cid}: {exc}")
            continue
        record["k"] = float(det.k_)
        record["calibration_oof_episodes_per_week"] = dict(
            zip(map(str, ms.weeks), map(int, det.calibration_episodes()))
        )
        record["response_levels"] = {
            t: {"rho": lv.rho, "gain_z": lv.gain_z, "clean_windows": lv.clean_windows}
            for t, lv in det.levels_.items()
        }
        record["report"] = evaluate(det, raw_frame, list(FAMILIES), seed=seed)
        rows: list[dict] = []
        for fam, variants in FAMILIES.items():
            for variant in variants:
                rows += event_rows(det, raw_frame, fam, variant, seed)
        record["response"] = summarize_events(rows)
        record["clean_run"] = clean_details(det, raw_frame)
        record["_events"] = rows
        record["eval_seconds"] = round(time.monotonic() - t0, 1)
        records[cid] = record
        b = record["report"]["budget"]["test"]["total"]
        _log(f"{cid}: k={det.k_} test budget median {b['median']} p90 {b['p90']} "
             f"({record['eval_seconds']} s)")
    ms.clear_cache()
    return records


def ridge_alpha_check(ms, raw_frame: pd.DataFrame) -> dict:
    """The final model's penalties, chosen again with RR-3's ``RidgeRelationModel`` (refits)."""
    from tests.research.injection.weeks import week_slice
    from tests.research.relation.features import channel_frame
    from tests.research.relation.models import RidgeRelationModel

    frames = [channel_frame(week_slice(raw_frame, k)) for k in ms.weeks]
    rr3 = RidgeRelationModel(ms.plan, lags_minutes=ms.final.lags_minutes,
                             include_target_lags=ms.include_target_lags, seed=ms.seed).fit(frames)
    return {t: {"fast": ms.final.alpha_[t], "rr3": rr3.alpha_[t], "equal": ms.final.alpha_[t] == rr3.alpha_[t]}
            for t in ms.plan.target_keys}


def run_configs(raw_frame: pd.DataFrame, ids: Sequence[str], *, seed: int, alpha_check: bool) -> dict:
    groups: dict[tuple, list[int]] = {}
    for cid in ids:
        family, channel_set, minutes, ablation = parse_config_id(cid)
        groups.setdefault((family, channel_set, ablation), []).append(minutes)
    out: dict[str, dict] = {}
    for (family, channel_set, ablation), windows in groups.items():
        out.update(run_model_set(raw_frame, family, channel_set, sorted(windows), ablation,
                                 seed=seed, alpha_check=alpha_check and channel_set == SELECTION_CHANNEL_SET
                                 and ablation is None))
    return out


def build_report(raw_frame: pd.DataFrame, *, seed: int = 0, only: Sequence[str] | None = None,
                 alpha_check: bool = True) -> dict:
    report: dict[str, Any] = {"settings": run_settings(seed)}
    if only:
        report["configurations"] = run_configs(raw_frame, only, seed=seed, alpha_check=False)
        report["only"] = list(only)
        return report
    configs = run_configs(raw_frame, main_config_ids(), seed=seed, alpha_check=alpha_check)
    selected_id, table = select_configuration(configs)
    report["selection"] = {
        "rule": ("highest sum over the four new families of (recall - clean coincidence rate), pooled over "
                 "each family's variants, on the calibration-week events of S-roles; ties to the first in "
                 "family order ridge, boosted_trees, then shorter L"),
        "channel_set": SELECTION_CHANNEL_SET,
        "split": "calibration",
        "families": list(NEW_FAMILIES),
        "table": table,
        "selected": selected_id,
    }
    if selected_id is not None:
        sel = configs[selected_id]
        report["selected"] = {"config_id": selected_id, "family": sel["family"],
                              "window_minutes": sel["window_minutes"], "channel_set": sel["channel_set"],
                              "k": sel["k"]}
        ablation_ids = [config_id(sel["family"], SELECTION_CHANNEL_SET, sel["window_minutes"], a)
                        for a in ABLATIONS]
        configs.update(run_configs(raw_frame, ablation_ids, seed=seed, alpha_check=False))
    else:
        report["selected"] = None
    for cid, c in configs.items():
        events = c.pop("_events", None)
        if cid == selected_id and events is not None:
            c["events"] = events
    report["configurations"] = configs
    baseline = json.loads(BASELINE_JSON.read_text(encoding="utf-8"))
    report["baseline"] = {"file": "tests/research/results/baseline_rules.json",
                          "detector": baseline.get("detector"), "commit": baseline.get("meta", {}).get("commit")}
    report["verdict"] = stop_rule(baseline, report)
    return report


def run_settings(seed: int) -> dict:
    import sklearn

    from tests.research.relation.models import HGB_LEARNING_RATE, HGB_MAX_ITER, RIDGE_ALPHAS

    return {
        "seed": int(seed),
        "model_families": list(MODEL_FAMILIES),
        "channel_sets": dict(CHANNEL_SETS),
        "windows_minutes": dict(WINDOWS),
        "window_share": DEFAULT_WINDOW_SHARE,
        "ablations": list(ABLATIONS),
        "k_grid": {"start": K_START, "stop": K_STOP, "step": K_STEP, "values": len(K_GRID)},
        "ridge_alphas": list(RIDGE_ALPHAS),
        "boosted_trees": {"max_iter": HGB_MAX_ITER, "learning_rate": HGB_LEARNING_RATE},
        "calibration_weeks": list(CLEAN_WEEKS_CALIBRATION),
        "test_weeks": list(CLEAN_WEEKS_TEST),
        "calibration_scoring": ("each calibration week is scored by the model fitted on the other 12 "
                                "calibration weeks (out of sample); test and other weeks by the model "
                                "fitted on all 13; one scale and one k per configuration"),
        "threads": 1,
        "sklearn": sklearn.__version__,
        "numpy": np.__version__,
        "pandas": pd.__version__,
    }


# ---------------------------------------------------------------------------
# Metadata, comparison, output
# ---------------------------------------------------------------------------

def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True,
                          cwd=Path(__file__).resolve().parent).stdout.strip()


def run_metadata() -> dict:
    status = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(status),
        "run_started_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    }


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


COMPARED_SPLIT_KEYS = ("events", "hits", "clean_coincidence")


def compare_configs(run: Mapping, committed: Mapping) -> list[str]:
    """Differences in events, hits, clean coincidence and budget between two reports' configurations."""
    diffs = []
    for cid, c in run["configurations"].items():
        other = committed["configurations"].get(cid)
        if other is None:
            diffs.append(f"{cid}: not in the committed report")
            continue
        if c.get("k") != other.get("k"):
            diffs.append(f"{cid}: k {c.get('k')} vs committed {other.get('k')}")
        a, b = c.get("report"), other.get("report")
        if not a or not b:
            if bool(a) != bool(b):
                diffs.append(f"{cid}: report present {bool(a)} vs committed {bool(b)}")
            continue
        for fam, variants in a["families"].items():
            for v, block in variants.items():
                for split in (*SPLITS, "all"):
                    for key in COMPARED_SPLIT_KEYS:
                        x, y = block[split][key], b["families"][fam][v][split][key]
                        if x != y:
                            diffs.append(f"{cid} {fam}/{v} {split} {key}: {x} vs committed {y}")
        for split in (*SPLITS, "all"):
            if a["budget"][split] != b["budget"][split]:
                diffs.append(f"{cid} budget {split}: {a['budget'][split]['total']} vs committed "
                             f"{b['budget'][split]['total']}")
    return diffs


def write_outputs(report: dict, out: Path) -> tuple[Path, Path]:
    from tests.research.relation.spike_markdown import render_markdown

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    md = out.with_suffix(".md")
    md.write_text(render_markdown(report), encoding="utf-8")
    return out, md


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path, help="JSON report path; the .md goes beside it")
    parser.add_argument("--only", action="append",
                        help="configuration family:set:L[:ablation], e.g. ridge:S-roles:3h (repeatable)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--compare", type=Path, help="committed report to compare the run's configurations with")
    parser.add_argument("--no-alpha-check", action="store_true",
                        help="skip refitting the S-roles ridge penalties with RR-3's slower search")
    args = parser.parse_args(argv)

    raw_path = os.environ.get(TENANT_CSV_ENV_VAR)
    if not raw_path or not Path(raw_path).expanduser().is_file():
        print(f"{TENANT_CSV_ENV_VAR} is unset or not a file: no tenant corpus, no figures.", file=sys.stderr)
        return 2
    if args.only:
        for cid in args.only:
            parse_config_id(cid)
    tenant_csv = Path(raw_path).expanduser()

    from threadpoolctl import threadpool_limits

    from tests.research.injection.corpus import read_raw_csv

    meta = run_metadata()
    started = time.monotonic()
    with threadpool_limits(limits=1):
        raw_frame = read_raw_csv(tenant_csv)
        meta["tenant_rows"] = int(len(raw_frame))
        meta["tenant_sha256"] = _sha256(tenant_csv)
        report = build_report(raw_frame, seed=args.seed, only=args.only, alpha_check=not args.no_alpha_check)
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

