"""Snapshot of the product path on synthetic frames, for the before/after check of ADR-090 section 9.5.3 (check 2).

Run (``HI-13`` and ``HI-14``, once at ``agent/HI-12`` and once at their HEAD, on one machine)::

    scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_snapshot --out <file>

then ``cmp`` the two files. They must be byte-equal: the fixes of section 9.5
change no param and no episode.

Six scenarios, each a top-level key of the document:

- ``frozen/<frame>/<table>`` (the path ``HI-10R`` measures):
  ``SiteRunDetector([STUCK_DETECTOR_ID], stored_config=SEASON_DOCUMENT)``,
  ``prepare(frame)`` (explicit calibration weeks, so the rest weeks are those
  weeks), ``alerts(frame)``; on ``conftest.product_frame()`` and on
  ``two_season_frame()``.
- ``selected/two_season/<table>`` (the path ``HI-6R`` measures): the
  ``operational_config`` row is stored before the upload and no explicit weeks
  are given, so the upload's own trigger calibrates and the rest weeks come
  from ``select_clean_weeks`` per season. Only the upload runs, as the first
  step of ``prepare`` runs it; ``prepare`` is not called.

``default_table`` and ``empty_table`` are the two arms of ADR-090 section 9.3
(a): the whole scenario runs inside ``run_season_rest_fault.arm_table('after')``
or ``arm_table('before')``, with the operational config store reset before
and after, as ``run_season_rest_fault.run_arm`` does.

Per scenario the document holds every ``site_detectors`` row of the scope
(full params, calibration span and weeks, state) and every
``site_detector_episodes`` row of the scope (detector, channel, onset,
detected, end, ongoing, mode), sorted. No clock, no duration, no commit id,
no path and no database id: a second run on the same machine and commit gives
the same bytes. The params hold calibrated levels of synthetic data; the file
is written only to ``--out``, is never committed and never copied into a
report. No tenant file is read.

Exit codes: 0 and ``wrote <path>``; 5 and one ``inert: ...`` line per failed
self-check, with no file written, when the snapshot does not reach the code it
is meant to compare (an inert snapshot proves nothing):

(i) in ``selected/two_season/default_table`` the ``stuck_tolerant`` row on
    ``['humidity']`` has no params key ``dwell_values_by_season``;
(ii) no ``frozen/.../default_table`` scenario has a season with a non-empty
    ``levels`` list on that row;
(iii) an ``empty_table`` scenario has the key ``dwell_values_by_season`` on
    any row.
"""

from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import select

from src.db.models import OperationalConfig, SiteDetectorEpisode
from src.models.operational_config_store import get_operational_config_store
from tests.research.injection.conftest import TEMP_COL
from tests.research.product import run_season_rest_fault as arm_cli
from tests.research.product import site_run_detector as srd
from tests.research.product.conftest import product_frame

EXIT_INERT = 5
HUMIDITY_CHANNELS: list[str] = ["humidity"]
SEASON_KEY = "dwell_values_by_season"

# ADR-090 section 9.4: a frame on which the upload trigger's own calibration,
# with the season map stored, takes more weeks for pair_air_canopy than the 13
# explicit weeks may replace (13 < used + SITE_DETECTOR_MIN_CLEAN_WEEKS needs
# used >= 10).
#
# Harness weeks 12..22 (11 contiguous weeks, 2026-03-26 .. 2026-06-11). The
# clean-week selector counts Monday-aligned weeks at 90 % coverage, so two
# consecutive harness weeks (Thursday to Thursday) make one clean week: 10
# clean weeks, Mondays 2026-03-30 .. 2026-06-01. By their Thursday, the first
# five lie in April (winter) and the last five in May/June (summer). Per season
# the upload selects up to 8 (fresh database), so pair_air_canopy gets 5 + 5 =
# 10; without the season map the pooled selection stops at 8, and 13 >= 8 + 4
# replaces it. Ten harness weeks (12..21) give 9 clean weeks, 13 >= 9 + 4: the
# explicit calibration replaces the params and nothing raises (measured), so 11
# is the smallest contiguous block.
#
# The air temperature column is a 3-sample centred rolling mean of
# product_frame's. product_frame's white noise on it (sd 0.3, variance ~0.09)
# sits at the upload's noise rule (temperature baseline 0.01 x ratio 10): on
# the unsmoothed frame the upload writes a noise anomaly episode in every week
# (491 on these weeks, measured), and select_clean_weeks then finds no clean
# week at all, so the upload trigger never calibrates. Only that column is
# changed; no constant and no selector is patched.
SEASON_GATE_WEEKS: tuple[int, ...] = tuple(range(12, 23))


def two_season_frame() -> pd.DataFrame:
    """The two-season frame of ``HI-11`` (comment above ``SEASON_GATE_WEEKS``)."""
    frame = product_frame(weeks=SEASON_GATE_WEEKS)
    frame[TEMP_COL] = frame[TEMP_COL].rolling(3, center=True, min_periods=1).mean().round(3)
    return frame


FRAMES: dict[str, Callable[[], pd.DataFrame]] = {
    "product_frame": product_frame,
    "two_season": two_season_frame,
}
# Table name -> arm of run_season_rest_fault.arm_table (ADR-090 section 9.3 (a)).
TABLES: dict[str, str] = {"default_table": "after", "empty_table": "before"}
SCENARIOS: tuple[str, ...] = (
    "frozen/product_frame/default_table",
    "frozen/product_frame/empty_table",
    "frozen/two_season/default_table",
    "frozen/two_season/empty_table",
    "selected/two_season/default_table",
    "selected/two_season/empty_table",
)


def _iso(value: dt.datetime | None) -> str | None:
    return None if value is None else srd._utc(value).isoformat()


def _detector_rows(det: srd.SiteRunDetector) -> list[dict[str, Any]]:
    return [
        {
            "detector_id": r["detector_id"],
            "binding_key": r["binding_key"],
            "channels": r["channels"],
            "state": r["state"],
            "state_reason": r["state_reason"],
            "params": r["params"],
            "calibrated_from": _iso(r["calibrated_from"]),
            "calibrated_to": _iso(r["calibrated_to"]),
            "clean_weeks_used": r["clean_weeks_used"],
        }
        for r in det.detector_rows()
    ]


def _episodes(det: srd.SiteRunDetector) -> list[dict[str, Any]]:
    async def go() -> list[dict[str, Any]]:
        stmt = select(
            SiteDetectorEpisode.detector_id,
            SiteDetectorEpisode.channel,
            SiteDetectorEpisode.onset_ts,
            SiteDetectorEpisode.detected_ts,
            SiteDetectorEpisode.end_ts,
            SiteDetectorEpisode.is_ongoing,
            SiteDetectorEpisode.mode,
        ).where(
            SiteDetectorEpisode.tenant_id == srd.TENANT_ID,
            SiteDetectorEpisode.greenhouse_id == srd.GREENHOUSE_ID,
        )
        async with det._sessions() as db:
            rows = (await db.execute(stmt)).all()
        return [
            {"detector_id": d, "channel": c, "onset": _iso(o), "detected": _iso(t), "end": _iso(e),
             "ongoing": bool(g), "mode": m}
            for d, c, o, t, e, g, m in rows
        ]

    out = det._run(go())
    return sorted(out, key=lambda e: json.dumps(e, sort_keys=True))


def _frozen(frame: pd.DataFrame) -> dict[str, Any]:
    with srd.SiteRunDetector([srd.STUCK_DETECTOR_ID], stored_config=arm_cli.SEASON_DOCUMENT) as det:
        det.prepare(frame)
        det.alerts(frame)
        return {"detector_rows": _detector_rows(det), "episodes": _episodes(det)}


def _selected(frame: pd.DataFrame) -> dict[str, Any]:
    det = srd.SiteRunDetector()
    try:
        det._open()

        async def store_row() -> None:
            async with det._sessions() as db:
                db.add(OperationalConfig(
                    tenant_id=srd.TENANT_ID,
                    greenhouse_id=srd.GREENHOUSE_ID,
                    config_json=copy.deepcopy(arm_cli.SEASON_DOCUMENT),
                ))
                await db.commit()

        det._run(store_row())
        path = det._temp_csv(frame, "clean")

        async def upload() -> None:
            async with det._sessions() as db:
                await det._upload(db, path)

        try:
            with srd._quiet(), srd._env(SITE_INVENTORY_ENABLED="true", SITE_DETECTORS_ENABLED="true"):
                det._run(upload())
        finally:
            path.unlink(missing_ok=True)
        return {"detector_rows": _detector_rows(det), "episodes": _episodes(det)}
    finally:
        det.close()


def run_scenario(name: str) -> dict[str, Any]:
    """One scenario of ``SCENARIOS`` (module docstring)."""
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario {name!r}")
    path, frame_name, table = name.split("/")
    frame = FRAMES[frame_name]()
    with arm_cli.arm_table(TABLES[table]):
        get_operational_config_store().reset()
        try:
            return _frozen(frame) if path == "frozen" else _selected(frame)
        finally:
            get_operational_config_store().reset()


def build_snapshot(scenarios: Iterable[str] = SCENARIOS) -> dict[str, Any]:
    """The snapshot document; ``scenarios`` limits it to some of ``SCENARIOS`` (for tests)."""
    return {name: run_scenario(name) for name in scenarios}


def dumps(doc: Mapping[str, Any]) -> str:
    """The bytes written to ``--out``: indent 1, sorted keys, a newline at the end."""
    return json.dumps(doc, indent=1, sort_keys=True) + "\n"


def humidity_rows(scenario: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The ``stuck_tolerant`` rows of a scenario bound to ``['humidity']``."""
    return [r for r in scenario["detector_rows"]
            if r["detector_id"] == srd.STUCK_DETECTOR_ID and r["channels"] == HUMIDITY_CHANNELS]


def _has_levels(row: Mapping[str, Any]) -> bool:
    params = row["params"] if isinstance(row["params"], Mapping) else {}
    seasons = (params.get(SEASON_KEY) or {}).get("seasons") or {}
    return any(isinstance(s, Mapping) and s.get("levels") for s in seasons.values())


def inert_reasons(doc: Mapping[str, Any]) -> list[str]:
    """The self-checks (i) to (iii) that fail, over the scenarios ``doc`` holds; empty when none fails."""
    out: list[str] = []
    selected = "selected/two_season/default_table"
    if selected in doc:
        rows = humidity_rows(doc[selected])
        if not any(isinstance(r["params"], Mapping) and SEASON_KEY in r["params"] for r in rows):
            out.append(f"{selected}: the stuck_tolerant humidity row has no {SEASON_KEY} "
                       "(the selection path was not reached)")
    frozen = [n for n in doc if n.startswith("frozen/") and n.endswith("/default_table")]
    if frozen and not any(_has_levels(r) for n in frozen for r in humidity_rows(doc[n])):
        out.append(f"no season of the stuck_tolerant humidity row has a level in {frozen}")
    for name in doc:
        if name.endswith("/empty_table"):
            rows = [f"{r['detector_id']}/{r['binding_key']}" for r in doc[name]["detector_rows"]
                    if isinstance(r["params"], Mapping) and SEASON_KEY in r["params"]]
            if rows:
                out.append(f"{name}: {SEASON_KEY} on {rows} with the empty table")
    return out


def main(argv: list[str] | None = None, *, scenarios: Iterable[str] = SCENARIOS) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    doc = build_snapshot(scenarios)
    reasons = inert_reasons(doc)
    if reasons:
        for reason in reasons:
            print(f"inert: {reason}", file=sys.stderr)
        return EXIT_INERT
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(dumps(doc), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
