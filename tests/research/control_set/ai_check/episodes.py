"""The control-set run's episode list to the AI-check episode file (ADR-113 D2, section 4.1).

``python -m tests.research.control_set.ai_check.episodes --episodes-today FILE --score FILE --out FILE [--cases FILE]``

What the tool does, and nothing else:

1. read ``episodes_today.json`` of a control-set run (``{"real": [...], "generated": [...]}``),
   the ``control_set_score.json`` of the same run, ``cases.json`` and the ``types.json`` beside it;
2. keep only the list ``real`` and only the cases of kind ``real``; an episode belongs to a case
   when ``control_set.score.matches(case, episode, types)`` is true, the function the score uses;
3. refuse (exit 2, nothing written) when the score's ``cases_sha256`` is not the hash of the cases
   file, or when for a real case the number of matching list entries (counted before duplicates
   are merged) differs from that case's ``matched`` in the score;
4. write one entry per distinct episode with its cases, a PROPOSED expected verdict taken from the
   cases and the cases' label status, to ``--out``, which must lie outside the repository (exit 3).

The expected verdicts are proposals, not labels: ``label_status`` is only ever copied from the
cases file, and ``confirmed_by_eugene`` appears on an entry only when every one of its cases holds
it. The tool never writes ``cases.json`` or any file other than ``--out``.

stdout holds case ids and counts only: no timestamp and no episode id.

Import rule: the standard library and ``tests.research.control_set`` ``schema``, ``score`` and
``run`` only; none of them imports ``src`` at import time.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tests.research.control_set import run as cs_run
from tests.research.control_set import schema, score

EXIT_REFUSED = 2
EXIT_BLOCKED = 3

REAL = "real"
TRUE, FALSE, CONFLICT = "true", "false", "conflict"
CONFIRMED = "confirmed_by_eugene"
PROPOSED = "proposed"
SPLIT = "test"
NOTE = "Expected verdicts are proposals taken from the control-set cases, not labels and not ground truth."

# expected.episodes of a case -> the verdict a review of an episode inside it is expected to give.
VERDICT_OF_EXPECTED = {"0": FALSE, "1": TRUE, "1+": TRUE}

ENTRY_KEYS = (
    "episode_id", "channel", "channels", "onset", "end", "table", "sources", "mode", "ongoing",
    "cases", "expected_verdict", "label_status", "split", "repeat",
)


class Refused(Exception):
    """The inputs do not belong together (another case set, or another episode list than the score's)."""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _read_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _ts(value: Any) -> datetime:
    ts = datetime.fromisoformat(str(value))
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def expected_verdict(case: Mapping[str, Any]) -> str:
    """``expected.episodes`` '0' gives 'false'; '1' and '1+' give 'true'."""
    want = case["expected"]["episodes"]
    if want not in VERDICT_OF_EXPECTED:
        raise ValueError(f"case {case.get('id')!r}: expected.episodes {want!r} is not one of {sorted(VERDICT_OF_EXPECTED)}")
    return VERDICT_OF_EXPECTED[want]


def episode_id(episode: Mapping[str, Any]) -> str:
    """``<table>|<sources joined by +>|<channels joined by +>|<start>``."""
    return "|".join((
        str(episode["table"]),
        "+".join(str(s) for s in episode.get("sources", [])),
        "+".join(str(c) for c in episode.get("channels", [])),
        str(episode["start"]),
    ))


def _case_ref(case: Mapping[str, Any]) -> dict[str, str]:
    return {
        "case_id": case["id"],
        "expected_episodes": case["expected"]["episodes"],
        "expected_verdict": expected_verdict(case),
        "label_status": case["label_status"],
    }


# ---------------------------------------------------------------------------
# the episode file
# ---------------------------------------------------------------------------


def build(
    episodes_today: Mapping[str, Any],
    score_doc: Mapping[str, Any],
    cases_doc: Mapping[str, Any],
    types: Mapping[str, Any],
    *,
    cases_sha256: str,
    episodes_today_sha256: str,
) -> dict[str, Any]:
    """The episode file of ADR-113 section 4.1; ``Refused`` when the inputs do not belong together."""
    if score_doc.get("cases_sha256") != cases_sha256:
        raise Refused(
            f"the score's cases_sha256 {score_doc.get('cases_sha256')} differs from the cases file's {cases_sha256}"
        )
    if not isinstance(episodes_today, Mapping) or not isinstance(episodes_today.get(REAL), list):
        raise Refused("the episode list has no list 'real'")

    real_cases = sorted((c for c in cases_doc["cases"] if c["kind"] == REAL), key=lambda c: c["id"])
    listed = list(episodes_today[REAL])

    # Membership: control_set.score.matches only, on every list entry (before duplicates are merged).
    members: dict[str, list[int]] = {
        c["id"]: [i for i, e in enumerate(listed) if score.matches(c, e, types)] for c in real_cases
    }

    scored = {c.get("id"): c.get("matched") for c in score_doc.get("cases", [])}
    differ = [(cid, len(idx), scored.get(cid)) for cid, idx in members.items() if len(idx) != scored.get(cid)]
    if differ:
        detail = ", ".join(f"{cid} list {n} score {m}" for cid, n, m in differ)
        raise Refused(f"matching list entries differ from the score's matched: {detail}")

    # One entry per distinct episode id; its cases are the union over the merged list entries.
    entries: dict[str, dict[str, Any]] = {}
    case_ids_of: dict[str, set[str]] = {}
    seen_index: set[int] = set()
    merged = 0
    for case in real_cases:
        for i in members[case["id"]]:
            ep = listed[i]
            eid = episode_id(ep)
            case_ids_of.setdefault(eid, set()).add(case["id"])
            if i in seen_index:
                continue
            seen_index.add(i)
            entry = entries.get(eid)
            if entry is None:
                channels = list(ep.get("channels", []))
                entries[eid] = {
                    "episode_id": eid,
                    "channel": channels[0] if channels else None,
                    "channels": channels,
                    "onset": ep["start"],
                    "end": ep["end"],
                    "table": ep["table"],
                    "sources": list(ep.get("sources", [])),
                    "mode": ep.get("mode"),
                    "ongoing": bool(ep.get("ongoing", False)),
                }
                continue
            merged += 1
            if _ts(ep["end"]) > _ts(entry["end"]):
                entry["end"] = ep["end"]
            entry["ongoing"] = entry["ongoing"] or bool(ep.get("ongoing", False))

    by_id = {c["id"]: c for c in real_cases}
    out_entries: list[dict[str, Any]] = []
    for eid, base in entries.items():
        refs = [_case_ref(by_id[cid]) for cid in sorted(case_ids_of[eid])]
        verdicts = {r["expected_verdict"] for r in refs}
        statuses = {r["label_status"] for r in refs}
        out_entries.append({
            **base,
            "cases": refs,
            "expected_verdict": verdicts.pop() if len(verdicts) == 1 else CONFLICT,
            "label_status": CONFIRMED if statuses == {CONFIRMED} else PROPOSED,
            "split": SPLIT,
            "repeat": False,
        })
    out_entries.sort(key=lambda e: (_ts(e["onset"]), e["episode_id"]))

    per_case = {cid: 0 for cid in by_id}
    for e in out_entries:
        for r in e["cases"]:
            per_case[r["case_id"]] += 1

    meta_score = score_doc.get("meta") or {}
    return {
        "source": {
            "tenant_sha256": (meta_score.get("tenant") or {}).get("sha256"),
            "control_set_commit": meta_score.get("commit"),
            "set_version": score_doc.get("set_version"),
            "cases_sha256": cases_sha256,
            "episodes_today_sha256": episodes_today_sha256,
        },
        "note": NOTE,
        "episodes": out_entries,
        "cases": [{**_case_ref(c), "episodes": per_case[c["id"]]} for c in real_cases],
        "meta": {
            "episodes": len(out_entries),
            "pairs": sum(per_case.values()),
            "in_several_cases": sum(1 for e in out_entries if len(e["cases"]) > 1),
            "conflict": sum(1 for e in out_entries if e["expected_verdict"] == CONFLICT),
            "merged_duplicates": merged,
        },
    }


def render_text(doc: Mapping[str, Any]) -> list[str]:
    """Case ids and counts only: no timestamp, no episode id."""
    lines = [
        f"{c['case_id']}: expected {c['expected_verdict']} ({c['label_status']}), episodes {c['episodes']}"
        for c in doc["cases"]
    ]
    m = doc["meta"]
    lines.append(
        f"episodes: {m['episodes']}, pairs {m['pairs']}, in several cases {m['in_several_cases']}, "
        f"conflict {m['conflict']}, merged duplicates {m['merged_duplicates']}"
    )
    return lines


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.research.control_set.ai_check.episodes",
                                     description=__doc__.split("\n")[0])
    parser.add_argument("--episodes-today", required=True, type=Path,
                        help="episodes_today.json of the control-set run")
    parser.add_argument("--score", required=True, type=Path, help="control_set_score.json of the same run")
    parser.add_argument("--out", required=True, type=Path, help="the episode file to write, outside the repository")
    parser.add_argument("--cases", type=Path, default=None,
                        help="cases.json (default: the committed set); types.json is the file beside it")
    args = parser.parse_args(argv)

    try:
        out = cs_run.refuse_inside_repository(args.out, "the AI-check episode file")
    except ValueError as exc:
        print(f"blocked: {exc}")
        return EXIT_BLOCKED

    cases_path = args.cases if args.cases is not None else schema.CASES_PATH
    types_path = Path(cases_path).with_name("types.json")
    types = schema.load_types(types_path)
    cases_doc = schema.load_cases(cases_path, types_path)
    try:
        doc = build(
            _read_json(args.episodes_today),
            _read_json(args.score),
            cases_doc,
            types,
            cases_sha256=schema.file_sha256(cases_path),
            episodes_today_sha256=schema.file_sha256(args.episodes_today),
        )
    except Refused as exc:
        print(f"refused: {exc}")
        return EXIT_REFUSED

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    for line in render_text(doc):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
