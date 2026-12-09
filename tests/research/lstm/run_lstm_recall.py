"""LSTM-VAE recall on the injection harness: arms A and B of ADR-029 §5 (RR-6).

Run::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.lstm.run_lstm_recall \\
        --out tests/research/results/lstm_recall.json [--only <arm>[:seed<n>[:<family>[:<variant>]]]] ...
        [--compare tests/research/results/lstm_recall.json]

Arms:

* **A** — the activated tenant_1 model (artifact
  ``shadow/cold_start/tenant_1/gh_A/20261129T205306Z``). If
  ``RR_ACTIVE_CHECKPOINT`` names a local copy, that file is scored and its
  sha256 recorded. Otherwise a **stand-in** is trained with the production
  function ``train_shadow_model`` on the tenant year with the default objective
  (``legacy``), seeds 0, 1, 2, and every figure is labelled
  ``"stand-in, not the production artifact"``.
* **B** — the same training with ``VAE_OBJECTIVE=elbo_sum``, seeds 0, 1, 2.

Each training runs in its own process (``tests.research.lstm.train_arm``),
because ``VAE_OBJECTIVE`` is read when ``src.config`` is imported. Trainings
run one after another, never two at once. Checkpoints and training files go to
``--work-dir`` (default: the system temp directory), never into the repository.

Per arm and seed: the threshold from the clean calibration weeks
(``score_detector.calibrate_threshold``), then RR-1's ``evaluate()`` over every
family variant (injection seed 0, as the rules baseline). For arm A also the
shipped live flag level ``LIVE_ANOMALY_THRESHOLD`` (information only).

The LSTM score has no channel: a hit is RR-1's any-channel hit
(``score_detector.any_view``). Production cold-start training sees the whole
year, test weeks included.

Output: the JSON at ``--out`` and, for a full run (no ``--only``), a Markdown
report beside it (same stem, ``.md``). Both hold counts, rates, scores and
settings only — never a reading value, a normalisation range or a row of the
tenant file.
"""

from __future__ import annotations

import argparse
import hashlib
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
BASELINE_JSON = REPO_ROOT / "tests" / "research" / "results" / "baseline_rules.json"

STAND_IN = "stand-in"
STAND_IN_LABEL = "stand-in, not the production artifact"
ACTIVE_ARTIFACT_KEY = "shadow/cold_start/tenant_1/gh_A/20261129T205306Z"
ACTIVE_CHECKPOINT_ENV = "RR_ACTIVE_CHECKPOINT"
ARMS: dict[str, str] = {"A": "legacy", "B": "elbo_sum"}
SEEDS: tuple[int, ...] = (0, 1, 2)
INJECTION_SEED = 0
SPLITS_SHOWN = ("test", "calibration")


# ---------------------------------------------------------------------------
# Selection (--only)
# ---------------------------------------------------------------------------


@dataclass
class Selection:
    """Which (arm, seed) models and which family variants to run; empty = everything."""

    models: dict[tuple[str, str], list] = field(default_factory=dict)

    def wants(self, arm: str, seed_key: str) -> bool:
        return not self.models or (arm, seed_key) in self.models or (arm, "*") in self.models

    def families(self, arm: str, seed_key: str) -> list:
        from tests.research.injection.faults import FAMILIES

        if not self.models:
            return list(FAMILIES)
        picked = self.models.get((arm, seed_key), []) + self.models.get((arm, "*"), [])
        if any(p is None for p in picked):
            return list(FAMILIES)
        out: list = []
        for p in picked:
            if p not in out:
                out.append(p)
        return out


def parse_only(items: Sequence[str]) -> Selection:
    """``A``, ``B:seed0``, ``B:seed0:humidity_offset``, ``B:seed0:humidity_offset:+10_12h``."""
    from tests.research.injection.faults import FAMILIES

    sel = Selection()
    for item in items:
        parts = item.split(":")
        arm = parts[0]
        if arm not in ARMS or len(parts) > 4:
            raise ValueError(f"--only {item!r}: expected <A|B>[:seed<n>|:artifact[:<family>[:<variant>]]]")
        seed_key = parts[1] if len(parts) > 1 else "*"
        if seed_key != "*" and seed_key != "artifact" and not (
            seed_key.startswith("seed") and seed_key[4:].isdigit()
        ):
            raise ValueError(f"--only {item!r}: bad seed {seed_key!r}")
        target: Any = None
        if len(parts) > 2:
            family = parts[2]
            if family not in FAMILIES:
                raise ValueError(f"--only {item!r}: unknown family {family!r}")
            target = family
            if len(parts) > 3:
                FAMILIES[family][parts[3]]  # KeyError on an unknown variant
                target = (family, parts[3])
        sel.models.setdefault((arm, seed_key), []).append(target)
    return sel


# ---------------------------------------------------------------------------
# Training (one process each)
# ---------------------------------------------------------------------------


def training_env(objective: str) -> dict[str, str]:
    from tests.research.lstm.train_arm import OBJECTIVE_OVERRIDES

    env = {k: v for k, v in os.environ.items() if k not in OBJECTIVE_OVERRIDES}
    env["VAE_OBJECTIVE"] = objective
    return env


def train_in_process(objective: str, seed: int, out_dir: Path) -> dict:
    cmd = [sys.executable, "-m", "tests.research.lstm.train_arm",
           "--objective", objective, "--seed", str(seed), "--out-dir", str(out_dir)]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, env=training_env(objective), capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"training {objective} seed {seed} failed:\n{proc.stderr[-4000:]}")
    return json.loads((out_dir / "summary.json").read_text())


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def checkpoint_settings(path: str | Path) -> dict:
    import torch

    from src.config import VAE_TRAINING_SETTINGS_KEY

    ckpt = torch.load(path, map_location="cpu", weights_only=False)
    return {
        "training_settings": ckpt.get(VAE_TRAINING_SETTINGS_KEY),
        "model_config": ckpt.get("model_config"),
        "stored_calibration_threshold": float(ckpt.get("loss")) if ckpt.get("loss") is not None else None,
    }


# ---------------------------------------------------------------------------
# Scoring one model
# ---------------------------------------------------------------------------


def any_channel_views(report: dict) -> dict:
    from tests.research.lstm.score_detector import any_view

    return {
        family: {variant: {split: any_view(block[split]) for split in ("test", "calibration", "all")}
                 for variant, block in variants.items()}
        for family, variants in report["families"].items()
    }


def calibration_windows_collapse(scorer, clean_adapter_frame) -> dict:
    """Collapse figures on the stride-1 windows of the clean calibration weeks (same windows for every model)."""
    import numpy as np
    import pandas as pd

    from src.models.data_utils import normalize_data
    from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, WEEK, week_start
    from tests.research.lstm.score_detector import channel_array, stride1_windows
    from tests.research.lstm.train_arm import collapse_metrics

    frame = clean_adapter_frame.sort_values("timestamp").reset_index(drop=True)
    windows = stride1_windows(channel_array(frame))
    ends = pd.DatetimeIndex(pd.to_datetime(frame["timestamp"], utc=True).iloc[len(frame) - len(windows):])
    keep = np.zeros(len(windows), dtype=bool)
    for k in CLEAN_WEEKS_CALIBRATION:
        lo, hi = week_start(k), week_start(k) + WEEK
        keep |= np.asarray((ends >= lo) & (ends < hi))
    norm = normalize_data(np.ascontiguousarray(windows[keep]), scorer.ranges)
    return collapse_metrics(scorer.model, norm.astype("float32"))


def score_model(arm: str, seed_key: str, ckpt: Path, raw, adapter, families: list) -> dict:
    from src.config import LIVE_ANOMALY_THRESHOLD
    from tests.research.injection.detector_api import evaluate
    from tests.research.lstm.score_detector import (
        CheckpointScorer,
        ScoreThresholdDetector,
        calibrate_detector,
    )

    scorer = CheckpointScorer(str(ckpt))
    detector = ScoreThresholdDetector(scorer, name=f"lstm_{arm}_{seed_key}", to_adapter_frame=adapter)
    started = time.time()
    threshold, per_week = calibrate_detector(detector, raw)
    report = evaluate(detector, raw, families, seed=INJECTION_SEED)
    out: dict[str, Any] = {
        "calibrated_threshold": threshold,
        "calibration_episodes_per_week": {str(k): v for k, v in per_week.items()},
        "collapse_calibration_windows": calibration_windows_collapse(scorer, adapter(raw)),
        "report": report,
        "any_channel": any_channel_views(report),
    }
    if arm == "A":
        live = detector.with_threshold(LIVE_ANOMALY_THRESHOLD, name=f"lstm_{arm}_{seed_key}_live")
        live_report = evaluate(live, raw, families, seed=INJECTION_SEED)
        out["live_level"] = {
            "threshold": LIVE_ANOMALY_THRESHOLD,
            "source": "src/config.py LIVE_ANOMALY_THRESHOLD (information only, not calibrated)",
            "report": live_report,
            "any_channel": any_channel_views(live_report),
        }
    out["score_seconds"] = round(time.time() - started, 1)
    return out


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()


def run(sel: Selection, work_dir: Path) -> dict:
    from tests.research.injection.corpus import load_tenant_frame, tenant_csv_path
    from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
    from tests.research.lstm.score_detector import CachedAdapter
    from tests.research.lstm.train_arm import outside_repo

    started = time.time()
    run_started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    outside_repo(work_dir)
    tenant = tenant_csv_path()
    supplied = os.environ.get(ACTIVE_CHECKPOINT_ENV)

    plan: list[tuple[str, str, int | None]] = []
    for arm in ARMS:
        if arm == "A" and supplied:
            if sel.wants(arm, "artifact"):
                plan.append((arm, "artifact", None))
            continue
        for seed in SEEDS:
            if sel.wants(arm, f"seed{seed}"):
                plan.append((arm, f"seed{seed}", seed))
    if not plan:
        raise SystemExit("--only selects no model")

    # 1. Train (sequentially, one process each).
    models: dict[tuple[str, str], dict] = {}
    for arm, seed_key, seed in plan:
        if seed is None:
            path = Path(supplied).resolve()
            entry = {
                "source": {"sha256": file_sha256(path), "artifact_key": ACTIVE_ARTIFACT_KEY},
                "label": "production artifact (local copy)",
                **checkpoint_settings(path),
            }
            models[(arm, seed_key)] = {"entry": entry, "ckpt": path}
            continue
        out_dir = work_dir / f"{arm}_{seed_key}"
        summary = train_in_process(ARMS[arm], seed, out_dir)
        entry = {
            "source": STAND_IN if arm == "A" else "retrain",
            "label": STAND_IN_LABEL if arm == "A" else f"retrain with VAE_OBJECTIVE={ARMS[arm]}",
            "seed": seed,
            "objective_env": summary["objective_env"],
            "training_settings": summary["training_settings"],
            "model_config": summary["model_config"],
            "stored_calibration_threshold": summary["stored_calibration_threshold"],
            "pass1": summary["pass1"],
            "imputed_channels_omitted": summary["imputed_channels_omitted"],
            "training_rows": summary["rows"],
            "collapse_training_windows": summary["collapse"],
            "state_sha256": summary["state_sha256"],
            "torch_threads": summary["torch_threads"],
            "train_seconds": summary["train_seconds"],
        }
        models[(arm, seed_key)] = {"entry": entry, "ckpt": out_dir / "checkpoint.pt"}

    # 2. Score (sequentially; adapter frames are shared between models).
    raw = load_tenant_frame()
    adapter = CachedAdapter()
    arms_out: dict[str, Any] = {}
    for (arm, seed_key), m in models.items():
        families = sel.families(arm, seed_key)
        m["entry"].update(score_model(arm, seed_key, m["ckpt"], raw, adapter, families))
        arm_out = arms_out.setdefault(arm, {
            "objective": ARMS[arm],
            "model": (f"{ACTIVE_ARTIFACT_KEY} (local copy)" if (arm == "A" and supplied)
                      else (STAND_IN_LABEL if arm == "A" else "elbo_sum retrain, same production function")),
            "models": {},
        })
        arm_out["models"][seed_key] = m["entry"]

    from src.config import LIVE_ANOMALY_THRESHOLD

    return {
        "meta": {
            "task": "RR-6",
            "commit": _git("rev-parse", "HEAD"),
            "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
            "tracked_changes_at_run": bool(_git("status", "--porcelain", "--untracked-files=no")),
            "run_started_utc": run_started,
            "duration_seconds": round(time.time() - started, 1),
            "tenant_rows": int(len(raw)),
            "tenant_sha256": file_sha256(tenant),
            "active_checkpoint_supplied": bool(supplied),
            "injection_seed": INJECTION_SEED,
            "weeks": {"calibration": list(CLEAN_WEEKS_CALIBRATION), "test": list(CLEAN_WEEKS_TEST)},
            "selection": "all" if not sel.models else sorted(f"{a}:{s}" for a, s in sel.models),
        },
        "definitions": {
            "score": "per-window reconstruction MSE (Pass2BootstrapDetector.infer / live path), stride-1 "
                     "windows of SEQ_LEN samples of temperature, humidity, co2, light from the CSVAdapter "
                     "frame, normalised with the checkpoint's stored ranges",
            "alert": "at the window's last timestamp when score >= threshold",
            "hit": "the score has no channel: a hit is RR-1's any-channel hit (alert in [onset, end + 60 min]); "
                   "'any_channel' holds these figures; RR-1's channel 'hits' in 'report' are 0 by construction",
            "threshold": "smallest threshold that keeps median <= 1 and p90 <= 3 episodes per clean calibration "
                         "week at that level and every level above it (scan from the top; the lowest level "
                         "alerts always and is one episode per week)",
            "budget": "ADR-016 §4.4: median <= 1 and p90 <= 3 episodes per clean week",
            "training_data": "production cold-start training sees the whole tenant year, test weeks included",
            "live_level": LIVE_ANOMALY_THRESHOLD,
        },
        "arms": arms_out,
    }


# ---------------------------------------------------------------------------
# Compare (criterion: an --only run reproduces the committed figures)
# ---------------------------------------------------------------------------

COMPARED = ("events", "hits", "clean_coincidence")


def compare(new: dict, committed: dict) -> list[str]:
    """Differences in events, hits and clean coincidence (any-channel view) and thresholds."""
    diffs: list[str] = []
    for arm, a in new["arms"].items():
        for seed_key, m in a["models"].items():
            old = committed["arms"][arm]["models"][seed_key]
            if m["calibrated_threshold"] != old["calibrated_threshold"]:
                diffs.append(f"{arm}:{seed_key} threshold {m['calibrated_threshold']} != {old['calibrated_threshold']}")
            for view in ("any_channel",):
                for family, variants in m[view].items():
                    for variant, splits in variants.items():
                        for split, block in splits.items():
                            ref = old[view][family][variant][split]
                            for k in COMPARED:
                                if block[k] != ref[k]:
                                    diffs.append(f"{arm}:{seed_key}:{family}:{variant}:{split}:{k} "
                                                 f"{block[k]} != {ref[k]}")
    return diffs


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{100 * x:.0f} %"


def _num(x: float | None, digits: int = 4) -> str:
    if x is None:
        return "–"
    if isinstance(x, float) and math.isinf(x):
        return "∞"
    return f"{x:.{digits}g}"


def _cell(block: dict) -> str:
    return f"{block['hits']}/{block['events']} ({block['clean_coincidence']})"


def _range(blocks: list[dict]) -> str:
    rec = [b["recall"] for b in blocks if b["recall"] is not None]
    cc = [b["clean_coincidence_rate"] for b in blocks if b["clean_coincidence_rate"] is not None]
    if not rec:
        return "–"
    return f"{_pct(min(rec))}–{_pct(max(rec))} / {_pct(min(cc))}–{_pct(max(cc))}"


def _budget_text(b: dict) -> str:
    from tests.research.lstm.score_detector import BUDGET_MEDIAN_MAX, BUDGET_P90_MAX

    t = b["total"]
    kept = t["median"] <= BUDGET_MEDIAN_MAX and t["p90"] <= BUDGET_P90_MAX
    return (f"median {_num(t['median'], 3)}, p90 {_num(t['p90'], 3)}, max {t['max']}, sum {t['sum']}: "
            + ("kept" if kept else "**exceeded**"))


def render_markdown(report: dict, baseline: dict | None) -> str:
    from tests.research.injection.faults import FAMILIES

    meta, arms = report["meta"], report["arms"]
    a_label = arms.get("A", {}).get("model", "–")
    lines = [
        "# LSTM-VAE recall on the injection harness (ADR-029 §5, arms A and B, RR-6)",
        "",
        f"- **Arm A is {'the production artifact (local copy)' if meta['active_checkpoint_supplied'] else 'a STAND-IN, not the production artifact'}.** "
        + ("" if meta["active_checkpoint_supplied"] else
           f"The activated model `{ACTIVE_ARTIFACT_KEY}` could not be reached (no `{ACTIVE_CHECKPOINT_ENV}`); "
           "arm A is a local retrain with the production function `train_shadow_model` "
           "(`src/models/shadow_retrain.py:460`) on the tenant year, default objective (`legacy`), seeds 0, 1, 2. "
           f"Every arm-A figure below is: *{STAND_IN_LABEL}*."),
        "- **Arm B:** the same training with `VAE_OBJECTIVE=elbo_sum`, seeds 0, 1, 2; each training in its own process.",
        "- **Training data:** production cold-start training sees the whole year, **test weeks included**. "
        "The models have seen the clean test weeks; the injected faults they have not. The threshold is "
        "chosen on the clean calibration weeks only.",
        "- **Channel:** the LSTM score belongs to a window, not a channel. **An LSTM hit is counted on any "
        "channel** (an alert anywhere in `[onset, end + 60 min]`, RR-1's any-channel hit). The rules are shown "
        "with their channel hits and, after the slash, their any-channel hits.",
        f"- Score: per-window reconstruction MSE (the upload and live score), stride-1 windows of 20 samples of "
        "temperature, humidity, co2, light from the `CSVAdapter` frame, normalised with each checkpoint's stored "
        "ranges; an alert at the window's last timestamp when the score is at or above the threshold.",
        "- Threshold: the smallest level that keeps the budget (median ≤ 1, p90 ≤ 3 episodes per clean "
        "calibration week) at that level and at every level above it. (The lowest level alerts on every window, "
        "one unbroken episode per week, and would meet the budget trivially.)",
        f"- Run: commit `{meta['commit']}` ({meta['commit_date']}); tracked changes at run: "
        f"{meta['tracked_changes_at_run']}; started {meta['run_started_utc']}; {meta['duration_seconds']} s. "
        f"Corpus: tenant year, {meta['tenant_rows']} rows, sha256 `{meta['tenant_sha256']}`, read in place. "
        f"Injection seed {meta['injection_seed']} (as the rules baseline). Checkpoints stayed outside the repository.",
        "",
        "A recall near its clean coincidence is not a detection (ADR-016 A.1). Decisions read the test weeks.",
        "",
        "## Models: source, training settings (read from each checkpoint), latent",
        "",
        "| arm | seed | source | objective | loss reduction | epochs | grad clip | train seq. | KL total (nats) | active units KL / var(mu) | shuffled-mu gap | KL per latent dim |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for arm, a in arms.items():
        for seed_key, m in a["models"].items():
            ts = m.get("training_settings") or {}
            col = m.get("collapse_training_windows") or m["collapse_calibration_windows"]
            src = m["source"] if isinstance(m["source"], str) else f"sha256 {m['source']['sha256'][:12]}…"
            lines.append(
                f"| {arm} | {seed_key} | {src} | {ts.get('objective', '–')} | {ts.get('loss_reduction', '–')} | "
                f"{ts.get('epochs', '–')} | {ts.get('grad_clip', '–')} | {ts.get('train_sequences', '–')} | "
                f"{_num(col['kl_total'], 3)} | {col['active_kl']} / {col['active_cov']} | "
                f"{_num(col['shuffled_gap_rel'], 2)} | {', '.join(_num(v, 2) for v in col['kl_per_dim'])} |"
            )
    lines += [
        "",
        "KL and active units on the exact training windows, as `tests/models/test_vae_collapse_fix.py` measures "
        "them (active: KL > 0.01 nats; var(mu) > 0.01). Shuffled-mu gap: relative rise of the reconstruction "
        "error when each window gets another window's mu (≈ 0: the decoder ignores the latent). The same figures "
        "on the clean calibration-week windows are in the JSON (`collapse_calibration_windows`).",
        "",
        "## Threshold and alert budget",
        "",
        "| arm | seed | calibrated threshold | budget, calibration weeks | budget, test weeks | checkpoint's own threshold (p-th pct. of training loss) |",
        "|---|---|---|---|---|---|",
    ]
    for arm, a in arms.items():
        for seed_key, m in a["models"].items():
            b = m["report"]["budget"]
            lines.append(f"| {arm} | {seed_key} | {_num(m['calibrated_threshold'])} | {_budget_text(b['calibration'])} | "
                         f"{_budget_text(b['test'])} | {_num(m.get('stored_calibration_threshold'))} |")
    if baseline:
        bb = baseline["budget"]
        lines.append(f"| rules | – | – | {_budget_text(bb['calibration'])} | {_budget_text(bb['test'])} | – |")
    lines += ["", "The threshold is fixed on the calibration weeks; the test-week budget is what it gives on weeks it was not "
              "chosen on (the models did train on them; episodes per clean week, all LSTM alerts as one detector)."]
    if "A" in arms and any("live_level" in m for m in arms["A"]["models"].values()):
        lines += ["", f"Arm A at the shipped live flag level `LIVE_ANOMALY_THRESHOLD` = "
                  f"{report['definitions']['live_level']} (information only; {a_label}):", "",
                  "| seed | budget, calibration weeks | budget, test weeks |", "|---|---|---|"]
        for seed_key, m in arms["A"]["models"].items():
            b = m["live_level"]["report"]["budget"]
            lines.append(f"| {seed_key} | {_budget_text(b['calibration'])} | {_budget_text(b['test'])} |")

    lines += [
        "",
        "## Recall and clean coincidence per family",
        "",
        "Cells: `hits/events (clean coincidence)`. LSTM: any-channel. Rules (`baseline_rules.json`): channel hits "
        "/ any-channel hits, then clean coincidence (channel / any-channel). Range: recall min–max / clean "
        "coincidence rate min–max over the seeds. Arm A: " + a_label + ".",
    ]
    seeds_by_arm = {arm: list(a["models"]) for arm, a in arms.items()}
    for family, variants in FAMILIES.items():
        present = [v for v in variants if any(family in m["any_channel"] and v in m["any_channel"][family]
                                              for a in arms.values() for m in a["models"].values())]
        if not present:
            continue
        header = ["variant", "split", "rules"]
        for arm, seeds in seeds_by_arm.items():
            header += [f"{arm} {s}" for s in seeds] + [f"{arm} range"]
        lines += ["", f"### {family}", "", "| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
        for variant in present:
            for split in SPLITS_SHOWN:
                row = [variant, split]
                if baseline and family in baseline["families"] and variant in baseline["families"][family]:
                    r = baseline["families"][family][variant][split]
                    row.append(f"{r['hits']}/{r['any_channel_hits']} of {r['events']} "
                               f"({r['clean_coincidence']}/{r['clean_any_channel_coincidence']})")
                else:
                    row.append("–")
                for arm, seeds in seeds_by_arm.items():
                    blocks = []
                    for s in seeds:
                        m = arms[arm]["models"][s]
                        blk = m["any_channel"].get(family, {}).get(variant, {}).get(split)
                        row.append(_cell(blk) if blk else "–")
                        if blk:
                            blocks.append(blk)
                    row.append(_range(blocks))
                lines.append("| " + " | ".join(row) + " |")
        if "A" in arms and any("live_level" in m for m in arms["A"]["models"].values()):
            cells = []
            for s, m in arms["A"]["models"].items():
                live = m["live_level"]["any_channel"].get(family, {})
                cells.append(f"{s}: " + ", ".join(
                    f"{v} {_cell(live[v]['test'])}" for v in present if v in live))
            lines.append("")
            lines.append(f"Arm A at the live level {report['definitions']['live_level']}, test weeks: " + "; ".join(cells))

    lines += ["", "## Summary (test weeks, computed)", ""]
    for arm, a in arms.items():
        better = []
        for family, variants in FAMILIES.items():
            for variant in variants:
                blocks = [m["any_channel"].get(family, {}).get(variant, {}).get("test") for m in a["models"].values()]
                blocks = [b for b in blocks if b]
                if blocks and all(b["hits"] > b["clean_coincidence"] for b in blocks):
                    better.append(f"{family}/{variant} ({_range(blocks)})")
        lines.append(f"- Arm {arm}: variants whose any-channel hits exceed their clean coincidence on every seed: "
                     + (", ".join(better) if better else "none") + ".")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True)
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("--work-dir", default=str(Path(tempfile.gettempdir()) / "rr6_lstm"))
    parser.add_argument("--compare", help="committed JSON: report differences in events, hits, clean coincidence")
    parser.add_argument("--render-only", action="store_true", help="re-render the Markdown from --out")
    args = parser.parse_args(argv)

    out = Path(args.out)
    baseline = json.loads(BASELINE_JSON.read_text()) if BASELINE_JSON.exists() else None
    if args.render_only:
        out.with_suffix(".md").write_text(render_markdown(json.loads(out.read_text()), baseline))
        return 0
    if not os.environ.get("PASS1_TENANT_CSV"):
        print("PASS1_TENANT_CSV is unset: the run needs the tenant file", file=sys.stderr)
        return 2

    sel = parse_only(args.only)
    report = run(sel, Path(args.work_dir))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, sort_keys=False) + "\n")
    if not sel.models:
        out.with_suffix(".md").write_text(render_markdown(report, baseline))
    print(f"wrote {out} in {report['meta']['duration_seconds']} s")
    if args.compare:
        diffs = compare(report, json.loads(Path(args.compare).read_text()))
        print("compare: identical" if not diffs else "compare: DIFFERENT\n" + "\n".join(diffs))
        return 0 if not diffs else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
