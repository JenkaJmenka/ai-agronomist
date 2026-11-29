#!/usr/bin/env python
"""Train a SHADOW cold-start model from a tenant's DB readings (B5 rollout step 1).

Reads ``sensor_readings`` for one tenant greenhouse from ``DATABASE_URL``,
runs production cold-start training (Pass 1 + Pass 2, the classes
``train_cold_start_from_csv`` runs), saves the checkpoint WITH
``normalisation_ranges`` and provenance metadata, and stores it in
``model_artifacts`` under a NEW version-scoped key::

    shadow/cold_start/<tenant>/<greenhouse>/<run_id>

**It never registers or activates anything.** No ``model_version`` and no
``model_deployment`` row is written, so ``ModelRegistry.get_active_model``
(the only selection rule: ``model_deployment.is_current``) cannot return it.
The write is a plain INSERT, never the ``put_checkpoint`` upsert, and is
refused before writing when the key is one any ``model_version`` row points
at, starts with a production prefix, or exists with other bytes. The
tenant's registry rows and the digest of every artifact they point at are
hashed before and after; the script exits non-zero if they differ.

Activation is a separate command: ``scripts/shadow_activate_cold_start.py``.

Usage::

    PYTHONPATH=. python scripts/shadow_retrain_cold_start.py \\
        --tenant tenant_1 --greenhouse default --dry-run
    PYTHONPATH=. python scripts/shadow_retrain_cold_start.py \\
        --tenant tenant_1 --greenhouse default [--run-id 20261129T200000Z]

Outputs (checkpoint, manifest, snapshots) go to ``--out-dir``
(default ``/tmp/retrain``). Customer readings are written only to a
temporary directory that is deleted at exit.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from src.config import RANDOM_SEED  # noqa: E402

logger = logging.getLogger("shadow_retrain_cold_start")

EXIT_OK = 0
EXIT_REFUSED = 2
EXIT_STATE_CHANGED = 3


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    """Parse the command line."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--greenhouse", default=None,
                        help="Greenhouse id. Omit to list the tenant's greenhouses and exit.")
    parser.add_argument("--run-id", default=None,
                        help="Key suffix; default: UTC timestamp. Re-using one never overwrites.")
    parser.add_argument("--seed", type=int, default=RANDOM_SEED)
    parser.add_argument("--include-live", action="store_true",
                        help="Also train on source='live' rows (default: CSV-upload rows only).")
    parser.add_argument("--out-dir", default="/tmp/retrain")
    parser.add_argument("--dry-run", action="store_true",
                        help="Do everything (including training) except the DB write.")
    return parser.parse_args(argv)


def mask_url(url: str) -> str:
    """Hide the password in a DB URL for printing."""
    if "@" not in url or "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    creds, host = rest.rsplit("@", 1)
    user = creds.split(":", 1)[0]
    return f"{scheme}://{user}:***@{host}"


async def run(args: argparse.Namespace) -> int:
    """Execute the shadow retrain. Returns the process exit code."""
    from src.db.session import AsyncSessionLocal, DATABASE_URL
    from src.models.shadow_retrain import (
        ShadowWriteRefused,
        assert_shadow_write_safe,
        default_run_id,
        file_sha256,
        list_greenhouses,
        load_tenant_readings,
        pass1_summary,
        ranges_as_lists,
        save_shadow_checkpoint,
        shadow_artifact_key,
        snapshot_protected_state,
        store_shadow_artifact,
        train_shadow_model,
        write_readings_csv,
    )
    from src.models.artifact_store import get_artifact_digest

    print(f"DB: {mask_url(DATABASE_URL)}")
    async with AsyncSessionLocal() as db:
        greenhouses = await list_greenhouses(db, args.tenant)
    print(f"tenant {args.tenant!r} greenhouses (rows): {greenhouses}")
    if args.greenhouse is None:
        print("No --greenhouse given; nothing else done.")
        return EXIT_OK
    if args.greenhouse not in greenhouses:
        print(f"REFUSED: greenhouse {args.greenhouse!r} has no readings")
        return EXIT_REFUSED

    run_id = args.run_id or default_run_id()
    key = shadow_artifact_key(args.tenant, args.greenhouse, run_id)
    out_dir = os.path.join(args.out_dir, f"{args.tenant}__{args.greenhouse}__{run_id}")
    os.makedirs(out_dir, exist_ok=True)

    async with AsyncSessionLocal() as db:
        before = await snapshot_protected_state(db, args.tenant)
        try:
            await assert_shadow_write_safe(db, key)
        except ShadowWriteRefused as exc:
            print(f"REFUSED before training: {exc}")
            return EXIT_REFUSED
        readings = await load_tenant_readings(
            db, args.tenant, args.greenhouse, include_live=args.include_live
        )
    _write_json(os.path.join(out_dir, "protected_state_before.json"), before.as_dict())
    print(f"active model: {before.active_model_id} -> {before.active_checkpoint_path}")
    for art_key, dig in before.artifacts.items():
        print(f"  artifact {art_key}: sha256={dig[0] if dig else None} size={dig[1] if dig else None}")
    print(f"protected-state digest before: {before.digest()}")
    frame = readings.frame
    print(f"readings by source: {readings.source_counts}; used {readings.sources_used}: "
          f"{len(frame)} rows")
    if frame.empty:
        print("REFUSED: no readings after the source filter")
        return EXIT_REFUSED
    print(f"span {frame['timestamp'].min()} .. {frame['timestamp'].max()}")

    started = time.time()
    with tempfile.TemporaryDirectory(prefix="shadow_retrain_") as work:
        csv_path = os.path.join(work, "readings.csv")
        omitted = write_readings_csv(frame, csv_path)
        print(f"imputed channels left out of the training CSV: {omitted}")
        result = train_shadow_model(csv_path, work, args.seed)
    train_seconds = time.time() - started

    checkpoint_path = os.path.join(out_dir, "shadow_cold_start.pt")
    metadata: Dict[str, Any] = {
        "status": "shadow",
        "tenant_id": args.tenant,
        "greenhouse_id": args.greenhouse,
        "run_id": run_id,
        "artifact_key": key,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "seed": args.seed,
        "sources_used": list(readings.sources_used),
        "source_counts": readings.source_counts,
        "rows": int(len(frame)),
        "span": [str(frame["timestamp"].min()), str(frame["timestamp"].max())],
        "imputed_channels_omitted": omitted,
        "pass1": pass1_summary(result.pass1),
        "calibration_threshold": result.calibration_threshold,
        "normalisation_ranges": ranges_as_lists(result.ranges),
        "train_seconds": round(train_seconds, 1),
        "active_model_at_training": before.active_model_id,
    }
    stored_ranges = save_shadow_checkpoint(result.detector, checkpoint_path, metadata)
    sha = file_sha256(checkpoint_path)
    metadata["checkpoint_sha256"] = sha
    metadata["checkpoint_bytes"] = os.path.getsize(checkpoint_path)
    print(f"trained in {train_seconds:.0f}s; pass1 {metadata['pass1']}")
    print(f"stored normalisation_ranges: {ranges_as_lists(stored_ranges)}")
    print(f"local checkpoint {checkpoint_path} sha256={sha}")

    if args.dry_run:
        metadata["written"] = False
        print(f"DRY RUN: would INSERT model_artifacts key {key!r}; no model_version/"
              "model_deployment row. Nothing written to the DB.")
    else:
        async with AsyncSessionLocal() as db:
            try:
                db_path = await store_shadow_artifact(db, key, checkpoint_path)
            except ShadowWriteRefused as exc:
                print(f"REFUSED at write: {exc}")
                return EXIT_REFUSED
            stored = await get_artifact_digest(db, key)
        if stored is None or stored[0] != sha:
            print(f"ERROR: stored artifact digest {stored} does not match local {sha}")
            return EXIT_STATE_CHANGED
        metadata["written"] = True
        metadata["db_path"] = db_path
        print(f"WROTE {db_path} (sha256 verified). Not registered, not active.")

    async with AsyncSessionLocal() as db:
        after = await snapshot_protected_state(db, args.tenant)
    _write_json(os.path.join(out_dir, "protected_state_after.json"), after.as_dict())
    metadata["protected_state_digest_before"] = before.digest()
    metadata["protected_state_digest_after"] = after.digest()
    _write_json(os.path.join(out_dir, "manifest.json"), metadata)
    print(f"protected-state digest after:  {after.digest()}")
    print(f"manifest: {os.path.join(out_dir, 'manifest.json')}")
    if after.digest() != before.digest():
        print("ERROR: the tenant's registry rows or production artifacts CHANGED")
        return EXIT_STATE_CHANGED
    print("OK: active model, registry rows and production artifact bytes unchanged.")
    return EXIT_OK


def _write_json(path: str, payload: Dict[str, Any]) -> None:
    with open(path, "w") as fh:
        json.dump(payload, fh, indent=1, default=str)


def main(argv: Optional[List[str]] = None) -> int:
    """Entry point."""
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    from src.models.torch_runtime import configure_torch_threads

    print(f"torch intra-op threads: {configure_torch_threads()}", flush=True)
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
