#!/usr/bin/env python
"""Compare the ACTIVE and a SHADOW cold-start model on the same windows (B5 step 2).

Read only: opens DB sessions for SELECTs and never commits. The only files
written are the local artifact cache (``ARTIFACT_CACHE_DIR``), temporary
week CSVs (deleted at exit) and the JSON report (``--out``).

What it measures, for each model (active, shadow) and each normalisation
mode:

* ``legacy`` -- the ``LEGACY_IGNORE_CHECKPOINT_RANGES`` flag True on every
  path: upload normalises with the file-adaptive head-sample ranges, live
  with the fixed ``SENSOR_RANGES``. Production until 2026-11-29; upload
  (batch) still ships True. Activation gates (a)-(b) read this mode.
* ``b5`` -- the flag False on that path: the checkpoint's stored ranges.
  Live (stream) and the API ship False since 2026-11-29. A
  legacy checkpoint (no ranges) falls back to ``legacy`` by design, so the
  active model's ``b5`` column equals its ``legacy`` column.

Paths:

* **upload** -- the real ``run_cold_run_upload`` on each clean week written
  as a CSV of the canonical channels (imputed channels left out, so the
  adapter imputes them as on the original upload), with
  ``upload_portions.BATCH_PROFILE`` swapped for the mode. Reported: the file
  threshold, LSTM rows (score above the file threshold: the rows
  ``LEGACY_LSTM_ALERTS['batch']=True`` would emit) and the LSTM rows the
  shipped config emits (0 since B9: the LSTM is a score only). Also run once
  on the whole history, bucketed per ISO week. Only the LSTM columns are
  comparable to production: the rule stages see no non-canonical columns
  (pipe, outdoor, ...) here, and they do not depend on the model.
* **live** -- the live tick maths on every stride-1 window: the mode's
  ranges, the forward pass, ``scaled_scores`` and ``lstm_flag`` at
  ``LIVE_ANOMALY_THRESHOLD`` (``>=``). Since B4 a live LSTM flag is a field,
  not an alert.
* **injected faults** -- ``--faults-per-week`` windows spread over each clean
  week, each injected with the accuracy gate's three faults (temperature
  spike, temperature noise, two-channel level shift, magnitudes from
  ``tests/models/test_detection_accuracy.py``), scored three ways: the
  **rules path** (``ComprehensiveInferencePipeline.run_rules`` with the live
  enrichment profile, the window normalised with ``SENSOR_RANGES`` and the
  clean ring the live scorer would hold; since B4/B9 the rule decision is the
  only thing that raises an alert, and it is the input of activation gate
  (b)), and, informational only, the LSTM flag with the live maths and with
  the upload maths against that week's file threshold.
* **accuracy composite** (``--accuracy``, needs ``tests/``: local only, the
  image excludes it) -- the July accuracy gate (``_measure_pipeline``) with
  each checkpoint, API pipeline flag as shipped and flipped.

"False flag" means an LSTM flag on a clean-week window. There are no labels,
so the clean-week flag rate is the precision proxy.

Usage::

    PYTHONPATH=. python scripts/shadow_compare_cold_start.py --tenant tenant_1 \\
        --greenhouse default --shadow-key shadow/cold_start/tenant_1/default/<run_id>
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import json
import logging
import os
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.config import LIVE_ANOMALY_THRESHOLD, SEQ_LEN  # noqa: E402

logger = logging.getLogger("shadow_compare_cold_start")

#: Clean tenant weeks: the output of the week rule in
#: tests/models/test_detection_accuracy_tenant.py (EXPECTED_WEEKS).
DEFAULT_WEEKS: Tuple[str, ...] = ("2026-01-08", "2026-04-02", "2026-09-03")
DAYS_PER_WEEK = 7
#: Fault magnitudes of the accuracy gate (tests/models/test_detection_accuracy.py).
SPIKE_DELTA_C = 6.0
NOISE_SIGMA_C = 1.0
LEVEL_SHIFT_START = 8
LEVEL_SHIFT_TEMP_C = 3.0
LEVEL_SHIFT_HUMIDITY = -10.0
FAULT_KINDS: Tuple[str, ...] = ("spike", "noise", "level_shift")
FAULT_SEED_BASE = 1000
DEFAULT_FAULTS_PER_WEEK = 40
MODES: Tuple[str, ...] = ("legacy", "b5")
UPLOAD_CHUNK_ROWS = 5000

EXIT_OK = 0
EXIT_STATE_CHANGED = 3


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--greenhouse", required=True)
    parser.add_argument("--shadow-key", default=None, help="Shadow artifact key in model_artifacts.")
    parser.add_argument("--shadow-checkpoint", default=None, help="Local shadow .pt instead of --shadow-key.")
    parser.add_argument("--active-checkpoint", default=None,
                        help="Local .pt to stand in for the active model (default: the registry's).")
    parser.add_argument("--weeks", default=",".join(DEFAULT_WEEKS), help="Comma-separated week starts (UTC).")
    parser.add_argument("--faults-per-week", type=int, default=DEFAULT_FAULTS_PER_WEEK)
    parser.add_argument("--no-year-upload", action="store_true", help="Skip the whole-history upload run.")
    parser.add_argument("--accuracy", action="store_true", help="Run the July accuracy composite (needs tests/).")
    parser.add_argument("--out", default=None, help="Report JSON path (default /tmp/retrain/compare_<ts>.json).")
    args = parser.parse_args(argv)
    if (args.shadow_key is None) == (args.shadow_checkpoint is None):
        parser.error("give exactly one of --shadow-key / --shadow-checkpoint")
    return args


# ---------------------------------------------------------------------------
# Profiles per mode
# ---------------------------------------------------------------------------


def _profile(base: Any, mode: str) -> Any:
    return dataclasses.replace(base, legacy_ignore_checkpoint_ranges=(mode == "legacy"))


@contextmanager
def batch_profile(mode: str) -> Iterator[Any]:
    """Swap ``upload_portions.BATCH_PROFILE`` for the mode, restore after."""
    from src.api.services import upload_portions

    original = upload_portions.BATCH_PROFILE
    upload_portions.BATCH_PROFILE = _profile(original, mode)
    try:
        yield upload_portions.BATCH_PROFILE
    finally:
        upload_portions.BATCH_PROFILE = original


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------


def _scores(detector: Any, physical_windows: np.ndarray, ranges: Sequence[Tuple[float, float]],
            profile: Any) -> np.ndarray:
    """Normalise physical windows with *ranges*, forward pass, scaled scores."""
    from src.models.data_utils import normalize_data
    from src.models.inference import ModelScorer
    from src.models.scoring.lstm import scaled_scores

    flat = physical_windows.reshape(-1, physical_windows.shape[-1])
    norm = normalize_data(flat.astype(np.float32), list(ranges)).reshape(physical_windows.shape)
    scores = ModelScorer.from_detector(detector).predict_with_channel_errors(norm.astype(np.float32))
    return np.asarray(scaled_scores(scores, profile), dtype=np.float64)


def _windows(values: np.ndarray) -> np.ndarray:
    from src.models.data_utils import preprocess_sequences

    return preprocess_sequences(values.astype(np.float32), seq_len=SEQ_LEN)


def live_maths(detector: Any, week: pd.DataFrame, mode: str) -> Dict[str, Any]:
    """Live tick maths on every stride-1 window of *week*."""
    from src.models.scoring import STREAM_PROFILE
    from src.models.scoring.lstm import checkpoint_ranges_of, lstm_flag, lstm_input_ranges

    profile = _profile(STREAM_PROFILE, mode)
    ranges = lstm_input_ranges(profile, checkpoint_ranges_of(detector))
    windows = _windows(week[list(_channels())].to_numpy(dtype=np.float32))
    scores = _scores(detector, windows, ranges, profile)
    flags = np.array([lstm_flag(float(s), LIVE_ANOMALY_THRESHOLD, profile) for s in scores])
    return {
        "windows": int(len(scores)),
        "false_flags": int(flags.sum()),
        "false_flag_rate": float(flags.mean()) if len(flags) else 0.0,
        "median_score": float(np.median(scores)) if len(scores) else None,
        "ranges": [list(r) for r in ranges],
    }


def _channels() -> Tuple[str, ...]:
    from src.models.shadow_retrain import CANONICAL_CHANNELS

    return CANONICAL_CHANNELS


async def upload_run(detector: Any, csv_path: str, tenant: str, greenhouse: str,
                     mode: str) -> Dict[str, Any]:
    """The real upload scoring on *csv_path*; nothing persisted."""
    from src.api.services.cold_run_upload import _calibrate_ranges_from_head, run_cold_run_upload
    from src.vendors.csv_adapter import CSVAdapter

    adapter = CSVAdapter({"filepath": csv_path})
    adapter.connect()
    try:
        with batch_profile(mode):
            response, seq_ts = await run_cold_run_upload(
                tmp_path=csv_path, adapter=adapter, detector=detector,
                tenant_id=tenant, greenhouse_id=greenhouse, seq_len=SEQ_LEN, persist_db=None,
            )
        file_ranges, _imputed = _calibrate_ranges_from_head(
            csv_path, UPLOAD_CHUNK_ROWS, adapter._csv_props, adapter
        )
    finally:
        adapter.disconnect()
    scores = np.asarray(response.anomaly_scores, dtype=np.float64)
    threshold = float(response.threshold_used)
    lstm_mask = scores > threshold
    shipped = sum(1 for h in response.high_anomalies if "lstm" in str(h.detector or ""))
    return {
        "scores": scores,
        "timestamps": list(seq_ts),
        "threshold": threshold,
        "threshold_method": getattr(response, "threshold_method", None),
        "file_ranges": [list(r) for r in file_ranges],
        "summary": {
            "windows": int(len(scores)),
            "threshold": threshold,
            "lstm_rows_above_threshold": int(lstm_mask.sum()),
            "lstm_rows_shipped_config": int(shipped),
        },
    }


def inject(kind: str, window: np.ndarray, seed: int) -> np.ndarray:
    """One accuracy-gate fault on a physical ``(SEQ_LEN, 4)`` window."""
    out = window.copy()
    if kind == "spike":
        out[SEQ_LEN // 2, 0] += SPIKE_DELTA_C
    elif kind == "noise":
        out[:, 0] += np.random.default_rng(FAULT_SEED_BASE + seed).normal(0.0, NOISE_SIGMA_C, SEQ_LEN)
    elif kind == "level_shift":
        out[LEVEL_SHIFT_START:, 0] += LEVEL_SHIFT_TEMP_C
        out[LEVEL_SHIFT_START:, 1] += LEVEL_SHIFT_HUMIDITY
    else:
        raise ValueError(kind)
    return out


def _spread(n_items: int, count: int) -> List[int]:
    if count >= n_items:
        return list(range(n_items))
    if count <= 1:
        return [n_items // 2]
    return [round(i * (n_items - 1) / (count - 1)) for i in range(count)]


def fault_recall(detector: Any, week: pd.DataFrame, mode: str, count: int,
                 upload_threshold: float, upload_file_ranges: Sequence[Sequence[float]]) -> Dict[str, Any]:
    """Recall on injected faults, live maths and upload maths."""
    from src.models.scoring import BATCH_PROFILE, STREAM_PROFILE
    from src.models.scoring.lstm import checkpoint_ranges_of, lstm_flag, lstm_input_ranges
    from src.models.scoring.stream_stages import clamp_frame

    windows = _windows(week[list(_channels())].to_numpy(dtype=np.float32))
    picks = _spread(len(windows), count)
    ckpt = checkpoint_ranges_of(detector)
    live_p = _profile(STREAM_PROFILE, mode)
    up_p = _profile(BATCH_PROFILE, mode)
    live_r = lstm_input_ranges(live_p, ckpt)
    up_r = lstm_input_ranges(up_p, ckpt, [tuple(r) for r in upload_file_ranges])
    result: Dict[str, Any] = {}
    for kind in ("clean",) + FAULT_KINDS:
        batch = np.stack([windows[i] if kind == "clean" else inject(kind, windows[i], i) for i in picks])
        live_s = _scores(detector, batch, live_r, live_p)
        clamped = np.stack([
            clamp_frame(pd.DataFrame(w, columns=list(_channels()))).to_numpy(dtype=np.float32) for w in batch
        ])
        up_s = _scores(detector, clamped, up_r, up_p)
        result[kind] = {
            "n": len(picks),
            "live_flagged": int(sum(lstm_flag(float(s), LIVE_ANOMALY_THRESHOLD, live_p) for s in live_s)),
            "upload_flagged": int(sum(lstm_flag(float(s), upload_threshold, up_p) for s in up_s)),
        }
    return result


def _rules_ring(windows: np.ndarray, pick: int) -> Optional[List[np.ndarray]]:
    """The clean ring the live scorer would hold before window *pick*.

    One window per full ``SEQ_LEN`` slide, newest ``CLEAN_WINDOW_HISTORY``,
    with the live admission rule (no fixed-baseline noise hit).
    """
    from src.live.scoring import CLEAN_WINDOW_HISTORY, _fixed_baseline_noise_hit

    ring: List[np.ndarray] = []
    j = pick - SEQ_LEN
    while j >= 0 and len(ring) < CLEAN_WINDOW_HISTORY:
        if not _fixed_baseline_noise_hit(windows[j]):
            ring.append(windows[j])
        j -= SEQ_LEN
    ring.reverse()
    return ring or None


async def rules_fault_recall(detector: Any, week: pd.DataFrame, count: int, tenant: str,
                             greenhouse: str) -> Dict[str, Dict[str, int]]:
    """Rule-path alerts on the clean and injected windows (gate (b) input).

    Same picks and injections as :func:`fault_recall`. The live tick's rule
    call: ``run_rules`` on the scope pipeline's profile, physical window
    normalised with ``SENSOR_RANGES``, the window's end time as
    ``sequence_timestamp``. ``is_anomaly`` is the alert. Read only: the
    session is rolled back and never committed.
    """
    from src.api.services.comprehensive_pipeline import (
        PIPELINE_PROFILE,
        ComprehensiveInferencePipeline,
    )
    from src.db.session import AsyncSessionLocal
    from src.models.data_utils import SENSOR_RANGES, normalize_data

    windows = _windows(week[list(_channels())].to_numpy(dtype=np.float32))
    stamps = pd.to_datetime(week["timestamp"], utc=True).tolist()
    picks = _spread(len(windows), count)
    pipeline = ComprehensiveInferencePipeline(detector=detector, profile=PIPELINE_PROFILE)
    result: Dict[str, Dict[str, int]] = {}
    async with AsyncSessionLocal() as db:
        try:
            for kind in ("clean",) + FAULT_KINDS:
                hits = 0
                for i in picks:
                    window = windows[i] if kind == "clean" else inject(kind, windows[i], i)
                    decision = await pipeline.run_rules(
                        customer_id=tenant,
                        sequence=normalize_data(window, SENSOR_RANGES).tolist(),
                        db=db,
                        greenhouse_id=greenhouse,
                        sequence_timestamp=stamps[i + SEQ_LEN - 1].isoformat(),
                        noise_clean_windows=_rules_ring(windows, i),
                    )
                    hits += int(bool(decision["is_anomaly"]))
                result[kind] = {"n": len(picks), "rules_flagged": hits}
        finally:
            await db.rollback()
    return result


def per_week_counts(timestamps: Sequence[str], mask: np.ndarray) -> Dict[str, int]:
    """LSTM rows per ISO week."""
    if not len(timestamps):
        return {}
    ts = pd.to_datetime(pd.Series(list(timestamps)), utc=True, errors="coerce")
    frame = pd.DataFrame({"ts": ts, "hit": mask[: len(ts)]}).dropna()
    iso = frame["ts"].dt.isocalendar()
    keys = iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2)
    return {k: int(v) for k, v in frame.groupby(keys)["hit"].sum().items()}


# ---------------------------------------------------------------------------
# Accuracy composite (local only)
# ---------------------------------------------------------------------------


def accuracy_composite(checkpoint: str, api_flag_flipped: bool) -> Dict[str, Any]:
    """The July accuracy gate with *checkpoint*; needs ``tests/``."""
    from src.api.services import comprehensive_pipeline as cp
    from tests.models import test_detection_accuracy as harness

    original_ckpt, original_profile = harness._CHECKPOINT, cp.PIPELINE_PROFILE
    harness._CHECKPOINT = checkpoint
    cp.PIPELINE_PROFILE = dataclasses.replace(
        original_profile, legacy_ignore_checkpoint_ranges=not api_flag_flipped
    )
    try:
        report = asyncio.run(harness._measure_pipeline())
    finally:
        harness._CHECKPOINT, cp.PIPELINE_PROFILE = original_ckpt, original_profile
    keep = ("composite", "clean_specificity", "mean_recall", "recall_by_fault")
    return {k: report[k] for k in keep if k in report} | {
        "raw_keys": sorted(report.keys())
    }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def _resolve(args: argparse.Namespace) -> Tuple[Dict[str, Any], Any, pd.DataFrame]:
    from src.db.session import AsyncSessionLocal
    from src.models.artifact_store import resolve_checkpoint
    from src.models.shadow_retrain import file_sha256, load_tenant_readings, snapshot_protected_state

    async with AsyncSessionLocal() as db:
        before = await snapshot_protected_state(db, args.tenant)
        active_path = args.active_checkpoint or await resolve_checkpoint(db, before.active_checkpoint_path)
        shadow_path = args.shadow_checkpoint or await resolve_checkpoint(
            db, f"db://model_artifacts/{args.shadow_key}"
        )
        readings = await load_tenant_readings(db, args.tenant, args.greenhouse)
    meta = {
        "active_model_id": before.active_model_id,
        "active_checkpoint_path": before.active_checkpoint_path,
        "active_local": active_path,
        "active_sha256": file_sha256(active_path) if active_path else None,
        "shadow_key": args.shadow_key,
        "shadow_local": shadow_path,
        "shadow_sha256": file_sha256(shadow_path),
        "protected_state_digest_before": before.digest(),
    }
    return meta, before, readings.frame


async def run(args: argparse.Namespace) -> int:
    """Execute the comparison. Returns the exit code."""
    from src.db.session import AsyncSessionLocal
    from src.models.inference import AnomalyDetector
    from src.models.shadow_retrain import snapshot_protected_state, write_readings_csv

    started = time.time()
    meta, before, frame = await _resolve(args)
    if not meta["active_local"]:
        print("No active model for this tenant; nothing to compare against.")
        return EXIT_STATE_CHANGED
    detectors = {
        "active": AnomalyDetector(checkpoint_path=meta["active_local"]),
        "shadow": AnomalyDetector(checkpoint_path=meta["shadow_local"]),
    }
    meta["active_has_ranges"] = detectors["active"].normalisation_ranges is not None
    meta["shadow_ranges"] = detectors["shadow"].normalisation_ranges
    print(json.dumps({k: v for k, v in meta.items()}, default=str, indent=1))

    weeks = [w.strip() for w in args.weeks.split(",") if w.strip()]
    report: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "tenant": args.tenant, "greenhouse": args.greenhouse, "meta": meta,
        "weeks": weeks, "faults_per_week": args.faults_per_week,
        "live_threshold": LIVE_ANOMALY_THRESHOLD, "results": {},
    }
    with tempfile.TemporaryDirectory(prefix="shadow_compare_") as work:
        for start in weeks:
            s = pd.Timestamp(start, tz="UTC")
            week = frame[(frame["timestamp"] >= s) & (frame["timestamp"] < s + pd.Timedelta(days=DAYS_PER_WEEK))]
            week = week.reset_index(drop=True)
            csv_path = os.path.join(work, f"week_{start}.csv")
            write_readings_csv(week, csv_path)
            for model, det in detectors.items():
                # Rules do not read the normalisation mode: score once per model.
                rules = await rules_fault_recall(det, week, args.faults_per_week,
                                                 args.tenant, args.greenhouse)
                for mode in MODES:
                    up = await upload_run(det, csv_path, args.tenant, args.greenhouse, mode)
                    entry = {
                        "rows": int(len(week)),
                        "live": live_maths(det, week, mode),
                        "upload": up["summary"],
                        "faults": fault_recall(det, week, mode, args.faults_per_week,
                                               up["threshold"], up["file_ranges"]),
                    }
                    for kind, counts in rules.items():
                        entry["faults"][kind]["rules_flagged"] = counts["rules_flagged"]
                    report["results"].setdefault(model, {}).setdefault(mode, {})[start] = entry
                    print(f"week {start} {model:6s} {mode:6s} live_ff={entry['live']['false_flags']}"
                          f"/{entry['live']['windows']} upload_lstm={up['summary']['lstm_rows_above_threshold']}"
                          f" thr={up['threshold']:.4f} faults(rules,live,upload)={ {k: (v['rules_flagged'], v['live_flagged'], v['upload_flagged']) for k, v in entry['faults'].items()} }",
                          flush=True)
        if not args.no_year_upload:
            csv_path = os.path.join(work, "history.csv")
            write_readings_csv(frame, csv_path)
            report["year_upload"] = {}
            for model, det in detectors.items():
                for mode in MODES:
                    up = await upload_run(det, csv_path, args.tenant, args.greenhouse, mode)
                    weekly = per_week_counts(up["timestamps"], up["scores"] > up["threshold"])
                    values = list(weekly.values()) or [0]
                    report["year_upload"].setdefault(model, {})[mode] = up["summary"] | {
                        "weeks": len(weekly), "lstm_rows_per_week_mean": float(np.mean(values)),
                        "lstm_rows_per_week_max": int(np.max(values)), "per_week": weekly,
                    }
                    print(f"history {model:6s} {mode:6s} {report['year_upload'][model][mode]['lstm_rows_above_threshold']} "
                          f"LSTM rows, mean/week {np.mean(values):.2f}, thr {up['threshold']:.4f}", flush=True)
    if args.accuracy:
        report["accuracy"] = {}
        for model in detectors:
            for flipped in (False, True):
                key = f"{model}__api_{'b5' if flipped else 'legacy'}"
                report["accuracy"][key] = await asyncio.to_thread(
                    accuracy_composite, meta[f"{model}_local"], flipped
                )
                print(f"accuracy {key}: {report['accuracy'][key].get('composite')}", flush=True)

    async with AsyncSessionLocal() as db:
        after = await snapshot_protected_state(db, args.tenant)
    report["meta"]["protected_state_digest_after"] = after.digest()
    report["runtime_seconds"] = round(time.time() - started, 1)
    out = args.out or f"/tmp/retrain/compare_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as fh:
        json.dump(report, fh, indent=1, default=str)
    print(f"report: {out} ({report['runtime_seconds']}s)")
    if after.digest() != before.digest():
        print("ERROR: protected state changed during a read-only comparison")
        return EXIT_STATE_CHANGED
    print("protected state unchanged (read only).")
    return EXIT_OK


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point."""
    logging.basicConfig(level=logging.ERROR)
    from src.models.torch_runtime import configure_torch_threads

    print(f"torch intra-op threads: {configure_torch_threads()}", flush=True)
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
