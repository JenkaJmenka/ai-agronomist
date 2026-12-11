"""Pipe episodes and true coverage after the heating-rest rule (ADR-055 4.6, task HR-2).

``scripts/agents/venv-python.sh -m tests.research.product.run_heating_rest_check --current <recheck json> --out <json>``

Optional ``--previous`` (default ``tests/research/results/real_data_recheck_ctx7.json``,
CTX-7's run) and ``--before`` (default ``tests/research/results/real_data_check.json``,
REAL-1's run). Loads the three files, stops with exit 3 and one line on stderr
when their tenant sha256 differ or one is missing, writes the JSON and the Markdown beside it
(same stem, ``.md``). Needs no tenant file and runs no detector.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tests.research.product import heating_rest_check as hrc
from tests.research.product.run_recheck_followup import repo_relative, tenant_sha, tenants_differ

REPO_ROOT = Path(__file__).resolve().parents[3]
RESULTS = REPO_ROOT / "tests" / "research" / "results"
DEFAULT_PREVIOUS = RESULTS / "real_data_recheck_ctx7.json"
DEFAULT_BEFORE = RESULTS / "real_data_check.json"
EXIT_BLOCKED = 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--previous", type=Path, default=DEFAULT_PREVIOUS)
    parser.add_argument("--before", type=Path, default=DEFAULT_BEFORE)
    args = parser.parse_args(argv)

    files = {"before": args.before, "previous": args.previous, "current": args.current}
    reports = {side: json.loads(Path(p).read_text(encoding="utf-8")) for side, p in files.items()}
    shas = {side: tenant_sha(r) for side, r in reports.items()}
    if tenants_differ(shas):
        print(f"blocked: the tenant sha256 of the three reports differ: {shas}", file=sys.stderr)
        return EXIT_BLOCKED

    report = hrc.build_report(
        reports["before"], reports["previous"], reports["current"],
        {side: repo_relative(p) for side, p in files.items()},
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(hrc.render_report(report), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
