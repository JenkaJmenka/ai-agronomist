#!/usr/bin/env python
"""Activate a gated shadow cold-start model, or roll back (B5 rollout step 3).

Separate from training on purpose: ``shadow_retrain_cold_start.py`` never
activates, and nothing here trains.

``activate`` makes the shadow artifact the tenant's active model through the
normal registry path (``ModelRegistry.register_model``: a new
``model_version`` row pointing at the shadow key, a new current
``model_deployment``, the previous deployment set not current). It refuses
unless:

* the comparison report is about THIS shadow artifact (sha256 matches the
  DB) and THIS active model (model id and artifact sha256 match the DB);
* gates (a)-(c) in ``src/models/shadow_gates.py`` pass. Gate (c) needs the
  accuracy composite, which needs ``tests/`` (not in the image); pass a local
  report's accuracy with ``--accuracy-report`` when the main report has none.

Gate (b) changed on 2026-11-29 (user decision). It is now the alert recall
of the shipped detection system: the rule path's recall on the injected
faults (``rules_flagged``, scored by ``shadow_compare_cold_start.py`` with
``run_rules``) must not decrease, plus the accuracy composite of gate (c).
Before, (b) compared LSTM flags on the injected-fault windows. On
production that number equalled the clean-window base rate for both models
(no real detection), and since B9 the LSTM raises no alert on any path, so
it cannot measure alert recall. The LSTM flag-on-fault rates are still
printed, labelled ``info`` and ``INFO (not gating)``; they never refuse an
activation. A report written before this change has no ``rules_flagged``
and is refused: re-run the comparison. Gate (a) is unchanged.

Before switching it writes a rollback record (previous model id, checkpoint
path, artifact key, sha256, size). After switching it verifies the new
active model, and that every artifact the tenant's registry rows point at,
the previous one included, kept its exact bytes (BACKLOG-9: several
``model_version`` rows share ``cold_start/<tenant>``, and only an upsert to
that key could change them; this script writes no artifact at all).

``rollback`` re-activates the recorded previous model with
``ModelRegistry.rollback_model``, after checking its artifact still holds the
recorded bytes; it refuses otherwise, because under BACKLOG-9 a rollback to a
key whose bytes changed would silently load other weights.

Both have ``--dry-run``: every check, no write.

Usage::

    PYTHONPATH=. python scripts/shadow_activate_cold_start.py activate \\
        --tenant tenant_1 --shadow-key shadow/cold_start/tenant_1/default/<run_id> \\
        --report /tmp/retrain/compare.json [--accuracy-report local.json] [--dry-run]
    PYTHONPATH=. python scripts/shadow_activate_cold_start.py rollback \\
        --record /tmp/retrain/activation_<tenant>_<ts>.json [--dry-run]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_STATE_CHANGED = 3


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    act = sub.add_parser("activate")
    act.add_argument("--tenant", required=True)
    act.add_argument("--shadow-key", required=True)
    act.add_argument("--report", required=True)
    act.add_argument("--accuracy-report", default=None)
    act.add_argument("--out-dir", default="/tmp/retrain")
    act.add_argument("--dry-run", action="store_true")
    rb = sub.add_parser("rollback")
    rb.add_argument("--record", required=True)
    rb.add_argument("--dry-run", action="store_true")
    return parser.parse_args(argv)


def _load(path: str) -> Dict[str, Any]:
    with open(path) as fh:
        return json.load(fh)


async def activate(args: argparse.Namespace) -> int:
    """Gate, record, switch, verify."""
    from src.db.session import AsyncSessionLocal
    from src.models.artifact_store import get_artifact_digest
    from src.models.model_registry import ModelRegistry
    from src.models.shadow_gates import evaluate_gates, format_gate_table, gates_pass
    from src.models.shadow_retrain import snapshot_protected_state

    report = _load(args.report)
    accuracy = None
    accuracy_meta: Dict[str, Any] = {}
    if args.accuracy_report:
        acc_report = _load(args.accuracy_report)
        accuracy = acc_report.get("accuracy")
        accuracy_meta = acc_report.get("meta", {})
    meta = report.get("meta", {})
    problems: List[str] = []

    async with AsyncSessionLocal() as db:
        before = await snapshot_protected_state(db, args.tenant)
        shadow_digest = await get_artifact_digest(db, args.shadow_key)
    if report.get("tenant") != args.tenant:
        problems.append(f"report tenant {report.get('tenant')!r} != {args.tenant!r}")
    if meta.get("shadow_key") != args.shadow_key:
        problems.append(f"report shadow_key {meta.get('shadow_key')!r} != {args.shadow_key!r}")
    if shadow_digest is None:
        problems.append(f"shadow artifact {args.shadow_key!r} not found")
    elif meta.get("shadow_sha256") != shadow_digest[0]:
        problems.append("report shadow_sha256 does not match the stored shadow artifact")
    if before.active_model_id is None:
        problems.append("tenant has no active model; this tool switches an existing one only")
    if meta.get("active_model_id") != before.active_model_id:
        problems.append(f"report active model {meta.get('active_model_id')!r} != current "
                        f"{before.active_model_id!r}")
    prev_key = None
    prev_digest = None
    if before.active_checkpoint_path and before.active_checkpoint_path.startswith("db://model_artifacts/"):
        prev_key = before.active_checkpoint_path[len("db://model_artifacts/"):]
        prev_digest = before.artifacts.get(prev_key)
        if prev_digest is None or meta.get("active_sha256") != prev_digest[0]:
            problems.append("report active_sha256 does not match the current active artifact")
    elif before.active_checkpoint_path is not None:
        problems.append("active checkpoint is not a db:// artifact; cannot verify its bytes")
    if any(v[3] == f"db://model_artifacts/{args.shadow_key}" for v in before.versions):
        problems.append("shadow key is already registered; refusing a second registration")

    rows = evaluate_gates(report, accuracy)
    print(format_gate_table(rows))
    if accuracy is not None and not report.get("accuracy"):
        same = (accuracy_meta.get("shadow_sha256") == meta.get("shadow_sha256")
                and accuracy_meta.get("active_sha256") == meta.get("active_sha256"))
        print(f"gate (c) taken from {args.accuracy_report}; checkpoint sha256 "
              f"{'MATCH' if same else 'DIFFER (WARNING: measured on other checkpoint bytes)'}")
    if not gates_pass(rows):
        problems.append("activation gates failed")
    if problems:
        for p in problems:
            print(f"REFUSED: {p}")
        return EXIT_REFUSED

    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    record = {
        "tenant_id": args.tenant,
        "created_at": ts,
        "previous_model_id": before.active_model_id,
        "previous_checkpoint_path": before.active_checkpoint_path,
        "previous_artifact_key": prev_key,
        "previous_artifact_sha256": prev_digest[0] if prev_digest else None,
        "previous_artifact_size": prev_digest[1] if prev_digest else None,
        "shadow_key": args.shadow_key,
        "shadow_sha256": shadow_digest[0] if shadow_digest else None,
        "protected_state_before": before.as_dict(),
        "report": os.path.abspath(args.report),
        "gates": [r.__dict__ for r in rows],
        "dry_run": bool(args.dry_run),
    }
    os.makedirs(args.out_dir, exist_ok=True)
    record_path = os.path.join(args.out_dir, f"activation_{args.tenant}_{ts}.json")
    with open(record_path, "w") as fh:
        json.dump(record, fh, indent=1, default=str)
    print(f"rollback record: {record_path}")
    print(f"previous: {before.active_model_id} -> {before.active_checkpoint_path} sha256={record['previous_artifact_sha256']}")
    if args.dry_run:
        print("DRY RUN: gates pass; would register the shadow artifact as the active model. Nothing written.")
        return EXIT_OK

    async with AsyncSessionLocal() as db:
        new_id = await ModelRegistry(db).register_model(
            customer_id=args.tenant,
            model_type="cold_start",
            checkpoint_path=f"db://model_artifacts/{args.shadow_key}",
            metrics={"source": "shadow_retrain_b5", "shadow_key": args.shadow_key,
                     "previous_model_id": before.active_model_id},
        )
    async with AsyncSessionLocal() as db:
        after = await snapshot_protected_state(db, args.tenant)
        active = await ModelRegistry(db).get_active_model(args.tenant)
    record["new_model_id"] = new_id
    record["protected_state_after"] = after.as_dict()
    with open(record_path, "w") as fh:
        json.dump(record, fh, indent=1, default=str)
    changed_artifacts = {k: v for k, v in before.artifacts.items() if after.artifacts.get(k) != v}
    ok = (active is not None and active["model_id"] == new_id
          and active["checkpoint_path"] == f"db://model_artifacts/{args.shadow_key}" and not changed_artifacts)
    print(f"activated {new_id} -> db://model_artifacts/{args.shadow_key}")
    print(f"previous artifact {prev_key} sha256 after: "
          f"{after.artifacts.get(prev_key, [None])[0] if prev_key else None} "
          f"({'intact' if not changed_artifacts else 'CHANGED'})")
    print(f"rollback: PYTHONPATH=. python scripts/shadow_activate_cold_start.py rollback --record {record_path}")
    return EXIT_OK if ok else EXIT_STATE_CHANGED


async def rollback(args: argparse.Namespace) -> int:
    """Re-activate the recorded previous model after verifying its bytes."""
    from src.db.session import AsyncSessionLocal
    from src.models.artifact_store import get_artifact_digest
    from src.models.model_registry import ModelRegistry

    record = _load(args.record)
    tenant = record["tenant_id"]
    prev_id = record["previous_model_id"]
    async with AsyncSessionLocal() as db:
        digest = (await get_artifact_digest(db, record["previous_artifact_key"])
                  if record.get("previous_artifact_key") else None)
        current = await ModelRegistry(db).get_active_model(tenant)
    print(f"current active: {current['model_id'] if current else None}; rolling back to {prev_id}")
    if record.get("previous_artifact_key") and (digest is None or digest[0] != record["previous_artifact_sha256"]):
        print(f"REFUSED: previous artifact {record['previous_artifact_key']!r} sha256 is "
              f"{digest[0] if digest else None}, recorded {record['previous_artifact_sha256']} "
              "(BACKLOG-9: the shared key was overwritten; a rollback would load other weights)")
        return EXIT_REFUSED
    print("previous artifact bytes intact (sha256 matches the record)")
    if args.dry_run:
        print("DRY RUN: would call ModelRegistry.rollback_model. Nothing written.")
        return EXIT_OK
    async with AsyncSessionLocal() as db:
        done = await ModelRegistry(db).rollback_model(tenant, prev_id)
        active = await ModelRegistry(db).get_active_model(tenant)
    ok = done and active is not None and active["model_id"] == prev_id
    print(f"rollback {'OK' if ok else 'FAILED'}: active = {active['model_id'] if active else None}")
    return EXIT_OK if ok else EXIT_STATE_CHANGED


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point."""
    args = parse_args(argv)
    return asyncio.run(activate(args) if args.command == "activate" else rollback(args))


if __name__ == "__main__":
    sys.exit(main())
