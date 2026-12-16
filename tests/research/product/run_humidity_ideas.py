"""The humidity ideas report: one upload of arm full, reproduce the recheck, then columns A to C (ADR-065, HI-1).

``PASS1_TENANT_CSV=<file> [HUMIDITY_LIMITS_FILE=<file outside the repository>]
scripts/agents/venv-python.sh -m tests.research.product.run_humidity_ideas --out <json> [--recheck FILE]``

``scripts/agents/venv-python.sh -m tests.research.product.run_humidity_ideas --check <json>``

What a run does, and nothing else:

1. stops with exit 3 (``blocked: ...``) when ``SITE_DETECTOR_ALERTING_FORCE_OFF``
   is set, when the limits file lies inside the repository or is not a JSON
   object with known words, when the tenant file is missing or its sha256
   differs from the reference recheck's (skipped for a ``source`` a test
   passes), or when the recheck was not made with the code default document;
2. ONE upload through the production path, as ``run_real_data_recheck.run_arm``
   does for arm ``full``: ``default_operational_config()`` is stored as the
   operational_config row, ``real1._upload`` and ``real1._read_tables`` are
   replaced inside try/finally and the operational config store is reset
   before and after. The replaced reader keeps IN MEMORY ONLY the tables and
   the clean weeks ``select_clean_weeks`` returns for the humidity channel;
3. the humidity channel is the stuck_tolerant binding whose channel has the
   inventory quantity ``relative_humidity`` (never its key's spelling);
4. reproduction check before any column: the binding's episodes and their
   same-level counts must equal the reference's, else exit 3 and no file;
5. the report (``humidity_ideas.build_report``) with the reference's verdicts
   and rules; a forbidden key raises ``RuntimeError``; the JSON and the
   Markdown beside it are written.

``--check FILE`` reads no tenant file: it recounts the report from its own rows
and exits 0 when all agree, else 1 with one line per difference.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src.api.services.site_detection_data import select_clean_weeks
from src.api.services.site_detection_runner import _week_frames
from src.db.models import OperationalConfig
from src.models.operational_config_store import (
    default_operational_config,
    get_operational_config_store,
)
from tests.research.product import humidity_ideas as hi
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_real_data_check as real1
from tests.research.product import run_real_data_recheck as rrun
from tests.research.product import run_recheck_followup as followup_run

REPO_ROOT = real1.REPO_ROOT
TENANT_ENV = real1.TENANT_ENV
FORCE_OFF_ENV = real1.FORCE_OFF_ENV
LIMITS_ENV = hi.LIMITS_ENV
EXIT_BLOCKED = real1.EXIT_BLOCKED
ARM = "full"
CODE_DEFAULT = "code default"
DEFAULT_RECHECK = REPO_ROOT / "tests" / "research" / "results" / "real_data_recheck_deficit_min_duration.json"
_INCLUSIVE_END = dt.timedelta(microseconds=1)


class Blocked(Exception):
    """A reason to stop with exit 3."""


def _blocked(msg: str) -> int:
    print(f"blocked: {msg}", file=sys.stderr)
    return EXIT_BLOCKED


def read_limits() -> dict[str, Any] | None:
    """The limits file named by ``HUMIDITY_LIMITS_FILE``; a file inside the repository is refused."""
    value = os.environ.get(LIMITS_ENV, "").strip()
    if value and rrun.inside_repository(Path(value)):
        raise Blocked(f"{LIMITS_ENV} names a file inside the repository; keep the limits file outside it")
    try:
        return hi.load_limits(None)
    except hi.LimitsFileError as exc:
        raise Blocked(str(exc)) from exc


def run_upload(source: Path, meta: dict[str, Any], document: dict[str, Any]) -> tuple[dict[str, Any], dict]:
    """One call of REAL-1's ``run`` with ``document`` stored before the one upload (``run_real_data_recheck.run_arm``).

    Returns REAL-1's report and what was kept in memory: the tables, the humidity bindings found and the clean weeks.
    """
    kept: dict[str, Any] = {"tables": None, "bindings": [], "clean_weeks": []}
    original_upload = real1._upload
    original_read = real1._read_tables

    async def upload_with_config(sessions, copy):
        async with sessions() as db:
            db.add(OperationalConfig(tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID,
                                     config_json=document))
            await db.commit()
        return await original_upload(sessions, copy)

    async def read_and_keep(sessions):
        tables = await original_read(sessions)
        kept["tables"] = tables
        found = hi.humidity_bindings(tables["detector_rows"], tables["channels"])
        kept["bindings"] = found
        if len(found) == 1 and tables["file_start"] is not None:
            key = found[0]["channels"][0]
            async with sessions() as db:
                kept["clean_weeks"] = await select_clean_weeks(
                    db, tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID, channel_keys=[key],
                    until=tables["file_end"] + _INCLUSIVE_END,
                    max_weeks=len(hi.weeks_touched(tables["file_start"], tables["file_end"])) + 1,
                )
        return tables

    get_operational_config_store().reset()
    real1._upload = upload_with_config
    real1._read_tables = read_and_keep
    try:
        report = real1.run(source, meta)
    finally:
        real1._upload = original_upload
        real1._read_tables = original_read
        get_operational_config_store().reset()
    return report, kept


def _of_binding(episodes: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    return [e for e in episodes if e["detector"] == hi.STUCK_ID and e["binding_key"] == key]


def write_report(report: dict[str, Any], out: Path) -> None:
    """Raise when a forbidden key is present; else write the JSON and the Markdown beside it."""
    found = hi.forbidden_keys(report)
    if found:
        raise RuntimeError(f"report would hold a level, a limit or a calibrated value: {found[:5]}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out}")
    md = out.with_suffix(".md")
    md.write_text(hi.render_markdown(report), encoding="utf-8")
    print(f"wrote {md}")


def check(path: Path) -> int:
    report = json.loads(Path(path).read_text(encoding="utf-8"))
    diffs = hi.check_report(report) if isinstance(report, dict) else ["the file is not a JSON object"]
    for d in diffs:
        print(d)
    if diffs:
        return 1
    print(f"check: {path} agrees with its rows")
    return 0


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--recheck", type=Path, default=DEFAULT_RECHECK)
    parser.add_argument("--check", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.check is not None:
        return check(args.check)
    if args.out is None:
        parser.error("--out or --check is required")

    if os.environ.get(FORCE_OFF_ENV, "").strip():
        return _blocked(f"{FORCE_OFF_ENV} is set; this run checks the alerting switch as merged")
    try:
        limits = read_limits()
    except Blocked as exc:
        return _blocked(str(exc))
    check_sha = source is None
    if source is None:
        value = os.environ.get(TENANT_ENV, "")
        source = Path(value) if value else None
        if source is None or not source.is_file():
            return _blocked(f"{TENANT_ENV} is unset or names no file")
    source = Path(source)

    if not Path(args.recheck).is_file():
        return _blocked(f"the reference recheck {args.recheck} does not exist")
    recheck = json.loads(Path(args.recheck).read_text(encoding="utf-8"))
    rmeta = recheck.get("meta") or {}
    ref_sha = followup_run.tenant_sha(recheck)
    sha = real1.file_sha256(source)
    if check_sha and sha != ref_sha:
        return _blocked(f"the tenant file's sha256 {sha} differs from the recheck's {ref_sha}")
    if rmeta.get("config_source") != CODE_DEFAULT:
        return _blocked(f"the recheck's config_source is {rmeta.get('config_source')!r}; only "
                        f"'{CODE_DEFAULT}' is supported (a recheck made with a file is not)")
    season_map = (rmeta.get("document") or {}).get("season_map")
    if not isinstance(season_map, dict) or ARM not in (recheck.get("arms") or {}):
        return _blocked("the recheck holds no season map in meta.document or no arm 'full'")

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.monotonic()
    with open(source, "rb") as fh:
        data_lines = max(0, sum(1 for _ in fh) - 1)
    commit = real1._git("rev-parse", "HEAD")
    document = rr.config_arms(default_operational_config())[ARM]
    run_report, kept = run_upload(source, {"arm": ARM, "commit": commit,
                                           "tenant": {"sha256": sha, "data_lines": data_lines},
                                           "d1_limits": list(rdc.D1_LIMITS)}, document)

    found = kept["bindings"]
    if len(found) != 1:
        keys = [r["channels"][0] for r in found]
        return _blocked(f"expected one stuck_tolerant binding on a {hi.RH_QUANTITY} channel, found {len(found)}: "
                        f"{keys}")
    row = found[0]
    key = row["channels"][0]
    params = row.get("params") or {}
    if not params.get("usable") or "dwell_width" not in params:
        return _blocked(f"the humidity binding {row['binding_key']} has no usable params")
    tables = kept["tables"]
    series = tables["frame"][key] if key in tables["frame"].columns else pd.Series(dtype="float64")
    w = float(params["dwell_width"])

    run_eps = _of_binding(run_report["episodes"], row["binding_key"])
    ref_eps = _of_binding(recheck["arms"][ARM]["episodes"], row["binding_key"])
    levels = [hi.episode_level(series, e["onset"], e["end"]) for e in run_eps]
    if any(lv is None for lv in levels):
        return _blocked("an episode of the run holds no finite sample of the channel")
    same = [hi.same_level_all(i, levels, w) for i in range(len(run_eps))]
    repro = hi.reproduction(run_eps, ref_eps, same)
    if not (repro["episodes_equal"] and repro["same_level_equal"]):
        return _blocked(
            "the run does not reproduce the reference recheck: "
            f"(i) episodes equal {repro['episodes_equal']}: {repro['episodes_in_run']} in the run, "
            f"{repro['episodes_in_reference']} in the reference, {repro['only_in_run']} only in the run, "
            f"{repro['only_in_reference']} only in the reference; "
            f"(ii) same-level counts equal {repro['same_level_equal']}: {repro['same_level_checked']} checked, "
            f"{repro['same_level_differ']} differ")

    week_frames = _week_frames(tables["frame"][[key]], kept["clean_weeks"])
    meta = {
        "commit": commit,
        "commit_date": real1._git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(real1._git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "tenant": {"sha256": sha, "data_lines": data_lines},
        "recheck": {"path": followup_run.repo_relative(args.recheck), "commit": rmeta.get("commit"),
                    "config_source": rmeta.get("config_source")},
        "arm": ARM,
        "channel": {"key": key, "quantity": hi.RH_QUANTITY},
        "constants": {"C_MIN_EARLIER": hi.C_MIN_EARLIER, "DISTANCE_BIN_EDGES": list(hi.DISTANCE_BIN_EDGES)},
        "duration_seconds": None,
        "limits_of_the_read": list(hi.LIMITS_OF_THE_READ),
    }
    report = hi.build_report(
        meta=meta, limits=limits, reproduction_block=repro, episodes=ref_eps, series=series, params=params,
        week_frames=week_frames, key=key, season_map=season_map,
    )
    report["meta"]["duration_seconds"] = round(time.monotonic() - t0, 1)
    write_report(report, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
