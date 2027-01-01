"""The read of ADR-090 section 6 over two committed recheck files (task HI-5).

``scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_read --current <recheck json> --out <json>``

Optional ``--reference`` (default ``tests/research/results/real_data_recheck_deficit_min_duration.json``,
SN-11's run) and ``--inventory`` (default ``tests/research/results/real_data_check.json``, REAL-1's run).
Writes the read's JSON and the Markdown beside it (same stem, ``.md``) and prints ``wrote ...`` twice.
Exit 3 with one ``blocked: ...`` line on stderr when the inventory has no or more than one channel with
quantity ``relative_humidity``. Needs no tenant file, no database, runs no detector and reads no clock.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tests.research.product import season_rest_read as sr

REPO_ROOT = Path(__file__).resolve().parents[3]
RESULTS = REPO_ROOT / "tests" / "research" / "results"
DEFAULT_REFERENCE = RESULTS / "real_data_recheck_deficit_min_duration.json"
DEFAULT_INVENTORY = RESULTS / "real_data_check.json"
EXIT_BLOCKED = 3


def repo_relative(path: Path) -> str:
    """The path relative to the repository root when it lies inside it, else the path as given."""
    p = Path(path).resolve()
    try:
        return p.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--reference", type=Path, default=DEFAULT_REFERENCE)
    parser.add_argument("--inventory", type=Path, default=DEFAULT_INVENTORY)
    args = parser.parse_args(argv)

    files = {"reference": args.reference, "current": args.current, "inventory": args.inventory}
    docs = {side: json.loads(Path(p).read_text(encoding="utf-8")) for side, p in files.items()}
    try:
        report = sr.build_read(docs["reference"], docs["current"], docs["inventory"],
                               {side: repo_relative(p) for side, p in files.items()})
    except sr.Blocked as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_BLOCKED

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(sr.render_markdown(report), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
