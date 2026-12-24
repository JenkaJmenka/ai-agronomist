"""Counts of the lost and the kept answers of one KB retest run, never a text (ADR-110 section 6; task KB2-3).

    python -m tests.research.kb_retest.diagnose --verdicts FILE --raw FILE [--out-json FILE]

Reads the verdict file of ``run.py`` and the raw file of the same run (the last raw line per (episode_id, arm,
run) counts). Per arm and per run, every record with status ``unknown`` falls into exactly one class, tested in
this order: ``at_cap`` (``output_tokens`` >= ``run.MAX_OUTPUT_TOKENS``); ``unknown_evidence_ref``
(``unknown_reason`` is ``UNKNOWN_EVIDENCE_REF`` of ``ai_review.py``); ``no_answer_object`` (the raw text is missing
or does not parse as a JSON object); else the first error of ``AiReviewVerdict.model_validate`` on that object:
``reason_too_long`` (string_too_long on ``reason``), ``refs_count`` (too_short or too_long on ``evidence_refs``),
``bad_value`` (literal_error), ``extra_or_missing_key`` (extra_forbidden or missing); else ``other``. The limits
are those of ``AiReviewVerdict``; this module holds none.

Also per arm: the kept (``reviewed``) answers whose reason names a note (``score.NOTE_NAMED``); and for arm
``neutral_kb``, per note id N1..N9 that occurs, the ``cannot_tell`` answers whose reason names it. Report only.

Writes counts only, to stdout and, with ``--out-json``, to that file: ``source`` (the two input file names without
directories and their SHA-256), ``unknown_classes`` {arm: {run: {class: count}}}, ``notes_named`` {arm: count},
``cannot_tell_by_note`` {note_id: count} and ``note``. No reason, raw text, card value or id is ever written.
Refused (exit 2, one ``refused:`` line on stderr, nothing written): an unreadable or non-JSON line, a verdict
record without the RECORD_KEYS, an ``--out-json`` equal to an input path. Nothing under ``src/`` imports this
module.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.api.services.llm.ai_review import UNKNOWN_EVIDENCE_REF, AiReviewVerdict
from tests.research.ai_review_eval.run import RECORD_KEYS
from tests.research.kb_eval.score import Refused
from tests.research.kb_retest import run as runner
from tests.research.kb_retest.run import ARMS, NEUTRAL_KB
from tests.research.kb_retest.score import CT, NOTE_NAMED, UNKNOWN

CLASSES = (
    "at_cap",
    "unknown_evidence_ref",
    "no_answer_object",
    "reason_too_long",
    "refs_count",
    "bad_value",
    "extra_or_missing_key",
    "other",
)
AT_CAP, EVIDENCE_REF, NO_OBJECT, REASON_TOO_LONG, REFS_COUNT, BAD_VALUE, KEY_ERROR, OTHER = CLASSES
COUNTS_NOTE = "counts only; no reason or raw text is written"
REVIEWED = "reviewed"
# A note id inside a bracket group of a reason: [N1], [N2, N3], [N4; N1].
BRACKET = re.compile(r"\[([^\[\]]*)\]")
NOTE_ID = re.compile(r"(?<![A-Za-z0-9])N([1-9])(?![0-9])")
EXIT_OK = 0
EXIT_REFUSED = 2


# ---------------------------------------------------------------------------- inputs


def _lines(path: Path, flag: str) -> list[tuple[int, dict[str, Any]]]:
    """``(line number, object)`` per non-blank line; Refused on an unreadable file or a line that is not an object."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused(f"{flag} {Path(path).name} is not readable") from None
    out: list[tuple[int, dict[str, Any]]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            doc = json.loads(line)
        except json.JSONDecodeError:
            raise Refused(f"{flag} {Path(path).name} line {lineno} is not JSON") from None
        if not isinstance(doc, dict):
            raise Refused(f"{flag} {Path(path).name} line {lineno} is not a JSON object")
        out.append((lineno, doc))
    return out


def read_records(path: Path) -> list[dict[str, Any]]:
    """The verdict records; Refused when a record lacks a key of RECORD_KEYS."""
    records = []
    for lineno, rec in _lines(path, "--verdicts"):
        missing = [k for k in RECORD_KEYS if k not in rec]
        if missing:
            raise Refused(f"--verdicts {Path(path).name} line {lineno} lacks the keys {missing}")
        records.append(rec)
    return records


def read_raw(path: Path) -> dict[tuple[str, str, Any], dict[str, Any]]:
    """The last raw line per (episode_id, arm, run)."""
    return {(str(doc.get("episode_id")), str(doc.get("arm")), doc.get("run")): doc for _n, doc in _lines(path, "--raw")}


# ---------------------------------------------------------------------------- classes


def _schema_class(obj: dict[str, Any]) -> str:
    """The class of the first ``AiReviewVerdict.model_validate`` error on ``obj``; OTHER when it validates."""
    try:
        AiReviewVerdict.model_validate(obj)
    except ValidationError as exc:
        errors = exc.errors()
        if not errors:
            return OTHER
        first = errors[0]
        kind, loc = first.get("type"), tuple(first.get("loc") or ())
        field = loc[0] if loc else None
        if kind == "string_too_long" and field == "reason":
            return REASON_TOO_LONG
        if kind in ("too_short", "too_long") and field == "evidence_refs":
            return REFS_COUNT
        if kind == "literal_error":
            return BAD_VALUE
        if kind in ("extra_forbidden", "missing"):
            return KEY_ERROR
    return OTHER


def unknown_class(rec: Mapping[str, Any], raw: Mapping[str, Any] | None) -> str:
    """The one class of an ``unknown`` record, tested in the order of ADR-110 section 6."""
    tokens = rec.get("output_tokens")
    if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens >= runner.MAX_OUTPUT_TOKENS:
        return AT_CAP
    if rec.get("unknown_reason") == UNKNOWN_EVIDENCE_REF:
        return EVIDENCE_REF
    text = raw.get("raw_text") if raw is not None else None
    if not isinstance(text, str):
        return NO_OBJECT
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        return NO_OBJECT
    if not isinstance(obj, dict):
        return NO_OBJECT
    return _schema_class(obj)


def notes_in(reason: str) -> set[str]:
    """The note ids N1..N9 that ``reason`` names inside square brackets."""
    return {f"N{m}" for group in BRACKET.findall(reason) for m in NOTE_ID.findall(group)}


def _arm_order(arms: set[str]) -> list[str]:
    return [a for a in ARMS if a in arms] + sorted(a for a in arms if a not in ARMS)


def diagnose(records: Sequence[Mapping[str, Any]], raw: Mapping[tuple[str, str, Any], Mapping[str, Any]]) -> dict[str, Any]:
    """The counts of ADR-110 section 6, without ``source``."""
    arms = _arm_order({str(r["arm"]) for r in records})
    classes: dict[str, dict[str, dict[str, int]]] = {}
    for arm in arms:
        runs = sorted({r["run"] for r in records if str(r["arm"]) == arm}, key=str)
        classes[arm] = {str(run): dict.fromkeys(CLASSES, 0) for run in runs}
    named = dict.fromkeys(arms, 0)
    by_note: dict[str, int] = {}
    for rec in records:
        arm, run = str(rec["arm"]), rec["run"]
        line = raw.get((str(rec["episode_id"]), arm, run))
        if rec["status"] == UNKNOWN:
            classes[arm][str(run)][unknown_class(rec, line)] += 1
            continue
        if rec["status"] != REVIEWED:
            continue
        reason = line.get("reason") if line is not None else None
        if not isinstance(reason, str):
            continue
        if NOTE_NAMED.search(reason):
            named[arm] += 1
        if arm == NEUTRAL_KB and rec["verdict"] == CT:
            for note in notes_in(reason):
                by_note[note] = by_note.get(note, 0) + 1
    return {
        "unknown_classes": classes,
        "notes_named": named,
        "cannot_tell_by_note": {k: by_note[k] for k in sorted(by_note)},
        "note": COUNTS_NOTE,
    }


# ---------------------------------------------------------------------------- CLI


def _source(path: Path) -> dict[str, str]:
    try:
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        raise Refused(f"{Path(path).name} is not readable") from None
    return {"name": Path(path).name, "sha256": digest}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="python -m tests.research.kb_retest.diagnose", description=__doc__.split("\n\n")[0]
    )
    p.add_argument("--verdicts", required=True, type=Path, help="the verdict file of run.py")
    p.add_argument("--raw", required=True, type=Path, help="the raw file of the same run (outside the repository)")
    p.add_argument("--out-json", type=Path, default=None, help="also write the counts to this file")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.out_json is not None and args.out_json.resolve() in {args.verdicts.resolve(), args.raw.resolve()}:
            raise Refused("--out-json is one of the input files")
        records = read_records(args.verdicts)
        raw = read_raw(args.raw)
        report = {"source": {"verdicts": _source(args.verdicts), "raw": _source(args.raw)}, **diagnose(records, raw)}
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    text = json.dumps(report, indent=1) + "\n"
    sys.stdout.write(text)
    if args.out_json is not None:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(text, encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
