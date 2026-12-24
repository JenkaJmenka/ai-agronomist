"""Read-only onset check of the season rest levels on the tenant file (ADR-090 section 9.6.3).

Run (``HI-16``, on the tenant file, after the two arm files of ``HI-10R``)::

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_onset \\
        --before <before arm json> --after <after arm json> --out <json>

One ``prepare`` of the after arm (``SiteRunDetector(["stuck_tolerant"],
stored_config=SEASON_DOCUMENT)``, the rest-level table as the build ships it),
no injection and no ``alerts`` call. The stored params of the one humidity
``stuck_tolerant`` row and the clean humidity series of the rows the scratch
database holds after ``prepare`` (the values the detector sees, not the CSV
column) go to ``season_rest_onset``; the outcomes per onset come from the two
committed arm files.

Self-checks, each ``not the same calibration: ...`` and exit 5 before any file
is written: the params digest differs from the after file's
``pooled_params_digest``; the season levels view differs from the after file's;
the tenant file's sha256 differs from either arm file's; the (week, day) of the
scheduled onsets inside the frame differ from those of the arm files.

Exit codes: 0 and ``wrote <path>`` twice (JSON, then the Markdown beside it);
2 on a malformed arm file or one of the wrong arm; 3 on a missing arm file
(``missing: ...``) or without a tenant file (``blocked: ...``); 4 and ``not the
build: ...``; 5 and ``not the same calibration: ...``. Reads no clock: a second
run writes the same bytes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd

from src.api.services.site_detection_data import _build_frame
from src.config import SYNTHETIC_SOURCE_PREFIX
from src.models.operational_config_store import get_operational_config_store
from tests.research.injection.weeks import CLEAN_WEEKS_TEST
from tests.research.product import run_product_stuck as rps
from tests.research.product import run_season_rest_fault as arm_cli
from tests.research.product import season_rest_fault as srf
from tests.research.product import season_rest_onset as sro
from tests.research.product.site_run_detector import REPO_ROOT, STUCK_DETECTOR_ID, SiteRunDetector, reading_values

TENANT_ENV = rps.TENANT_ENV
EXIT_MALFORMED = 2
EXIT_MISSING = 3
EXIT_BLOCKED = rps.EXIT_BLOCKED
EXIT_NOT_THE_BUILD = arm_cli.EXIT_NOT_THE_BUILD
EXIT_NOT_THE_SAME = 5
SEASON_DOCUMENT: dict[str, Any] = arm_cli.SEASON_DOCUMENT


class NotTheSameCalibration(RuntimeError):
    """The prepared run is not the calibration of the two arm files."""


def repo_relative(path: Path) -> str:
    """The path relative to the repository root when it lies inside it, else the path as given."""
    try:
        return Path(path).resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def clean_series(rows: list[tuple]) -> pd.Series:
    """The humidity column the detector loads from ``raw_readings`` rows (``load_channel_frame``)."""
    kept = [(t, d) for t, s, d in reading_values(rows)
            if s is None or not str(s).startswith(SYNTHETIC_SOURCE_PREFIX)]
    return _build_frame(kept, [srf.CHANNEL])[srf.CHANNEL]


def humidity_params(det: SiteRunDetector) -> dict[str, Any]:
    """The params of the one ``stuck_tolerant`` row whose channels are ``['humidity']``."""
    rows = [r for r in det.detector_rows(STUCK_DETECTOR_ID) if r["channels"] == [srf.CHANNEL]]
    if len(rows) != 1 or not isinstance(rows[0]["params"], dict):
        raise NotTheSameCalibration(f"{len(rows)} humidity stuck_tolerant rows with params, not one")
    return rows[0]["params"]


def prepared(frame: pd.DataFrame) -> tuple[dict[str, Any], pd.Series]:
    """One prepare of the after arm: the humidity params and the clean humidity series. No alerts, no faults."""
    with arm_cli.arm_table("after"):
        get_operational_config_store().reset()
        try:
            with SiteRunDetector([STUCK_DETECTOR_ID], stored_config=SEASON_DOCUMENT) as det:
                det.prepare(frame)
                params = humidity_params(det)
                series = clean_series(det.raw_rows())
        finally:
            get_operational_config_store().reset()
    return params, series


def onsets_in_frame(series: pd.Series) -> list[dict[str, Any]]:
    """The scheduled onsets with a finite sample of ``series`` in ``[onset, onset + longest duration)``.

    These are the onsets an arm file keeps (``inject`` keeps an event with a
    finite sample in its window; the arm files hold every variant).
    """
    s = series[pd.notna(series.to_numpy())]
    longest = sro.longest_duration()
    return [o for o in sro.scheduled_onsets()
            if ((s.index >= o["onset"]) & (s.index < o["onset"] + longest)).any()]


def self_check(params: dict[str, Any], before: dict[str, Any], after: dict[str, Any],
               onsets: list[dict[str, Any]], tenant_sha: str | None) -> None:
    """Raise ``NotTheSameCalibration`` on the first of the four self-checks that fails."""
    if srf.params_digest(params) != after["pooled_params_digest"]:
        raise NotTheSameCalibration("the params digest differs from the after file's pooled_params_digest")
    binding = after.get("humidity_binding") or {}
    if srf.season_levels_view(params) != binding.get("season_levels_view"):
        raise NotTheSameCalibration("the season levels view differs from the after file's")
    if tenant_sha is not None:
        for name, doc in (("before", before), ("after", after)):
            if doc["meta"].get("tenant_sha256") != tenant_sha:
                raise NotTheSameCalibration(f"the tenant file's sha256 differs from the {name} file's")
    scheduled = {(o["week"], o["day"]) for o in onsets}
    if scheduled != sro.onset_set(before) or scheduled != sro.onset_set(after):
        raise NotTheSameCalibration("the scheduled onsets inside the frame differ from those of the arm files")


def _meta(tenant: Path | None, frame: pd.DataFrame, paths: dict[str, Path], tenant_sha: str | None) -> dict:
    return {
        "rule": sro.RULE,
        "commit": rps._git("rev-parse", "HEAD"),
        "tracked_changes_at_run": bool(rps._git("status", "--porcelain", "--untracked-files=no")),
        "tenant_sha256": tenant_sha,
        "tenant_rows": None if tenant is None else int(len(frame)),
        "arm_files": {name: {"path": repo_relative(p), "sha256": rps.file_sha256(p)} for name, p in paths.items()},
        "family": sro.FAMILY,
        "channel": sro.CHANNEL,
        "season_map": dict(SEASON_DOCUMENT["season_map"]),
        "band_weeks": "test",
    }


def main(argv: list[str] | None = None, *, frame: pd.DataFrame | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    paths = {"before": args.before, "after": args.after}
    docs: dict[str, dict[str, Any]] = {}
    for name, path in paths.items():
        if not path.is_file():
            print(f"missing: the {name} arm file {path} does not exist", file=sys.stderr)
            return EXIT_MISSING
    for name, path in paths.items():
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
            srf._validate_arm(doc, name)
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            print(f"malformed: {exc}", file=sys.stderr)
            return EXIT_MALFORMED
        docs[name] = doc

    tenant: Path | None = None
    if frame is None:
        value = os.environ.get(TENANT_ENV, "")
        tenant = Path(value) if value else None
        if tenant is None or not tenant.is_file():
            print(f"blocked: {TENANT_ENV} is unset or names no file", file=sys.stderr)
            return EXIT_BLOCKED
    try:
        arm_cli.check_build()
    except arm_cli.NotTheBuild as exc:
        print(f"not the build: {exc}", file=sys.stderr)
        return EXIT_NOT_THE_BUILD
    tenant_sha = None
    if frame is None:
        from tests.research.injection.corpus import read_raw_csv

        tenant_sha = rps.file_sha256(tenant)
        frame = read_raw_csv(tenant)

    try:
        params, series = prepared(frame)
        onsets = onsets_in_frame(series)
        self_check(params, docs["before"], docs["after"], onsets, tenant_sha)
    except NotTheSameCalibration as exc:
        print(f"not the same calibration: {exc}", file=sys.stderr)
        return EXIT_NOT_THE_SAME
    except arm_cli.NotTheBuild as exc:
        print(f"not the build: {exc}", file=sys.stderr)
        return EXIT_NOT_THE_BUILD

    season_map = SEASON_DOCUMENT["season_map"]
    facts = sro.onset_facts(series, params, onsets, season_map)
    outcomes = sro.arm_outcomes(docs["before"], docs["after"])
    band_counts = sro.band(series, params, season_map, CLEAN_WEEKS_TEST)
    doc = sro.report(_meta(tenant, frame, paths, tenant_sha), facts, outcomes, band_counts)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(sro.render_markdown(doc), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
