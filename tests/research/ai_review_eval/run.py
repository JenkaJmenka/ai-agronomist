"""One-arm runner of the product's AI review on the KB-13 test episodes (ADR-094 sections 4.1 to 4.3; task AG3-1).

    python -m tests.research.ai_review_eval.run --episodes FILE --cards FILE --verdicts FILE \\
        --meta-out FILE --raw-out FILE [--dry-run] [--resume] [--price-input USD] [--price-output USD] [--go TEXT]

EXPLORATION, never a gate reading: no decision word is computed here.

The plan: run 1 for every test episode in onset order, then run 2 for every episode with ``repeat`` true.
A plan above MAX_CALLS, a dev episode in the plan, or a planned episode without a card or whose card has
no ``repeats`` is refused (exit 2). Each call is the product's request (``AI_REVIEW_SYSTEM_PROMPT``,
``AiReviewVerdict``, task ``ai_review``) through one ``LlmGateway``; the answer is read by
``validate_ai_review``. ``LlmSchemaError`` is ``unknown`` / ``ungrounded_output:schema`` and is never asked
again: exactly one gateway request per planned call.

Estimate per call: the system prompt and the card JSON at CHARS_PER_TOKEN characters a token, the JSON
schema of ``AiReviewVerdict`` likewise, plus TOOL_OVERHEAD_TOKENS; that sum times
INPUT_TOKEN_FACTOR_PERCENT / 100, rounded up (``kb_eval/run_ab.py``'s constants). A call's bound is that
at the input price plus MAX_OUTPUT_TOKENS at the output price, per million tokens.

``--dry-run`` needs no key, no switch, no ids and no ``--go``, and builds no provider and no gateway. It
prints the plan, the estimate and the cost bound on stdout and ``dry run: PASS``; a bound above CEILING_USD
is refused. A live run needs ``AI_REVIEW_EVAL_LIVE=1``, ``ANTHROPIC_API_KEY``, ``KB_EVAL_TENANT_ID``,
``KB_EVAL_GREENHOUSE_ID`` and a non-empty ``--go``. Before the first call the bound of the remaining plan
must be at or below CEILING_USD and every planned card passes the egress guard with the real ids. BEFORE
EVERY CALL the cost of every recorded answer (all segments, at the meta's price; a null token count is
taken at its bound) plus this call's bound must be at or below CEILING_USD, else the run stops.

The run stops itself (exit 3, a ``stopped:`` line, records and meta kept) at the ceiling, on
``LlmConfigError`` or ``LlmDisabled``, HTTP 401 or 403, an exception that is not an ``LlmError``, and after
MAX_CONSECUTIVE_FAILED failed calls in a row. A failed call writes no record; exit 1 when the end is reached
with failed calls (run again with ``--resume``).

``--verdicts``: one JSON line per answered call with exactly RECORD_KEYS; no reason text. ``--raw-out``
(outside the repository) keeps the raw answer and its reason. The meta is written before the first call
and when the calls end, also on a stop; ``calls.failed`` adds the failed calls of every segment.
``--resume`` continues only when the existing meta's IDENTITY_KEYS (the prices among them) equal the
current ones; without it, a non-empty ``--verdicts`` or ``--raw-out`` is refused. On ``--resume`` a last line
of ``--verdicts`` without a newline is torn: it is skipped with one warning, its call is made again, and its
bytes are cut once every refusal has passed. A price must be a finite number above 0. Every live run that
reached its calls ends with SPEND_NOTE on stderr. No message holds an exception's text, the key, an id
or the ``--go`` text. Nothing under ``src/`` imports this module.

Exit codes: 0 every planned call has a record (or a dry run); 1 failed calls remain; 2 refused, nothing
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
# ADR-094 section 4.3: the hard ceiling in USD, not a flag; the price flags do not move it.
CEILING_USD = 20
# USD per million tokens (ADR-072 section 9 price row), overridable by --price-input / --price-output.
DEFAULT_PRICE_INPUT = 4
DEFAULT_PRICE_OUTPUT = 20
# ADR-094 section 4.2: 78 test episodes once and 17 repeat episodes twice.
MAX_CALLS = 95
MAX_CONSECUTIVE_FAILED = 3
LIVE_ENV = "AI_REVIEW_EVAL_LIVE"
KEY_ENV = "ANTHROPIC_API_KEY"
ID_ENV = ("KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID")
TASK = "ai_review"
SPLIT = "test"
RECORD_KEYS = (
    "episode_id", "run", "status", "verdict", "confidence", "unknown_reason", "evidence_refs",
    "input_tokens", "output_tokens",
)
# ADR-095 N1: the price is part of the experiment; a resume at another price would move the ceiling's arithmetic.
IDENTITY_KEYS = (
    "model", "prompt_version", "max_output_tokens", "cards_sha256", "episodes_sha256", "commit",
    "price_input", "price_output",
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
    run: int

    @property
    def key(self) -> tuple[str, int]:
        return (self.episode_id, self.run)


@dataclass
class Inputs:
    episode_doc: dict[str, Any]
    packs: dict[str, EvidencePack]
    tokens: dict[str, int]
    cards_sha256: str
    episodes_sha256: str


# ---------------------------------------------------------------------------- plan and estimate


def _onset(ep: Mapping[str, Any]) -> datetime:
    ts = datetime.fromisoformat(str(ep["onset"]))
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def plan_calls(episode_doc: Mapping[str, Any]) -> list[Call]:
    """Run 1 of every test episode by onset, then run 2 of every episode with ``repeat`` true (by onset)."""
    eps = sorted(episode_doc["episodes"], key=lambda e: (_onset(e), str(e["episode_id"])))
    run1 = [Call(str(e["episode_id"]), 1) for e in eps if e.get("split") == SPLIT]
    run2 = [Call(str(e["episode_id"]), 2) for e in eps if e.get("repeat") is True]
    return run1 + run2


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


def estimate(plan: Sequence[Call], inputs: Inputs, price_input: Fraction, price_output: Fraction) -> dict[str, Any]:
    tokens = sum(inputs.tokens[c.episode_id] for c in plan)
    bound = sum((call_bound(inputs.tokens[c.episode_id], price_input, price_output) for c in plan), Fraction(0))
    return {
        "calls": len(plan),
        "run_1": sum(1 for c in plan if c.run == 1),
        "run_2": sum(1 for c in plan if c.run == 2),
        "input_tokens": tokens,
        "input_token_factor_percent": INPUT_TOKEN_FACTOR_PERCENT,
        "output_tokens": len(plan) * MAX_OUTPUT_TOKENS,
        "bound_usd": float(bound),
        "_bound": bound,
    }


def _public(est: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in est.items() if not k.startswith("_")}


def _num(x: Fraction) -> str:
    return str(x.numerator) if x.denominator == 1 else repr(float(x))


def _usd(x: Fraction) -> str:
    return f"{float(x):.2f}"


def _factor_text() -> str:
    return f"{INPUT_TOKEN_FACTOR_PERCENT // 100}.{INPUT_TOKEN_FACTOR_PERCENT % 100:02d}"


# ---------------------------------------------------------------------------- inputs


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
    split_of = {str(e["episode_id"]): e.get("split") for e in episode_doc["episodes"]}
    packs: dict[str, EvidencePack] = {}
    for eid in dict.fromkeys(c.episode_id for c in plan):
        if split_of[eid] != SPLIT:
            raise Refused(f"episode {eid} is a {split_of[eid]} episode in the plan; only test episodes are read")
        card = cards.get(eid)
        if not isinstance(card, dict):
            raise Refused(f"episode {eid} of the plan has no card")
        if card.get("repeats") is None:
            raise Refused(f"the card of {eid} has no 'repeats'; build the cards with ai_review_eval.cards")
        try:
            packs[eid] = EvidencePack.model_validate(card)
        except ValidationError:
            raise Refused(f"the card of {eid} is not an EvidencePack") from None
    tokens = {eid: call_input_tokens(p) for eid, p in packs.items()}
    return Inputs(episode_doc, packs, tokens, _sha256(card_bytes), _sha256(episode_bytes)), plan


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

    A null input count is the call's estimate (``inputs.tokens[episode_id]``), a null output count is
    MAX_OUTPUT_TOKENS. The verdict file keeps the measured values; only the sums use this rule.
    """
    i = _int(rec.get("input_tokens"))
    o = _int(rec.get("output_tokens"))
    if i is None:
        i = inputs.tokens.get(str(rec.get("episode_id")), 0)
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
    return len({c.key for c in plan} & {(str(r.get("episode_id")), r.get("run")) for r in records})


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
    verdicts_path: Path,
    raw_path: Path,
    progress: Progress,
) -> None:
    """Every planned call without a record, one after another. Raises Stopped by the rules above."""
    done = {(str(r.get("episode_id")), r.get("run")) for r in progress.records}
    in_a_row = 0
    with open(verdicts_path, "a", encoding="utf-8") as vf, open(raw_path, "a", encoding="utf-8") as rf:
        for call in plan:
            if call.key in done:
                continue
            pack = inputs.packs[call.episode_id]
            # ADR-094 section 4.3: before EVERY call, the recorded spend plus this call's bound.
            spent = spend(progress.records, inputs, price_input, price_output)
            bound = call_bound(inputs.tokens[call.episode_id], price_input, price_output)
            if spent + bound > CEILING_USD:
                raise Stopped(
                    f"stopped: ceiling; recorded spend USD {_usd(spent)} plus the next call's bound USD {_usd(bound)} "
                    f"would pass the ceiling USD {CEILING_USD}"
                )
            try:
                fields, raw = await ask(gateway, pack, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            except EgressViolation as exc:
                raise Stopped(f"stopped: egress violation, rule {exc.rule}, on {call.episode_id} run {call.run}") from None
            except LlmError as exc:
                progress.failed += 1
                kind = _failure_kind(exc)
                print(f"call failed: {call.episode_id} run {call.run}: {kind}", file=sys.stderr)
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
            ids = {"episode_id": call.episode_id, "run": call.run}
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


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path)
    p.add_argument("--cards", required=True, type=Path, help="the card file of ai_review_eval.cards; outside the repository")
    p.add_argument("--verdicts", required=True, type=Path)
    p.add_argument("--meta-out", required=True, type=Path)
    p.add_argument("--raw-out", required=True, type=Path, help="raw answers and reasons; outside the repository")
    p.add_argument("--dry-run", action="store_true", help="plan, estimate and cost bound; no key, no call")
    p.add_argument("--resume", action="store_true", help="continue the same experiment")
    p.add_argument("--price-input", type=_price, default=Fraction(DEFAULT_PRICE_INPUT), help="USD per million input tokens")
    p.add_argument("--price-output", type=_price, default=Fraction(DEFAULT_PRICE_OUTPUT), help="USD per million output tokens")
    p.add_argument("--go", default=None, help="the go words; required for a live run, written to the meta")
    return p


def _main(args: argparse.Namespace, provider: LlmProvider | None, sleep: Sleep | None) -> int:
    started = datetime.now(UTC).isoformat()
    pin, pout = args.price_input, args.price_output
    ids = None if args.dry_run else _live_ids(args.go)
    _check_paths(args)
    inputs, plan = load_inputs(args)
    est = estimate(plan, inputs, pin, pout)

    if args.dry_run:
        print(f"plan: {est['calls']} calls (run 1: {est['run_1']}, run 2: {est['run_2']})")
        print(
            f"estimate: input {est['input_tokens']} tokens at the factor {_factor_text()}, "
            f"output at most {est['output_tokens']} tokens"
        )
        print(f"cost bound: USD {_usd(est['_bound'])} at {_num(pin)} / {_num(pout)} per million tokens; ceiling USD {CEILING_USD}")
        if est["_bound"] > CEILING_USD:
            raise Refused(f"the cost bound USD {_usd(est['_bound'])} is above the ceiling USD {CEILING_USD}")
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
    }
    earlier = _resume_meta(args, identity) if args.resume else None
    planned = {c.key for c in plan}
    records, cut = read_resume_records(args.verdicts) if args.resume else ([], None)
    recorded = {(str(r.get("episode_id")), r.get("run")) for r in records} & planned
    remaining = [c for c in plan if c.key not in recorded]
    rest = estimate(remaining, inputs, pin, pout)["_bound"]
    if rest > CEILING_USD:
        raise Refused(f"the cost bound of the remaining plan USD {_usd(rest)} is above the ceiling USD {CEILING_USD}")
    check_egress_all(plan, inputs, tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len)
    try:
        gateway = LlmGateway(settings, provider=provider) if sleep is None else LlmGateway(settings, provider=provider, sleep=sleep)
    except LlmConfigError:
        raise Refused("LLM_PROVIDER names a provider the gateway does not support; nothing was called") from None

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
        _write_meta(args.meta_out, {
            **identity,
            "tracked_changes_at_run": tracked_changes,
            "ceiling_usd": CEILING_USD,
            "go": go,
            "go_recorded_utc": go_utc,
            "started_utc": first_started,
            "segments_started_utc": segments,
            "ended_utc": ended,
            "calls": {"planned": len(plan), "recorded": _recorded(plan, recs), "failed": failed_before + progress.failed},
            "tokens": {
                "input": sum(record_tokens(r, inputs)[0] for r in recs),
                "output": sum(record_tokens(r, inputs)[1] for r in recs),
                "records_without_counts": sum(1 for r in recs if _without_counts(r)),
            },
            "spend_usd": round(float(spend(recs, inputs, pin, pout)), 6),
            "estimate": _public(est),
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
            plan, inputs, gateway, tenant_id=tenant_id, greenhouse_id=greenhouse_id, price_input=pin,
            price_output=pout, verdicts_path=args.verdicts, raw_path=args.raw_out, progress=progress,
        ))
    except Stopped as exc:
        stop = exc.line
    finally:
        write_meta(ended=datetime.now(UTC).isoformat(), stop=stop)

    if stop is not None:
        print(f"{stop}; {_recorded(plan, progress.records)} of {len(plan)} planned calls have a record", file=sys.stderr)
        code = EXIT_STOPPED
    elif missing := len(plan) - _recorded(plan, progress.records):
        print(f"{missing} calls failed; run again with --resume")
        code = EXIT_INCOMPLETE
    else:
        print(f"all {len(plan)} planned calls have a record", file=sys.stderr)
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
