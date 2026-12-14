"""stuck_tolerant noise per channel and true episodes kept (ADR-061 section 6, task SN-5).

``scripts/agents/venv-python.sh -m tests.research.product.run_stuck_noise_check --current <recheck json> --out <json>``

Optional ``--before`` (default ``tests/research/results/real_data_check.json``,
REAL-1's run) and a repeatable ``--reference NAME=PATH``. The references are
``ctx7`` (CTX-7's recheck) and ``heating_rest`` (the result of pull request
296), followed by the given ones in the order given; a repeated or reserved
name, or an argument without ``=``, exits 2. Stops with exit 3 and one line on
stderr, nothing written, when the tenant sha256 of the files differ or one is
missing. Writes the JSON and the Markdown beside it (same stem, ``.md``).
Needs no tenant file and runs no detector.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tests.research.product import stuck_noise_check as snc
from tests.research.product.run_recheck_followup import (
    repo_relative,
    tenant_sha,
    tenants_differ,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
RESULTS = REPO_ROOT / "tests" / "research" / "results"
DEFAULT_BEFORE = RESULTS / "real_data_check.json"
DEFAULT_REFERENCES: tuple[tuple[str, Path], ...] = (
    ("ctx7", RESULTS / "real_data_recheck_ctx7.json"),
    ("heating_rest", RESULTS / "real_data_recheck_heating_rest.json"),
)
EXIT_BLOCKED = 3


def _reference(text: str) -> tuple[str, Path]:
    name, sep, path = text.partition("=")
    if not sep or not name or not path:
        raise argparse.ArgumentTypeError(f"expected NAME=PATH, got {text!r}")
    return name, Path(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--before", type=Path, default=DEFAULT_BEFORE)
    parser.add_argument("--reference", action="append", type=_reference, default=[], metavar="NAME=PATH")
    args = parser.parse_args(argv)

    references = [*DEFAULT_REFERENCES, *args.reference]
    names = [n for n, _ in references]
    repeated = sorted({n for n in names if names.count(n) > 1})
    if repeated:
        parser.error(f"reference name given more than once: {repeated}")
    reserved = sorted(set(names) & snc.RESERVED_NAMES)
    if reserved:
        parser.error(f"reserved reference name: {reserved}")

    files = {snc.BEFORE: args.before, **dict(references), snc.CURRENT: args.current}
    reports = {side: json.loads(Path(p).read_text(encoding="utf-8")) for side, p in files.items()}
    shas = {side: tenant_sha(r) for side, r in reports.items()}
    if tenants_differ(shas):
        print(f"blocked: the tenant sha256 of the reports differ or one is missing: {shas}", file=sys.stderr)
        return EXIT_BLOCKED

    report = snc.build_report(
        reports[snc.BEFORE], {n: reports[n] for n in names}, reports[snc.CURRENT],
        {side: repo_relative(p) for side, p in files.items()},
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(snc.render_report(report), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
