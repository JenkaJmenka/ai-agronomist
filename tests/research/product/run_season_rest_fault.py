"""One arm of the injected-fault check of the season rest levels (ADR-090 section 9.3 (a), (b), (c), (e)).

Run (``HI-10``, on the tenant file, before first, then after)::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_fault \\
        --arm {before,after} --out <json>

Both arms use the same harness, the same seed (``run_product_stuck.INJECTION_SEED``)
and the same stored document, ``SEASON_DOCUMENT`` = the ``season_map_only`` arm
of ``real_data_recheck.config_arms(default_operational_config())``. The before
arm empties ``stuck_tolerant.SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES`` for the
whole arm (prepare and every ``alerts`` call) and restores it afterwards; the
after arm leaves the table as the build ships it.

Per arm: ``SiteRunDetector(["stuck_tolerant"], stored_config=SEASON_DOCUMENT)``
is prepared on the clean frame, the clean run is scored, then every
``humidity_stuck`` variant of ``faults.FAMILIES`` is scheduled, injected and
scored. Each kept event of the test and calibration weeks becomes one outcome
(``season_rest_fault.event_outcomes``). The arm file holds counts, digests,
week numbers, settings and season names only: never a reading value or a rest
level. There is no selection option and no seed option.

Exit codes: 0 and ``wrote <path>``; 3 and ``blocked: ...`` when
``PASS1_TENANT_CSV`` is unset or names no file; 4 and ``not the build: ...``
when the rest-level table or ``rest_levels_per_season`` is missing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src.models.operational_config_store import default_operational_config, get_operational_config_store
from src.models.site_detection import stuck_tolerant
from tests.research.injection.faults import FAMILIES, inject, schedule_events
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.product import real_data_recheck
from tests.research.product import run_product_stuck as rps
from tests.research.product import season_rest_fault as srf
from tests.research.product.site_run_detector import STUCK_DETECTOR_ID, SiteRunDetector

TENANT_ENV = rps.TENANT_ENV
EXIT_BLOCKED = rps.EXIT_BLOCKED
EXIT_NOT_THE_BUILD = 4
TABLE_ATTR = "SITE_STUCK_SEASON_REST_LEVEL_QUANTITIES"
SEASON_DOCUMENT: dict[str, Any] = real_data_recheck.config_arms(default_operational_config())["season_map_only"]
_COUNTED_WEEKS = frozenset(CLEAN_WEEKS_TEST) | frozenset(CLEAN_WEEKS_CALIBRATION)


class NotTheBuild(RuntimeError):
    """The code under test lacks the rest-level table or ``rest_levels_per_season`` (ADR-090 D1, D4)."""


def check_build() -> None:
    """Raise ``NotTheBuild`` unless the table exists and ``rest_levels_per_season is True``."""
    if not hasattr(stuck_tolerant, TABLE_ATTR):
        raise NotTheBuild(f"stuck_tolerant has no {TABLE_ATTR}")
    if getattr(stuck_tolerant.StuckTolerantDetector, "rest_levels_per_season", None) is not True:
        raise NotTheBuild("StuckTolerantDetector.rest_levels_per_season is not True")


@contextlib.contextmanager
def arm_table(arm: str) -> Iterator[tuple[str, ...]]:
    """The rest-level table of ``arm`` for the block: ``()`` for before, unchanged for after; restored after."""
    if arm not in srf.ARMS:
        raise ValueError(f"arm must be one of {srf.ARMS}, got {arm!r}")
    check_build()
    saved = getattr(stuck_tolerant, TABLE_ATTR)
    try:
        if arm == "before":
            setattr(stuck_tolerant, TABLE_ATTR, ())
        yield tuple(getattr(stuck_tolerant, TABLE_ATTR))
    finally:
        setattr(stuck_tolerant, TABLE_ATTR, saved)


def _budget_humidity(clean_alerts: list) -> dict[str, dict[str, Any]]:
    by_split = rps.channel_budget(clean_alerts)
    out = {}
    for split, weeks in (("test", CLEAN_WEEKS_TEST), ("calibration", CLEAN_WEEKS_CALIBRATION)):
        out[split] = by_split.get(split, {}).get(srf.CHANNEL) or {
            "weeks": len(weeks), "median": 0.0, "p90": 0.0, "max": 0, "sum": 0,
        }
    return out


def _humidity_binding(det: SiteRunDetector) -> tuple[int, dict[str, Any] | None, str | None]:
    rows = [r for r in det.detector_rows(STUCK_DETECTOR_ID) if r["channels"] == [srf.CHANNEL]]
    if len(rows) != 1:
        return len(rows), None, None
    row = rows[0]
    quantity = next((c["quantity"] for c in det.channel_rows() if c["channel_key"] == srf.CHANNEL), None)
    params = row["params"] if isinstance(row["params"], dict) else None
    binding = {
        "binding_key": row["binding_key"],
        "quantity": quantity,
        "state": row["state"],
        "state_reason": row["state_reason"],
        "season_levels_view": srf.season_levels_view(params),
    }
    return 1, binding, None if params is None else srf.params_digest(params)


def run_arm(raw: pd.DataFrame, arm: str, *, seed: int = rps.INJECTION_SEED,
            tenant: Path | None = None) -> dict[str, Any]:
    """One arm on ``raw`` (module docstring); raises ``RuntimeError`` on a forbidden key."""
    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.monotonic()
    season_map = dict(SEASON_DOCUMENT["season_map"])
    with arm_table(arm) as table:
        get_operational_config_store().reset()
        try:
            with SiteRunDetector([STUCK_DETECTOR_ID], stored_config=SEASON_DOCUMENT) as det:
                det.prepare(raw)
                n_bindings, binding, digest = _humidity_binding(det)
                clean = det.alerts(raw)
                events: list[dict[str, Any]] = []
                scheduled: dict[str, int] = {}
                outside: dict[str, int] = {}
                for variant in FAMILIES[srf.FAMILY]:
                    planned = schedule_events(srf.FAMILY, variant)
                    edited, report = inject(raw, planned, seed=seed)
                    fault = det.alerts(edited)
                    kept = [r.event for r in report.events if r.samples > 0]
                    scheduled[variant] = len(planned)
                    outside[variant] = len(planned) - len(kept)
                    counted = [e for e in kept if e.week in _COUNTED_WEEKS]
                    events.extend(srf.event_outcomes(counted, fault, clean, season_map))
        finally:
            get_operational_config_store().reset()
    out: dict[str, Any] = {
        "arm": arm,
        "seed": int(seed),
        "family": srf.FAMILY,
        "channel": srf.CHANNEL,
        "season_map": season_map,
        "rest_level_quantities": list(table),
        "humidity_bindings": n_bindings,
        "humidity_binding": binding,
        "pooled_params_digest": digest,
        "other_channels_clean_digest": srf.alerts_digest(clean, srf.CHANNEL),
        "events_scheduled": scheduled,
        "events_outside_frame": outside,
        "events": events,
        "budget_humidity": _budget_humidity(clean),
        "meta": rps._meta(tenant, raw, [], started, time.monotonic() - t0),
    }
    bad = srf.forbidden_keys(out)
    if bad:
        raise RuntimeError(f"the {arm} arm would hold forbidden keys: {bad}")
    return out


def main(argv: list[str] | None = None, *, frame: pd.DataFrame | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--arm", required=True, choices=srf.ARMS)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    tenant: Path | None = None
    if frame is None:
        value = os.environ.get(TENANT_ENV, "")
        tenant = Path(value) if value else None
        if tenant is None or not tenant.is_file():
            print(f"blocked: {TENANT_ENV} is unset or names no file", file=sys.stderr)
            return EXIT_BLOCKED
    try:
        check_build()
    except NotTheBuild as exc:
        print(f"not the build: {exc}", file=sys.stderr)
        return EXIT_NOT_THE_BUILD
    if frame is None:
        from tests.research.injection.corpus import read_raw_csv

        frame = read_raw_csv(tenant)
    try:
        report = run_arm(frame, args.arm, tenant=tenant)
    except NotTheBuild as exc:
        print(f"not the build: {exc}", file=sys.stderr)
        return EXIT_NOT_THE_BUILD

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
