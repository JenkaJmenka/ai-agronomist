"""Two-arm interleaved runner of the KB retest (ADR-103 sections 4, 7.3 and 7.5; ADR-096 section 4; task KBR-5).

    python -m tests.research.kb_retest.run --episodes FILE --cards FILE --kb-text FILE --verdicts FILE \\
        --meta-out FILE --raw-out FILE [--dry-run] [--resume] [--price-input USD] [--price-output USD] \\
        [--go TEXT] [--round {1,2}]

Arms (ADR-103 section 7.1): ``neutral`` sends the card with ``prompts.neutral_prompt()``; ``neutral_kb`` sends the
same card with ``prompts.kb_prompt(<the --kb-text file's text>)``. The pack is ``EvidencePack.model_validate(card)``
in both arms. Each call is one ``LlmRequest`` (task ``ai_review``, ``AiReviewVerdict``, MAX_OUTPUT_TOKENS,
TIMEOUT_SECONDS) through one ``LlmGateway``; the answer is read by ``validate_ai_review``. ``LlmSchemaError`` is
``unknown`` / ``ungrounded_output:schema`` and is never asked again: exactly one gateway request per planned call.

The plan (ADR-103 section 7.3): units are run 1 of every test episode by onset, then run 2 of every test episode
with ``repeat`` true by onset, then run 1 of every dev episode by onset. For unit i (from 0) both arms run back to
back, in ARMS order when i is even and reversed when i is odd. Refused (exit 2, nothing called): a plan above
MAX_CALLS, a dev episode with ``repeat`` true, a split other than dev or test, an episode without a card or whose
card has a missing or null ``repeats``, a ``--kb-text`` whose ``text_sha256`` is not the SHA-256 of its ``text``
or whose ``notes`` list is empty.

Estimate per call, from the arm's system prompt and the card (so per episode and arm), as
``ai_review_eval/run.py`` computes it: characters / CHARS_PER_TOKEN, the schema tokens of ``AiReviewVerdict``,
TOOL_OVERHEAD_TOKENS, times INPUT_TOKEN_FACTOR_PERCENT / 100 rounded up. A call's bound adds MAX_OUTPUT_TOKENS at
the output price. BEFORE THE FIRST CALL (and in the dry run) each arm's own bound, from no spend, must be at or
below CEILING_USD, else refused. BEFORE EVERY CALL the spend of every record of the verdict file (both arms, all
segments; a null token count counted at its bound, ADR-095 N2) plus this call's bound must be at or below
CEILING_USD, else ``stopped: ceiling`` (exit 3, records and meta kept). CEILING_USD is per run, never per arm.

``--dry-run`` needs no key, no switch, no ids and no ``--go`` and builds no provider and no gateway. A live run
needs ``KB_RETEST_LIVE=1``, ``ANTHROPIC_API_KEY``, ``KB_EVAL_TENANT_ID``, ``KB_EVAL_GREENHOUSE_ID`` and a non-empty
``--go``; every pack passes the egress guard with the real ids before the first call. Stops, exit codes, failed
calls, ``--resume`` (identity: IDENTITY_KEYS), the torn-line rule, SPEND_NOTE as the last stderr line and
``--cards`` / ``--raw-out`` outside the repository are as in ``ai_review_eval/run.py``, whose helpers are imported.
``--verdicts`` holds one JSON line per answered call with exactly RECORD_KEYS and no reason text; the raw answer
and its reason go to ``--raw-out`` only. No message holds an exception's text, the key, an id or the ``--go``
text. Nothing under ``src/`` imports this module.

Exit codes: 0 every planned call has a record (or a dry run); 1 failed calls remain; 2 refused, nothing was
called; 3 the run stopped itself.

Round 2 (ADR-110 section 7.3, ``--round 2``; round 1 is the default and today's code path): arm ``neutral`` sends
``prompts.neutral2_prompt()`` and arm ``neutral_kb`` ``prompts.kb2_prompt(<text>)``, and the meta's
``prompt_versions`` are PROMPT_VERSIONS_2. Everything else (ARMS, MAX_CALLS, CEILING_USD, MAX_OUTPUT_TOKENS,
LIVE_ENV, the plan, the estimate, the bound, the stops, the records and the resume rules) is the same for both
rounds. The meta holds the key ``round``; since ``prompt_versions`` is one of IDENTITY_KEYS, a ``--resume`` of a
run of the other round is refused.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.api.services.llm.ai_review import (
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
from tests.research.ai_review_eval import run as ai_run
from tests.research.ai_review_eval.run import (
    ID_ENV,
    KEY_ENV,
    RECORD_KEYS,
    SPEND_NOTE,
    Sleep,
    _ceil_div,
    _check_paths,
    _factor_text,
    _int,
    _num,
    _price,
    _public,
    _usd,
    _without_counts,
    _write_meta,
    onset_of,
    read_resume_records,
    record_key,
    record_tokens,
    schema_tokens,
    spend,
)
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
)
from tests.research.kb_retest.prompts import (
    KB2_VERSION,
    KB_VERSION,
    NEUTRAL2_VERSION,
    NEUTRAL_VERSION,
    kb2_prompt,
    kb_prompt,
    neutral2_prompt,
    neutral_prompt,
)

# ADR-103 section 7.1: a closed tuple; unit i runs them in this order when i is even, reversed when odd.
ARMS = ("neutral", "neutral_kb")
NEUTRAL, NEUTRAL_KB = ARMS
# ADR-103 D7: 2 arms x (155 run-1 calls + 17 test repeat calls).
MAX_CALLS = 344
# ADR-103 section 7.5: the hard ceiling in USD for the whole run (both arms), not a flag.
CEILING_USD = 20
# ADR-103 D3: the product's answer cap; a typed wait; the gateway's retries of a transient error.
MAX_OUTPUT_TOKENS = 1024
TIMEOUT_SECONDS = 120.0
MAX_RETRIES = 2
# USD per million tokens (ADR-103 section 7.5, Eugene's statement), overridable by --price-input / --price-output.
DEFAULT_PRICE_INPUT = 4
DEFAULT_PRICE_OUTPUT = 20
MAX_CONSECUTIVE_FAILED = 3
LIVE_ENV = "KB_RETEST_LIVE"
TASK = "ai_review"
TEST, DEV = "test", "dev"
SPLITS = (TEST, DEV)
PROMPT_VERSIONS = {NEUTRAL: NEUTRAL_VERSION, NEUTRAL_KB: KB_VERSION}
# ADR-110 section 7: round 2 runs the same arms with the prompts of ADR-110 section 4; round 1 is the default.
PROMPT_VERSIONS_2 = {NEUTRAL: NEUTRAL2_VERSION, NEUTRAL_KB: KB2_VERSION}
ROUNDS = (1, 2)
PROMPT_VERSIONS_OF_ROUND = {1: PROMPT_VERSIONS, 2: PROMPT_VERSIONS_2}
# ADR-103 section 7.3: the experiment a --resume continues.
IDENTITY_KEYS = (
    "model", "prompt_versions", "kb_text_sha256", "arms", "price_input", "price_output", "max_output_tokens",
    "cards_sha256", "episodes_sha256", "commit",
)
MILLION = 1_000_000

EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_REFUSED = 2
EXIT_STOPPED = 3

Refused = ai_run.Refused
Stopped = ai_run.Stopped
Call = ai_run.Call
Progress = ai_run.Progress


@dataclass
class Inputs:
    episode_doc: dict[str, Any]
    # episode_id -> the one pack sent in both arms
    packs: dict[str, EvidencePack]
    # arm -> the system prompt of that arm
    systems: dict[str, str]
    # (episode_id, arm) -> the scaled input estimate of that call (read by ai_run.record_tokens)
    tokens: dict[tuple[str, str], int]
    split_of: dict[str, str]
    cards_sha256: str
    episodes_sha256: str
    kb_text_sha256: str
    kb_notes: list[str]


# ---------------------------------------------------------------------------- plan and estimate


def plan_units(episode_doc: Mapping[str, Any]) -> list[tuple[str, int]]:
    """``(episode_id, run)`` per unit: test run 1 by onset, test run 2 of the repeat episodes, dev run 1 by onset.

    Raises Refused for a split other than dev or test and for a dev episode with ``repeat`` true.
    """
    eps = sorted(episode_doc["episodes"], key=lambda e: (onset_of(e), str(e["episode_id"])))
    for e in eps:
        if e.get("split") not in SPLITS:
            raise Refused(f"episode {e['episode_id']} has split {e.get('split')!r}, not one of {list(SPLITS)}")
        if e.get("split") == DEV and e.get("repeat") is True:
            raise Refused(f"episode {e['episode_id']} is a dev episode with repeat true; run 2 is for test episodes only")
    test = [(str(e["episode_id"]), 1) for e in eps if e["split"] == TEST]
    repeat = [(str(e["episode_id"]), 2) for e in eps if e["split"] == TEST and e.get("repeat") is True]
    dev = [(str(e["episode_id"]), 1) for e in eps if e["split"] == DEV]
    return test + repeat + dev


def plan_calls(episode_doc: Mapping[str, Any]) -> list[Call]:
    """ADR-103 section 7.3: per unit both arms back to back, ARMS order for an even unit, reversed for an odd one."""
    plan: list[Call] = []
    for i, (eid, run) in enumerate(plan_units(episode_doc)):
        order = ARMS if i % 2 == 0 else tuple(reversed(ARMS))
        plan += [Call(eid, arm, run) for arm in order]
    return plan


def call_input_tokens(system: str, pack: EvidencePack) -> int:
    """The scaled input estimate of one call with this system prompt (ai_review_eval/run.py's rule)."""
    billed = _ceil_div(len(system) + len(pack.to_json()), CHARS_PER_TOKEN) + schema_tokens() + TOOL_OVERHEAD_TOKENS
    return _ceil_div(billed * INPUT_TOKEN_FACTOR_PERCENT, 100)


def call_bound(input_tokens: int, price_input: Fraction, price_output: Fraction) -> Fraction:
    return (input_tokens * price_input + MAX_OUTPUT_TOKENS * price_output) / MILLION


def estimate(plan: Sequence[Call], inputs: Inputs, price_input: Fraction, price_output: Fraction) -> dict[str, Any]:
    tokens = sum(inputs.tokens[(c.episode_id, c.arm)] for c in plan)
    bound = sum(
        (call_bound(inputs.tokens[(c.episode_id, c.arm)], price_input, price_output) for c in plan), Fraction(0)
    )

    def count(split: str, run: int) -> int:
        return sum(1 for c in plan if c.run == run and inputs.split_of[c.episode_id] == split)

    return {
        "calls": len(plan),
        "test_run_1": count(TEST, 1),
        "test_run_2": count(TEST, 2),
        "dev_run_1": count(DEV, 1),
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


def check_arm_bounds(by_arm: Mapping[str, Mapping[str, Any]]) -> None:
    """Each arm's own bound at or below CEILING_USD; the run's total is not checked here (ADR-103 section 7.5)."""
    for arm in ARMS:
        if by_arm[arm]["_bound"] > CEILING_USD:
            raise Refused(
                f"the cost bound of arm {arm} USD {_usd(by_arm[arm]['_bound'])} is above the ceiling USD {CEILING_USD}"
            )


def _bound_line(by_arm: Mapping[str, Mapping[str, Any]], run_bound: Fraction) -> str:
    arms = ", ".join(f"arm {arm} USD {_usd(by_arm[arm]['_bound'])}" for arm in ARMS)
    return f"cost bound: {arms}, run USD {_usd(run_bound)}"


# ---------------------------------------------------------------------------- inputs


def round_systems(round_: int, notes_text: str) -> dict[str, str]:
    """The system prompt of each arm in round ``round_`` (1: ADR-103 section 4; 2: ADR-110 section 4)."""
    if round_ == 1:
        return {NEUTRAL: neutral_prompt(), NEUTRAL_KB: kb_prompt(notes_text)}
    if round_ == 2:
        return {NEUTRAL: neutral2_prompt(), NEUTRAL_KB: kb2_prompt(notes_text)}
    raise Refused(f"round {round_!r} is not one of {list(ROUNDS)}")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_kb_text(path: Path) -> tuple[str, str, list[str]]:
    """``(text, text_sha256, ['chunk_id@version', ...])`` of a kb_text.py file; Refused when it does not hold."""
    try:
        doc = json.loads(Path(path).read_bytes())
    except OSError:
        raise Refused(f"--kb-text {path} is not readable") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(f"--kb-text {path} is not JSON") from None
    if not isinstance(doc, dict) or not isinstance(doc.get("text"), str) or not isinstance(doc.get("text_sha256"), str):
        raise Refused(f"--kb-text {path} is not a note text file (no string 'text' and 'text_sha256')")
    text = doc["text"]
    if _sha256(text.encode("utf-8")) != doc["text_sha256"]:
        raise Refused(f"--kb-text {path}: text_sha256 is not the SHA-256 of its text")
    notes = doc.get("notes")
    if not isinstance(notes, list) or not notes:
        raise Refused(f"--kb-text {path} has no notes")
    if not all(isinstance(n, dict) and isinstance(n.get("chunk_id"), str) and _int(n.get("version")) is not None for n in notes):
        raise Refused(f"--kb-text {path}: every note needs a string chunk_id and an integer version")
    if not text.strip():
        raise Refused(f"--kb-text {path} has an empty text")
    return text, doc["text_sha256"], [f"{n['chunk_id']}@{n['version']}" for n in notes]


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
    text, text_sha, kb_notes = load_kb_text(args.kb_text)

    plan = plan_calls(episode_doc)
    if len(plan) > MAX_CALLS:
        raise Refused(f"the plan has {len(plan)} calls, above MAX_CALLS {MAX_CALLS}")
    split_of = {str(e["episode_id"]): str(e["split"]) for e in episode_doc["episodes"]}
    packs: dict[str, EvidencePack] = {}
    for eid in dict.fromkeys(c.episode_id for c in plan):
        card = cards.get(eid)
        if not isinstance(card, dict):
            raise Refused(f"episode {eid} of the plan has no card")
        if card.get("repeats") is None:
            raise Refused(f"the card of {eid} has no 'repeats'; build the cards with ai_review_eval.cards")
        try:
            packs[eid] = EvidencePack.model_validate(card)
        except ValidationError:
            raise Refused(f"the card of {eid} is not an EvidencePack") from None
    systems = round_systems(getattr(args, "round", 1), text)
    tokens = {(eid, arm): call_input_tokens(systems[arm], p) for arm in ARMS for eid, p in packs.items()}
    inputs = Inputs(
        episode_doc, packs, systems, tokens, split_of, _sha256(card_bytes), _sha256(episode_bytes), text_sha, kb_notes
    )
    return inputs, plan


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


def _recorded(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> int:
    """The planned calls that have a record."""
    return len({c.key for c in plan} & {record_key(r) for r in records})


# ---------------------------------------------------------------------------- the calls


def build_request(system: str, pack: EvidencePack) -> LlmRequest:
    """The product's AI review request with the arm's system prompt (ADR-103 D3)."""
    return LlmRequest(
        task=TASK,
        system=system,
        evidence=pack,
        output_schema=AiReviewVerdict,
        max_output_tokens=MAX_OUTPUT_TOKENS,
        timeout_s=TIMEOUT_SECONDS,
    )


async def ask(
    gateway: LlmGateway, system: str, pack: EvidencePack, *, tenant_id: str, greenhouse_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """ONE gateway request and its reading: ``(record fields, raw fields)``. LlmSchemaError is read here."""
    try:
        resp = await gateway.complete(build_request(system, pack), tenant_id=tenant_id, greenhouse_id=greenhouse_id)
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
    """Every planned call without a record, one after another, in plan order. Raises Stopped by the rules above."""
    done = {record_key(r) for r in progress.records}
    in_a_row = 0
    with open(verdicts_path, "a", encoding="utf-8") as vf, open(raw_path, "a", encoding="utf-8") as rf:
        for call in plan:
            if call.key in done:
                continue
            # Before EVERY call: the spend of every record of the verdict file (both arms) plus this call's bound.
            spent = spend(progress.records, inputs, price_input, price_output)
            bound = call_bound(inputs.tokens[(call.episode_id, call.arm)], price_input, price_output)
            if spent + bound > CEILING_USD:
                raise Stopped(
                    f"stopped: ceiling; recorded spend USD {_usd(spent)} (both arms) plus the next call's bound "
                    f"USD {_usd(bound)} would pass the ceiling USD {CEILING_USD} per run"
                )
            where = f"{call.episode_id} arm {call.arm} run {call.run}"
            try:
                fields, raw = await ask(
                    gateway, inputs.systems[call.arm], inputs.packs[call.episode_id],
                    tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                )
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


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--episodes", required=True, type=Path)
    p.add_argument("--cards", required=True, type=Path, help="the card file of ai_review_eval.cards; outside the repository")
    p.add_argument("--kb-text", required=True, type=Path, help="the note text file of kb_retest.kb_text")
    p.add_argument("--verdicts", required=True, type=Path)
    p.add_argument("--meta-out", required=True, type=Path)
    p.add_argument("--raw-out", required=True, type=Path, help="raw answers and reasons; outside the repository")
    p.add_argument("--dry-run", action="store_true", help="plan, estimate and cost bound per arm; no key, no call")
    p.add_argument("--resume", action="store_true", help="continue the same experiment")
    p.add_argument("--price-input", type=_price, default=Fraction(DEFAULT_PRICE_INPUT), help="USD per million input tokens")
    p.add_argument("--price-output", type=_price, default=Fraction(DEFAULT_PRICE_OUTPUT), help="USD per million output tokens")
    p.add_argument("--go", default=None, help="the go words; required for a live run, written to the meta")
    p.add_argument(
        "--round", type=int, choices=ROUNDS, default=1,
        help="1: the prompts of ADR-103 section 4 (default); 2: the prompts of ADR-110 section 4",
    )
    return p


def _main(args: argparse.Namespace, provider: LlmProvider | None, sleep: Sleep | None) -> int:
    started = datetime.now(UTC).isoformat()
    pin, pout = args.price_input, args.price_output
    ids = None if args.dry_run else _live_ids(args.go)
    _check_paths(args)
    inputs, plan = load_inputs(args)
    est = estimate(plan, inputs, pin, pout)
    by_arm = estimate_by_arm(plan, inputs, pin, pout)

    if args.dry_run:
        print(f"plan: {len(plan)} calls; " + "; ".join(f"arm {arm} {by_arm[arm]['calls']}" for arm in ARMS))
        for arm in ARMS:
            print(
                f"estimate: arm {arm} input {by_arm[arm]['input_tokens']} tokens at the factor {_factor_text()}, "
                f"output at most {by_arm[arm]['output_tokens']} tokens"
            )
        print(
            f"{_bound_line(by_arm, est['_bound'])} at {_num(pin)} / {_num(pout)} per million tokens; "
            f"ceiling USD {CEILING_USD} per run"
        )
        check_arm_bounds(by_arm)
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
        "prompt_versions": dict(PROMPT_VERSIONS_OF_ROUND[args.round]),
        "kb_text_sha256": inputs.kb_text_sha256,
        "arms": list(ARMS),
        "price_input": float(pin),
        "price_output": float(pout),
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "cards_sha256": inputs.cards_sha256,
        "episodes_sha256": inputs.episodes_sha256,
        "commit": commit,
    }
    earlier = _resume_meta(args, identity) if args.resume else None
    records, cut = read_resume_records(args.verdicts) if args.resume else ([], None)
    # Each arm's own bound, from no spend; the run's bound and the spend are only printed.
    check_arm_bounds(by_arm)
    # One pack per episode, the same in both arms: the guard sees every pack that is sent.
    check_egress_all(
        plan, ai_run.ArmPacks(inputs.packs),  # type: ignore[arg-type]
        tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len,
    )
    try:
        gateway = LlmGateway(settings, provider=provider) if sleep is None else LlmGateway(settings, provider=provider, sleep=sleep)
    except LlmConfigError:
        raise Refused("LLM_PROVIDER names a provider the gateway does not support; nothing was called") from None
    print(
        f"{_bound_line(by_arm, est['_bound'])}; recorded spend USD {_usd(spend(records, inputs, pin, pout))}; "
        f"ceiling USD {CEILING_USD} per run",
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
            "round": args.round,
            "kb_notes": list(inputs.kb_notes),
            "tracked_changes_at_run": tracked_changes,
            "ceiling_usd": CEILING_USD,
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
                "input": sum(record_tokens(r, inputs)[0] for r in recs),  # type: ignore[arg-type]
                "output": sum(record_tokens(r, inputs)[1] for r in recs),  # type: ignore[arg-type]
                "records_without_counts": sum(1 for r in recs if _without_counts(r)),
            },
            "spend_usd": round(float(spend(recs, inputs, pin, pout)), 6),  # type: ignore[arg-type]
            "by_arm": {
                arm: {
                    "input": sum(record_tokens(r, inputs)[0] for r in arm_recs[arm]),  # type: ignore[arg-type]
                    "output": sum(record_tokens(r, inputs)[1] for r in arm_recs[arm]),  # type: ignore[arg-type]
                    "spend_usd": round(float(spend(arm_recs[arm], inputs, pin, pout)), 6),  # type: ignore[arg-type]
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
