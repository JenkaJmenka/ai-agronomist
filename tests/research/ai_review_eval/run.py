"""Two-arm runner of the product's AI review on all labelled KB-13 episodes (ADR-094 4.1-4.3, ADR-096 4; AG3-4).

    python -m tests.research.ai_review_eval.run --episodes FILE --cards FILE --verdicts FILE \\
        --meta-out FILE --raw-out FILE [--arm ARM] [--dry-run] [--resume] [--price-input USD] \\
        [--price-output USD] [--ceiling-usd USD] [--go TEXT]

EXPLORATION, never a gate reading: no decision word is computed here.

Arms (ADR-096 section 4.1): ``with_repeats`` sends the card as ``cards.py`` built it
(``EvidencePack.model_validate(card)``); ``no_repeats`` sends the same pack with ``repeats`` set to None
(``model_copy(update={'repeats': None})``); its refs must be the ``with_repeats`` refs minus the repeats ref.

The plan, for each arm in ARMS order: run 1 of every test episode by onset, then run 2 of every test episode
with ``repeat`` true (by onset), then run 1 of every dev episode by onset. Refused (exit 2, nothing called): a
plan above MAX_CALLS, a dev episode with ``repeat`` true, a split other than dev or test, an episode without a
card or whose card has a missing or null ``repeats``. ``--arm`` limits a segment to that arm's calls; without it
both arms run in ARMS order. One meta, one verdict file and one raw file hold the whole run. Each call is the
product's request (``AI_REVIEW_SYSTEM_PROMPT``, ``AiReviewVerdict``, task ``ai_review``) through one
``LlmGateway``; the answer is read by ``validate_ai_review``. ``LlmSchemaError`` is ``unknown`` /
``ungrounded_output:schema`` and is never asked again: exactly one gateway request per planned call.

Estimate per call, from the pack actually sent (so per episode and arm): the system prompt and the card JSON
at CHARS_PER_TOKEN characters a token, the JSON schema of ``AiReviewVerdict`` likewise, plus
TOOL_OVERHEAD_TOKENS; that sum times INPUT_TOKEN_FACTOR_PERCENT / 100, rounded up (``kb_eval/run_ab.py``'s
constants). A call's bound is that at the input price plus MAX_OUTPUT_TOKENS at the output price, per million.

``--dry-run`` needs no key, no switch, no ids and no ``--go``, and builds no provider and no gateway. It prints
the plan per arm, one estimate per arm, the cost bound per arm and of the run, and ``dry run: PASS``.
BEFORE THE FIRST CALL (and in the dry run) each arm on its own is checked: the bound of all of that arm's
planned calls, from no spend, must be at or below the ceiling, else refused. The run's total bound and the
recorded spend are printed and refuse nothing by themselves. A live run needs ``AI_REVIEW_EVAL_LIVE=1``,
``ANTHROPIC_API_KEY``, ``KB_EVAL_TENANT_ID``, ``KB_EVAL_GREENHOUSE_ID`` and a non-empty ``--go``; every pack of
both arms passes the egress guard with the real ids before the first call. BEFORE EVERY CALL the cost of every
record of the verdict file (both arms, all segments, at the meta's price; a null token count is taken at its
bound) plus this call's bound must be at or below the ceiling, else the run stops. The ceiling is per run,
never per arm.

The ceiling (ADR-113 D6): CEILING_USD is the most any run may spend. ``--ceiling-usd X`` lowers it for one run:
X must be a finite number above 0 and at or below CEILING_USD, else the parser refuses (exit 2, no file read,
nothing called); default CEILING_USD. The effective ceiling is used by both checks above, printed, written to the
meta as ``ceiling_usd`` (an int when whole) and is one of IDENTITY_KEYS: a ``--resume`` with another ceiling is
refused, so the ceiling of a started run does not move (ADR-096 section 4.3).

The run stops itself (exit 3, a ``stopped:`` line, records and meta kept) at the ceiling, on
``LlmConfigError`` or ``LlmDisabled``, HTTP 401 or 403, an exception that is not an ``LlmError``, and after
MAX_CONSECUTIVE_FAILED failed calls in a row. A failed call writes no record; exit 1 when the end is reached
with failed calls (run again with ``--resume``).

``--verdicts``: one JSON line per answered call with exactly RECORD_KEYS; no reason text. ``--raw-out``
(outside the repository) keeps the raw answer and its reason. The meta is written before the first call
and when the calls end, also on a stop; ``calls.failed`` adds the failed calls of every segment.
``--resume`` continues only when the existing meta's IDENTITY_KEYS (the prices and the arms among them) equal
the current ones; without it, a non-empty ``--verdicts`` or ``--raw-out`` is refused. On ``--resume`` a last
line of ``--verdicts`` without a newline is torn: it is skipped with one warning, its call is made again, and
its bytes are cut once every refusal has passed. A price must be a finite number above 0. Every live run that
reached its calls ends with SPEND_NOTE on stderr. No message holds an exception's text, the key, an id
or the ``--go`` text. Nothing under ``src/`` imports this module.

Exit codes: 0 every call of the segment has a record (or a dry run); 1 failed calls remain; 2 refused, nothing
was called; 3 the run stopped itself.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import os
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.api.services.llm.ai_review import (
    AI_REVIEW_SYSTEM_PROMPT,
    PROMPT_VERSION,
    UNKNOWN_SCHEMA,
    AiReviewVerdict,
    validate_ai_review,
)
from src.api.services.llm.errors import (
    EgressViolation,
    LlmConfigError,
    LlmError,
    LlmSchemaError,
)
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack, LlmProvider, LlmRequest
from tests.research.kb_eval import run_ab
from tests.research.kb_eval import score as kb_score
from tests.research.kb_eval.gitinfo import run_state
from tests.research.kb_eval.run_ab import (
    AGENT_FILE,
    CHARS_PER_TOKEN,
    INPUT_TOKEN_FACTOR_PERCENT,
    TOOL_OVERHEAD_TOKENS,
    _ends_without_newline,
    _failure_kind,
    _fatal_cause,
    _non_empty,
    check_egress_all,
    read_model,
    read_records,
)
from tests.research.product.run_real_data_recheck import inside_repository

# ADR-094 section 4.1: the product's answer cap and a typed wait; the gateway's retries of a transient error.
MAX_OUTPUT_TOKENS = 1024
TIMEOUT_SECONDS = 120.0
MAX_RETRIES = 2
# ADR-094 section 4.3, ADR-096 D4: the hard ceiling in USD for the whole run (both arms), not a flag.
CEILING_USD = 20
# USD per million tokens (ADR-072 section 9 price row), overridable by --price-input / --price-output.
DEFAULT_PRICE_INPUT = 4
DEFAULT_PRICE_OUTPUT = 20
# ADR-096 D3: 2 x (155 run-1 calls + 17 test repeat calls).
MAX_CALLS = 344
MAX_CONSECUTIVE_FAILED = 3
LIVE_ENV = "AI_REVIEW_EVAL_LIVE"
KEY_ENV = "ANTHROPIC_API_KEY"
ID_ENV = ("KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID")
TASK = "ai_review"
# ADR-096 section 4.1: a closed tuple, in plan order; an unknown arm is refused.
ARMS = ("with_repeats", "no_repeats")
WITH_REPEATS, NO_REPEATS = ARMS
TEST, DEV = "test", "dev"
SPLITS = (TEST, DEV)
RECORD_KEYS = (
    "episode_id", "arm", "run", "status", "verdict", "confidence", "unknown_reason", "evidence_refs",
    "input_tokens", "output_tokens",
)
# ADR-095 N1: the price is part of the experiment; ADR-096 4.3: so are the arms (a one-arm meta does not resume);
# ADR-113 D6: so is the effective ceiling.
IDENTITY_KEYS = (
    "model", "prompt_version", "max_output_tokens", "cards_sha256", "episodes_sha256", "commit",
    "price_input", "price_output", "arms", "ceiling_usd",
)
# ADR-095 N3: printed as the last stderr line of every live run that reached its calls; score.py reports it.
SPEND_NOTE = (
    "spend_usd covers recorded answers only; a failed call may still be billed by the provider; "
    "the provider's bill is the authority."
)
TORN_WARNING = "warning: the last line of --verdicts has no newline; it is skipped and its call is made again"
MILLION = 1_000_000

EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_REFUSED = 2
EXIT_STOPPED = 3

Sleep = Callable[[float], Awaitable[Any]]


class Refused(Exception):
    """The run cannot start; one line, no key, no id, no exception text."""


class Stopped(Exception):
    """The run stopped itself; ``line`` is the runner's own text, never an exception's."""

    def __init__(self, line: str) -> None:
        super().__init__(line)
        self.line = line


@dataclass(frozen=True)
class Call:
    episode_id: str
    arm: str
    run: int

    @property
    def key(self) -> tuple[str, str, int]:
        return (self.episode_id, self.arm, self.run)


@dataclass
class Inputs:
    episode_doc: dict[str, Any]
    # arm -> episode_id -> the pack sent in that arm
    packs: dict[str, dict[str, EvidencePack]]
    # (episode_id, arm) -> the scaled input estimate of that pack
    tokens: dict[tuple[str, str], int]
    split_of: dict[str, str]
    cards_sha256: str
    episodes_sha256: str


@dataclass
class ArmPacks:
    """What ``run_ab.check_egress_all`` reads: ``.packs`` keyed by episode_id (one arm's packs)."""

    packs: dict[str, EvidencePack]


def record_key(rec: Mapping[str, Any]) -> tuple[str, Any, Any]:
    return (str(rec.get("episode_id")), rec.get("arm"), rec.get("run"))


# ---------------------------------------------------------------------------- plan and estimate


def onset_of(ep: Mapping[str, Any]) -> datetime:
    ts = datetime.fromisoformat(str(ep["onset"]))
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def plan_calls(episode_doc: Mapping[str, Any]) -> list[Call]:
    """For each arm in ARMS: test run 1 by onset, test run 2 of the repeat episodes, dev run 1 by onset.

    Raises Refused for a split other than dev or test and for a dev episode with ``repeat`` true.
    """
    eps = sorted(episode_doc["episodes"], key=lambda e: (onset_of(e), str(e["episode_id"])))
    for e in eps:
        if e.get("split") not in SPLITS:
            raise Refused(f"episode {e['episode_id']} has split {e.get('split')!r}, not one of {list(SPLITS)}")
        if e.get("split") == DEV and e.get("repeat") is True:
            raise Refused(f"episode {e['episode_id']} is a dev episode with repeat true; run 2 is for test episodes only")
    test = [str(e["episode_id"]) for e in eps if e["split"] == TEST]
    repeat = [str(e["episode_id"]) for e in eps if e["split"] == TEST and e.get("repeat") is True]
    dev = [str(e["episode_id"]) for e in eps if e["split"] == DEV]
    plan: list[Call] = []
    for arm in ARMS:
        plan += [Call(eid, arm, 1) for eid in test]
        plan += [Call(eid, arm, 2) for eid in repeat]
        plan += [Call(eid, arm, 1) for eid in dev]
    return plan


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def schema_tokens() -> int:
    return _ceil_div(len(json.dumps(AiReviewVerdict.model_json_schema())), CHARS_PER_TOKEN)


def call_input_tokens(pack: EvidencePack) -> int:
    """The scaled input estimate of one call (the factor of ADR-074 D4, rounded up)."""
    billed = (
        _ceil_div(len(AI_REVIEW_SYSTEM_PROMPT) + len(pack.to_json()), CHARS_PER_TOKEN)
        + schema_tokens()
        + TOOL_OVERHEAD_TOKENS
    )
    return _ceil_div(billed * INPUT_TOKEN_FACTOR_PERCENT, 100)


def call_bound(input_tokens: int, price_input: Fraction, price_output: Fraction) -> Fraction:
    return (input_tokens * price_input + MAX_OUTPUT_TOKENS * price_output) / MILLION


def _count(plan: Sequence[Call], inputs: Inputs, split: str, run: int) -> int:
    return sum(1 for c in plan if c.run == run and inputs.split_of[c.episode_id] == split)


def estimate(plan: Sequence[Call], inputs: Inputs, price_input: Fraction, price_output: Fraction) -> dict[str, Any]:
    tokens = sum(inputs.tokens[(c.episode_id, c.arm)] for c in plan)
    bound = sum(
        (call_bound(inputs.tokens[(c.episode_id, c.arm)], price_input, price_output) for c in plan), Fraction(0)
    )
    return {
        "calls": len(plan),
        "test_run_1": _count(plan, inputs, TEST, 1),
        "test_run_2": _count(plan, inputs, TEST, 2),
        "dev_run_1": _count(plan, inputs, DEV, 1),
        "input_tokens": tokens,
        "input_token_factor_percent": INPUT_TOKEN_FACTOR_PERCENT,
        "output_tokens": len(plan) * MAX_OUTPUT_TOKENS,
        "bound_usd": float(bound),
        "_bound": bound,
    }


def estimate_by_arm(
    plan: Sequence[Call], inputs: Inputs, price_input: Fraction, price_output: Fraction
) -> dict[str, dict[str, Any]]:
    """The estimate of every planned call of each arm on its own (from no spend)."""
    return {arm: estimate([c for c in plan if c.arm == arm], inputs, price_input, price_output) for arm in ARMS}


def _public(est: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in est.items() if not k.startswith("_")}


def _num(x: Fraction) -> str:
    return str(x.numerator) if x.denominator == 1 else repr(float(x))


def _usd(x: Fraction) -> str:
    return f"{float(x):.2f}"


def _factor_text() -> str:
    return f"{INPUT_TOKEN_FACTOR_PERCENT // 100}.{INPUT_TOKEN_FACTOR_PERCENT % 100:02d}"


def check_arm_bounds(by_arm: Mapping[str, Mapping[str, Any]], ceiling: Fraction) -> None:
    """ADR-096 section 4.3: each arm's own bound at or below the ceiling; the run's total is not checked here."""
    for arm in ARMS:
        if by_arm[arm]["_bound"] > ceiling:
            raise Refused(
                f"the cost bound of arm {arm} USD {_usd(by_arm[arm]['_bound'])} is above the ceiling USD {_num(ceiling)}"
            )


def _bound_line(by_arm: Mapping[str, Mapping[str, Any]], run_bound: Fraction) -> str:
    arms = ", ".join(f"arm {arm} USD {_usd(by_arm[arm]['_bound'])}" for arm in ARMS)
    return f"cost bound: {arms}, run USD {_usd(run_bound)}"


# ---------------------------------------------------------------------------- inputs


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def arm_packs(card: Mapping[str, Any], eid: str) -> dict[str, EvidencePack]:
    """The pack of each arm from one card: ``with_repeats`` as built, ``no_repeats`` without ``repeats``."""
    try:
        full = EvidencePack.model_validate(card)
    except ValidationError:
        raise Refused(f"the card of {eid} is not an EvidencePack") from None
    if full.repeats is None:
        raise Refused(f"the card of {eid} has no 'repeats'; build the cards with ai_review_eval.cards")
    bare = full.model_copy(update={"repeats": None})
    if bare.refs() != [r for r in full.refs() if r != full.repeats.ref]:
        raise Refused(f"the no_repeats refs of {eid} are not the with_repeats refs without the repeats ref")
    return {WITH_REPEATS: full, NO_REPEATS: bare}


def load_inputs(args: argparse.Namespace) -> tuple[Inputs, list[Call]]:
    try:
        episode_bytes = Path(args.episodes).read_bytes()
        episode_doc = kb_score.load_episode_file(args.episodes)
    except OSError:
        raise Refused(f"--episodes {args.episodes} is not readable") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(f"--episodes {args.episodes} is not JSON") from None
    try:
        card_bytes = Path(args.cards).read_bytes()
        card_doc = json.loads(card_bytes)
    except OSError:
        raise Refused(f"--cards {args.cards} is not readable") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(f"--cards {args.cards} is not JSON") from None
    cards = card_doc.get("cards") if isinstance(card_doc, dict) else None
    if not isinstance(cards, dict):
        raise Refused(f"--cards {args.cards} is not a card file (no object 'cards')")

    plan = plan_calls(episode_doc)
    if len(plan) > MAX_CALLS:
        raise Refused(f"the plan has {len(plan)} calls, above MAX_CALLS {MAX_CALLS}")
    split_of = {str(e["episode_id"]): str(e["split"]) for e in episode_doc["episodes"]}
    packs: dict[str, dict[str, EvidencePack]] = {arm: {} for arm in ARMS}
    for eid in dict.fromkeys(c.episode_id for c in plan):
        card = cards.get(eid)
        if not isinstance(card, dict):
            raise Refused(f"episode {eid} of the plan has no card")
        if card.get("repeats") is None:
            raise Refused(f"the card of {eid} has no 'repeats'; build the cards with ai_review_eval.cards")
        for arm, pack in arm_packs(card, eid).items():
            packs[arm][eid] = pack
    tokens = {(eid, arm): call_input_tokens(p) for arm in ARMS for eid, p in packs[arm].items()}
    return Inputs(episode_doc, packs, tokens, split_of, _sha256(card_bytes), _sha256(episode_bytes)), plan


def _check_paths(args: argparse.Namespace) -> None:
    for flag, path in (("--cards", args.cards), ("--raw-out", args.raw_out)):
        if inside_repository(Path(path)):
            raise Refused(f"{flag} {path} lies inside the repository; it holds channel levels or model text")


def _live_ids(go: str | None) -> tuple[str, str]:
    """The switch, the key, both ids and --go; a message names a missing variable, never a value."""
    if os.environ.get(LIVE_ENV) != "1":
        raise Refused(f"a live run is a paid call and needs {LIVE_ENV}=1; use --dry-run for the free estimate")
    if not os.environ.get(KEY_ENV, "").strip():
        raise Refused(f"{KEY_ENV} is not set")
    for name in ID_ENV:
        if not os.environ.get(name, "").strip():
            raise Refused(f"{name} is not set (the egress guard needs the site's real ids)")
    if not (go or "").strip():
        raise Refused("a live run needs a non-empty --go with the go words")
    return os.environ[ID_ENV[0]].strip(), os.environ[ID_ENV[1]].strip()


def _resume_meta(args: argparse.Namespace, identity: Mapping[str, Any]) -> dict[str, Any] | None:
    meta_path = Path(args.meta_out)
    if not meta_path.exists():
        if _non_empty(args.verdicts) or _non_empty(args.raw_out):
            raise Refused(f"--resume: {meta_path} does not exist, so the records' experiment is unknown; nothing was called")
        return None
    try:
        earlier = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        earlier = None
    if not isinstance(earlier, dict):
        raise Refused(f"--resume: the meta {meta_path} is not a JSON object; nothing was called")
    differ = [k for k in IDENTITY_KEYS if earlier.get(k, object()) != identity[k]]
    if differ:
        raise Refused(f"--resume: the meta {meta_path} differs in {', '.join(differ)}; another experiment, nothing was called")
    return earlier


def read_resume_records(path: Path) -> tuple[list[dict[str, Any]], int | None]:
    """ADR-095 N6: the records of ``--verdicts`` on a resume and the length to cut it to (None: nothing torn).

    A file that does not end in a newline has a torn last line: it is skipped whether or not it parses, and the
    length returned is just after the last newline (0 when there is none). Every other line is read as
    ``run_ab.read_records`` reads it: a blank line is skipped and a line that is not JSON is refused.
    """
    if not _ends_without_newline(path):
        return read_records(path), None
    data = Path(path).read_bytes()
    keep = data.rfind(b"\n") + 1
    out: list[dict[str, Any]] = []
    for lineno, line in enumerate(data[:keep].decode("utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            raise Refused(f"{path}:{lineno} is not JSON") from None
    print(TORN_WARNING, file=sys.stderr)
    return out, keep


def _write_meta(path: Path, meta: Mapping[str, Any]) -> None:
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    tmp.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------------------- spend


def _int(v: Any) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def record_tokens(rec: Mapping[str, Any], inputs: Inputs) -> tuple[int, int]:
    """ADR-095 N2, the one token rule: a record's ``(input, output)`` tokens, a null count taken at its bound.

    A null input count is the estimate of the pack of the record's arm (``inputs.tokens[(episode_id, arm)]``),
    a null output count is MAX_OUTPUT_TOKENS. The verdict file keeps the measured values; only the sums use
    this rule.
    """
    i = _int(rec.get("input_tokens"))
    o = _int(rec.get("output_tokens"))
    if i is None:
        i = inputs.tokens.get((str(rec.get("episode_id")), str(rec.get("arm"))), 0)
    if o is None:
        o = MAX_OUTPUT_TOKENS
    return i, o


def _without_counts(rec: Mapping[str, Any]) -> bool:
    return _int(rec.get("input_tokens")) is None or _int(rec.get("output_tokens")) is None


def spend(records: Sequence[Mapping[str, Any]], inputs: Inputs, price_input: Fraction, price_output: Fraction) -> Fraction:
    """Cost of the recorded answers at the price, by ``record_tokens``."""
    total = Fraction(0)
    for r in records:
        i, o = record_tokens(r, inputs)
        total += (i * price_input + o * price_output) / MILLION
    return total


def _recorded(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> int:
    """The planned calls that have a record."""
    return len({c.key for c in plan} & {record_key(r) for r in records})


# ---------------------------------------------------------------------------- the calls


def build_request(pack: EvidencePack) -> LlmRequest:
    """The product's AI review request (ADR-094 section 4.1)."""
    return LlmRequest(
        task=TASK,
        system=AI_REVIEW_SYSTEM_PROMPT,
        evidence=pack,
        output_schema=AiReviewVerdict,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        timeout_s=TIMEOUT_SECONDS,
    )


async def ask(
    gateway: LlmGateway, pack: EvidencePack, *, tenant_id: str, greenhouse_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """ONE gateway request and its reading: ``(record fields, raw fields)``. LlmSchemaError is read here."""
    try:
        resp = await gateway.complete(build_request(pack), tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    except LlmSchemaError as exc:
        # The product rule (ai_review_service.py): never asked again; unknown with the exception's tokens.
        fields = {
            "status": "unknown", "verdict": None, "confidence": None, "unknown_reason": UNKNOWN_SCHEMA,
            "evidence_refs": None, "input_tokens": exc.input_tokens, "output_tokens": exc.output_tokens,
        }
        return fields, {"raw_text": exc.raw_text, "reason": None}
    result = validate_ai_review(resp.parsed if resp.parsed is not None else resp.raw_text, pack)
    answer = result.verdict if result.status == "reviewed" else None
    fields = {
        "status": result.status,
        "verdict": answer.verdict if answer else None,
        "confidence": answer.confidence if answer else None,
        "unknown_reason": result.unknown_reason,
        "evidence_refs": list(answer.evidence_refs) if answer else None,
        "input_tokens": resp.input_tokens,
        "output_tokens": resp.output_tokens,
    }
    reason = result.verdict.reason if result.verdict is not None else None
    return fields, {"raw_text": resp.raw_text, "reason": reason}


@dataclass
class Progress:
    records: list[dict[str, Any]]
    failed: int = 0


async def run_calls(
    plan: Sequence[Call],
    inputs: Inputs,
    gateway: LlmGateway,
    *,
    tenant_id: str,
    greenhouse_id: str,
    price_input: Fraction,
    price_output: Fraction,
    ceiling: Fraction,
    verdicts_path: Path,
    raw_path: Path,
    progress: Progress,
) -> None:
    """Every planned call without a record, one after another. Raises Stopped by the rules above."""
    done = {record_key(r) for r in progress.records}
    in_a_row = 0
    with open(verdicts_path, "a", encoding="utf-8") as vf, open(raw_path, "a", encoding="utf-8") as rf:
        for call in plan:
            if call.key in done:
                continue
            pack = inputs.packs[call.arm][call.episode_id]
            # ADR-094 section 4.3, ADR-096 section 4.3: before EVERY call, the spend of every record of the
            # verdict file (both arms) plus this call's bound.
            spent = spend(progress.records, inputs, price_input, price_output)
            bound = call_bound(inputs.tokens[(call.episode_id, call.arm)], price_input, price_output)
            if spent + bound > ceiling:
                raise Stopped(
                    f"stopped: ceiling; recorded spend USD {_usd(spent)} (both arms) plus the next call's bound "
                    f"USD {_usd(bound)} would pass the ceiling USD {_num(ceiling)} per run"
                )
            where = f"{call.episode_id} arm {call.arm} run {call.run}"
            try:
                fields, raw = await ask(gateway, pack, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            except EgressViolation as exc:
                raise Stopped(f"stopped: egress violation, rule {exc.rule}, on {where}") from None
            except LlmError as exc:
                progress.failed += 1
                kind = _failure_kind(exc)
                print(f"call failed: {where}: {kind}", file=sys.stderr)
                fatal = _fatal_cause(exc)
                if fatal is not None:
                    raise Stopped(f"stopped: {fatal}") from None
                in_a_row += 1
                if in_a_row >= MAX_CONSECUTIVE_FAILED:
                    raise Stopped(f"stopped: {in_a_row} calls failed in a row (last: {kind})") from None
                continue
            except Exception as exc:
                raise Stopped(f"stopped: unexpected {type(exc).__name__}") from None
            in_a_row = 0
            ids = {"episode_id": call.episode_id, "arm": call.arm, "run": call.run}
            rf.write(json.dumps({**ids, **raw}) + "\n")
            rf.flush()
            record = {k: {**ids, **fields}[k] for k in RECORD_KEYS}
            vf.write(json.dumps(record) + "\n")
            vf.flush()
            progress.records.append(record)


# ---------------------------------------------------------------------------- main


def _price(text: str) -> Fraction:
    """ADR-095 N1: a finite number strictly above 0; ``0``, negatives, ``nan``, ``inf`` and ``1/0`` are refused."""
    try:
        # Fraction has no nan or inf: such text raises here, as ``1/0`` does.
        value = Fraction(text.strip())
    except (ValueError, ZeroDivisionError, OverflowError):
        raise argparse.ArgumentTypeError("must be a finite number of USD per million tokens") from None
    if value <= 0:
        raise argparse.ArgumentTypeError("must be above 0; a price of 0 turns the ceiling off")
    return value


def _ceiling(text: str) -> Fraction:
    """ADR-113 D6: a finite number above 0 and at or below CEILING_USD; the flag can only lower the ceiling."""
    rule = f"the ceiling can only be lowered: a finite number of USD above 0 and at or below CEILING_USD {CEILING_USD}"
    try:
        value = Fraction(text.strip())
    except (ValueError, ZeroDivisionError, OverflowError):
        raise argparse.ArgumentTypeError(f"must be {rule}") from None
    if value <= 0:
        raise argparse.ArgumentTypeError(f"must be above 0; {rule}")
    if value > CEILING_USD:
        raise argparse.ArgumentTypeError(f"is above CEILING_USD {CEILING_USD}; {rule}")
    return value


def _meta_number(x: Fraction) -> int | float:
    return int(x) if x.denominator == 1 else float(x)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path)
    p.add_argument("--cards", required=True, type=Path, help="the card file of ai_review_eval.cards; outside the repository")
    p.add_argument("--verdicts", required=True, type=Path)
    p.add_argument("--meta-out", required=True, type=Path)
    p.add_argument("--raw-out", required=True, type=Path, help="raw answers and reasons; outside the repository")
    p.add_argument("--arm", choices=ARMS, default=None, help="make only this arm's calls (a segment); default: both arms in order")
    p.add_argument("--dry-run", action="store_true", help="plan, estimate and cost bound per arm; no key, no call")
    p.add_argument("--resume", action="store_true", help="continue the same experiment")
    p.add_argument("--price-input", type=_price, default=Fraction(DEFAULT_PRICE_INPUT), help="USD per million input tokens")
    p.add_argument("--price-output", type=_price, default=Fraction(DEFAULT_PRICE_OUTPUT), help="USD per million output tokens")
    p.add_argument(
        "--ceiling-usd", type=_ceiling, default=Fraction(CEILING_USD),
        help=f"the ceiling in USD for this run; can only lower CEILING_USD {CEILING_USD} (default)",
    )
    p.add_argument("--go", default=None, help="the go words; required for a live run, written to the meta")
    return p


def _plan_text(by_arm: Mapping[str, Mapping[str, Any]], total: int) -> str:
    arms = "; ".join(
        f"arm {arm} {e['calls']} (test run 1: {e['test_run_1']}, test run 2: {e['test_run_2']}, dev run 1: {e['dev_run_1']})"
        for arm, e in by_arm.items()
    )
    return f"plan: {total} calls; {arms}"


def _main(args: argparse.Namespace, provider: LlmProvider | None, sleep: Sleep | None) -> int:
    started = datetime.now(UTC).isoformat()
    pin, pout, ceiling = args.price_input, args.price_output, args.ceiling_usd
    ids = None if args.dry_run else _live_ids(args.go)
    _check_paths(args)
    inputs, plan = load_inputs(args)
    est = estimate(plan, inputs, pin, pout)
    by_arm = estimate_by_arm(plan, inputs, pin, pout)

    if args.dry_run:
        print(_plan_text(by_arm, len(plan)))
        for arm in ARMS:
            print(
                f"estimate: arm {arm} input {by_arm[arm]['input_tokens']} tokens at the factor {_factor_text()}, "
                f"output at most {by_arm[arm]['output_tokens']} tokens"
            )
        print(
            f"{_bound_line(by_arm, est['_bound'])} at {_num(pin)} / {_num(pout)} per million tokens; "
            f"ceiling USD {_num(ceiling)} per run"
        )
        check_arm_bounds(by_arm, ceiling)
        print("dry run: PASS")
        return EXIT_OK

    assert ids is not None
    tenant_id, greenhouse_id = ids
    if not args.resume:
        for flag, path in (("--verdicts", args.verdicts), ("--raw-out", args.raw_out)):
            if _non_empty(path):
                raise Refused(f"{flag} {path} exists and is not empty; pass --resume to continue it")
    model = read_model(AGENT_FILE)
    try:
        env_settings = LlmSettings.from_env()
    except ValueError:
        raise Refused("an LLM_* environment variable that must be a number does not parse") from None
    settings = dataclasses.replace(
        env_settings,
        enabled=True,
        anthropic_model=model,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        timeout_seconds=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
    )
    commit, tracked_changes = run_state()
    identity = {
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "cards_sha256": inputs.cards_sha256,
        "episodes_sha256": inputs.episodes_sha256,
        "commit": commit,
        "price_input": float(pin),
        "price_output": float(pout),
        "arms": list(ARMS),
        "ceiling_usd": _meta_number(ceiling),
    }
    earlier = _resume_meta(args, identity) if args.resume else None
    records, cut = read_resume_records(args.verdicts) if args.resume else ([], None)
    # ADR-096 section 4.3: each arm's own bound, from no spend; the run's bound and the spend are only printed.
    check_arm_bounds(by_arm, ceiling)
    for arm in ARMS:
        check_egress_all(
            [c for c in plan if c.arm == arm], ArmPacks(inputs.packs[arm]),  # type: ignore[arg-type]
            tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len,
        )
    try:
        gateway = LlmGateway(settings, provider=provider) if sleep is None else LlmGateway(settings, provider=provider, sleep=sleep)
    except LlmConfigError:
        raise Refused("LLM_PROVIDER names a provider the gateway does not support; nothing was called") from None
    segment = [c for c in plan if args.arm is None or c.arm == args.arm]
    # Every refusal has passed: the run's bound and the recorded spend are printed, not checked.
    print(
        f"{_bound_line(by_arm, est['_bound'])}; recorded spend USD {_usd(spend(records, inputs, pin, pout))}; "
        f"ceiling USD {_num(ceiling)} per run",
        file=sys.stderr,
    )

    go, go_utc, first_started, segments, failed_before = args.go.strip(), started, started, [started], 0
    if earlier is not None:
        if isinstance(earlier.get("go"), str):
            go = earlier["go"]
        if isinstance(earlier.get("go_recorded_utc"), str):
            go_utc = earlier["go_recorded_utc"]
        if isinstance(earlier.get("started_utc"), str):
            first_started = earlier["started_utc"]
        before = earlier.get("segments_started_utc")
        segments = [s for s in before if isinstance(s, str)] + [started] if isinstance(before, list) else [first_started, started]
        failed_before = _int((earlier.get("calls") or {}).get("failed")) or 0

    progress = Progress(records=records)
    for path in (args.verdicts, args.raw_out, args.meta_out):
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    def write_meta(*, ended: str | None, stop: str | None) -> None:
        recs = progress.records
        arm_recs = {arm: [r for r in recs if r.get("arm") == arm] for arm in ARMS}
        _write_meta(args.meta_out, {
            **identity,
            "tracked_changes_at_run": tracked_changes,
            "ceiling_usd": identity["ceiling_usd"],
            "go": go,
            "go_recorded_utc": go_utc,
            "started_utc": first_started,
            "segments_started_utc": segments,
            "ended_utc": ended,
            "calls": {
                "planned": len(plan),
                "recorded": _recorded(plan, recs),
                "failed": failed_before + progress.failed,
                "planned_by_arm": {arm: sum(1 for c in plan if c.arm == arm) for arm in ARMS},
                "recorded_by_arm": {arm: _recorded([c for c in plan if c.arm == arm], recs) for arm in ARMS},
            },
            "tokens": {
                "input": sum(record_tokens(r, inputs)[0] for r in recs),
                "output": sum(record_tokens(r, inputs)[1] for r in recs),
                "records_without_counts": sum(1 for r in recs if _without_counts(r)),
            },
            "spend_usd": round(float(spend(recs, inputs, pin, pout)), 6),
            "by_arm": {
                arm: {
                    "input": sum(record_tokens(r, inputs)[0] for r in arm_recs[arm]),
                    "output": sum(record_tokens(r, inputs)[1] for r in arm_recs[arm]),
                    "spend_usd": round(float(spend(arm_recs[arm], inputs, pin, pout)), 6),
                }
                for arm in ARMS
            },
            "estimate": {**_public(est), "by_arm": {arm: _public(by_arm[arm]) for arm in ARMS}},
            "stop": stop,
        })

    # ADR-095 N6: every refusal has passed; cut the torn bytes so the next record starts on its own line.
    if cut is not None:
        os.truncate(args.verdicts, cut)
    if _ends_without_newline(args.raw_out):
        with open(args.raw_out, "a", encoding="utf-8") as rf:
            rf.write("\n")
    write_meta(ended=None, stop=None)
    stop: str | None = None
    try:
        asyncio.run(run_calls(
            segment, inputs, gateway, tenant_id=tenant_id, greenhouse_id=greenhouse_id, price_input=pin,
            price_output=pout, ceiling=ceiling, verdicts_path=args.verdicts, raw_path=args.raw_out, progress=progress,
        ))
    except Stopped as exc:
        stop = exc.line
    finally:
        write_meta(ended=datetime.now(UTC).isoformat(), stop=stop)

    if stop is not None:
        print(f"{stop}; {_recorded(segment, progress.records)} of {len(segment)} calls of this segment have a record", file=sys.stderr)
        code = EXIT_STOPPED
    elif missing := len(segment) - _recorded(segment, progress.records):
        print(f"{missing} calls failed; run again with --resume")
        code = EXIT_INCOMPLETE
    else:
        print(f"all {len(segment)} calls of this segment have a record", file=sys.stderr)
        code = EXIT_OK
    print(SPEND_NOTE, file=sys.stderr)
    return code


def main(argv: Sequence[str] | None = None, *, provider: LlmProvider | None = None, sleep: Sleep | None = None) -> int:
    """Run the CLI. ``provider`` and ``sleep`` are for the tests and go to LlmGateway."""
    args = _parser().parse_args(argv)
    try:
        return _main(args, provider, sleep)
    except (Refused, run_ab.Refused, kb_score.Refused) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
