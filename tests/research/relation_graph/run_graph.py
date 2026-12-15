"""Validate one greenhouse's hypothesis files on its own file and write the graph report (ADR-064 §7; RG-6).

    PASS1_TENANT_CSV=<file> scripts/agents/venv-python.sh -m tests.research.relation_graph.run_graph \\
        --hypotheses FILE [--hypotheses FILE ...] --out tests/research/results/relation_graph.json

Exit 3 with ``blocked: ...`` when the tenant file is missing, when its sha256 differs from
``meta.tenant.sha256`` of ``tests/research/results/real_data_check.json``, when a hypothesis file's
``csv_sha256`` differs from the tenant file's, or when the hypothesis files disagree on the nodes. A
``source`` path a test passes skips the first two checks (as ``run_real_data_recheck.py`` does), never the
third. A missing ``real_data_check.json`` is blocked too. The JSON is written to ``--out`` and the Markdown
of ``graph_markdown`` beside it; both are rendered before either is written, so a failure leaves neither. The
runner raises when the report would hold a level or a series (``graph.forbidden_keys``). The tenant file's
path is never written. When ``git`` fails, ``commit``, ``commit_date`` and ``tracked_changes_at_run`` are
written as null, never as a clean tree.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.models.site_detection.contracts import ChannelBinding
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import graph, graph_markdown
from tests.research.relation_graph import hypotheses as hyp

TENANT_ENV = "PASS1_TENANT_CSV"
EXIT_BLOCKED = 3
REPO_ROOT = graph.REPO_ROOT
BEFORE_PATH = REPO_ROOT / "tests" / "research" / "results" / "real_data_check.json"
GIT = "git"


def _git(*args: str) -> str | None:
    """``git``'s stripped stdout, or None when git is missing or exits non-zero (review N2)."""
    try:
        done = subprocess.run([GIT, *args], cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def git_meta() -> dict[str, Any]:
    """Commit, commit date and tracked changes; each None when git could not answer."""
    status = _git("status", "--porcelain", "--untracked-files=no")
    return {
        "commit": _git("rev-parse", "HEAD"),
        "commit_date": _git("show", "-s", "--format=%cI", "HEAD"),
        "tracked_changes_at_run": None if status is None else bool(status),
    }


def _blocked(reason: str) -> int:
    print(f"blocked: {reason}", file=sys.stderr)
    return EXIT_BLOCKED


def _nodes(doc: hyp.HypothesisFile) -> list[ChannelBinding]:
    return sorted(
        (ChannelBinding(channel_key=n.channel_key, role=n.role, quantity=n.quantity, unit=n.unit,
                        location=n.location, status=n.status) for n in doc.nodes),
        key=lambda b: b.channel_key,
    )


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_graph", description=__doc__.split("\n\n")[0])
    parser.add_argument("--hypotheses", action="append", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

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
        if not BEFORE_PATH.is_file():
            return _blocked(f"{graph.repo_path(BEFORE_PATH)} does not exist")
        before = json.loads(BEFORE_PATH.read_text(encoding="utf-8"))
        before_sha = before["meta"]["tenant"]["sha256"]
        if sha != before_sha:
            return _blocked(f"the tenant file's sha256 {sha} differs from REAL-1's {before_sha}")

    docs = []
    for path in args.hypotheses:
        if not path.is_file():
            return _blocked(f"hypothesis file {path} does not exist")
        doc = hyp.from_file(path)
        if doc.meta.csv_sha256 != sha:
            return _blocked(
                f"hypothesis file {path} was made from a CSV with sha256 {doc.meta.csv_sha256}, not this file's {sha}"
            )
        docs.append(doc)
    nodes = _nodes(docs[0])
    for path, doc in zip(args.hypotheses[1:], docs[1:]):
        if _nodes(doc) != nodes:
            return _blocked(f"hypothesis file {path} holds other nodes than {args.hypotheses[0]}")

    started = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with open(source, "rb") as fh:
        data_lines = max(0, sum(1 for _ in fh) - 1)
    meta: dict[str, Any] = {
        **git_meta(),
        "run_started_utc": started,
        "tenant": {"sha256": sha, "data_lines": data_lines},
    }
    levels = frame_mod.site_frame(source)
    report = graph.build_graph_report(levels, args.hypotheses, nodes, meta)

    found = graph.forbidden_keys(report)
    if found:
        raise RuntimeError(f"report would hold a level or a series: {found[:5]}")

    text = json.dumps(report, indent=1, ensure_ascii=False) + "\n"
    markdown = graph_markdown.render_markdown(report)  # before anything is written: no half-written pair
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding="utf-8")
    md = args.out.with_suffix(".md")
    md.write_text(markdown, encoding="utf-8")
    print(f"wrote {args.out} and {md}")
    print(graph_markdown.prior_line(report))
    print(graph_markdown.catalogue_line(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
