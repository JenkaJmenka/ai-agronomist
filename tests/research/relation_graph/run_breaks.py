"""Broken links on clean weeks, on injected faults and on the stuck_tolerant humidity episodes (ADR-064 §6, §7, §17; RG-7).

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation_graph.run_breaks \\
        --hypotheses FILE [--episodes RECHECK_JSON] [--only-family FAMILY:VARIANT] \\
        --out tests/research/results/relation_graph_breaks.json
    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation_graph.run_breaks --preflight

Order: the tenant checks of ``run_graph`` (the file exists; its sha256 equals ``meta.tenant.sha256`` of
``tests/research/results/real_data_check.json``; a ``source`` path a test passes skips these two); then the FRAME
CHECK on the channel-key frame, BEFORE any model is built: one line ``frame: ...``, and exit 3 with ``blocked: ...``
when a timestamp is off the regular grid or one dense window array is above ``breaks.MAX_DENSE_WINDOW_ARRAY_MB``.
``--preflight`` stops here, builds no model and writes no file. Then exit 3 when the hypothesis file is for another
CSV or the recheck file's ``meta.tenant.sha256`` is not this file's. Then M3 and M5 on the clean frame, M4 with
RR-1's ``evaluate`` once per family variant (one printed line each), the JSON at ``--out`` and the Markdown of
``breaks_markdown`` beside it. The runner raises when the report would hold a level or a series
(``graph.forbidden_keys``). The tenant file's path is never written.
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

from src.config import SITE_DETECTOR_BUDGET_MEDIAN, SITE_DETECTOR_BUDGET_P90
from src.models.site_detection.contracts import ChannelBinding
from tests.research.f2_mapping.harness import REPO_ROOT
from tests.research.injection import corpus
from tests.research.injection.faults import FAMILIES
from tests.research.relation_graph import breaks, breaks_markdown, episode_table, graph
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import hypotheses as hyp
from tests.research.relation_graph.detector import GraphDetector

TENANT_ENV = "PASS1_TENANT_CSV"
EXIT_BLOCKED = 3
BEFORE_PATH = REPO_ROOT / "tests" / "research" / "results" / "real_data_check.json"


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False).stdout.strip()


def _blocked(reason: str) -> int:
    print(f"blocked: {reason}", file=sys.stderr)
    return EXIT_BLOCKED


def _nodes(doc: hyp.HypothesisFile) -> list[ChannelBinding]:
    return sorted(
        (ChannelBinding(channel_key=n.channel_key, role=n.role, quantity=n.quantity, unit=n.unit,
                        location=n.location, status=n.status) for n in doc.nodes),
        key=lambda b: b.channel_key,
    )


def parse_families(values: list[str] | None) -> list[Any] | None:
    """``FAMILY:VARIANT`` items as pairs; None (every family of ``FAMILIES``) when none is given."""
    if not values:
        return None
    out = []
    for v in values:
        family, sep, variant = v.partition(":")
        if not sep or family not in FAMILIES or variant not in FAMILIES[family]:
            raise ValueError(f"unknown family variant {v!r}; expected FAMILY:VARIANT of tests.research.injection.faults")
        out.append((family, variant))
    return out


def assemble(
    run: breaks.GraphRun,
    nodes: list[ChannelBinding],
    m3: dict[str, Any],
    m4: dict[str, Any],
    m5: dict[str, Any],
    meta: dict[str, Any],
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "report_kind": breaks.REPORT_KIND,
        "meta": meta,
        "nodes": breaks.node_rows(nodes),
        "catalogue": graph.catalogue_block(),
        "m3": m3,
        "m4": m4,
        "m5": m5,
    }
    report["lines"] = breaks.lines_of(report)
    return report


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_breaks", description=__doc__.split("\n\n")[0])
    parser.add_argument("--hypotheses", type=Path)
    parser.add_argument("--episodes", type=Path, default=episode_table.DEFAULT_RECHECK)
    parser.add_argument("--only-family", action="append", dest="only_family")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--preflight", action="store_true")
    args = parser.parse_args(argv)
    if not args.preflight and (args.hypotheses is None or args.out is None):
        parser.error("--hypotheses and --out are required unless --preflight")

    t0 = time.monotonic()
    check_tenant = source is None
    if source is None:
        value = os.environ.get(TENANT_ENV, "").strip()
        source = Path(value) if value else None
        if source is None or not source.is_file():
            return _blocked(f"{TENANT_ENV} is unset or names no file")
    source = Path(source)
    if not source.is_file():
        return _blocked("the source file does not exist")

    sha = hyp.file_sha256(source)
    if check_tenant:
        before = json.loads(BEFORE_PATH.read_text(encoding="utf-8"))
        before_sha = before["meta"]["tenant"]["sha256"]
        if sha != before_sha:
            return _blocked(f"the tenant file's sha256 {sha} differs from REAL-1's {before_sha}")

    # (8) the frame check, before any model is built (ADR-064 §17.4). The CSV is parsed once: the channel-key
    # frame is built from the same raw frame M4 evaluates (review N6).
    raw = corpus.read_raw_csv(source)
    levels = frame_mod.levels_from_raw(raw)
    try:
        check = breaks.frame_check(levels)
    except ValueError as exc:  # fewer than two samples: no interval to check (review N5)
        return _blocked(f"frame check: {exc}")
    print(breaks.frame_line(check))
    why = breaks.frame_blocked(check)
    if why is not None:
        return _blocked(why)
    if args.preflight:
        return 0

    if not args.hypotheses.is_file():
        return _blocked(f"hypothesis file {args.hypotheses} does not exist")
    doc = hyp.from_file(args.hypotheses)
    if doc.meta.csv_sha256 != sha:
        return _blocked(
            f"hypothesis file {args.hypotheses} was made from a CSV with sha256 {doc.meta.csv_sha256}, not this file's {sha}"
        )
    if not args.episodes.is_file():
        return _blocked(f"recheck file {args.episodes} does not exist")
    recheck = episode_table.load_recheck(args.episodes)
    mismatch = episode_table.tenant_mismatch(recheck, sha)
    if mismatch is not None:
        return _blocked(mismatch)
    nodes = _nodes(doc)
    bad = episode_table.unknown_verdicts(episode_table.humidity_episodes(recheck, nodes))
    if bad:  # review N1: an episode counted in no table row would bias the separation line silently
        return _blocked(f"recheck episode verdict(s) {', '.join(bad)} are none of {list(episode_table.VERDICTS)}")
    try:
        families = parse_families(args.only_family)
    except ValueError as exc:
        return _blocked(str(exc))

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    # The file's own line count (as run_graph writes it), a byte scan, not a second CSV parse.
    with open(source, "rb") as fh:
        data_lines = max(0, sum(1 for _ in fh) - 1)

    run = breaks.graph_model(levels, doc, nodes)
    score = breaks.score_frame(run)
    m3 = breaks.m3_block(run, score, nodes)
    m5 = episode_table.m5_block(recheck, nodes, score, args.episodes)
    detector = GraphDetector(run)
    m4 = breaks.m4_block(detector, raw, families, progress=print)

    light = run.light
    meta: dict[str, Any] = {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": bool(_git("status", "--porcelain", "--untracked-files=no")),
        "run_started_utc": started,
        "tenant": {"sha256": sha, "data_lines": data_lines},
        "hypothesis_file": {"path": graph.repo_path(args.hypotheses), "source": doc.meta.source,
                            "variant": doc.meta.variant, "csv_sha256": doc.meta.csv_sha256, "answer_read": 1},
        "families": "all" if families is None else [f"{f}:{v}" for f, v in families],
        "relation_graph_constants": graph.relation_constants(),
        "budget_constants": {"SITE_DETECTOR_BUDGET_MEDIAN": SITE_DETECTOR_BUDGET_MEDIAN,
                             "SITE_DETECTOR_BUDGET_P90": SITE_DETECTOR_BUDGET_P90},
        "weeks": {"calibration": list(frame_mod.week_list("calibration")), "test": list(frame_mod.week_list("test"))},
        "light_channel": (
            {"key": light.channel_key, "role": light.role, "quantity": light.quantity} if light is not None else None
        ),
        "frame": {**check, "duplicate_rows_dropped": int(levels.attrs.get("duplicate_rows_dropped", 0))},
        "duration_seconds": round(time.monotonic() - t0, 1),
    }
    report = assemble(run, nodes, m3, m4, m5, meta)

    found = graph.forbidden_keys(report)
    if found:
        raise RuntimeError(f"report would hold a level or a series: {found[:5]}")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    md = args.out.with_suffix(".md")
    md.write_text(breaks_markdown.render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out} and {md}")
    for name in breaks.LINE_NAMES:
        print(breaks_markdown.line_text(report, name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
