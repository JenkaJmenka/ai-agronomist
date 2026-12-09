"""Hour of day as an LSTM-VAE input, paired against a 4-input control (ADR-029 §5 arm C, RR-7).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.lstm.run_hour_input \\
        --out tests/research/results/lstm_hour_input.json \\
        [--only seed<n>[:<family>[:<variant>]]] ... [--compare <committed json>]

What it does:

1. Pass 1 of production cold-start training (``ColdStartBootstrap``, as
   ``train_shadow_model`` runs it, ``src/models/shadow_retrain.py:460``) on the
   tenant year, read in place; its clean rows are the rows production Pass 2
   would train on (as RR-6 arm B). Windows, adaptive ranges and the 5000-window
   cap as ``Pass2BootstrapDetector.train`` builds them (``hour_input.training_rows``).
2. Per seed (0, 1, 2): ``hour_input.paired_training`` trains the 4-input control
   and the 6-input model (sine/cosine of the hour appended) with the same loop,
   windows, normalisation, epochs and seed. Models stay in memory; no checkpoint
   is written.
3. Each model is run through RR-6's ``ScoreThresholdDetector`` (as
   ``hour_input.HourAwareDetector``, which passes window timestamps to the
   scorer): threshold from the clean calibration weeks at the budget
   (``score_detector.calibrate_detector``), then RR-1's ``evaluate()`` on every
   family variant (injection seed 0). Score: reconstruction MSE of the four
   sensor channels only, for both models.
4. Per model and seed, the clean-score difference day (10:00-16:00) minus night
   (22:00-04:00) on the test weeks.

The 4-input model of this loop is the control. The comparison holds within this
training loop only; RR-6's arms were trained by another loop and are not
compared here.

Output: the JSON at ``--out`` and, for a full run (no ``--only``), the Markdown
report beside it. Both hold counts, rates, scores and settings only — never a
reading value, a normalisation range or a row of the tenant file.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]

SEEDS: tuple[int, ...] = (0, 1, 2)
MODELS: tuple[str, ...] = ("input4", "input6")
INJECTION_SEED = 0
SPLITS_SHOWN = ("test", "calibration")
COMPARED = ("events", "hits", "clean_coincidence")


# ---------------------------------------------------------------------------
# Selection (--only)
# ---------------------------------------------------------------------------


@dataclass
class Selection:
    """Which seeds and family variants to run; empty = everything. Both models always run."""

    seeds: dict[int, list] = field(default_factory=dict)

    def seed_list(self) -> list[int]:
        return list(SEEDS) if not self.seeds else [s for s in SEEDS if s in self.seeds]

    def families(self, seed: int) -> list:
        from tests.research.injection.faults import FAMILIES

        picked = self.seeds.get(seed, [None]) if self.seeds else [None]
        if any(p is None for p in picked):
            return list(FAMILIES)
        out: list = []
        for p in picked:
            if p not in out:
                out.append(p)
        return out


def parse_only(items: Sequence[str]) -> Selection:
    """``seed0``, ``seed0:humidity_offset``, ``seed0:humidity_offset:+10_12h``."""
    from tests.research.injection.faults import FAMILIES

    sel = Selection()
    for item in items:
        parts = item.split(":")
        if len(parts) > 3 or not (parts[0].startswith("seed") and parts[0][4:].isdigit()):
            raise ValueError(f"--only {item!r}: expected seed<n>[:<family>[:<variant>]]")
        seed = int(parts[0][4:])
        if seed not in SEEDS:
            raise ValueError(f"--only {item!r}: seed {seed} not in {SEEDS}")
        target: Any = None
        if len(parts) > 1:
            if parts[1] not in FAMILIES:
                raise ValueError(f"--only {item!r}: unknown family {parts[1]!r}")
            target = parts[1]
            if len(parts) > 2:
                FAMILIES[parts[1]][parts[2]]  # KeyError on an unknown variant
                target = (parts[1], parts[2])
        sel.seeds.setdefault(seed, []).append(target)
    return sel


# ---------------------------------------------------------------------------
# Paired figures
# ---------------------------------------------------------------------------


def _diff(a, b):
    return None if a is None or b is None else b - a


def paired_block(b4: dict, b6: dict) -> dict:
    """One split of one variant: the 6-input model minus the 4-input control (any-channel view)."""
    if b4["events"] != b6["events"]:
        raise ValueError(f"paired models saw different events: {b4['events']} != {b6['events']}")
    return {
        "events": b4["events"],
        "hits_input4": b4["hits"],
        "hits_input6": b6["hits"],
        "clean_coincidence_input4": b4["clean_coincidence"],
        "clean_coincidence_input6": b6["clean_coincidence"],
        "hits_difference": b6["hits"] - b4["hits"],
        "clean_coincidence_difference": b6["clean_coincidence"] - b4["clean_coincidence"],
        "recall_difference": _diff(b4["recall"], b6["recall"]),
        "clean_coincidence_rate_difference": _diff(b4["clean_coincidence_rate"], b6["clean_coincidence_rate"]),
        "excess_input4": b4["hits"] - b4["clean_coincidence"],
        "excess_input6": b6["hits"] - b6["clean_coincidence"],
    }


def paired(models: dict) -> dict:
    a4, a6 = models["input4"]["any_channel"], models["input6"]["any_channel"]
    return {
        family: {variant: {split: paired_block(a4[family][variant][split], a6[family][variant][split])
                           for split in SPLITS_SHOWN}
                 for variant in variants}
        for family, variants in a4.items()
    }


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()


def pass1_rows(tenant_csv: Path):
    """Pass 1 on the tenant year; returns (TrainingRows, pass1 summary, imputed channels omitted)."""
    from src.models.bootstrap import ColdStartBootstrap
    from src.models.shadow_retrain import pass1_summary, write_readings_csv
    from tests.models.test_detection_accuracy import _load_csv
    from tests.research.lstm.hour_input import training_rows
    from tests.research.lstm.train_arm import outside_repo

    frame = _load_csv(tenant_csv)
    with tempfile.TemporaryDirectory(prefix="rr7_pass1_") as work:
        outside_repo(work)
        csv_path = os.path.join(work, "readings.csv")
        omitted = write_readings_csv(frame, csv_path)
        clean_path = os.path.join(work, "pass1_clean.csv")
        pass1 = ColdStartBootstrap(clean_path=clean_path,
                                   anomaly_path=os.path.join(work, "pass1_anomaly.csv")).run(csv_path)
        rows = training_rows(clean_path)
    return rows, pass1_summary(pass1), omitted, int(len(frame))


def score_model(key: str, seed: int, model, record: dict, rows, raw, adapter, families: list) -> dict:
    from tests.research.injection.detector_api import evaluate
    from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
    from tests.research.lstm.hour_input import (
        HOUR_INPUT_DIM,
        HourAwareDetector,
        HourInputScorer,
        add_hour_features,
        day_night_difference,
    )
    from tests.research.lstm.run_lstm_recall import any_channel_views
    from tests.research.lstm.train_arm import collapse_metrics

    started = time.time()
    scorer = HourInputScorer(model, rows.ranges)
    detector = HourAwareDetector(scorer, name=f"lstm_{key}_seed{seed}", to_adapter_frame=adapter)
    from tests.research.lstm.score_detector import calibrate_detector

    threshold, per_week = calibrate_detector(detector, raw)
    report = evaluate(detector, raw, families, seed=INJECTION_SEED)
    clean_scores = detector.scores(raw)
    inputs = rows.sequences if model.input_dim != HOUR_INPUT_DIM else add_hour_features(rows.sequences, rows.stamps)
    return {
        **record,
        "calibrated_threshold": threshold,
        "calibration_episodes_per_week": {str(k): v for k, v in per_week.items()},
        "day_night_test": day_night_difference(clean_scores, CLEAN_WEEKS_TEST),
        "day_night_calibration": day_night_difference(clean_scores, CLEAN_WEEKS_CALIBRATION),
        "collapse_training_windows": collapse_metrics(model, inputs),
        "report": report,
        "any_channel": any_channel_views(report),
        "score_seconds": round(time.time() - started, 1),
    }


def run(sel: Selection) -> dict:
    from tests.research.injection.corpus import load_tenant_frame, tenant_csv_path
    from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
    from tests.research.lstm.hour_input import (
        DAY_HOURS,
        HOUR_INPUT_DIM,
        NIGHT_HOURS,
        SENSOR_DIM,
        paired_training,
        training_settings,
    )
    from tests.research.lstm.run_lstm_recall import file_sha256
    from tests.research.lstm.score_detector import CachedAdapter

    started = time.time()
    run_started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    tenant = tenant_csv_path()
    settings = training_settings()

    rows, pass1, omitted, adapter_rows = pass1_rows(tenant)
    raw = load_tenant_frame()
    adapter = CachedAdapter()

    seeds_out: dict[str, Any] = {}
    for seed in sel.seed_list():
        families = sel.families(seed)
        pair = paired_training(rows.sequences, rows.stamps, seed=seed, settings=settings)
        models = {key: score_model(key, seed, *pair[key], rows, raw, adapter, families) for key in MODELS}
        seeds_out[f"seed{seed}"] = {"models": models, "paired": paired(models)}

    return {
        "meta": {
            "task": "RR-7",
            "commit": _git("rev-parse", "HEAD"),
            "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
            "tracked_changes_at_run": bool(_git("status", "--porcelain", "--untracked-files=no")),
            "run_started_utc": run_started,
            "duration_seconds": round(time.time() - started, 1),
            "tenant_rows": int(len(raw)),
            "tenant_sha256": file_sha256(tenant),
            "injection_seed": INJECTION_SEED,
            "seeds": list(sel.seed_list()),
            "weeks": {"calibration": list(CLEAN_WEEKS_CALIBRATION), "test": list(CLEAN_WEEKS_TEST)},
            "selection": "all" if not sel.seeds else sorted(f"seed{s}" for s in sel.seeds),
        },
        "training_rows": {
            "source": "Pass-1 clean rows of production cold-start training (ColdStartBootstrap) on the "
                      "whole tenant year, test weeks included (as RR-6 arm B)",
            "adapter_rows": adapter_rows,
            "imputed_channels_omitted": omitted,
            "pass1": pass1,
            "clean_rows": rows.clean_rows,
            "windows_before_cap": rows.windows_before_cap,
            "train_sequences": int(len(rows.sequences)),
            "normalisation": "compute_adaptive_sensor_ranges on the clean rows (Pass2BootstrapDetector.train); "
                             "the same ranges for both models; ranges are not recorded",
        },
        "training_settings": settings,
        "definitions": {
            "control": "the 4-input model trained by this loop; the comparison holds within this training loop "
                       "only (RR-6's arms were trained by another loop)",
            "hour_features": f"sin and cos of 2*pi*seconds_of_day/86400 of each sample's timestamp, appended as "
                             f"input channels {SENSOR_DIM} and {SENSOR_DIM + 1} (input_dim {HOUR_INPUT_DIM}); the "
                             "hour is the UTC wall clock, which is the tenant file's own clock (naive stamps are "
                             "localised to UTC by the upload path)",
            "score": f"per-window mean squared reconstruction error of the {SENSOR_DIM} sensor channels only "
                     "(temperature, humidity, co2, light), for both models; the hour channels of the 6-input "
                     "model are not scored. Stride-1 windows of SEQ_LEN samples of the CSVAdapter frame, "
                     "normalised with the training ranges",
            "alert": "at the window's last timestamp when score >= threshold",
            "hit": "the score has no channel: a hit is RR-1's any-channel hit (alert in [onset, end + 60 min]); "
                   "'any_channel' holds these figures; RR-1's channel 'hits' in 'report' are 0 by construction",
            "threshold": "RR-6 calibrate_threshold: smallest level that keeps median <= 1 and p90 <= 3 episodes "
                         "per clean calibration week at that level and every level above it",
            "budget": "ADR-016 §4.4: median <= 1 and p90 <= 3 episodes per clean week",
            "paired": "6-input minus 4-input, same seed, same events (any-channel view); excess = hits - clean "
                      "coincidence",
            "day_night": f"clean-run scores of windows whose last sample's hour is in [{DAY_HOURS[0]}, "
                         f"{DAY_HOURS[1]}) (day) or [{NIGHT_HOURS[0]}, 24) + [0, {NIGHT_HOURS[1]}) (night); "
                         "difference = day minus night",
            "seeds": "three training seeds give a range, not a significance claim",
            "training_data": "the models have seen the clean test weeks (production cold-start trains on the whole "
                             "year); they have not seen the injected faults",
        },
        "seeds": seeds_out,
    }


# ---------------------------------------------------------------------------
# Compare (criterion: an --only run reproduces the committed figures)
# ---------------------------------------------------------------------------


def compare(new: dict, committed: dict) -> list[str]:
    """Differences in thresholds and in events, hits and clean coincidence (any-channel view)."""
    diffs: list[str] = []
    for seed_key, s in new["seeds"].items():
        for key, m in s["models"].items():
            old = committed["seeds"][seed_key]["models"][key]
            if m["calibrated_threshold"] != old["calibrated_threshold"]:
                diffs.append(f"{seed_key}:{key} threshold {m['calibrated_threshold']} != {old['calibrated_threshold']}")
            for family, variants in m["any_channel"].items():
                for variant, splits in variants.items():
                    for split, block in splits.items():
                        ref = old["any_channel"][family][variant][split]
                        for k in COMPARED:
                            if block[k] != ref[k]:
                                diffs.append(f"{seed_key}:{key}:{family}:{variant}:{split}:{k} {block[k]} != {ref[k]}")
    return diffs


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f} %"


def _pp(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:+.0f} pp"


def _num(x: float | None, digits: int = 4) -> str:
    if x is None:
        return "–"
    if isinstance(x, float) and math.isinf(x):
        return "∞"
    return f"{x:.{digits}g}"


def _signed(x: float | None, digits: int = 3) -> str:
    return "–" if x is None else f"{x:+.{digits}g}"


def _budget_text(b: dict) -> str:
    from tests.research.lstm.score_detector import BUDGET_MEDIAN_MAX, BUDGET_P90_MAX

    t = b["total"]
    kept = t["median"] <= BUDGET_MEDIAN_MAX and t["p90"] <= BUDGET_P90_MAX
    return (f"median {_num(t['median'], 3)}, p90 {_num(t['p90'], 3)}, max {t['max']}: "
            + ("kept" if kept else "**exceeded**"))


def _rc(block: dict) -> str:
    return (f"{block['hits']}/{block['events']} = {_pct(block['recall'])} · "
            f"{block['clean_coincidence']} = {_pct(block['clean_coincidence_rate'])}")


def render_markdown(report: dict) -> str:
    from tests.research.injection.faults import FAMILIES

    meta, seeds, ts, tr = report["meta"], report["seeds"], report["training_settings"], report["training_rows"]
    lines = [
        "# Hour of day as an LSTM-VAE input (ADR-029 §5, arm C, RR-7)",
        "",
        "- **Question:** does telling the LSTM-VAE the hour of day (sine and cosine, two extra inputs, "
        "`input_dim` 6) remove the day/night swing of its score and let a threshold at the budget find faults?",
        "- **Control:** a 4-input model trained by **the same loop**, on the same rows, normalisation, epochs and "
        "seeds. **The comparison holds within this training loop only**; RR-6's arms (`lstm_recall.md`) were "
        "trained by another loop and are not compared with these figures.",
        f"- **Score, both models:** per-window mean squared reconstruction error of the **four sensor channels "
        "only** (temperature, humidity, co2, light). The 6-input model's hour channels are not scored, so both "
        "models are scored on the same quantity.",
        "- **Hour:** `2π · seconds_of_day / 86400` of each sample's timestamp (00:00 → (0, 1), 06:00 → (1, 0)), "
        "on the UTC wall clock, which is the tenant file's own clock (the upload path localises its naive stamps "
        "to UTC).",
        f"- **Training rows:** {tr['source']}. {tr['clean_rows']} clean rows → {tr['windows_before_cap']} windows "
        f"→ {tr['train_sequences']} after the production even-stride cap. Pass 1 discard status: "
        f"{tr['pass1']['discard_status']}.",
        f"- **Training settings (both models):** objective `{ts['objective']}`: loss reduction "
        f"`{ts['loss_reduction']}`, {ts['epochs']} epochs (fixed, no early stopping, as production Pass 2), "
        f"gradient clip {ts['grad_clip']}, learning rate {ts['learning_rate']}, batch {ts['batch_size']}; "
        f"hidden {ts['hidden_dims']}, latent {ts['latent_dim']}, seq_len {ts['seq_len']}, beta {ts['beta']}, "
        f"dropout {ts['dropout']} (all from `src/config.py` and the Pass-2 loop). Only `input_dim` differs.",
        "- **Detector:** RR-6's `ScoreThresholdDetector` (scorer given the window timestamps); threshold = the "
        "smallest level that keeps the budget (median ≤ 1, p90 ≤ 3 episodes per clean calibration week) at that "
        "level and every level above it; then RR-1's `evaluate()`, injection seed "
        f"{meta['injection_seed']}. **An LSTM hit is counted on any channel** (the score has no channel).",
        "- **Three training seeds give a range, not a significance claim.** No figure below is tested for "
        "significance.",
        "- The models have seen the clean test weeks (production cold-start trains on the whole year), not the "
        "injected faults. Decisions read the test weeks. A recall near its clean coincidence is not a detection "
        "(ADR-016 A.1).",
        f"- Run: commit `{meta['commit']}` ({meta['commit_date']}); tracked changes at run: "
        f"{meta['tracked_changes_at_run']}; started {meta['run_started_utc']}; {meta['duration_seconds']} s. "
        f"Corpus: tenant year, {meta['tenant_rows']} rows, sha256 `{meta['tenant_sha256']}`, read in place. "
        "No checkpoint was written.",
        "",
        "## Models, threshold and budget",
        "",
        "| seed | model | input_dim | train seq. | final epoch loss | KL total (nats) | active units KL / var(mu) "
        "| calibrated threshold | budget, calibration weeks | budget, test weeks |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for seed_key, s in seeds.items():
        for key, m in s["models"].items():
            col, b = m["collapse_training_windows"], m["report"]["budget"]
            lines.append(
                f"| {seed_key} | {key} | {m['input_dim']} | {m['train_sequences']} | {_num(m['final_epoch_loss'])} | "
                f"{_num(col['kl_total'], 3)} | {col['active_kl']} / {col['active_cov']} | "
                f"{_num(m['calibrated_threshold'])} | {_budget_text(b['calibration'])} | {_budget_text(b['test'])} |"
            )
    lines += [
        "",
        "Final epoch loss is the training objective (`sum` reduction), which for the 6-input model includes the "
        "hour channels; it is not comparable across the two models. KL on the training windows (active: KL > 0.01 "
        "nats; var(mu) > 0.01), as `tests/models/test_vae_collapse_fix.py` measures it.",
        "",
        "## Day/night clean-score difference (test weeks)",
        "",
        "Clean-run scores of windows whose last sample lies in 10:00–16:00 (day) or 22:00–04:00 (night); "
        "difference = day minus night. The threshold is shown for scale.",
        "",
        "| seed | model | day mean | night mean | mean difference | median difference | difference / threshold "
        "| day / night windows |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for seed_key, s in seeds.items():
        for key, m in s["models"].items():
            d, t = m["day_night_test"], m["calibrated_threshold"]
            ratio = (d["mean_difference"] / t if d["mean_difference"] is not None and t and math.isfinite(t)
                     else None)
            lines.append(f"| {seed_key} | {key} | {_num(d['day_mean'])} | {_num(d['night_mean'])} | "
                         f"{_signed(d['mean_difference'])} | {_signed(d['median_difference'])} | {_signed(ratio, 2)} | "
                         f"{d['day_windows']} / {d['night_windows']} |")
    lines += [
        "",
        "## Recall and clean coincidence per family",
        "",
        "Cells: `hits/events = recall · clean coincidence = rate` (any-channel). Δ = 6-input minus 4-input, "
        "same seed and events: recall difference / clean-coincidence difference, in percentage points.",
    ]
    for family, variants in FAMILIES.items():
        present = [v for v in variants
                   if any(family in s["models"]["input4"]["any_channel"]
                          and v in s["models"]["input4"]["any_channel"][family] for s in seeds.values())]
        if not present:
            continue
        lines += ["", f"### {family}", "",
                  "| variant | split | seed | 4-input | 6-input | Δ recall / Δ clean |", "|---|---|---|---|---|---|"]
        for variant in present:
            for split in SPLITS_SHOWN:
                for seed_key, s in seeds.items():
                    a4 = s["models"]["input4"]["any_channel"].get(family, {}).get(variant)
                    if not a4:
                        continue
                    b4 = a4[split]
                    b6 = s["models"]["input6"]["any_channel"][family][variant][split]
                    p = s["paired"][family][variant][split]
                    lines.append(f"| {variant} | {split} | {seed_key} | {_rc(b4)} | {_rc(b6)} | "
                                 f"{_pp(p['recall_difference'])} / {_pp(p['clean_coincidence_rate_difference'])} |")

    lines += ["", "## Summary (test weeks, computed)", ""]
    for key in MODELS:
        better = []
        for family, variants in FAMILIES.items():
            for variant in variants:
                blocks = [s["models"][key]["any_channel"].get(family, {}).get(variant, {}).get("test")
                          for s in seeds.values()]
                blocks = [b for b in blocks if b]
                if blocks and len(blocks) == len(seeds) and all(b["hits"] > b["clean_coincidence"] for b in blocks):
                    better.append(f"{family}/{variant}")
        lines.append(f"- {key}: variants whose hits exceed their clean coincidence on every seed: "
                     + (", ".join(better) if better else "none") + ".")
    up, down = [], []
    for family, variants in FAMILIES.items():
        for variant in variants:
            ps = [s["paired"].get(family, {}).get(variant, {}).get("test") for s in seeds.values()]
            ps = [p for p in ps if p]
            if not ps or len(ps) != len(seeds):
                continue
            ex = [p["excess_input6"] - p["excess_input4"] for p in ps]
            if all(e > 0 for e in ex):
                up.append(f"{family}/{variant} ({', '.join(f'{e:+d}' for e in ex)})")
            elif all(e < 0 for e in ex):
                down.append(f"{family}/{variant} ({', '.join(f'{e:+d}' for e in ex)})")
    lines.append("- Variants where the 6-input model's excess (hits − clean coincidence) is above the control's on "
                 "every seed: " + (", ".join(up) if up else "none") + ".")
    lines.append("- … below the control's on every seed: " + (", ".join(down) if down else "none") + ".")
    dn = {key: [s["models"][key]["day_night_test"]["mean_difference"] for s in seeds.values()] for key in MODELS}
    lines.append("- Day/night mean difference on the test weeks, per seed: "
                 + "; ".join(f"{key} " + ", ".join(_signed(v) for v in vals) for key, vals in dn.items()) + ".")
    lines.append("- Three seeds give a range; the comparison is within this training loop only.")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--compare", help="committed JSON: report differences in events, hits, clean coincidence")
    parser.add_argument("--render-only", action="store_true", help="re-render the Markdown from --out")
    args = parser.parse_args(argv)

    out = Path(args.out)
    if args.render_only:
        out.with_suffix(".md").write_text(render_markdown(json.loads(out.read_text())))
        return 0
    if not os.environ.get("PASS1_TENANT_CSV"):
        print("PASS1_TENANT_CSV is unset: the run needs the tenant file", file=sys.stderr)
        return 2

    sel = parse_only(args.only)
    report = run(sel)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=False) + "\n")
    if not sel.seeds:
        out.with_suffix(".md").write_text(render_markdown(report))
    print(f"wrote {out} in {report['meta']['duration_seconds']} s")
    if args.compare:
        diffs = compare(report, json.loads(Path(args.compare).read_text()))
        print("compare: identical" if not diffs else "compare: DIFFERENT\n" + "\n".join(diffs))
        return 0 if not diffs else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
