"""The read of the injected-fault check of the season rest levels (ADR-090 section 9.3 (d), (e)).

``scripts/agents/venv-python.sh -m tests.research.product.run_season_rest_fault_read --before <json> --after <json> --out <json>``

Reads the two arm files of ``run_season_rest_fault`` and, when present,
``tests/research/results/product_stuck.json`` for the figures shown beside (from
before ADR-061, not read). Writes the JSON (``indent=1``, sorted keys) and the
Markdown beside it (same stem, ``.md``) and prints ``wrote ...`` twice. Exit 0
whatever the word is, 2 on a malformed input, 3 on a missing input file. Needs
no tenant file, no database, runs no detector and reads no clock: a second run
writes the same bytes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tests.research.product import season_rest_fault as srf

REPO_ROOT = Path(__file__).resolve().parents[3]
PRODUCT_STUCK_JSON = REPO_ROOT / "tests" / "research" / "results" / "product_stuck.json"
EXIT_MALFORMED = 2
EXIT_MISSING = 3


def repo_relative(path: Path) -> str:
    """The path relative to the repository root when it lies inside it, else the path as given."""
    p = Path(path).resolve()
    try:
        return p.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def main(argv: list[str] | None = None, *, product_stuck_path: Path | None = PRODUCT_STUCK_JSON) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--before", required=True, type=Path)
    parser.add_argument("--after", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    for side, path in (("before", args.before), ("after", args.after)):
        if not path.is_file():
            print(f"missing: the {side} arm file {path} does not exist", file=sys.stderr)
            return EXIT_MISSING
    product_stuck = None
    if product_stuck_path is not None and Path(product_stuck_path).is_file():
        product_stuck = json.loads(Path(product_stuck_path).read_text(encoding="utf-8"))
    try:
        before = json.loads(args.before.read_text(encoding="utf-8"))
        after = json.loads(args.after.read_text(encoding="utf-8"))
        report = srf.read(before, after, product_stuck=product_stuck)
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"malformed: {exc}", file=sys.stderr)
        return EXIT_MALFORMED
    report["meta"]["inputs"] = {"before": repo_relative(args.before), "after": repo_relative(args.after),
                                "product_stuck": None if product_stuck is None
                                else repo_relative(Path(product_stuck_path))}

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    md = args.out.with_suffix(".md")
    md.write_text(srf.render_markdown(report), encoding="utf-8")
    print(f"wrote {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
