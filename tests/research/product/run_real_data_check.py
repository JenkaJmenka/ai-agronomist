"""One persisted upload of the real tenant file, then read the tables (ADR-047 D1, task REAL-1).

``scripts/agents/venv-python.sh -m tests.research.product.run_real_data_check --out <json>``

What the run does, and nothing else:

1. a scratch directory from ``tempfile.mkdtemp`` in the system temp directory
   (refused when it lies inside the repository) holding an empty SQLite
   database with the ORM schema and a byte copy of the source file;
2. ONE call of ``run_cold_run_upload`` on that copy with a ``CSVAdapter``,
   ``persist_db`` = a session of the scratch database, the constant-score
   LSTM stand-in ``_mock_detector()`` and ``SITE_INVENTORY_ENABLED=true`` /
   ``SITE_DETECTORS_ENABLED=true`` for that call. The upload trigger itself
   refreshes the inventory, calibrates on the weeks the production selector
   finds and detects (``cold_run_upload.py``, ``site_detection_runner.py``);
3. this module runs no detector and calibrates nothing itself (no harness
   ``prepare`` step, no explicit calibration, no explicit detector run, no
   explicit calibration weeks): that is the difference from PR-12 / PR-13;
4. read the scratch tables, build the report (``real_data_check``), write the
   JSON and the Markdown beside it, and delete the scratch directory in a
   ``finally`` block, also when something raises.

``SITE_DETECTOR_ALERTING_FORCE_OFF`` set: exit 3. No tenant file and no
``source``: ``blocked: PASS1_TENANT_CSV is unset or names no file``, exit 3.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src import config
from src.api.services import cold_run_upload as upload_mod
from src.api.services.site_detection_data import load_channel_frame
from src.db.models import Base
from src.models.site_detection.registry import registered_detectors
from src.vendors.csv_adapter import CSVAdapter
from tests.research.product import real_data_check as rdc
from tests.research.product.site_run_detector import _env, _quiet

REPO_ROOT = Path(__file__).resolve().parents[3]
TENANT_ENV = "PASS1_TENANT_CSV"
FORCE_OFF_ENV = config.SITE_DETECTOR_ALERTING_FORCE_OFF_ENV
EXIT_BLOCKED = 3
TENANT_ID = "research_real1"
GREENHOUSE_ID = "gh_research_real1"
UPLOAD_NAME = "upload.csv"
DB_NAME = "scratch.sqlite"
_INCLUSIVE_END = dt.timedelta(microseconds=1)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.strip()


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _make_scratch() -> Path:
    path = Path(tempfile.mkdtemp(prefix="real1_scratch_")).resolve()
    if path.is_relative_to(REPO_ROOT):
        shutil.rmtree(path, ignore_errors=True)
        raise RuntimeError(f"scratch directory {path} would lie inside the repository")
    return path


async def _upload(sessions: async_sessionmaker, copy: Path) -> Any:
    """The one upload: ``run_cold_run_upload`` with ``persist_db`` on the scratch copy."""
    from tests.api.test_fixture_a_stuck_contract import _mock_detector

    adapter = CSVAdapter({"filepath": str(copy)})
    adapter.connect()
    try:
        async with sessions() as db:
            response, _ = await upload_mod.run_cold_run_upload(
                tmp_path=str(copy),
                adapter=adapter,
                detector=_mock_detector(),
                tenant_id=TENANT_ID,
                greenhouse_id=GREENHOUSE_ID,
                persist_db=db,
            )
            await db.commit()
        return response
    finally:
        adapter.disconnect()


async def _read_tables(sessions: async_sessionmaker) -> dict[str, Any]:
    """Everything the report needs from the scratch database (read only)."""
    scope = {"tenant_id": TENANT_ID, "greenhouse_id": GREENHOUSE_ID}
    site_ids = [d.detector_id for d in registered_detectors()]
    async with sessions() as db:
        episodes = await rdc.read_site_episodes(db, **scope)
        detector_rows = await rdc.read_detector_rows(db, **scope)
        channels = await rdc.read_channel_rows(db, **scope)
        old_episodes = await rdc.read_old_episodes(db, **scope, site_detector_ids=site_ids)
        drift = await rdc.read_drift_episodes(db, **scope)
        file_start, file_end, raw_rows = await rdc.read_file_span(db, **scope)
        keys: dict[str, None] = {}
        for r in detector_rows:
            for c in r["channels"]:
                keys[str(c)] = None
        for e in episodes:
            for c in e["channels"]:
                keys[str(c)] = None
        frame = await load_channel_frame(
            db, **scope, since=file_start, until=file_end + _INCLUSIVE_END, channel_keys=list(keys)
        ) if file_start is not None else None
    return {
        "episodes": episodes,
        "detector_rows": detector_rows,
        "channels": channels,
        "old_episodes": old_episodes,
        "drift": drift,
        "file_start": file_start,
        "file_end": file_end,
        "raw_rows": raw_rows,
        "frame": frame,
    }


def _report(tables: dict[str, Any], response: Any, meta: dict[str, Any]) -> dict[str, Any]:
    alerts = (
        rdc.old_alerts_from_response(response)
        + rdc.old_alerts_from_episodes(tables["old_episodes"], tables["file_end"])
        + rdc.old_alerts_from_drift(tables["drift"])
    )
    mapping, unmapped = rdc.channel_mapping((a["column"] for a in alerts), (c["channel_key"] for c in tables["channels"]))
    records = rdc.measure_episodes(
        episodes=tables["episodes"],
        detector_rows=tables["detector_rows"],
        frame=tables["frame"],
        file_start=tables["file_start"],
        file_end=tables["file_end"],
        alerts=alerts,
        mapping=mapping,
    ) if tables["episodes"] else []
    meta = {
        **meta,
        "file_span": [rdc.iso(tables["file_start"]), rdc.iso(tables["file_end"])],
        "raw_rows_stored": tables["raw_rows"],
        "old_alert_sources": ["high_anomalies (rule label)", "anomaly_episodes (not a site-detector id)",
                              "drift_watch_episodes"],
    }
    return rdc.build_report(
        meta=meta,
        bindings=[rdc.binding_report(r) for r in tables["detector_rows"]],
        channels=tables["channels"],
        mapping=mapping,
        unmapped=unmapped,
        totals=rdc.old_totals(alerts),
        episodes=records,
    )


def run(source: Path, meta: dict[str, Any]) -> dict[str, Any]:
    """Scratch, one upload, read, report; the scratch directory is always removed."""
    scratch = _make_scratch()
    loop = asyncio.new_event_loop()
    engine = None
    try:
        copy = scratch / UPLOAD_NAME
        shutil.copyfile(source, copy)
        engine = create_async_engine(f"sqlite+aiosqlite:///{scratch / DB_NAME}")
        sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async def create() -> None:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        loop.run_until_complete(create())
        with _quiet(), _env(SITE_INVENTORY_ENABLED="true", SITE_DETECTORS_ENABLED="true"):
            response = loop.run_until_complete(_upload(sessions, copy))
        with _quiet():
            tables = loop.run_until_complete(_read_tables(sessions))
            return _report(tables, response, meta)
    finally:
        try:
            if engine is not None:
                loop.run_until_complete(engine.dispose())
        finally:
            loop.close()
            shutil.rmtree(scratch, ignore_errors=True)


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    if os.environ.get(FORCE_OFF_ENV, "").strip():
        print(f"blocked: {FORCE_OFF_ENV} is set; this run checks the alerting switch as merged", file=sys.stderr)
        return EXIT_BLOCKED
    if source is None:
        value = os.environ.get(TENANT_ENV, "")
        source = Path(value) if value else None
        if source is None or not source.is_file():
            print(f"blocked: {TENANT_ENV} is unset or names no file", file=sys.stderr)
            return EXIT_BLOCKED
    source = Path(source)

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.monotonic()
    with open(source, "rb") as fh:
        data_lines = max(0, sum(1 for _ in fh) - 1)
    meta = {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(_git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "tenant": {"sha256": file_sha256(source), "data_lines": data_lines},
        "alerting": {
            "SITE_DETECTOR_ALERTING_ENABLED": dict(config.SITE_DETECTOR_ALERTING_ENABLED),
            FORCE_OFF_ENV: os.environ.get(FORCE_OFF_ENV),
        },
        "limits": dict(rdc.LIMITS),
        "d1_limits": list(rdc.D1_LIMITS),
    }
    report = run(source, meta)
    report["meta"]["duration_seconds"] = round(time.monotonic() - t0, 1)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(rdc.render_markdown(report), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
