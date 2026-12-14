"""The REAL-1 check repeated in four arms of stored operational config (ADR-048 D6, task CTX-5).

``scripts/agents/venv-python.sh -m tests.research.product.run_real_data_recheck --out <json>``

What the run does, and nothing else:

1. reads the document: the JSON file named by ``REAL_CHECK_OPERATIONAL_CONFIG``
   (refused when it lies inside the repository), else
   ``default_operational_config()``;
2. reads REAL-1's committed result (``tests/research/results/real_data_check.json``)
   as the ``before`` side, not re-run; stops with exit 3 when the tenant file's
   sha256 differs from the one recorded there (skipped for a ``source`` a test
   passes);
2a. optional ``--baseline <recheck json>`` (default none): an earlier recheck
   that the stuck_tolerant losses without a stored config are attributed
   against (ADR-058 2.1). Its ``meta.tenant.sha256`` must equal REAL-1's; a
   missing or different hash stops the run with exit 3 before any arm runs and
   writes nothing (checked also for a ``source`` a test passes). With a
   baseline, ``meta.baseline`` holds its repository path and commit, and only
   the pair_air_canopy notes of ``rr.NOTES`` are attached;
3. for the arms ``no_config``, ``day_window_only``, ``season_map_only`` and
   ``full``, one after the other: ``get_operational_config_store().reset()``,
   then ONE call of REAL-1's ``run(source, meta)`` (its own scratch directory
   and database, one upload, read the tables, the REAL-1 report with the
   REAL-1 rules). Two module attributes of ``run_real_data_check`` are replaced
   inside a try/finally for that call and restored afterwards:

   - ``_upload``: when the arm's document is not None, one
     ``operational_config`` row (REAL-1's tenant and greenhouse, the document)
     is added through the given session factory and committed, then the
     original upload runs;
   - ``_read_tables``: the original runs; from its ``detector_rows`` only six
     booleans (``regime``, ``seasonal``, ``limit_rest``, ``heating_rest`` in
     params, ``limit_rest.always`` exactly True, ``min_duration_hours`` in
     params) and the usable season names are recorded per binding; its result
     is returned unchanged.

   This module runs no detector and calibrates nothing itself: the upload
   trigger does all of it, as in production (ADR-047 D1);
4. compares each arm with ``before`` (``real_data_recheck``), writes the JSON
   and the Markdown beside it.

``SITE_DETECTOR_ALERTING_FORCE_OFF`` set: exit 3. No tenant file and no
``source``: ``blocked: PASS1_TENANT_CSV is unset or names no file``, exit 3.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src import config
from src.db.models import OperationalConfig
from src.models.operational_config_store import default_operational_config, get_operational_config_store
from tests.research.product import real_data_check as rdc
from tests.research.product import real_data_recheck as rr
from tests.research.product import run_real_data_check as real1
from tests.research.product import run_recheck_followup as followup_run

REPO_ROOT = real1.REPO_ROOT
TENANT_ENV = real1.TENANT_ENV
FORCE_OFF_ENV = real1.FORCE_OFF_ENV
CONFIG_ENV = "REAL_CHECK_OPERATIONAL_CONFIG"
EXIT_BLOCKED = real1.EXIT_BLOCKED
BEFORE_PATH = REPO_ROOT / "tests" / "research" / "results" / "real_data_check.json"


def _git_common_root() -> Path | None:
    out = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    ).stdout.strip()
    return Path(out).resolve().parent if out else None


def inside_repository(path: Path) -> bool:
    """True when ``path`` lies in this worktree or in the checkout that holds the git directory."""
    p = Path(path).resolve()
    roots = [REPO_ROOT.resolve()]
    common = _git_common_root()
    if common is not None:
        roots.append(common)
    return any(p.is_relative_to(r) for r in roots)


def load_document() -> tuple[dict[str, Any], str]:
    """The operational document and its source ('file' or 'code default')."""
    value = os.environ.get(CONFIG_ENV, "").strip()
    if not value:
        return default_operational_config(), "code default"
    path = Path(value)
    if inside_repository(path):
        raise ValueError(f"{CONFIG_ENV} names a file inside the repository; keep the greenhouse's config outside it")
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    if not isinstance(doc, dict):
        raise ValueError(f"{CONFIG_ENV} must name a JSON object")
    return doc, "file"


def run_arm(source: Path, meta: dict[str, Any], document: dict[str, Any] | None) -> tuple[dict[str, Any], dict]:
    """One call of REAL-1's ``run`` with the arm's document stored before the one upload.

    Returns REAL-1's report and the params facts per (detector_id, binding_key).
    """
    facts: dict[tuple[str, str], dict[str, Any]] = {}
    original_upload = real1._upload
    original_read = real1._read_tables

    async def upload_with_config(sessions, copy):
        if document is not None:
            async with sessions() as db:
                db.add(OperationalConfig(
                    tenant_id=real1.TENANT_ID, greenhouse_id=real1.GREENHOUSE_ID, config_json=document,
                ))
                await db.commit()
        return await original_upload(sessions, copy)

    async def read_with_facts(sessions):
        tables = await original_read(sessions)
        for row in tables["detector_rows"]:
            facts[(row["detector_id"], row["binding_key"])] = rr.params_facts(row.get("params") or {})
        return tables

    get_operational_config_store().reset()
    real1._upload = upload_with_config
    real1._read_tables = read_with_facts
    try:
        report = real1.run(source, meta)
    finally:
        real1._upload = original_upload
        real1._read_tables = original_read
        get_operational_config_store().reset()
    return report, facts


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--baseline", type=Path, default=None)
    args = parser.parse_args(argv)

    if os.environ.get(FORCE_OFF_ENV, "").strip():
        print(f"blocked: {FORCE_OFF_ENV} is set; this run checks the alerting switch as merged", file=sys.stderr)
        return EXIT_BLOCKED
    check_sha = source is None
    if source is None:
        value = os.environ.get(TENANT_ENV, "")
        source = Path(value) if value else None
        if source is None or not source.is_file():
            print(f"blocked: {TENANT_ENV} is unset or names no file", file=sys.stderr)
            return EXIT_BLOCKED
    source = Path(source)

    try:
        document, config_source = load_document()
    except (OSError, ValueError) as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return EXIT_BLOCKED

    before = json.loads(BEFORE_PATH.read_text(encoding="utf-8"))
    before_sha = before["meta"]["tenant"]["sha256"]
    sha = real1.file_sha256(source)
    if check_sha and sha != before_sha:
        print(f"blocked: the tenant file's sha256 {sha} differs from REAL-1's {before_sha}", file=sys.stderr)
        return EXIT_BLOCKED

    baseline: dict[str, Any] | None = None
    if args.baseline is not None:
        baseline = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
        baseline_sha = followup_run.tenant_sha(baseline)
        if followup_run.tenants_differ({"before": before_sha, "baseline": baseline_sha}):
            print(f"blocked: the baseline's tenant sha256 {baseline_sha} differs from REAL-1's {before_sha}",
                  file=sys.stderr)
            return EXIT_BLOCKED

    started =datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    t0 = time.monotonic()
    with open(source, "rb") as fh:
        data_lines = max(0, sum(1 for _ in fh) - 1)
    limits = list(rdc.D1_LIMITS)
    if config_source == "code default":
        limits.append(rr.LIMIT_CODE_DEFAULT)
    limits += [rr.LIMIT_NEIGHBOUR_DAYS, rr.LIMIT_OLD_DETECTORS]
    reach = rr.humidity_band_reach(document, config.SITE_SATURATION_SETPOINT_KEY, config.SITE_SATURATION_SETPOINT_LEVEL)
    meta: dict[str, Any] = {
        "commit": real1._git("rev-parse", "HEAD"),
        "commit_date": real1._git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(real1._git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "tenant": {"sha256": sha, "data_lines": data_lines},
        "before": {"commit": before["meta"].get("commit"), "tenant_sha256": before_sha,
                   "path": str(BEFORE_PATH.relative_to(REPO_ROOT))},
        "config_source": config_source,
        "document": {
            "day_window": document.get("day_window"),
            "season_map": document.get("season_map"),
            "humidity_bands": reach,
        },
        "alerting": {
            "SITE_DETECTOR_ALERTING_ENABLED": dict(config.SITE_DETECTOR_ALERTING_ENABLED),
            FORCE_OFF_ENV: os.environ.get(FORCE_OFF_ENV),
        },
        "rule_limits": dict(rdc.LIMITS),
        "limits": limits,
        "arm_order": list(rr.ARMS),
    }
    if baseline is not None:
        meta["baseline"] = {"path": followup_run.repo_relative(args.baseline),
                            "commit": (baseline.get("meta") or {}).get("commit")}
    notes = rr.notes_for_run(True) if baseline is not None else None

    documents = rr.config_arms(document)
    arm_reports: dict[str, dict[str, Any]] = {}
    arm_facts: dict[str, dict] = {}
    durations: dict[str, float] = {}
    for arm in rr.ARMS:
        ta = time.monotonic()
        arm_meta = {"arm": arm, "commit": meta["commit"], "tenant": meta["tenant"],
                    "d1_limits": list(rdc.D1_LIMITS)}
        arm_reports[arm], arm_facts[arm] = run_arm(source, arm_meta, documents[arm])
        durations[arm] = round(time.monotonic() - ta, 1)
        print(f"arm {arm}: {len(arm_reports[arm]['episodes'])} episodes in {durations[arm]} s", file=sys.stderr)
    meta["duration_seconds_per_arm"] = durations
    meta["duration_seconds"] = round(time.monotonic() - t0, 1)

    report = rr.build_recheck_report(
        meta=meta, before_report=before, arm_reports=arm_reports, arm_facts=arm_facts, arm_documents=documents,
        notes=notes, baseline=baseline,
    )
    found = rr.forbidden_keys(report)
    if found:
        raise RuntimeError(f"report would hold a level or calibrated value: {found[:5]}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(rr.render_markdown(report, before["episodes"]), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
