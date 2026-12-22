"""The relation-discovery run: preflight, stages, jobs, resume, null site and the report (ADR-092 §5.6, §5.7, §6, §7).

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation_discovery.run_discovery --preflight
    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation_discovery.run_discovery \\
        --out-dir DIR [--jobs N] [--work-dir DIR]

Exit 3, one or more lines starting ``blocked:`` and no file written: ``PASS1_TENANT_CSV`` unset or naming
no file; its sha256 differs from ``meta.tenant.sha256`` of ``tests/research/results/real_data_check.json``;
a block rule of ``prep`` (interval, off-grid, one line per ``unit_suspect`` channel); a ``--work-dir``
inside the repository. Exit 4 with a line starting ``stop:`` when the run-time estimate is above
``params.PREFLIGHT_MAX_HOURS``: the preflight prints it, the run stops on it before any method runs.

Stages, in order, each written to the work directory as JSON with an input key (sha256 of the tenant
sha256, the git commit, the tracked-changes state of ``git_meta`` (False, True or None), ``params.as_json()``
and the stage name): prep, association, direction, conditional, events, fdr, null_site, links. A stage file
with the same key is read instead of computed (resume); any other key is computed again. Every stage
result is passed on as it reads back from JSON, so a resumed run and a fresh one see the same values, and
the order of the cells does not depend on ``--jobs``. No resume on a tree not known to be clean: when
``tracked_changes_at_run`` is not False and the work directory already holds a stage file, the run exits 3
with a ``blocked:`` line before any stage file is read (ADR-092 §16.4).

The work directory (ADR-092 §16.4). The first line a run prints is ``work-dir: <path> (temporary)`` or
``work-dir: <path> (given)``. A temporary directory (no ``--work-dir``) is removed, and ``work-dir: removed
<path>`` printed, once the four files are written or when the run stops with exit 3 or 4; when the run
ends any other way (an error, an interrupt) it stays, so that it can be resumed with ``--work-dir``. A
given directory is never removed. A preflight has no work directory.

Four files in ``--out-dir``: ``relation_discovery_prep.json``, ``relation_discovery_tests.json``,
``relation_discovery.json`` (top-level keys ``REPORT_KEYS``) and ``relation_discovery.md``. All are
rendered and checked by ``forbidden_keys`` before any is written: the runner raises ``RuntimeError``
when one would hold a level or a series (ADR-047 D5, ADR-092 §5.7). The tenant file's path and the dark
level are never written.

``main(argv, *, site=None, source=None)`` is the test seam: ``site`` a prebuilt ``prep.Site`` (no file
is read), ``source`` a file whose sha256 is not checked. Research code: nothing under ``src/`` imports
it; no LLM or HTTP client is imported (ADR-092 D9).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

import numpy as np
import pandas as pd

from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import (
    CATALOGUE_REVIEWED_ON,
    CATALOGUE_VERSION,
    review_counts,
)
from tests.research.relation_discovery import (
    association,
    conditional,
    direction,
    events,
    links,
    nulls,
    params,
    prep,
    report_markdown,
)
from tests.research.relation_discovery.nulls import Cell
from tests.research.relation_discovery.prep import Block, Channel, Site
from tests.research.relation_graph import inventory

TENANT_ENV = "PASS1_TENANT_CSV"
EXIT_BLOCKED = 3
EXIT_STOP = 4
REPO_ROOT = Path(__file__).resolve().parents[3]
RESULTS_DIR = REPO_ROOT / "tests" / "research" / "results"
BEFORE_PATH = RESULTS_DIR / "real_data_check.json"
ADR064_REPORT = RESULTS_DIR / "relation_graph.json"
GIT = "git"

STAGES: tuple[str, ...] = ("prep", "association", "direction", "conditional", "events", "fdr", "null_site", "links")
REPORT_KEYS: tuple[str, ...] = (
    "meta", "catalogue", "headline", "links", "suggestive", "missed", "per_stratum", "null_site", "prep_counts",
    "limits",
)
OUT_FILES: dict[str, str] = {
    "prep": "relation_discovery_prep.json",
    "tests": "relation_discovery_tests.json",
    "report": "relation_discovery.json",
    "markdown": "relation_discovery.md",
}
# ADR-092 §5.7, ADR-047 D5: no key of these names may appear at any depth of a written file.
FORBIDDEN_KEYS: frozenset[str] = frozenset({
    "level", "levels", "value", "values", "series", "slope", "min", "max", "mean", "median", "median_value",
    "dark_level", "vendor_field", "tenant_id", "greenhouse_id",
})
# ADR-092 §5.6: the methods the null site runs, in the primary strata only.
NULL_SITE_METHODS: tuple[str, ...] = association.METHODS + direction.METHODS
UNCLASSIFIED = "unclassified"

# ADR-092 §9 and §15.5: the limits a reader needs beside the figures. Each applies to every run; the
# conditional ones are added by ``limits`` when the run shows them.
LIMITS_ALWAYS: tuple[tuple[str, str], ...] = (
    ("fixed_values", "Every fixed value (ranges, spike factor, fill runs, grids, 6 h, bins, orders, event quantile, "
                     "surrogates, q, p, lag tolerance) was typed before the run; a second run with other values is a "
                     "new decision (ADR-092 §9)."),
    ("multiplicity", "BH per method and period controls false cells, not pairs; the found rule of §5.1 controls "
                     "false pairs by confirmation on the other period (ADR-092 §9, §15)."),
    ("p_tail", "p_tail is a Gaussian approximation of the surrogate null; it is too small in the far tail, more so "
               "for right-skewed statistics (ADR-092 §15.5). The null site gives the scale."),
    ("anomalies_hide_slow_links", "The 7-day time-of-day anomaly removes the daily cycle; a link that acts only "
                                  "through the daily shape is removed with it (ADR-092 §9)."),
    ("common_drivers", "Two channels driven by the weather correlate without a link between them; partial_all "
                       "separates them only when the driver is measured (ADR-092 §9)."),
    ("collinear_controllers", "Two pipes and one setpoint are close to collinear; partial_all may show neither "
                              "pipe as direct (ADR-092 §9)."),
    ("events_at_fixed_hours", "Event responses are matched on hour of day, not on that day's light; scheduled "
                              "switches have no control time and are left out (ADR-092 §9, §14)."),
    ("utc", "Hours of day are UTC, not local time; day and night come from the light channel (ADR-092 §3.2)."),
    ("one_site", "One site, one vendor, one year (ADR-092 §9)."),
    ("catalogue_unverified", "The catalogue is unverified (ADR-064 §3.1): 'expected' and 'new' are relative to an "
                             "unreviewed list."),
    ("periods_nearly_independent", "The anomaly profile of the first week of period B uses the last week of A "
                                   "(ADR-092 §15.5)."),
    ("found_links_cell_level", "Families, strata, direction and lags of a found link are read from all its "
                               "significant cells; 'high' means confirmed and seen by more than one kind of method, "
                               "not confirmed twice (ADR-092 §15.5)."),
    ("granger_order_outside_null", "Granger's order is chosen once, by BIC on the observed series, and every "
                                   "surrogate reuses that order: the order search is not inside the null, so "
                                   "Granger's p_tail is somewhat too small. The null site runs Granger the same "
                                   "way (ADR-092 §16.3)."),
    ("event_windows_overlap", "A response window reaches 6 h after an event, while events and control times keep "
                              "only 2 h from other steps of the driver: the response to a later step can lie "
                              "inside an earlier window. This holds for events and controls alike; it adds noise "
                              "and is not a known bias (ADR-092 §9, §16.6)."),
    ("null_site_weekly_rhythm", "The null site shifts any two channels against each other by a whole number of "
                                "weeks and both periods are whole weeks long, so a weekly pattern two channels "
                                "share survives on the null site and raises its false-link figure (ADR-092 §9, "
                                "§16.6)."),
    ("null_site_family", "The null-site block is the figure of four methods (xcorr, mi, granger, te) in the "
                         "primary strata under its own BH family; it is not the false-link rate of the headline "
                         "links, which come from seven methods in eighteen strata (ADR-092 §16.1)."),
)


class StopRun(Exception):
    """A rule of the run stopped it before any file was written."""

    def __init__(self, code: int, lines: Sequence[str]) -> None:
        super().__init__("\n".join(lines))
        self.code = code
        self.lines = list(lines)


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def forbidden_keys(obj: Any, path: str = "$") -> list[str]:
    """Paths of every key of ``FORBIDDEN_KEYS`` in ``obj``, at any depth (the pattern of relation_graph/graph.py)."""
    found: list[str] = []
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            p = f"{path}.{k}"
            if k in FORBIDDEN_KEYS:
                found.append(p)
            found.extend(forbidden_keys(v, p))
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            found.extend(forbidden_keys(v, f"{path}[{i}]"))
    return found


def _jsonable(value: Any) -> Any:
    """Plain JSON data: tuples become lists, numpy scalars Python ones, NaN and infinities None."""
    if isinstance(value, Mapping):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, np.ndarray):
        return [_jsonable(v) for v in value.tolist()]
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        v = float(value)
        return v if math.isfinite(v) else None
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    return value


def _dumps(obj: Any, indent: Optional[int] = None) -> str:
    return json.dumps(obj, indent=indent, ensure_ascii=False, allow_nan=False)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def _data_lines(path: Path) -> int:
    with open(path, "rb") as fh:
        return max(0, sum(1 for _ in fh) - 1)


def _git(*args: str) -> Optional[str]:
    """``git``'s stripped stdout, or None when git is missing or exits non-zero."""
    try:
        done = subprocess.run([GIT, *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def git_meta() -> dict[str, Any]:
    """Commit, commit date and tracked changes; each None when git could not answer (never a clean tree)."""
    status = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": None if status is None else bool(status),
    }


def _repository_roots() -> list[Path]:
    """This checkout and, for a git worktree, the main checkout it belongs to."""
    roots = [REPO_ROOT.resolve()]
    common = _git("rev-parse", "--path-format=absolute", "--git-common-dir")
    if common:
        main = Path(common).resolve().parent
        if main not in roots:
            roots.append(main)
    return roots


def inside_repository(path: Path) -> bool:
    """True when ``path`` (resolved, whether it exists or not) lies inside this checkout or its main checkout."""
    resolved = Path(path).expanduser().resolve()
    return any(resolved == root or resolved.is_relative_to(root) for root in _repository_roots())


def input_key(tenant_sha256: str, commit: Optional[str], tracked_changes: Optional[bool], stage: str) -> str:
    """sha256 of (tenant sha256, git commit, tracked-changes state, ``params.as_json()``, stage name).

    ``tracked_changes`` is ``git_meta()['tracked_changes_at_run']`` as it is (False, True or None), so a
    stage written on an edited tree never matches a run on the clean commit (ADR-092 §16.4). Read at call
    time.
    """
    payload = json.dumps([tenant_sha256, commit, tracked_changes, params.as_json(), stage], sort_keys=True,
                         ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def primary_strata(site: Site) -> list[str]:
    return [links.primary_stratum(p) for p in site.periods]


# --------------------------------------------------------------------------- #
# The site as JSON (the prep stage file; never an output file)
# --------------------------------------------------------------------------- #


def _frame_json(frame: pd.DataFrame) -> dict[str, Any]:
    idx = frame.index
    return {
        "index_ns": idx.asi8.tolist(),
        "unit": str(idx.dtype),
        "freq": idx.freqstr,
        "name": idx.name,
        "columns": {str(c): _jsonable(frame[c].to_numpy(dtype=float)) for c in frame.columns},
    }


def _frame_from(data: Mapping[str, Any]) -> pd.DataFrame:
    index = pd.DatetimeIndex(pd.to_datetime(np.asarray(data["index_ns"], dtype=np.int64), unit="ns", utc=True),
                             name=data["name"])
    if data["unit"] != str(index.dtype):
        index = index.as_unit(str(data["unit"]).split("[")[1].split(",")[0])
    if data["freq"]:
        index = pd.DatetimeIndex(index, freq=data["freq"])
    cols = {k: np.asarray([np.nan if v is None else v for v in vals], dtype=float)
            for k, vals in data["columns"].items()}
    return pd.DataFrame(cols, index=index)


def site_to_json(site: Site, nodes: Sequence[ChannelBinding]) -> dict[str, Any]:
    """The site and its inventory nodes as JSON data; ``site_from_json`` rebuilds them exactly."""
    return {
        "levels": _frame_json(site.levels),
        "anomalies": _frame_json(site.anomalies),
        "coarse": _frame_json(site.coarse),
        "channels": [
            {"key": c.key, "role": c.role, "quantity": c.quantity, "unit": c.unit, "origin": c.origin,
             "in_inventory": c.in_inventory}
            for c in site.channels
        ],
        "light_key": site.light_key,
        "dark": _jsonable(site.dark_level),
        "masks": {sid: np.flatnonzero(m).tolist() for sid, m in site.masks.items()},
        "blocks": [
            {"period": b.period, "season": b.season, "positions": b.positions.tolist(), "block_days": b.block_days,
             "contiguous": b.contiguous}
            for b in site.blocks.values()
        ],
        "summary": _jsonable(site.summary),
        "periods": {p: [s.isoformat(), e.isoformat()] for p, (s, e) in site.periods.items()},
        "untestable": dict(site.untestable),
        "nodes": [
            {"channel_key": n.channel_key, "role": n.role, "quantity": n.quantity, "unit": n.unit,
             "location": n.location, "status": n.status}
            for n in nodes
        ],
    }


def site_from_json(data: Mapping[str, Any]) -> tuple[Site, list[ChannelBinding]]:
    levels = _frame_from(data["levels"])
    n = len(levels)
    masks = {}
    for sid, pos in data["masks"].items():
        m = np.zeros(n, dtype=bool)
        m[np.asarray(pos, dtype=np.int64)] = True
        masks[sid] = m
    blocks = {
        (b["period"], b["season"]): Block(b["period"], b["season"], np.asarray(b["positions"], dtype=np.int64),
                                          int(b["block_days"]), bool(b["contiguous"]))
        for b in data["blocks"]
    }
    site = Site(
        levels=levels,
        anomalies=_frame_from(data["anomalies"]),
        coarse=_frame_from(data["coarse"]),
        channels=tuple(Channel(c["key"], c["role"], c["quantity"], c["unit"], c["origin"], c["in_inventory"])
                       for c in data["channels"]),
        light_key=data["light_key"],
        dark_level=data["dark"],
        masks=masks,
        blocks=blocks,
        summary=dict(data["summary"]),
        periods={p: (pd.Timestamp(s), pd.Timestamp(e)) for p, (s, e) in data["periods"].items()},
        untestable=dict(data["untestable"]),
    )
    nodes = [ChannelBinding(**node) for node in data["nodes"]]
    return site, nodes


def nodes_of_channels(channels: Sequence[Channel]) -> list[ChannelBinding]:
    """Graph nodes of a prebuilt site: its inventory channels that are not unclassified (status measured)."""
    return sorted(
        (ChannelBinding(channel_key=c.key, role=c.role, quantity=c.quantity or "", unit=c.unit or "", location="",
                        status="measured")
         for c in channels if c.in_inventory and c.role != UNCLASSIFIED),
        key=lambda b: b.channel_key,
    )


def build_from_file(path: Path) -> tuple[Site, list[ChannelBinding]]:
    """``prep.build_site(path)`` and the inventory nodes of the same upload (ADR-092 §16.5).

    The production inventory rows are fetched once (``inventory.site_rows``) and passed to
    ``prep.build_site``; the nodes the links stage binds the catalogue to come from the same rows
    (``inventory.nodes``), so the scratch upload runs once.
    """
    rows = inventory.site_rows([str(path)])
    site = prep.build_site(path, inventory_rows=rows)
    return site, inventory.nodes(rows)


def site_fingerprint(site: Site) -> str:
    """sha256 of a prebuilt site's cleaned levels (the test seam has no file to hash)."""
    h = hashlib.sha256()
    h.update(_dumps(list(site.levels.columns)).encode("utf-8"))
    h.update(site.levels.index.asi8.tobytes())
    h.update(np.ascontiguousarray(site.levels.to_numpy(dtype=float)).tobytes())
    return h.hexdigest()


# --------------------------------------------------------------------------- #
# Plan and estimate (§7)
# --------------------------------------------------------------------------- #


def _keys(site: Site) -> list[str]:
    return sorted(c.key for c in site.channels)


def _pairs(site: Site) -> list[tuple[str, str]]:
    keys = _keys(site)
    return [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:]]


def _controller_driven(site: Site) -> list[tuple[str, str]]:
    roles = {c.key: c.role for c in site.channels}
    return [(x, y) for (a, b) in _pairs(site) for (x, y) in ((a, b), (b, a)) if roles[x] in params.CONTROLLER_ROLES]


def testable_strata(site: Site) -> dict[str, list[str]]:
    """Per period, the strata with a mask of at least ``MIN_STRATUM_SAMPLES`` samples."""
    out: dict[str, list[str]] = {p: [] for p in site.periods}
    for sid in prep.stratum_ids(site.periods):
        if sid in site.untestable or sid not in site.masks:
            continue
        if int(site.masks[sid].sum()) >= params.MIN_STRATUM_SAMPLES:
            out[sid.split("|")[0]].append(sid)
    return out


def plan(site: Site) -> dict[str, Any]:
    """Channels, pairs, strata and the number of cells every method and the null site will compute."""
    pairs = _pairs(site)
    n_strata = len(prep.stratum_ids(site.periods))
    n_primary = len(site.periods)
    cells = {
        "xcorr": len(pairs) * n_strata,
        "mi": len(pairs) * n_strata,
        "granger": 2 * len(pairs) * n_strata,
        "te": 2 * len(pairs) * n_strata,
        "partial_all": 2 * len(pairs) * n_strata,
        "controller_residual": 2 * len(pairs) * n_strata,
        "event_response": len(_controller_driven(site)) * n_strata,
    }
    null_cells = {
        "xcorr": len(pairs) * n_primary,
        "mi": len(pairs) * n_primary,
        "granger": 2 * len(pairs) * n_primary,
        "te": 2 * len(pairs) * n_primary,
    }
    return {
        "channels": len(site.channels),
        "pairs": len(pairs),
        "strata": n_strata,
        "strata_testable": {p: len(v) for p, v in testable_strata(site).items()},
        "cells": cells,
        "null_site_cells": null_cells,
    }


_TIMED: tuple[tuple[str, Callable[..., Cell]], ...] = (
    ("xcorr", lambda s, x, y, st, n: association.xcorr(s, *sorted((x, y)), st, n_surrogates=n)),
    ("mi", lambda s, x, y, st, n: association.mi(s, *sorted((x, y)), st, n_surrogates=n)),
    ("granger", lambda s, x, y, st, n: direction.granger(s, x, y, st, n_surrogates=n)),
    ("te", lambda s, x, y, st, n: direction.te(s, x, y, st, n_surrogates=n)),
    ("partial_all", lambda s, x, y, st, n: conditional.partial_all(s, x, y, st, n_surrogates=n)),
    ("controller_residual", lambda s, x, y, st, n: conditional.controller_residual(s, x, y, st, n_surrogates=n)),
    ("event_response", lambda s, x, y, st, n: events.event_response(s, x, y, st, n_surrogates=n)),
)


def estimate(site: Site, the_plan: Mapping[str, Any], jobs: int) -> dict[str, Any]:
    """Wall-time estimate in hours: every method timed on one pair in one stratum with the full surrogate count.

    The pair is the first unordered pair (sorted keys; for ``event_response`` the first ordered pair whose
    driver is a controller channel), the stratum the primary stratum of the first period. Each method's
    seconds per cell times its cells (real site and null site), summed, divided by ``jobs``. The method
    functions are called directly: no stage ``run`` is called.
    """
    pairs = _pairs(site)
    stratum = primary_strata(site)[0]
    per_cell: dict[str, float] = {}
    if pairs:
        driven = _controller_driven(site)
        for method, fn in _TIMED:
            if method == "event_response":
                if not driven:
                    per_cell[method] = 0.0
                    continue
                x, y = driven[0]
            else:
                x, y = pairs[0]
            t0 = time.perf_counter()
            fn(site, x, y, stratum, params.N_SURROGATES)
            per_cell[method] = time.perf_counter() - t0
    total = sum(per_cell.get(m, 0.0) * n for m, n in the_plan["cells"].items())
    total += sum(per_cell.get(m, 0.0) * n for m, n in the_plan["null_site_cells"].items())
    hours = total / max(1, int(jobs)) / 3600.0
    return {"hours": hours, "seconds_per_cell": per_cell, "stratum": stratum,
            "pair": list(pairs[0]) if pairs else None, "jobs": int(jobs)}


def _fmt_share(value: Any) -> str:
    return "n/a" if value is None else f"{float(value):.4f}"


def preflight_lines(site: Site, the_plan: Mapping[str, Any], est: Mapping[str, Any]) -> list[str]:
    """The ``frame:``, ``unit:``, ``plan:`` and ``estimate:`` lines (counts and shares only)."""
    s = site.summary
    lines = [
        f"frame: interval={params.EXPECTED_INTERVAL_MINUTES}min rows={s.get('rows')} "
        f"grid_samples={s.get('grid_samples')} missing={s.get('missing')} off_grid=0 duplicates={s.get('duplicates')}"
    ]
    for row in s.get("unit_table", []):
        light_unit = f" light_source_unit={row.get('light_source_unit')}" if row["key"] == site.light_key else ""
        lines.append(
            f"unit: key={row['key']} origin={row.get('origin')} role={row.get('role')} quantity={row.get('quantity')} "
            f"unit={row.get('unit')}{light_unit} share_outside_range={_fmt_share(row.get('share_outside_range'))}"
        )
    testable = ",".join(f"{p}:{n}" for p, n in the_plan["strata_testable"].items())
    cells = ",".join(f"{m}:{n}" for m, n in the_plan["cells"].items())
    null_cells = ",".join(f"{m}:{n}" for m, n in the_plan["null_site_cells"].items())
    lines.append(
        f"plan: channels={the_plan['channels']} pairs={the_plan['pairs']} strata={the_plan['strata']} "
        f"strata_testable={testable} cells={cells} null_site_cells={null_cells}"
    )
    per = ",".join(f"{m}:{v:.3f}" for m, v in est["seconds_per_cell"].items())
    lines.append(
        f"estimate: hours={est['hours']:.4f} jobs={est['jobs']} limit_hours={params.PREFLIGHT_MAX_HOURS} "
        f"seconds_per_cell={per} stratum={est['stratum']}"
    )
    return lines


def _stop_line(est: Mapping[str, Any]) -> str:
    return (f"stop: estimate {est['hours']:.4f} h is above PREFLIGHT_MAX_HOURS {params.PREFLIGHT_MAX_HOURS} h; "
            f"no method was run (ADR-092 §7)")


# --------------------------------------------------------------------------- #
# Stages
# --------------------------------------------------------------------------- #


class Stages:
    """Stage files in the work directory, keyed by their input key (resume)."""

    def __init__(self, work_dir: Path, tenant_sha256: str, commit: Optional[str],
                 tracked_changes: Optional[bool]) -> None:
        self.work_dir = Path(work_dir)
        self.tenant_sha256 = tenant_sha256
        self.commit = commit
        self.tracked_changes = tracked_changes
        self.durations: dict[str, float] = {}
        self.resumed: list[str] = []
        self.keys: dict[str, str] = {}

    def path(self, stage: str) -> Path:
        return self.work_dir / f"{stage}.json"

    def existing(self) -> list[str]:
        """The stages of ``STAGES`` whose file is in the work directory (whatever its key)."""
        return [s for s in STAGES if self.path(s).is_file()]

    def read(self, stage: str) -> Optional[Any]:
        """The stored data when the stage file exists with this run's input key, else None."""
        key = input_key(self.tenant_sha256, self.commit, self.tracked_changes, stage)
        self.keys[stage] = key
        path = self.path(stage)
        if not path.is_file():
            return None
        try:
            stored = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(stored, dict) or stored.get("stage") != stage or stored.get("input_key") != key:
            return None
        return stored["data"]

    def write(self, stage: str, data: Any) -> Any:
        """Write the stage file (atomically) and return the data as it reads back from JSON."""
        key = input_key(self.tenant_sha256, self.commit, self.tracked_changes, stage)
        self.keys[stage] = key
        text = _dumps({"stage": stage, "input_key": key, "data": data})
        self.work_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path(stage).with_suffix(".json.tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, self.path(stage))
        return json.loads(text)["data"]

    def run(self, stage: str, compute: Callable[[], Any]) -> Any:
        t0 = time.perf_counter()
        data = self.read(stage)
        if data is None:
            data = self.write(stage, compute())
            how = "computed"
        else:
            self.resumed.append(stage)
            how = "read"
        self.durations[stage] = round(time.perf_counter() - t0, 3)
        print(f"stage: {stage} {how} in {self.durations[stage]:.1f} s", flush=True)
        return data


def _cells_json(cells: Sequence[Cell]) -> list[dict[str, Any]]:
    return [c.as_json() for c in cells]


def _cells(data: Sequence[Mapping[str, Any]]) -> list[Cell]:
    return [Cell.from_json(d) for d in data]


def _load_adr064() -> Optional[dict[str, Any]]:
    if ADR064_REPORT.is_file():
        return json.loads(ADR064_REPORT.read_text(encoding="utf-8"))
    return None


def _link_diagnostics(site: Site, link: Mapping[str, Any]) -> dict[str, Any]:
    lag = link["lag"]["minutes"]
    return {p: _jsonable(conditional.diagnostics(site, link["a"], link["b"], int(lag or 0), p)) for p in site.periods}


def run_stages(stages: Stages, site_data: Any, jobs: int) -> dict[str, Any]:
    """Every stage after prep, in order; returns the stage data (as read back from JSON)."""
    site, nodes = site_from_json(site_data)
    n = params.N_SURROGATES  # passed explicitly: worker processes need not share a patched module
    out: dict[str, Any] = {}
    out["association"] = stages.run("association", lambda: _cells_json(
        association.run(site, jobs=jobs, n_surrogates=n)))
    out["direction"] = stages.run("direction", lambda: _cells_json(direction.run(site, jobs=jobs, n_surrogates=n)))
    out["conditional"] = stages.run("conditional", lambda: _cells_json(
        conditional.run(site, jobs=jobs, n_surrogates=n)))
    out["events"] = stages.run("events", lambda: _cells_json(events.run(site, jobs=jobs, n_surrogates=n)))

    def fdr() -> list[dict[str, Any]]:
        cells = []
        for stage in ("association", "direction", "conditional", "events"):
            cells.extend(_cells(out[stage]))
        return _cells_json(nulls.apply_fdr(cells))

    out["fdr"] = stages.run("fdr", fdr)

    def null_site() -> list[dict[str, Any]]:
        shifted = nulls.null_site(site)
        strata = primary_strata(site)
        cells = (association.run(shifted, strata=strata, jobs=jobs, n_surrogates=n)
                 + direction.run(shifted, strata=strata, jobs=jobs, n_surrogates=n))
        return _cells_json(nulls.apply_fdr(cells))

    out["null_site"] = stages.run("null_site", null_site)

    def build() -> dict[str, Any]:
        result = links.build_links(_cells(out["fdr"]), site, nodes, _load_adr064())
        for link in result["links"]:
            link["diagnostics"] = _link_diagnostics(site, link)
        return _jsonable(result)

    out["links"] = stages.run("links", build)
    return out


# --------------------------------------------------------------------------- #
# The report
# --------------------------------------------------------------------------- #


def catalogue_block() -> dict[str, Any]:
    counts = review_counts()
    unreviewed = int(counts.get("unreviewed", 0))
    return {
        "version": CATALOGUE_VERSION,
        "reviewed_on": CATALOGUE_REVIEWED_ON,
        "review_counts": dict(counts),
        "bindable_entries": int(sum(counts.values())),
        "unreviewed": unreviewed,
        "unverified": unreviewed > 0,
    }


def _per_method_period(cells: Sequence[Cell], status: str) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for c in cells:
        if c.status == status:
            out.setdefault(c.method, {}).setdefault(c.period, 0)
            out[c.method][c.period] += 1
    return {m: dict(sorted(v.items())) for m, v in sorted(out.items())}


def cell_reading(cells: Sequence[Cell]) -> dict[str, Any]:
    """Tested and significant cells, pairs with any significant cell and pairs found by §5.1 (as amended)."""
    tested = [c for c in cells if c.status == nulls.TESTED]
    significant = [c for c in tested if c.significant]
    per_method = {
        m: {"tested_cells": sum(1 for c in tested if c.method == m),
            "significant_cells": sum(1 for c in significant if c.method == m)}
        for m in NULL_SITE_METHODS
    }
    found = sum(1 for d in links.pair_decisions(cells) if d["found"]) if tested else 0
    return {
        "tested_cells": len(tested),
        "significant_cells": len(significant),
        "pairs_with_significant_cell": len({links.pair_of(c) for c in significant}),
        "pairs_found": found,
        "per_method": per_method,
    }


def comparison_cells(cells: Sequence[Cell], strata: Sequence[str]) -> list[Cell]:
    """The cells of ``NULL_SITE_METHODS`` in ``strata``, with q and significant recomputed from their p_tail by
    ``nulls.apply_fdr`` over exactly these cells: BH per method and period over the comparison family
    (ADR-092 §5.6, §16.1). The flags the cells arrive with are not used."""
    chosen = set(strata)
    return nulls.apply_fdr([c for c in cells if c.method in NULL_SITE_METHODS and c.stratum in chosen])


def bh_family_text(strata: Sequence[str]) -> str:
    return (f"Both sides are read under Benjamini-Hochberg per method and period over the tested cells of "
            f"{', '.join(NULL_SITE_METHODS)} in the strata {', '.join(strata)}; the real-site figures of this "
            f"block are therefore not a sub-count of the main report, whose family is all strata of a period "
            f"(ADR-092 §16.1).")


def null_site_block(real_cells: Sequence[Cell], null_cells: Sequence[Cell], strata: Sequence[str]) -> dict[str, Any]:
    """The null site beside the real site's cells of the same methods and strata, both read under one BH family
    (``comparison_cells``; ADR-092 §5.6, §15, §16.1)."""
    return {
        "methods": list(NULL_SITE_METHODS),
        "strata": list(strata),
        "shift_rule": params.NULL_SITE_SHIFT_RULE,
        "bh_family": bh_family_text(strata),
        "real_site": cell_reading(comparison_cells(real_cells, strata)),
        "null_site": cell_reading(comparison_cells(null_cells, strata)),
        "note": "a reading of this pipeline on this file, not a pass mark (ADR-092 §5.6)",
    }


def headline_block(result: Mapping[str, Any], cells: Sequence[Cell], null_block: Mapping[str, Any]) -> dict[str, Any]:
    counts = result["counts"]
    per_basis = {b: sum(1 for s in result["suggestive"] if b in s["basis"]) for b in links.BASES}
    return {
        "links_found": len(result["links"]),
        "links_per_grade": dict(counts["by_grade"]),
        "links_per_label_and_grade": {k: dict(v) for k, v in counts["by_label_and_grade"].items()},
        "suggestive": counts["suggestive"],
        "suggestive_per_basis": per_basis,
        "missed": len(result["missed"]),
        "pairs_tested": counts["pairs_tested"],
        "tests_per_method_and_period": _per_method_period(cells, nulls.TESTED),
        "untestable_per_method_and_period": _per_method_period(cells, nulls.UNTESTABLE),
        "untestable_per_method_and_reason": counts["untestable_per_method_and_reason"],
        "null_site": {
            "real_site": {k: null_block["real_site"][k] for k in
                          ("significant_cells", "pairs_with_significant_cell", "pairs_found")},
            "null_site": {k: null_block["null_site"][k] for k in
                          ("significant_cells", "pairs_with_significant_cell", "pairs_found")},
            "methods": list(null_block["methods"]),
            "strata": list(null_block["strata"]),
        },
    }


def per_stratum_block(site: Site, result: Mapping[str, Any], cells: Sequence[Cell]) -> dict[str, Any]:
    """Per stratum: found links with a significant cell in it, tested and significant cells."""
    sig = result["counts"]["significant_per_stratum"]
    out = {}
    for sid in prep.stratum_ids(site.periods):
        in_stratum = [c for c in cells if c.stratum == sid]
        out[sid] = {
            "found_links_significant": int(sig.get(sid, 0)),
            "tested_cells": sum(1 for c in in_stratum if c.status == nulls.TESTED),
            "significant_cells": sum(1 for c in in_stratum if c.significant),
            "untestable_reason": site.untestable.get(sid),
        }
    return out


def prep_counts_block(site: Site) -> dict[str, Any]:
    s = site.summary
    return _jsonable({
        "rows": s.get("rows"),
        "rows_without_timestamp": s.get("rows_without_timestamp"),
        "duplicates": s.get("duplicates"),
        "grid_samples": s.get("grid_samples"),
        "missing": s.get("missing"),
        "light_source_unit": s.get("light_source_unit"),
        "cleaning": s.get("cleaning"),
        "strata": s.get("strata"),
        "blocks": s.get("blocks"),
        "unit_table": s.get("unit_table"),
    })


def prep_file(site: Site) -> dict[str, Any]:
    """``relation_discovery_prep.json``: the prep summary and the unit table (counts, shares, keys, units)."""
    summary = {k: v for k, v in site.summary.items() if k != "unit_table"}
    return _jsonable({"summary": summary, "unit_table": site.summary.get("unit_table", [])})


def limits(site: Site, cells: Sequence[Cell]) -> list[dict[str, str]]:
    out = [{"id": i, "text": t} for i, t in LIMITS_ALWAYS]
    if site.light_key is None or site.untestable:
        out.append({"id": "light_strata_untestable",
                    "text": "Some day/night strata are untestable: " + ", ".join(sorted(set(site.untestable.values())))
                    if site.untestable else "No light channel: the day and night strata are untestable."})
    ev = [c for c in cells if c.method == events.METHOD]
    if ev and sum(1 for c in ev if c.status == nulls.UNTESTABLE) * 2 > len(ev):
        out.append({"id": "event_response_mostly_untestable",
                    "text": "Most event_response cells are untestable (ADR-092 §14): it reads only steps made at "
                            "unusual times."})
    collisions = null_site_shift_collisions(site)
    if collisions:
        parts = [f"period {p}: " + ", ".join(f"{a} and {b}" for a, b in pairs) for p, pairs in collisions.items()]
        out.append({"id": "null_site_shift_collision",
                    "text": "On the null site two channels' shifts are equal modulo the period's length in days, so "
                            "these pairs keep their coupling there: " + "; ".join(parts) + " (ADR-092 §5.6, §16.6)."})
    return out


def null_site_shift_collisions(site: Site) -> dict[str, list[tuple[str, str]]]:
    """Per period, the channel pairs whose null-site shifts (``params.null_site_shift_days(i)``, i the index in
    sorted key order as ``nulls.null_site`` uses it) are equal modulo the ``block_days`` of the period's
    ``(period, 'all')`` block. Periods without a collision are left out."""
    keys = sorted(site.levels.columns)
    out: dict[str, list[tuple[str, str]]] = {}
    for period in site.periods:
        block = site.blocks.get((period, "all"))
        if block is None or block.block_days <= 0:
            continue
        residue = {k: params.null_site_shift_days(i) % block.block_days for i, k in enumerate(keys)}
        pairs = [(a, b) for i, a in enumerate(keys) for b in keys[i + 1:] if residue[a] == residue[b]]
        if pairs:
            out[period] = pairs
    return out


def build_report(*, meta: Mapping[str, Any], site: Site, cells: Sequence[Cell], null_cells: Sequence[Cell],
                 result: Mapping[str, Any]) -> dict[str, Any]:
    nb = null_site_block(cells, null_cells, primary_strata(site))
    report = {
        "meta": dict(meta),
        "catalogue": catalogue_block(),
        "headline": headline_block(result, cells, nb),
        "links": result["links"],
        "suggestive": result["suggestive"],
        "missed": result["missed"],
        "per_stratum": per_stratum_block(site, result, cells),
        "null_site": nb,
        "prep_counts": prep_counts_block(site),
        "limits": limits(site, cells),
    }
    if tuple(report) != REPORT_KEYS:
        raise RuntimeError(f"report keys {tuple(report)} differ from REPORT_KEYS")
    return _jsonable(report)


def build_meta(*, git: Mapping[str, Any], started: str, durations: Mapping[str, float], resumed: Sequence[str],
               jobs: int, tenant: Mapping[str, Any], site: Site, keys: Mapping[str, str]) -> dict[str, Any]:
    roles = {c.key: c.role for c in site.channels}
    return {
        **dict(git),
        "run_started_utc": started,
        "durations_seconds": dict(durations),
        "resumed_stages": list(resumed),
        "jobs": int(jobs),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "pandas": pd.__version__,
        "tenant": dict(tenant),
        "params": params.as_json(),
        "stage_input_keys": dict(keys),
        "light": {"key": site.light_key, "role": roles.get(site.light_key) if site.light_key else None},
        "adr064_report": str(ADR064_REPORT.relative_to(REPO_ROOT)) if ADR064_REPORT.is_file() else None,
    }


def render_outputs(report: Mapping[str, Any], tests: Mapping[str, Any], prep_doc: Mapping[str, Any]) -> dict[str, str]:
    """The four files' texts; ``RuntimeError`` before anything is written when one holds a forbidden key."""
    docs = {"prep": prep_doc, "tests": tests, "report": report}
    for name, doc in docs.items():
        found = forbidden_keys(doc)
        if found:
            raise RuntimeError(f"{OUT_FILES[name]} would hold a level or a series: {found[:5]}")
    texts = {name: _dumps(doc, indent=1) + "\n" for name, doc in docs.items()}
    texts["markdown"] = report_markdown.render_markdown(report)
    return texts


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #


def _blocked(lines: Sequence[str]) -> StopRun:
    return StopRun(EXIT_BLOCKED, [f"blocked: {line}" for line in lines])


def _prep_blocked(exc: prep.Blocked) -> StopRun:
    return _blocked([line for line in str(exc).splitlines() if line.strip()] or ["prep"])


def _resolve_source(site: Optional[Site], source: Optional[Path]) -> tuple[Optional[Path], dict[str, Any]]:
    """The data file (None with a prebuilt site) and the tenant meta; ``StopRun`` on a block rule."""
    if site is not None:
        return None, {"sha256": site_fingerprint(site), "data_lines": site.summary.get("rows"), "source": "site"}
    check = source is None
    if source is None:
        value = os.environ.get(TENANT_ENV, "").strip()
        if not value or not Path(value).is_file():
            raise _blocked([f"{TENANT_ENV} is unset or names no file"])
        source = Path(value)
    source = Path(source)
    if not source.is_file():
        raise _blocked(["the source file does not exist"])
    sha = file_sha256(source)
    if check:
        if not BEFORE_PATH.is_file():
            raise _blocked([f"{BEFORE_PATH.relative_to(REPO_ROOT)} does not exist"])
        before = json.loads(BEFORE_PATH.read_text(encoding="utf-8"))["meta"]["tenant"]["sha256"]
        if sha != before:
            raise _blocked([f"the tenant file's sha256 {sha} differs from {BEFORE_PATH.name}'s {before}"])
    return source, {"sha256": sha, "data_lines": _data_lines(source), "source": "file"}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="run_discovery", description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflight", action="store_true", help="print frame, units, plan and estimate; write nothing")
    mode.add_argument("--out-dir", type=Path, help="directory of the four result files")
    parser.add_argument("--jobs", type=int, default=1, help="processes per stage (default 1)")
    parser.add_argument("--work-dir", type=Path, default=None,
                        help="stage files (resume); default a new directory under the system temp dir")
    return parser


def _main(args: argparse.Namespace, site: Optional[Site], source: Optional[Path]) -> int:
    if args.jobs < 1:
        raise _blocked([f"--jobs must be at least 1, got {args.jobs}"])
    if not args.preflight and args.work_dir is not None and inside_repository(args.work_dir):
        raise _blocked([f"--work-dir {args.work_dir} lies inside the repository; stage files hold the cleaned "
                        "series and must stay outside it"])
    path, tenant = _resolve_source(site, source)

    if args.preflight:
        try:
            built = site if site is not None else build_from_file(path)[0]
        except prep.Blocked as exc:
            raise _prep_blocked(exc) from None
        the_plan = plan(built)
        est = estimate(built, the_plan, args.jobs)
        for line in preflight_lines(built, the_plan, est):
            print(line)
        if est["hours"] > params.PREFLIGHT_MAX_HOURS:
            raise StopRun(EXIT_STOP, [_stop_line(est)])
        return 0

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    git = git_meta()
    temporary = args.work_dir is None
    if temporary:
        made = tempfile.mkdtemp(prefix="relation_discovery_")
        work_dir = Path(made)
        print(f"work-dir: {made} (temporary)", flush=True)
    else:
        work_dir = Path(args.work_dir).expanduser().absolute()
        print(f"work-dir: {work_dir} (given)", flush=True)
    try:
        code = _run(args, site, path, tenant, git, started, work_dir, temporary)
    except StopRun:
        if temporary:
            _remove_work_dir(work_dir)
        raise
    if temporary:
        _remove_work_dir(work_dir)
    return code


def _remove_work_dir(work_dir: Path) -> None:
    """Remove a temporary work directory with everything in it, and say so (ADR-092 §16.4)."""
    shutil.rmtree(work_dir, ignore_errors=False)
    print(f"work-dir: removed {work_dir}", flush=True)


def _run(args: argparse.Namespace, site: Optional[Site], path: Optional[Path], tenant: Mapping[str, Any],
         git: Mapping[str, Any], started: str, work_dir: Path, temporary: bool) -> int:
    """The run in its work directory; ``StopRun`` on a block or stop rule."""
    if temporary and inside_repository(work_dir):
        raise _blocked([f"the system temp dir {work_dir.parent} lies inside the repository"])
    stages = Stages(work_dir, tenant["sha256"], git["commit"], git["tracked_changes_at_run"])
    existing = stages.existing()
    if git["tracked_changes_at_run"] is not False and existing:
        state = "unknown (git did not answer)" if git["tracked_changes_at_run"] is None else "present"
        raise _blocked([f"tracked changes {state} and the work directory {work_dir} already holds stage files "
                        f"({', '.join(existing)}): no resume on a tree not known to be clean; commit or revert, "
                        "or give a new work directory (ADR-092 §16.4)"])

    # prep: read or computed; written only after the estimate passed (a stopped run leaves nothing).
    t0 = time.perf_counter()
    site_data = stages.read("prep")
    computed = site_data is None
    if computed:
        try:
            built, nodes = (site, nodes_of_channels(site.channels)) if site is not None else build_from_file(path)
        except prep.Blocked as exc:
            raise _prep_blocked(exc) from None
        site_data = json.loads(_dumps(site_to_json(built, nodes)))
    real_site, _ = site_from_json(site_data)
    the_plan = plan(real_site)
    est = estimate(real_site, the_plan, args.jobs)
    print(preflight_lines(real_site, the_plan, est)[-1])
    if est["hours"] > params.PREFLIGHT_MAX_HOURS:
        raise StopRun(EXIT_STOP, [_stop_line(est)])
    if computed:
        site_data = stages.write("prep", site_data)
    else:
        stages.resumed.append("prep")
    stages.durations["prep"] = round(time.perf_counter() - t0, 3)
    print(f"stage: prep {'computed' if computed else 'read'} in {stages.durations['prep']:.1f} s", flush=True)

    data = run_stages(stages, site_data, args.jobs)
    cells = _cells(data["fdr"])
    null_cells = _cells(data["null_site"])
    meta = build_meta(git=git, started=started, durations=stages.durations, resumed=stages.resumed,
                      jobs=args.jobs, tenant=tenant, site=real_site, keys=stages.keys)
    report = build_report(meta=meta, site=real_site, cells=cells, null_cells=null_cells, result=data["links"])
    tests_doc = {
        "meta": {"commit": git["commit"], "tenant_sha256": tenant["sha256"], "params": params.as_json()},
        "cells": data["fdr"],
        "null_site_cells": data["null_site"],
    }
    texts = render_outputs(report, tests_doc, prep_file(real_site))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (out_dir / OUT_FILES[name]).write_text(text, encoding="utf-8")
    print(f"wrote {', '.join(OUT_FILES[n] for n in texts)} to {out_dir}")
    print(report_markdown.catalogue_line(report))
    return 0


def main(argv: Optional[Sequence[str]] = None, *, site: Optional[Site] = None,
         source: Optional[Path] = None) -> int:
    args = _parser().parse_args(None if argv is None else list(argv))
    try:
        return _main(args, site, source)
    except StopRun as stop:
        for line in stop.lines:
            print(line, file=sys.stderr)
        return stop.code


if __name__ == "__main__":
    sys.exit(main())
