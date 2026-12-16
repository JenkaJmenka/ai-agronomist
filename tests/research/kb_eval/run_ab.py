"""The A/B runner of the KB keep-gate (ADR-072 sections 3, 4.3 to 4.6 and 6; ADR-066 sections 9.1 and 10; task KB-11).

For every test episode it asks the agronomist's model once in arm ``no_kb`` and once in arm ``kb`` on
the same alert card, checks each answer by the citation rules and appends one record per call in the
shape the scorer reads (``score.py``). The prompt is the pre-registered one of ADR-072 section 4.4 as
amended by ADR-074 section 2.1 (version ``kb-eval-2026-12-16.1``: the base gains an answer-format block
that names every key of the answer and says that an item of ``checks`` has only ``text`` and
``chunk_ids``).

    python -m tests.research.kb_eval.run_ab --episodes FILE --retrieval FILE --cards FILE \\
        --verdicts FILE --meta-out FILE --raw-out FILE [--m5-sheet FILE] [--dry-run] [--pilot] [--resume]

``--dry-run`` needs no key, builds no provider and prints the planned calls, characters and estimated
input tokens per arm. A live run needs ``KB_EVAL_LIVE=1``, ``ANTHROPIC_API_KEY`` and the site's real ids
in ``KB_EVAL_TENANT_ID`` and ``KB_EVAL_GREENHOUSE_ID``; the caps, the embedder of the retrieval file, the
model line of the agent file and the egress guard on every card of the plan are all checked before the
first call. Calls go one after another through ``LlmGateway`` only (the precedent is
``tests/research/f2_mapping/run_eval.py``). A failed call writes no record; ``--resume`` makes it again.

The estimate counts, per call, the system prompt and the card JSON (``est_input_tokens``) plus the tool
the gateway sends with every call (ADR-073 C4): the JSON schema of ``AlertCheck`` at CHARS_PER_TOKEN
characters a token plus TOOL_OVERHEAD_TOKENS for the tool instruction and the provider's own tool text
(``tool_overhead_tokens``). Their sum is ``est_billed_input_tokens``. ADR-074 D4: that sum times
INPUT_TOKEN_FACTOR_PERCENT / 100, rounded up, is ``est_scaled_input_tokens`` (the input tokens measured in
the first pilot of KB-13 were up to 1.62 times the billed estimate), and the token cap
MAX_EST_INPUT_TOKENS is compared with the scaled figure. The answer cap is MAX_OUTPUT_TOKENS per call.

The run meta (``--meta-out``) is written before the first call and again when the calls end, also when
the run stops itself or is interrupted. Its identity is IDENTITY_KEYS (pilot, model, prompt version,
embedder, limits, the SHA-256 of the card, retrieval and episode files, the commit). ``--resume``
continues only the same experiment (ADR-073 C1, C2): an existing meta must be a JSON object whose
identity equals the current one; without a meta, ``--verdicts`` and ``--raw-out`` must be empty or
missing. Otherwise the resume is refused before any call and every file keeps its bytes.

A run stops itself (ADR-073 C3) on an error that is not an ``LlmError``, on ``LlmConfigError`` or
``LlmDisabled``, on HTTP 401 or 403, and after MAX_CONSECUTIVE_FAILED failed calls in a row; a written
record sets that count back to zero. The records so far are kept and ``--resume`` continues.

Results go to stdout, one line each: the dry run's estimate (per arm, the tool overhead, the estimated
input tokens at the measured factor, the output bound ``output: at most <o> tokens (<c> calls of at most
<MAX_OUTPUT_TOKENS>)``, the caps and, last, the bound with form retries ``form retries: at most <r> of at most
<MAX_FORM_RETRIES>; ...``), the pilot lines and ``<n> calls failed; run again with --resume``.
A pilot that was not stopped prints three kinds of lines (ADR-074 D5): per arm the share lost to form
(``pilot arm <arm>: <lost> of <n> records lost to form (...)``), per arm the records at the output cap
(``pilot arm <arm>: <k> of <n> records at the output cap of <MAX_OUTPUT_TOKENS> tokens``, reported only),
and one ``pilot form check: PASS`` or ``pilot form check: FAIL (<reasons>)`` by pilot_form_check. The
check changes no exit code. A normal run prints no pilot line. Every other message (refusals,
``call failed:``, ``stopped:``, the measured against estimated input tokens, the M5 sheet and completion
lines) goes to stderr. No message holds the text of an exception or the value of an environment variable.

Answers with unknown keys under ``checks`` (ADR-075): when the gateway rejects an answer, the runner removes
every key that is not a field of ``Check`` from each object of the top-level list ``checks``
(drop_unknown_check_keys) and, when at least one key was removed, judges what is left by the unchanged
rules; otherwise the record is ``schema`` as before. The rule is the same in both arms and knows no arm.
A removed key's value is thrown away: never a citation, never support. ``--raw-out`` keeps the answer as
the model wrote it. The run meta names the rule in ``answer_reading`` and counts per arm in
``dropped_check_keys`` (``records``, ``evidence_refs``, ``other``, ``not_schema``), recomputed from the
files at every write so that a resume covers every segment; every live run prints the same counts on
stderr, one ``dropped keys arm <arm>: ...`` line per arm. A key name other than ``evidence_refs`` is
counted as ``other`` and written nowhere but ``--raw-out``. The M5 sheet reads answers the same way.
ADR-075 section 10: the drop rule runs only on an answer the gateway's validation rejected; an answer the
model wrote as text without calling the tool is ``schema`` whatever its text holds, and stderr names it
with ``not a validated tool answer: <episode_id> arm <arm> run <n>; stored as schema``. A line of
``--raw-out`` that is not JSON (cut off by a kill or a full disk) is skipped by the meta and the M5 sheet
and reported on stderr as ``raw-out: skipped lines that are not JSON: <n>``.

One retry on a lost form (ADR-076): when the reading of a call's first answer ends with reason ``schema``
and its output is below MAX_OUTPUT_TOKENS (wants_form_retry, which knows no arm), the runner sends the
identical request object once more, directly; the second answer is read by the same rules and is final,
whatever it is (never a third request). A retry that fails keeps the first answer; a fatal cause still
stops the run after that record is written. ``--raw-out`` keeps both answers (``attempt`` 1 and 2, the
first answer's tokens on the second line, ``retry_failed`` or ``retry_skipped`` when there was no second
answer); the verdict record is the stored answer's. The run meta names the rule in ``form_retry_rule`` and
counts per arm in ``form_retry`` (first-try and final losses, retries, failed and skipped retries, the
first answers' tokens), from the files at every write; every live run prints one ``form retry arm <arm>:
...`` line per arm on stderr. At most MAX_FORM_RETRIES retries per run, counted over every segment; after
that a lost answer is stored without a retry and stderr says so once. Before the first call the plan's
scaled estimate plus that of its largest calls, one per possible retry, is checked against
MAX_EST_INPUT_TOKENS_WITH_RETRIES. Since one reader reads both attempts inside the call's ``try``, an
exception raised while the first answer is read (by judge or drop_unknown_check_keys) stops the run with
exit 3 and a ``stopped: unexpected ...`` line, the meta written (before ADR-076 it went up uncaught;
ADR-076 A5). A process killed between a retried call's raw lines and its verdict line leaves one paid retry
that a ``--resume`` does not count toward MAX_FORM_RETRIES, since the counts read only keys with a verdict
record (ADR-076 section 8 item 6).

Exit codes: 0 every planned call has a record (or a dry run); 1 the run reached its end and some
calls failed, run again with ``--resume``; 2 refused, nothing was called, or the egress guard stopped
the run; 3 the run stopped itself, the records so far are kept, read the ``stopped:`` line.

Cards, raw answers, the M5 sheet and pilot records hold channel levels or free model text: their paths
must lie outside the repository (ADR-072 D8). ``--verdicts`` holds no claim text and no card value; the
run meta holds no key and no real id. Nothing under ``src/`` imports this module.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import math
import os
import random
import sys
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from types import TracebackType
from typing import Any

from pydantic import ValidationError

from src.api.services.kb.citations import (
    CANNOT_TELL,
    NO_CLAIM,
    SCHEMA,
    UNKNOWN_CITATION,
    UNKNOWN_EVIDENCE_REF,
    VERDICTS_NEEDING_A_CLAIM,
    AlertCheck,
    Check,
    Claim,
    validate_alert_check,
)
from src.api.services.kb.retrieve import RetrievalResult, RetrievedItem
from src.api.services.llm.errors import (
    EgressViolation,
    LlmConfigError,
    LlmDisabled,
    LlmError,
    LlmHttpError,
    LlmSchemaError,
)
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack, LlmProvider, LlmRequest
from tests.research.kb_eval import gitinfo, score
from tests.research.product.run_real_data_recheck import inside_repository

REPO_ROOT = Path(__file__).resolve().parents[3]
AGENT_FILE = REPO_ROOT / ".claude" / "agents" / "agronomist.md"

PROMPT_VERSION = "kb-eval-2026-12-16.1"

# ADR-072 section 4.4 as amended by ADR-074 section 2.1 (block "Base, both arms"), word for word and line
# for line: the base of ADR-072 unchanged, an empty line, then the answer-format block of ADR-074 D1.
BASE_PROMPT = """\
You are an AI greenhouse agronomist. You are an AI, not a human agronomist.
You check one alert that a detector of a greenhouse monitoring system raised.

The user message is one alert card as JSON. Every item of the card has a reference `ref`
(ev1, ev2, ...). The card holds summaries only.

Give one verdict:
- plausible_fault: the evidence supports a real sensor or equipment fault.
- likely_false_alarm: the evidence supports normal greenhouse behaviour.
- cannot_tell: the evidence does not decide. Choose it whenever you are not sure.

Rules:
1. Use only facts that are in the card or in the knowledge chunks, if any are given below.
   Never invent a reading, a setpoint or a number.
2. Give each reason as one claim. Name in `evidence_refs` the card items the claim uses.
3. `checks` are things a person should look at.
4. `kb_gap` is one sentence on knowledge you needed and did not have, or null."""
BASE_PROMPT += """

Answer format. The answer is one object with exactly these four keys:
- `verdict`: one of the three words above.
- `claims`: a list, which may be empty. Each item has exactly these keys: `text`, `chunk_ids`, `evidence_refs`.
- `checks`: a list, which may be empty. Each item has exactly these keys: `text`, `chunk_ids`.
- `kb_gap`: one sentence, or null.
An item of `checks` has no `evidence_refs`: only an item of `claims` names card items.
`text` is a string. `chunk_ids` and `evidence_refs` are lists of strings.
Give every key named here and no other key, at any level. An answer with another key is rejected."""

NO_KB_TAIL = """\
No knowledge chunks are given. `chunk_ids` is an empty list in every claim and every check."""

KB_TAIL = """\
Knowledge chunks follow. Each starts with its citation in square brackets. They are unreviewed drafts.
Every claim and every check must name in `chunk_ids` at least one citation, copied exactly, of a chunk
that supports it. Do not make a claim that no chunk supports. If no claim is left, answer cannot_tell."""

# ADR-074 D2 and D3: the answer cap per call and the wait per request (twice the cap, twice the wait).
MAX_OUTPUT_TOKENS = 4096
TIMEOUT_SECONDS = 240.0
MAX_RETRIES = 2
# The hard caps of ADR-072 section 6 as amended by ADR-074 section 3, checked before the first call of
# every live run. MAX_EST_INPUT_TOKENS is compared with est_scaled_input_tokens (ADR-074 D4).
MAX_CALLS = 210
MAX_EST_INPUT_TOKENS = 3300000
# Measured input tokens over the billed estimate in the first pilot of KB-13, the larger of the two arms
# (1.62 no_kb, 1.51 kb), ADR-074 section 3. In percent, so the scaled estimate stays integer arithmetic.
INPUT_TOKEN_FACTOR_PERCENT = 162
# ADR-072 section 4.6 and K6: the largest share of an arm's records that may be lost to form; the same
# value as gate.FORM_LOST_MAX (gate.py is not imported here). Read by pilot_form_check (ADR-074 D5).
FORM_LOST_MAX = Fraction(1, 5)
CHARS_PER_TOKEN = 4
# ADR-073 C4: per call, beyond the JSON schema of AlertCheck, the tool instruction, the tool's name and
# description and the provider's own text for tool use. Typed, not measured; the pilot measures it.
TOOL_OVERHEAD_TOKENS = 600
# ADR-073 C3: failed calls in a row after which the run stops itself, and the statuses that stop it at once.
MAX_CONSECUTIVE_FAILED = 3
FATAL_HTTP_STATUS = (401, 403)
# ADR-073 C1: the meta values that name one experiment; --resume refuses when any of them differs.
IDENTITY_KEYS = (
    "pilot",
    "model",
    "prompt_version",
    "embedder_model_id",
    "limits",
    "cards_sha256",
    "retrieval_sha256",
    "episodes_sha256",
    "commit",
)
FORM_REASONS = ("schema", "uncited_claim", "unknown_citation", "unknown_evidence_ref")
LIVE_ENV = "KB_EVAL_LIVE"
KEY_ENV = "ANTHROPIC_API_KEY"
ID_ENV = ("KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID")
VOYAGE_PREFIX = "voyage:"
TASK = "f1_explain"
ARMS = ("no_kb", "kb")
PILOT_PER_LABEL = 2
M5_SAMPLE = 20
# ADR-075 D4: the name of the reading rule in the run meta; not an identity key.
ANSWER_READING = "drop-unknown-check-keys.1"
# ADR-075 section 3.3: a key name is model text, so only this name is ever written; every other dropped
# key is counted under DROPPED_OTHER.
DROPPED_NAMED = ("evidence_refs",)
DROPPED_OTHER = "other"
# ADR-076 D5: the name of the retry rule in the run meta; not an identity key (the commit is one).
FORM_RETRY_RULE = "retry-once-on-schema.1"
# ADR-076 section 6.1: form retries per run, over all segments; after it, an answer lost to schema is stored
# without a retry and the run goes on.
MAX_FORM_RETRIES = 95
# ADR-076 section 6.2: the cap on the scaled estimate of the plan plus that of its retry_bound retries.
MAX_EST_INPUT_TOKENS_WITH_RETRIES = 5800000

EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_REFUSED = 2
EXIT_STOPPED = 3


class Refused(Exception):
    """The run cannot start or must stop; the message is one line and holds no key and no real id."""


class Stopped(Exception):
    """The run stopped itself (ADR-073 C3). ``cause`` is the runner's own text, never an exception's."""

    def __init__(self, cause: str) -> None:
        super().__init__(cause)
        self.cause = cause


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
    retrieval_doc: dict[str, Any]
    cards_meta: dict[str, Any]
    cards_sha256: str
    packs: dict[str, EvidencePack]
    retrieved: dict[str, RetrievalResult]
    retrieval_sha256: str
    episodes_sha256: str
    # The episode file's seed, checked as an int when --m5-sheet is given (ADR-073 C5), else None.
    seed: int | None = None


@dataclass
class Progress:
    """What the calls of this segment did; filled while they run, read when the meta is written."""

    failed: dict[str, int]
    models: set[str]


# ---------------------------------------------------------------------------- plan


def plan_calls(episode_doc: Mapping[str, Any], *, pilot: bool) -> list[Call]:
    """Normal: run 1 of every test episode in file order and arm order, then run 2 of the repeats.

    Pilot: the first PILOT_PER_LABEL development episodes of each label by onset, run 1 of both arms,
    in file order. A pilot never holds a test episode.
    """
    episodes = list(episode_doc["episodes"])
    if pilot:
        chosen: set[str] = set()
        by_label: dict[str, list[Mapping[str, Any]]] = {}
        for ep in episodes:
            if ep["split"] == "dev":
                by_label.setdefault(ep["label"], []).append(ep)
        for group in by_label.values():
            group.sort(key=lambda e: (e["onset"], e["episode_id"]))
            chosen.update(e["episode_id"] for e in group[:PILOT_PER_LABEL])
        return [
            Call(ep["episode_id"], arm, 1) for ep in episodes if ep["episode_id"] in chosen for arm in ep["arm_order"]
        ]
    test = [ep for ep in episodes if ep["split"] == "test"]
    plan = [Call(ep["episode_id"], arm, 1) for ep in test for arm in ep["arm_order"]]
    plan += [Call(ep["episode_id"], arm, 2) for ep in test if ep.get("repeat") for arm in ep["arm_order"]]
    return plan


# ---------------------------------------------------------------------------- prompt


def system_prompt(arm: str, retrieved: RetrievalResult) -> str:
    """BASE_PROMPT, an empty line, then the arm's tail; arm kb adds each retrieved chunk in order."""
    if arm == "no_kb":
        return f"{BASE_PROMPT}\n\n{NO_KB_TAIL}"
    if arm != "kb":
        raise ValueError(f"unknown arm {arm!r}")
    parts = [BASE_PROMPT, KB_TAIL]
    parts += [f"[{item.citation}] {item.title}\n{item.body}" for item in retrieved.items]
    return "\n\n".join(parts)


def tool_overhead_tokens_per_call() -> int:
    """ADR-073 C4: the tokens every call carries beyond its system prompt and card (the tool it sends)."""
    return math.ceil(len(json.dumps(AlertCheck.model_json_schema())) / CHARS_PER_TOKEN) + TOOL_OVERHEAD_TOKENS


def estimate(plan: Sequence[Call], inputs: Inputs) -> dict[str, dict[str, int]]:
    """Per arm and in total: calls, sum and largest of (system prompt + card JSON) characters, tokens.

    ``est_input_tokens`` counts the system prompt and the card; ``tool_overhead_tokens`` is the calls times
    tool_overhead_tokens_per_call(); ``est_billed_input_tokens`` is their sum. ``est_scaled_input_tokens``
    is that sum times INPUT_TOKEN_FACTOR_PERCENT / 100, rounded up in integer arithmetic (ADR-074 D4), and
    is what the cap reads.
    """
    out: dict[str, dict[str, int]] = {}
    card_chars = {eid: len(pack.to_json()) for eid, pack in inputs.packs.items()}
    per_call = tool_overhead_tokens_per_call()
    for name in (*ARMS, "total"):
        sizes = [
            len(system_prompt(c.arm, inputs.retrieved[c.episode_id])) + card_chars[c.episode_id]
            for c in plan
            if name == "total" or c.arm == name
        ]
        total = sum(sizes)
        est_input = math.ceil(total / CHARS_PER_TOKEN)
        overhead = len(sizes) * per_call
        billed = est_input + overhead
        out[name] = {
            "calls": len(sizes),
            "chars_sum": total,
            "chars_max": max(sizes, default=0),
            "est_input_tokens": est_input,
            "tool_overhead_tokens": overhead,
            "est_billed_input_tokens": billed,
            "est_scaled_input_tokens": -(-billed * INPUT_TOKEN_FACTOR_PERCENT // 100),
        }
    return out


def _factor_text() -> str:
    """INPUT_TOKEN_FACTOR_PERCENT as a factor with two decimals (162 -> ``1.62``), without a float."""
    return f"{INPUT_TOKEN_FACTOR_PERCENT // 100}.{INPUT_TOKEN_FACTOR_PERCENT % 100:02d}"


def _print_estimate(est: Mapping[str, Mapping[str, int]]) -> None:
    for name, e in est.items():
        print(
            f"{name}: calls {e['calls']}, characters sum {e['chars_sum']}, largest {e['chars_max']}, "
            f"estimated input tokens {e['est_input_tokens']}"
        )
    for name, e in est.items():
        print(
            f"{name}: tool overhead {e['tool_overhead_tokens']} tokens, "
            f"estimated billed input tokens {e['est_billed_input_tokens']}"
        )
    for name, e in est.items():
        print(
            f"{name}: estimated input tokens at the measured factor {_factor_text()}: "
            f"{e['est_scaled_input_tokens']}"
        )
    t = est["total"]
    print(
        f"output: at most {t['calls'] * MAX_OUTPUT_TOKENS} tokens "
        f"({t['calls']} calls of at most {MAX_OUTPUT_TOKENS})"
    )
    print(
        f"caps: calls {t['calls']} of at most {MAX_CALLS}; estimated input tokens at the measured factor "
        f"{t['est_scaled_input_tokens']} of at most {MAX_EST_INPUT_TOKENS}"
    )


def check_caps(est: Mapping[str, Mapping[str, int]]) -> None:
    t = est["total"]
    if t["calls"] > MAX_CALLS:
        raise Refused(f"{t['calls']} planned calls exceed MAX_CALLS={MAX_CALLS}; nothing was called")
    if t["est_scaled_input_tokens"] > MAX_EST_INPUT_TOKENS:
        raise Refused(
            f"{t['est_scaled_input_tokens']} estimated input tokens at the measured factor exceed "
            f"MAX_EST_INPUT_TOKENS={MAX_EST_INPUT_TOKENS}; nothing was called"
        )


def retry_bound(plan: Sequence[Call], inputs: Inputs) -> dict[str, int]:
    """ADR-076 section 6: the most the form retries can add to a plan.

    ``retries``: min(MAX_FORM_RETRIES, planned calls). ``est_scaled_input_tokens``: the plan's scaled
    estimate plus the ``retries`` largest scaled estimates of single planned calls (each through estimate
    alone). ``output_tokens``: (calls + retries) * MAX_OUTPUT_TOKENS.
    """
    calls = len(plan)
    retries = min(MAX_FORM_RETRIES, calls)
    # ADR-076 A7 (review note F6): one figure per distinct (episode_id, arm), each from inputs that hold only
    # that call's pack, so a pack is serialised a bounded number of times; runs 1 and 2 send the same request.
    per_pair: dict[tuple[str, str], int] = {}
    for c in plan:
        pair = (c.episode_id, c.arm)
        if pair not in per_pair:
            only = dataclasses.replace(inputs, packs={c.episode_id: inputs.packs[c.episode_id]})
            per_pair[pair] = estimate([c], only)["total"]["est_scaled_input_tokens"]
    singles = sorted((per_pair[(c.episode_id, c.arm)] for c in plan), reverse=True)
    scaled = estimate(plan, inputs)["total"]["est_scaled_input_tokens"] + sum(singles[: max(retries, 0)])
    return {"retries": retries, "est_scaled_input_tokens": scaled, "output_tokens": (calls + retries) * MAX_OUTPUT_TOKENS}


def _print_retry_bound(bound: Mapping[str, int]) -> None:
    print(
        f"form retries: at most {bound['retries']} of at most {MAX_FORM_RETRIES}; with them, estimated input tokens "
        f"at the measured factor {bound['est_scaled_input_tokens']} of at most {MAX_EST_INPUT_TOKENS_WITH_RETRIES}, "
        f"output at most {bound['output_tokens']} tokens"
    )


def check_retry_cap(bound: Mapping[str, int]) -> None:
    """ADR-076 section 6.2: checked after check_caps, before the first call of every live run."""
    s = bound["est_scaled_input_tokens"]
    if s > MAX_EST_INPUT_TOKENS_WITH_RETRIES:
        raise Refused(
            f"{s} estimated input tokens at the measured factor with retries exceed "
            f"MAX_EST_INPUT_TOKENS_WITH_RETRIES={MAX_EST_INPUT_TOKENS_WITH_RETRIES}; nothing was called"
        )


def wants_form_retry(reason: str | None, output_tokens: Any) -> bool:
    """ADR-076 D2: True exactly when the reading of a first answer ended with ``schema`` below the answer cap.

    Only ``schema`` (both origins: tool input that fails validation after the drop rule, and text outside
    the tool); never ``uncited_claim``, ``unknown_citation``, ``unknown_evidence_ref`` or ``no_claim``; never
    an answer whose output_tokens is an int (not a bool) at or above MAX_OUTPUT_TOKENS. None and any other
    non-integer count as below the cap. The function knows no arm, no episode and no answer text.
    """
    if reason != SCHEMA:
        return False
    at_cap = isinstance(output_tokens, int) and not isinstance(output_tokens, bool) and output_tokens >= MAX_OUTPUT_TOKENS
    return not at_cap


# ---------------------------------------------------------------------------- answers


def judge_no_kb(answer: AlertCheck, refs: set[str]) -> tuple[str, str | None]:
    """ADR-072 section 4.3: the three rules of arm no_kb, in this order."""
    if any(c.chunk_ids for c in answer.claims) or any(c.chunk_ids for c in answer.checks):
        return CANNOT_TELL, UNKNOWN_CITATION
    if any(ref not in refs for claim in answer.claims for ref in claim.evidence_refs):
        return CANNOT_TELL, UNKNOWN_EVIDENCE_REF
    if answer.verdict in VERDICTS_NEEDING_A_CLAIM and not answer.claims:
        return CANNOT_TELL, NO_CLAIM
    return answer.verdict, None


def cited_of(answer: AlertCheck | None, retrieved: RetrievalResult) -> list[dict[str, Any]]:
    """Distinct citations of the claims and checks that are in the retrieved set, in order of first use."""
    if answer is None:
        return []
    by_citation: dict[str, RetrievedItem] = {item.citation: item for item in retrieved.items}
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for chunk_ids in [c.chunk_ids for c in answer.claims] + [c.chunk_ids for c in answer.checks]:
        for citation in chunk_ids:
            if citation in seen or citation not in by_citation:
                continue
            seen.add(citation)
            item = by_citation[citation]
            out.append(
                {
                    "citation": citation,
                    "collection": item.collection,
                    "review_status": item.review_status,
                    "licence_status": item.licence_status,
                }
            )
    return out


def judge(
    arm: str, raw_text: str, pack: EvidencePack, retrieved: RetrievalResult
) -> tuple[str, str | None, list[dict[str, Any]]]:
    """``(verdict, reason, cited)`` of one parsed answer."""
    refs = set(pack.refs())
    if arm == "kb":
        checked = validate_alert_check(
            raw_text,
            retrieved=retrieved,
            evidence_refs=refs,
            allow_unreviewed=True,
            allow_unchecked_licence=True,
        )
        return checked.verdict, checked.reason, cited_of(checked.answer, retrieved)
    try:
        answer = AlertCheck.model_validate_json(raw_text)
    except ValidationError:
        return CANNOT_TELL, SCHEMA, []
    verdict, reason = judge_no_kb(answer, refs)
    return verdict, reason, []


def drop_unknown_check_keys(raw_text: str) -> tuple[str, dict[str, int]]:
    """ADR-075 section 3.1: ``(text, counts)``, the answer without the unknown keys of its check items.

    For every object in the top-level list ``checks``, every key that is not a field of ``Check`` (read
    from ``Check.model_fields``) is removed with its value and counted: under its own name when the name is
    in DROPPED_NAMED, else under DROPPED_OTHER. ``counts`` always has exactly those keys. Nothing else is
    touched: no top-level key, no item of ``claims``, no value of a kept key, no item that is not an
    object. When the text is not JSON, not an object, or its ``checks`` is missing or not a list, or when no
    key is removed, the very string given comes back with all counts zero; otherwise the JSON of the
    cleaned document.

    ADR-075 D2: the value of a removed key is thrown away; it is never a citation, never support for a
    claim and never checked against the card. The function knows no arm, no episode and no card.
    """
    counts = dict.fromkeys((*DROPPED_NAMED, DROPPED_OTHER), 0)
    try:
        doc = json.loads(raw_text)
    except (TypeError, ValueError, RecursionError):
        return raw_text, counts
    if not isinstance(doc, dict) or not isinstance(doc.get("checks"), list):
        return raw_text, counts
    kept = Check.model_fields
    for entry in doc["checks"]:
        if not isinstance(entry, dict):
            continue
        for name in [k for k in entry if k not in kept]:
            del entry[name]
            counts[name if name in DROPPED_NAMED else DROPPED_OTHER] += 1
    if sum(counts.values()) == 0:
        return raw_text, counts
    return json.dumps(doc), counts


# ---------------------------------------------------------------------------- inputs


def _load_json(path: Path, what: str) -> tuple[Any, bytes]:
    """The parsed document and the bytes it was parsed from (their SHA-256 goes into the run meta)."""
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError as exc:
        raise Refused(f"{what} {path} does not exist") from exc
    try:
        return json.loads(data.decode("utf-8")), data
    except json.JSONDecodeError as exc:
        raise Refused(f"{what} {path} is not JSON ({exc.msg})") from exc


def load_inputs(args: argparse.Namespace, *, pilot: bool) -> tuple[Inputs, list[Call]]:
    episode_doc, episode_bytes = _load_json(args.episodes, "episode file")
    retrieval_doc, retrieval_bytes = _load_json(args.retrieval, "retrieval file")
    seed: int | None = None
    if args.m5_sheet is not None:
        seed = episode_doc.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            raise Refused("the episode file's seed is missing or not an integer; --m5-sheet needs it")
    try:
        cards_bytes = Path(args.cards).read_bytes()
    except FileNotFoundError as exc:
        raise Refused(f"card file {args.cards} does not exist") from exc
    try:
        cards_doc = json.loads(cards_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Refused(f"card file {args.cards} is not JSON") from exc

    cards_meta = cards_doc.get("meta") or {}
    episodes_sha = (episode_doc.get("source") or {}).get("tenant_sha256")
    if cards_meta.get("tenant_sha256") != episodes_sha:
        raise Refused("the card file's meta.tenant_sha256 differs from the episode file's source.tenant_sha256")

    plan = plan_calls(episode_doc, pilot=pilot)
    plan_ids = list(dict.fromkeys(c.episode_id for c in plan))
    cards = cards_doc.get("cards") or {}
    queries = retrieval_doc.get("queries") or []
    index = retrieval_doc.get("episodes") or {}
    no_card = [eid for eid in plan_ids if eid not in cards]
    no_query = [eid for eid in plan_ids if not isinstance(index.get(eid), int) or not 0 <= index[eid] < len(queries)]
    if no_card:
        raise Refused(f"{len(no_card)} episode(s) of the plan have no card, first {no_card[0]}")
    if no_query:
        raise Refused(f"{len(no_query)} episode(s) of the plan have no query, first {no_query[0]}")

    packs: dict[str, EvidencePack] = {}
    retrieved: dict[str, RetrievalResult] = {}
    for eid in plan_ids:
        try:
            packs[eid] = EvidencePack.model_validate(cards[eid])
        except ValidationError as exc:
            raise Refused(f"the card of {eid} is not an EvidencePack ({exc.error_count()} error(s))") from None
        try:
            retrieved[eid] = RetrievalResult.model_validate(queries[index[eid]]["result"])
        except (ValidationError, KeyError, TypeError):
            raise Refused(f"the query of {eid} holds no valid RetrievalResult") from None
    inputs = Inputs(
        episode_doc=episode_doc,
        retrieval_doc=retrieval_doc,
        cards_meta=cards_meta,
        cards_sha256=hashlib.sha256(cards_bytes).hexdigest(),
        packs=packs,
        retrieved=retrieved,
        retrieval_sha256=hashlib.sha256(retrieval_bytes).hexdigest(),
        episodes_sha256=hashlib.sha256(episode_bytes).hexdigest(),
        seed=seed,
    )
    return inputs, plan


def read_model(path: Path) -> str:
    """The value of the ``model:`` line of the agent file's frontmatter, read at run time."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError as exc:
        raise Refused(f"agent file {path} does not exist") from exc
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            if line.strip() == "---":
                break
            if line.startswith("model:"):
                value = line[len("model:"):].strip().strip("'\"")
                if value:
                    return value
    raise Refused(f"agent file {path} has no 'model:' line in its frontmatter")


def _live_ids() -> tuple[str, str]:
    """Check the switch, the key and both ids; name a missing variable, never a value."""
    if os.environ.get(LIVE_ENV) != "1":
        raise Refused(f"a live run is a paid call and needs {LIVE_ENV}=1; use --dry-run for the free estimate")
    if not os.environ.get(KEY_ENV, "").strip():
        raise Refused(f"{KEY_ENV} is not set")
    for name in ID_ENV:
        if not os.environ.get(name, "").strip():
            raise Refused(f"{name} is not set (the egress guard needs the site's real ids)")
    return os.environ[ID_ENV[0]].strip(), os.environ[ID_ENV[1]].strip()


def _check_paths(args: argparse.Namespace) -> None:
    named = [("--cards", args.cards), ("--raw-out", args.raw_out)]
    if args.m5_sheet is not None:
        named.append(("--m5-sheet", args.m5_sheet))
    if args.pilot:
        named += [("--verdicts", args.verdicts), ("--meta-out", args.meta_out)]
    for flag, path in named:
        if inside_repository(Path(path)):
            raise Refused(f"{flag} {path} lies inside the repository; it holds channel levels or model text")


def _non_empty(path: Path) -> bool:
    return Path(path).is_file() and Path(path).stat().st_size > 0


def read_records(path: Path) -> list[dict[str, Any]]:
    if not Path(path).is_file():
        return []
    out: list[dict[str, Any]] = []
    for lineno, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            raise Refused(f"{path}:{lineno} is not JSON") from None
        out.append(rec)
    return out


def read_raw_records(path: Path) -> tuple[list[dict[str, Any]], int]:
    """ADR-075 section 10.2: the lines of ``--raw-out`` that parse as a JSON object, in order, and the
    number of non-blank lines that do not (not JSON, or JSON that is not an object).

    A missing file gives ``([], 0)``. Never raises Refused: a raw line cut off by a kill or a full disk
    has no record (the raw line is written before the verdict line) and --resume makes that call again.
    """
    if not Path(path).is_file():
        return [], 0
    out: list[dict[str, Any]] = []
    skipped = 0
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except (ValueError, RecursionError):
            skipped += 1
            continue
        if not isinstance(rec, dict):
            skipped += 1
            continue
        out.append(rec)
    return out, skipped


def _ends_without_newline(path: Path) -> bool:
    """True when ``path`` is a file that is not empty and whose last byte is not a newline."""
    p = Path(path)
    if not p.is_file() or p.stat().st_size == 0:
        return False
    with open(p, "rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) != b"\n"


def _rejected_by_validation(exc: LlmSchemaError) -> bool:
    """True exactly when ``exc`` is the gateway's validation failure for the schema the runner asks for.

    ADR-075 section 10.1: LlmSchemaError has two origins, the gateway's validation of the tool input and
    the provider when the model wrote text and called no tool; only the first gets the drop rule. The
    exception has no field for its origin, so its message is compared with the gateway's message for
    AlertCheck. str(exc) holds no model text (errors.py: raw_text is not part of str(exc)). Any other
    message is read strictly, so a changed message turns the drop rule off and never on. The message is
    compared only: never printed, stored or put into a message.
    """
    return str(exc) == f"answer does not match {AlertCheck.__name__}"


def _key(rec: Mapping[str, Any]) -> tuple[str, str, int]:
    return (rec["episode_id"], rec["arm"], rec["run"])


def check_egress_all(plan: Sequence[Call], inputs: Inputs, *, tenant_id: str, greenhouse_id: str, max_series_len: int) -> None:
    """Every card of the plan through the egress guard against the real ids; refuse on the first violation."""
    for eid in dict.fromkeys(c.episode_id for c in plan):
        try:
            check_egress(
                inputs.packs[eid].to_json(),
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                max_series_len=max_series_len,
                pack_type=EvidencePack,
            )
        except EgressViolation as exc:
            raise Refused(f"the card of {eid} fails the egress guard, rule {exc.rule}; no call was made") from None


# ---------------------------------------------------------------------------- the run


async def _run_calls(
    plan: Sequence[Call],
    inputs: Inputs,
    gateway: LlmGateway,
    *,
    tenant_id: str,
    greenhouse_id: str,
    done: set[tuple[str, str, int]],
    verdicts_path: Path,
    raw_path: Path,
    progress: Progress,
    form_retries_before: int = 0,
) -> None:
    """Make every planned call that has no record yet, one after another; fill ``progress`` as they go.

    Raises Refused on an egress violation and Stopped by the rules of ADR-073 C3. No message built here
    holds the text of an exception: only class names, HTTP statuses, file names and line numbers.
    ``form_retries_before``: the form retries on file at the start of the segment (ADR-076 section 3.2).
    """
    in_a_row = 0
    # ADR-076 section 3.2: the budget counts the retries on file at the start of the segment and those made here.
    retries_made = form_retries_before
    budget_told = False
    # ADR-075 section 10.2: a raw line torn by an earlier segment stays alone on its line.
    heal_raw = _ends_without_newline(raw_path)
    with open(verdicts_path, "a", encoding="utf-8") as vf, open(raw_path, "a", encoding="utf-8") as rf:
        for call in plan:
            if call.key in done:
                continue
            pack = inputs.packs[call.episode_id]
            retrieved = inputs.retrieved[call.episode_id]
            req = LlmRequest(
                task=TASK,
                system=system_prompt(call.arm, retrieved),
                evidence=pack,
                output_schema=AlertCheck,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                timeout_s=TIMEOUT_SECONDS,
            )
            try:
                first = await _ask(gateway, req, call.arm, pack, retrieved, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            except EgressViolation as exc:
                raise Refused(
                    f"egress violation, rule {exc.rule}, on {call.episode_id} arm {call.arm}; the run stopped"
                ) from None
            except LlmError as exc:
                # A failed call stores nothing; --resume makes it again.
                progress.failed[call.arm] += 1
                kind = _failure_kind(exc)
                print(f"call failed: {call.episode_id} arm {call.arm} run {call.run}: {kind}", file=sys.stderr)
                fatal = _fatal_cause(exc)
                if fatal is not None:
                    raise Stopped(fatal) from None
                in_a_row += 1
                if in_a_row >= MAX_CONSECUTIVE_FAILED:
                    raise Stopped(f"{in_a_row} calls failed in a row (last: {kind})") from None
                continue
            except Exception as exc:
                # Not an LlmError: a programming error or a missing package, the same for every call.
                raise Stopped(f"unexpected {type(exc).__name__} at {_innermost_frame(exc.__traceback__)}") from None

            ids = {"episode_id": call.episode_id, "arm": call.arm, "run": call.run}
            stored = first
            raw_lines: list[dict[str, Any]] = [{**ids, "raw_text": first.raw_text}]
            retry_error: Exception | None = None
            answered = [first]
            # ADR-076 sections 3.1 and 3.2: one arm-blind decision, the identical request object, at most once.
            if wants_form_retry(first.reason, first.output_tokens):
                if retries_made < MAX_FORM_RETRIES:
                    retries_made += 1
                    try:
                        second = await _ask(
                            gateway, req, call.arm, pack, retrieved, tenant_id=tenant_id, greenhouse_id=greenhouse_id
                        )
                    except Exception as exc:  # noqa: BLE001 - every kind is handled after the write, below
                        # ADR-076 D3: the first answer is stored and the retry counts as used.
                        retry_error = exc
                        # ADR-076 A4 (review note F3): _failure_kind reads only an LlmError.
                        kind = _failure_kind(exc) if isinstance(exc, LlmError) else type(exc).__name__
                        raw_lines = [{**ids, "raw_text": first.raw_text, "attempt": 1, "retry_failed": kind}]
                    else:
                        stored = second
                        answered.append(second)
                        raw_lines = [
                            {**ids, "raw_text": first.raw_text, "attempt": 1},
                            {
                                **ids,
                                "raw_text": second.raw_text,
                                "attempt": 2,
                                "first_try_input_tokens": first.input_tokens,
                                "first_try_output_tokens": first.output_tokens,
                            },
                        ]
                else:
                    raw_lines = [{**ids, "raw_text": first.raw_text, "retry_skipped": "budget"}]
                    if not budget_told:
                        budget_told = True
                        print(
                            f"form retries: the budget of {MAX_FORM_RETRIES} is used up; a later answer lost to "
                            "schema is stored without a retry",
                            file=sys.stderr,
                        )
            in_a_row = 0
            for a in answered:
                if a.model:
                    progress.models.add(a.model)
            if heal_raw:
                rf.write("\n")
                heal_raw = False
            # ADR-076 section 4.2: all raw lines of a call together, before its verdict line.
            rf.write("".join(json.dumps(line) + "\n" for line in raw_lines))
            rf.flush()
            record = {
                **ids,
                "verdict": stored.verdict,
                "reason": stored.reason,
                "cited": stored.cited,
                "input_tokens": stored.input_tokens,
                "output_tokens": stored.output_tokens,
            }
            vf.write(json.dumps({k: record[k] for k in score.RECORD_KEYS}) + "\n")
            vf.flush()
            if stored.text_only:
                # ADR-076 section 3.2: once per call, for the answer that is stored.
                print(
                    f"not a validated tool answer: {call.episode_id} arm {call.arm} run {call.run}; stored as schema",
                    file=sys.stderr,
                )
            if retry_error is None:
                continue
            # ADR-076 section 2.2: the record is written; then the rules of a failed request apply.
            if isinstance(retry_error, EgressViolation):
                raise Refused(
                    f"egress violation, rule {retry_error.rule}, on {call.episode_id} arm {call.arm}; the run stopped"
                ) from None
            if isinstance(retry_error, LlmError):
                print(
                    f"form retry failed: {call.episode_id} arm {call.arm} run {call.run}: "
                    f"{_failure_kind(retry_error)}; the first answer is stored",
                    file=sys.stderr,
                )
                fatal = _fatal_cause(retry_error)
                if fatal is not None:
                    raise Stopped(fatal) from None
                continue
            raise Stopped(
                f"unexpected {type(retry_error).__name__} at {_innermost_frame(retry_error.__traceback__)}"
            ) from None


@dataclass(frozen=True)
class _Answer:
    """One answer of the model as read by the runner (ADR-075 sections 3 and 10; ADR-076 section 3.2)."""

    raw_text: str
    verdict: str
    reason: str | None
    cited: list[dict[str, Any]]
    input_tokens: Any
    output_tokens: Any
    model: str | None
    # True when the model wrote text outside the tool (LlmSchemaError not from the gateway's validation).
    text_only: bool


async def _ask(
    gateway: LlmGateway,
    req: LlmRequest,
    arm: str,
    pack: EvidencePack,
    retrieved: RetrievalResult,
    *,
    tenant_id: str,
    greenhouse_id: str,
) -> _Answer:
    """One request and the reading of its answer; the one reading for a first answer and for its retry.

    Raises every error of the gateway except LlmSchemaError, which is read here.
    """
    try:
        resp = await gateway.complete(req, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    except LlmSchemaError as exc:
        raw_text = exc.raw_text or ""
        # ADR-075 section 3.2: the same rule in both arms; raw_text is stored as written.
        # Section 10.1: only for an answer the gateway's validation rejected; any other is schema.
        text_only = not _rejected_by_validation(exc)
        verdict, reason, cited = CANNOT_TELL, SCHEMA, []
        if not text_only:
            cleaned, dropped = drop_unknown_check_keys(raw_text)
            if sum(dropped.values()) > 0:
                verdict, reason, cited = judge(arm, cleaned, pack, retrieved)
        return _Answer(raw_text, verdict, reason, cited, exc.input_tokens, exc.output_tokens, exc.model, text_only)
    verdict, reason, cited = judge(arm, resp.raw_text, pack, retrieved)
    return _Answer(resp.raw_text, verdict, reason, cited, resp.input_tokens, resp.output_tokens, resp.model, False)


def _failure_kind(exc: LlmError) -> str:
    """``<ClassName>``, with `` HTTP <status>`` for an LlmHttpError; never the exception's text."""
    if isinstance(exc, LlmHttpError):
        return f"{type(exc).__name__} HTTP {exc.status_code}"
    return type(exc).__name__


def _fatal_cause(exc: LlmError) -> str | None:
    """The cause when this failure cannot heal between two calls (ADR-073 C3 rule 2), else None."""
    if isinstance(exc, (LlmConfigError, LlmDisabled)):
        return type(exc).__name__
    if isinstance(exc, LlmHttpError) and exc.status_code in FATAL_HTTP_STATUS:
        return f"HTTP {exc.status_code}"
    return None


def _innermost_frame(tb: TracebackType | None) -> str:
    """``<file name>:<line>`` of the innermost frame of a traceback."""
    if tb is None:
        return "unknown:0"
    while tb.tb_next is not None:
        tb = tb.tb_next
    return f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}"


def _planned_records(
    plan: Sequence[Call], records: Sequence[Mapping[str, Any]]
) -> dict[tuple[str, str, int], Mapping[str, Any]]:
    """The records of planned calls by key, in the order of ``records``; records of other calls are left out.

    When a key has more than one record the LAST one counts; the key keeps the place of its first record.
    The one rule for counting a pilot's or a run's records (ADR-074 section 7.1, review notes 1 and 2).
    """
    planned = {c.key for c in plan}
    return {_key(r): r for r in records if _key(r) in planned}


def _form_counts(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> dict[str, tuple[int, int]]:
    """Per arm of ARMS, in order, ``(lost, n)``: n the records of _planned_records of that arm, lost those
    whose reason is in FORM_REASONS."""
    mine = _planned_records(plan, records)
    out: dict[str, tuple[int, int]] = {}
    for arm in ARMS:
        recs = [r for k, r in mine.items() if k[1] == arm]
        out[arm] = (sum(1 for r in recs if r["reason"] in FORM_REASONS), len(recs))
    return out


def _summary(plan: Sequence[Call], records: Sequence[Mapping[str, Any]], failed: Mapping[str, int]) -> dict[str, Any]:
    planned = {c.key for c in plan}
    mine = _planned_records(plan, records)
    calls, tokens, reasons = {}, {}, {}
    for arm in ARMS:
        recs = [r for k, r in mine.items() if k[1] == arm]
        calls[arm] = {"planned": sum(1 for c in plan if c.arm == arm), "recorded": len(recs), "failed": failed[arm]}
        tokens[arm] = {
            "input": sum(r.get("input_tokens") or 0 for r in recs),
            "output": sum(r.get("output_tokens") or 0 for r in recs),
        }
        counts: dict[str, int] = {}
        for r in recs:
            name = r["reason"] if r["reason"] is not None else score.NO_REASON
            counts[name] = counts.get(name, 0) + 1
        reasons[arm] = dict(sorted(counts.items()))
    return {"calls": calls, "tokens": tokens, "reasons": reasons, "missing": len(planned) - len(mine)}


def _dropped_summary(
    plan: Sequence[Call], records: Sequence[Mapping[str, Any]], raw_records: Sequence[Mapping[str, Any]]
) -> dict[str, dict[str, int]]:
    """ADR-075 section 3.3: per arm of ARMS, over the records of _planned_records of that arm, the counts of
    drop_unknown_check_keys on each record's raw text.

    The raw text of a key is that of the LAST line of ``raw_records`` with that key and a string
    ``raw_text``; a record without one counts nothing. ``records``: records whose raw text loses at least
    one key; ``evidence_refs`` and ``other``: the dropped keys; ``not_schema``: those records whose stored
    reason is not ``schema`` (the answers a strict reading would have stored as ``schema``).
    """
    raw: dict[tuple[str, str, int], str] = {}
    for line in raw_records:
        if not isinstance(line, Mapping) or not isinstance(line.get("raw_text"), str):
            continue
        try:
            raw[_key(line)] = line["raw_text"]
        except KeyError:
            continue
    mine = _planned_records(plan, records)
    out: dict[str, dict[str, int]] = {}
    for arm in ARMS:
        totals = dict.fromkeys((*DROPPED_NAMED, DROPPED_OTHER), 0)
        n_records = not_schema = 0
        for k, rec in mine.items():
            if k[1] != arm or k not in raw:
                continue
            _, counts = drop_unknown_check_keys(raw[k])
            if sum(counts.values()) == 0:
                continue
            n_records += 1
            for name, value in counts.items():
                totals[name] += value
            if rec.get("reason") != SCHEMA:
                not_schema += 1
        out[arm] = {"records": n_records, **totals, "not_schema": not_schema}
    return out


def _print_dropped(
    plan: Sequence[Call], records: Sequence[Mapping[str, Any]], dropped: Mapping[str, Mapping[str, int]]
) -> None:
    """ADR-075 section 3.3: one stderr line per arm of ARMS with the counts of _dropped_summary."""
    mine = _planned_records(plan, records)
    for arm in ARMS:
        d = dropped[arm]
        n = sum(1 for k in mine if k[1] == arm)
        print(
            f"dropped keys arm {arm}: evidence_refs {d['evidence_refs']}, other {d[DROPPED_OTHER]}, "
            f"in {d['records']} of {n} records; not schema {d['not_schema']}",
            file=sys.stderr,
        )


FORM_RETRY_KEYS = (
    "records",
    "retries",
    "retry_failed",
    "budget_skipped",
    "final_lost",
    "first_try_lost",
    "first_try_input_tokens",
    "first_try_output_tokens",
)


def _int_or_zero(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _form_retry_summary(
    plan: Sequence[Call], records: Sequence[Mapping[str, Any]], raw_records: Sequence[Mapping[str, Any]]
) -> dict[str, dict[str, int]]:
    """ADR-076 section 4.3: per arm of ARMS, over the records of _planned_records of that arm, the form retries.

    Each record is read with the LAST line of ``raw_records`` that has its key and a string ``raw_text``; a
    record without one counts as not retried. ``retries``: last line with ``attempt`` 2, or ``attempt`` 1
    with ``retry_failed``; ``retry_failed`` and ``budget_skipped``: last line with ``retry_failed`` or
    ``retry_skipped``; ``final_lost``: records with a reason of FORM_REASONS; ``first_try_lost``: retries
    plus the records not retried with a reason of FORM_REASONS; ``first_try_input_tokens`` and
    ``first_try_output_tokens``: sums over the last lines with ``attempt`` 2 (a value that is not an int,
    or is a bool, counts 0).
    """
    last: dict[tuple[str, str, int], Mapping[str, Any]] = {}
    for line in raw_records:
        if not isinstance(line, Mapping) or not isinstance(line.get("raw_text"), str):
            continue
        try:
            last[_key(line)] = line
        except (KeyError, TypeError):
            continue
    mine = _planned_records(plan, records)
    out: dict[str, dict[str, int]] = {}
    for arm in ARMS:
        c = dict.fromkeys(FORM_RETRY_KEYS, 0)
        for k, rec in mine.items():
            if k[1] != arm:
                continue
            line = last.get(k, {})
            attempt = _int_or_zero(line.get("attempt"))
            failed = "retry_failed" in line
            retried = attempt == 2 or (attempt == 1 and failed)
            lost = rec.get("reason") in FORM_REASONS
            c["records"] += 1
            c["retries"] += retried
            c["retry_failed"] += failed
            c["budget_skipped"] += "retry_skipped" in line
            c["final_lost"] += lost
            c["first_try_lost"] += retried or lost
            if attempt == 2:
                c["first_try_input_tokens"] += _int_or_zero(line.get("first_try_input_tokens"))
                c["first_try_output_tokens"] += _int_or_zero(line.get("first_try_output_tokens"))
        out[arm] = {name: int(value) for name, value in c.items()}
    return out


def _print_form_retry(form_retry: Mapping[str, Mapping[str, int]]) -> None:
    """ADR-076 section 4.3: one stderr line per arm of ARMS with the counts of _form_retry_summary."""
    for arm in ARMS:
        f = form_retry[arm]
        n = f["records"]
        print(
            f"form retry arm {arm}: first try lost {f['first_try_lost']} of {n}, retries {f['retries']} "
            f"(failed {f['retry_failed']}, not made for the budget {f['budget_skipped']}), final lost "
            f"{f['final_lost']} of {n}; first-try tokens input {f['first_try_input_tokens']}, "
            f"output {f['first_try_output_tokens']}",
            file=sys.stderr,
        )


# ---------------------------------------------------------------------------- M5 sheet


def m5_claims(verdicts_path: Path, raw_path: Path) -> list[tuple[str, int, Claim]]:
    """``(episode_id, position, claim)`` of every claim of arm kb, run 1, whose stored reason is null."""
    # ADR-075 section 10.2: a torn raw line is skipped, so it never refuses the sheet of a resumed run.
    raw: dict[tuple[str, str, int], str] = {_key(r): r["raw_text"] for r in read_raw_records(raw_path)[0]}
    out: list[tuple[str, int, Claim]] = []
    for rec in read_records(verdicts_path):
        if rec["arm"] != "kb" or rec["run"] != 1 or rec["reason"] is not None:
            continue
        text = raw.get(_key(rec))
        if text is None:
            continue
        if isinstance(text, str):
            # ADR-075 D5: the same reading as the runner, so an answer kept after a drop is in the draw.
            text = drop_unknown_check_keys(text)[0]
        try:
            answer = AlertCheck.model_validate_json(text)
        except ValidationError:
            continue
        out += [(rec["episode_id"], i, claim) for i, claim in enumerate(answer.claims)]
    out.sort(key=lambda t: (t[0], t[1]))
    return out


def build_m5_sheet(
    verdicts_path: Path, raw_path: Path, retrieved: Mapping[str, RetrievalResult], seed: int
) -> tuple[str, list[tuple[str, int]]]:
    """The Markdown sheet and the drawn ``(episode_id, position)`` list."""
    claims = m5_claims(verdicts_path, raw_path)
    drawn = claims if len(claims) <= M5_SAMPLE else random.Random(seed).sample(claims, M5_SAMPLE)
    lines = [
        f"{len(claims)} valid claims of arm kb, run 1 existed; {len(drawn)} are on this sheet "
        f"(random.Random({seed}).sample).",
        "",
        "# M5: claims of arm kb against their cited chunks (ADR-072 section 3, step 9)",
        "",
        "Read each claim against its cited chunks. Write yes when the chunks support the claim, no otherwise.",
    ]
    for number, (eid, position, claim) in enumerate(drawn, start=1):
        lines += ["", f"## Claim {number}", "", f"- episode_id: {eid}", f"- claim {position + 1}: {claim.text}", ""]
        items = {item.citation: item for item in (retrieved.get(eid).items if eid in retrieved else [])}
        for citation in dict.fromkeys(claim.chunk_ids):
            item = items.get(citation)
            if item is None:
                lines += [f"### [{citation}] (not in the retrieved set)", ""]
                continue
            lines += [f"### [{citation}] {item.title}", "", item.body, ""]
        lines += ["| supported (yes/no): |  |", "|---|---|"]
    return "\n".join(lines) + "\n", [(eid, position) for eid, position, _ in drawn]


# ---------------------------------------------------------------------------- main


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m tests.research.kb_eval.run_ab",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--episodes", required=True, type=Path, help="episode file of episodes.py")
    ap.add_argument("--retrieval", required=True, type=Path, help="retrieval file of retrieval.py")
    ap.add_argument("--cards", required=True, type=Path, help="card file of cards.py (outside the repository)")
    ap.add_argument("--verdicts", required=True, type=Path, help="verdict file (JSON lines) to append to")
    ap.add_argument("--meta-out", required=True, type=Path, help="run meta (JSON) to write")
    ap.add_argument("--raw-out", required=True, type=Path, help="raw answers (outside the repository)")
    ap.add_argument("--m5-sheet", type=Path, help="M5 sheet to write (normal run only; outside the repository)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan's size; no key, no call")
    ap.add_argument("--pilot", action="store_true", help="2 development episodes per label, both arms")
    ap.add_argument("--resume", action="store_true", help="skip every call already in --verdicts; the same experiment only")
    return ap


def _form_share(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> None:
    for arm, (lost, n) in _form_counts(plan, records).items():
        share = (100.0 * lost / n) if n else 0.0
        print(f"pilot arm {arm}: {lost} of {n} records lost to form ({share:.1f} %)")


def pilot_form_check(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> tuple[bool, list[str]]:
    """ADR-074 D5: the pass rule of a pilot, ``(passed, reasons)``; a form check only, never a gate reading.

    An arm fails when it has no record at all or when more than FORM_LOST_MAX of its records have a reason
    of FORM_REASONS (an exact fraction). Planned calls without a record fail the check; that text comes
    last. The pilot passes when the list is empty.
    """
    planned = {c.key for c in plan}
    mine = _planned_records(plan, records)
    reasons: list[str] = []
    for arm, (lost, n) in _form_counts(plan, records).items():
        if n == 0 or Fraction(lost, n) > FORM_LOST_MAX:
            reasons.append(f"arm {arm}: {lost} of {n} records lost to form")
    without = len(planned - set(mine))
    if without > 0:
        reasons.append(f"{without} planned calls have no record")
    return not reasons, reasons


def _print_pilot_check(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> None:
    """Per arm the records at the output cap (reported only), then the word of pilot_form_check."""
    mine = _planned_records(plan, records)
    for arm in ARMS:
        recs = [r for k, r in mine.items() if k[1] == arm]
        at_cap = sum(
            1
            for r in recs
            if isinstance(r.get("output_tokens"), (int, float))
            and not isinstance(r.get("output_tokens"), bool)
            and r["output_tokens"] >= MAX_OUTPUT_TOKENS
        )
        print(f"pilot arm {arm}: {at_cap} of {len(recs)} records at the output cap of {MAX_OUTPUT_TOKENS} tokens")
    passed, reasons = pilot_form_check(plan, records)
    print("pilot form check: PASS" if passed else f"pilot form check: FAIL ({'; '.join(reasons)})")


Sleep = Callable[[float], Awaitable[Any]]


def _resume_meta(args: argparse.Namespace, identity: Mapping[str, Any]) -> dict[str, Any] | None:
    """ADR-073 C1, C2: the earlier meta when ``--resume`` continues the same experiment, None for a fresh start.

    Refused, before any call and any write, when the meta is unreadable, is not a JSON object, lacks an
    identity key or holds another value for one, and when there is no meta beside a non-empty verdict or
    raw file. The message names keys only, never a value.
    """
    meta_path = Path(args.meta_out)
    if not meta_path.exists():
        if _non_empty(args.verdicts) or _non_empty(args.raw_out):
            raise Refused(
                f"--resume: {meta_path} does not exist, so the experiment of the records in --verdicts or "
                "--raw-out is unknown; nothing was called"
            )
        return None
    try:
        earlier = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        earlier = None
    if not isinstance(earlier, dict):
        raise Refused(f"--resume: the meta {meta_path} is not readable as a JSON object; nothing was called")
    missing = [k for k in IDENTITY_KEYS if k not in earlier]
    differ = [k for k in IDENTITY_KEYS if k in earlier and earlier[k] != identity[k]]
    if missing or differ:
        parts = ([f"lacks {', '.join(missing)}"] if missing else []) + (
            [f"differs in {', '.join(differ)}"] if differ else []
        )
        raise Refused(
            f"--resume: the meta {meta_path} {' and '.join(parts)}; this is another experiment, nothing was called"
        )
    return earlier


def _write_meta(path: Path, meta: Mapping[str, Any]) -> None:
    """Write through a temporary file, so an interrupted write never leaves half a meta."""
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    tmp.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _print_measured(plan: Sequence[Call], inputs: Inputs, records: Sequence[Mapping[str, Any]]) -> None:
    """Per arm: measured input tokens of the recorded planned calls against the billed estimate of those calls."""
    mine = _planned_records(plan, records)
    recorded = [c for c in plan if c.key in mine]
    est = estimate(recorded, inputs)
    for arm in ARMS:
        measured = sum(mine[c.key].get("input_tokens") or 0 for c in recorded if c.arm == arm)
        print(
            f"input tokens arm {arm}: measured {measured}, estimated {est[arm]['est_billed_input_tokens']} "
            f"for {est[arm]['calls']} recorded calls",
            file=sys.stderr,
        )


def _wait_warning() -> str:
    """The stderr line on the longest silent wait of a dead connection, from the constants at call time.

    ``TIMEOUT_SECONDS * (MAX_RETRIES + 1) * MAX_CONSECUTIVE_FAILED`` seconds in minutes, rounded up; the
    gateway's pauses between retries are not counted (ADR-074 section 2.2).
    """
    t = TIMEOUT_SECONDS
    t_text = str(int(t)) if float(t).is_integer() else str(t)
    r = MAX_RETRIES + 1
    f = MAX_CONSECUTIVE_FAILED
    m = math.ceil(Fraction(t) * r * f / 60)
    return (
        f"warning: a dead connection looks like a long silent wait: up to {t_text} s per request, "
        f"{r} requests per call, and the run stops itself only after {f} failed calls in a row, "
        f"about {m} minutes"
    )


def _main(args: argparse.Namespace, provider: LlmProvider | None, sleep: Sleep | None = None) -> int:
    started = datetime.now(UTC).isoformat()
    ids: tuple[str, str] | None = None
    if not args.dry_run:
        ids = _live_ids()
    if args.pilot and args.m5_sheet is not None:
        raise Refused("--m5-sheet is for a normal run only, not with --pilot")
    _check_paths(args)
    inputs, plan = load_inputs(args, pilot=args.pilot)
    est = estimate(plan, inputs)
    bound = retry_bound(plan, inputs)
    if args.dry_run:
        _print_estimate(est)
        # ADR-076 section 6.3: directly after the caps line.
        _print_retry_bound(bound)
        return EXIT_OK

    assert ids is not None
    retrieval_meta = inputs.retrieval_doc.get("meta") or {}
    embedder = str(retrieval_meta.get("embedder_model_id") or "")
    if not embedder.startswith(VOYAGE_PREFIX):
        raise Refused(f"the retrieval file's embedder {embedder!r} is not voyage:...; hash-test vectors carry no meaning")
    check_caps(est)
    check_retry_cap(bound)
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
        timeout_seconds=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
    )
    tenant_id, greenhouse_id = ids
    check_egress_all(plan, inputs, tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len)
    try:
        if sleep is None:
            gateway = LlmGateway(settings, provider=provider)
        else:
            gateway = LlmGateway(settings, provider=provider, sleep=sleep)
    except LlmConfigError:
        raise Refused("LLM_PROVIDER names a provider the gateway does not support; nothing was called") from None

    commit, tracked_changes = gitinfo.run_state()
    identity: dict[str, Any] = {
        "pilot": bool(args.pilot),
        "model": model,
        "prompt_version": PROMPT_VERSION,
        "embedder_model_id": retrieval_meta.get("embedder_model_id"),
        "limits": retrieval_meta.get("limits"),
        "cards_sha256": inputs.cards_sha256,
        "retrieval_sha256": inputs.retrieval_sha256,
        "episodes_sha256": inputs.episodes_sha256,
        "commit": commit,
    }
    first_started, segments, models = started, [started], set()
    earlier = _resume_meta(args, identity) if args.resume else None
    if earlier is not None:
        before = earlier.get("segments_started_utc")
        if isinstance(earlier.get("started_utc"), str):
            first_started = earlier["started_utc"]
        if isinstance(before, list):
            segments = [s for s in before if isinstance(s, str)] + [started]
        else:
            segments = [first_started, started]
        models = {m for m in earlier.get("models_answered") or [] if isinstance(m, str)}

    done = {_key(r) for r in read_records(args.verdicts)} if args.resume else set()
    progress = Progress(failed=dict.fromkeys(ARMS, 0), models=models)
    for path in (args.verdicts, args.raw_out, args.meta_out):
        Path(path).parent.mkdir(parents=True, exist_ok=True)

    def write_meta(
        *, ended: str | None, stopped: str | None
    ) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, dict[str, int]], int, dict[str, dict[str, int]]]:
        """Write the meta; return the records, the summary, the dropped counts, the raw lines skipped and
        the form retry counts."""
        records = read_records(args.verdicts)
        summary = _summary(plan, records, progress.failed)
        # ADR-075 section 3.3: from the files, so a --resume segment counts the earlier segments too.
        # Section 10.2: a raw line that is not JSON is skipped and counted, never a refusal.
        raw_records, raw_skipped = read_raw_records(args.raw_out)
        dropped = _dropped_summary(plan, records, raw_records)
        # ADR-076 section 4.3: from the files as well.
        form_retry = _form_retry_summary(plan, records, raw_records)
        meta = {
            "commit": identity["commit"],
            "tracked_changes_at_run": tracked_changes,
            "pilot": identity["pilot"],
            "model": model,
            "models_answered": sorted(progress.models),
            "prompt_version": PROMPT_VERSION,
            "embedder_model_id": identity["embedder_model_id"],
            "limits": identity["limits"],
            "cards_sha256": inputs.cards_sha256,
            "retrieval_sha256": inputs.retrieval_sha256,
            "episodes_sha256": inputs.episodes_sha256,
            "episodes_source": inputs.episode_doc.get("source"),
            "calls": summary["calls"],
            "tokens": summary["tokens"],
            "reasons": summary["reasons"],
            "started_utc": first_started,
            "segments_started_utc": segments,
            "ended_utc": ended,
            "estimate": est,
            "stopped": stopped,
            "answer_reading": ANSWER_READING,
            "dropped_check_keys": dropped,
            "form_retry_rule": FORM_RETRY_RULE,
            "form_retry": form_retry,
        }
        _write_meta(args.meta_out, meta)
        return records, summary, dropped, raw_skipped, form_retry

    # Before the first call, so that a run that stops, is refused or is interrupted has a meta to resume against.
    _, _, _, _, form_retry_before = write_meta(ended=None, stopped=None)
    # ADR-074 sections 2.2 and 7.1 (review note 5): once per live segment, after every check and the
    # first meta write, so a refusal stays one stderr line and a dry run prints nothing new; stdout holds
    # results only.
    print(_wait_warning(), file=sys.stderr)
    stopped: str | None = None
    try:
        asyncio.run(
            _run_calls(
                plan,
                inputs,
                gateway,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                done=done,
                verdicts_path=args.verdicts,
                raw_path=args.raw_out,
                progress=progress,
                # ADR-076 section 3.2: the budget is counted from the files, over every segment.
                form_retries_before=sum(form_retry_before[arm]["retries"] for arm in ARMS),
            )
        )
    except Stopped as exc:
        stopped = exc.cause
    finally:
        records, summary, dropped, raw_skipped, form_retry = write_meta(
            ended=datetime.now(UTC).isoformat(), stopped=stopped
        )
        _print_measured(plan, inputs, records)
        _print_dropped(plan, records, dropped)
        _print_form_retry(form_retry)
        if raw_skipped:
            print(f"raw-out: skipped lines that are not JSON: {raw_skipped}", file=sys.stderr)

    if stopped is not None:
        print(
            f"stopped: {stopped}; {len(plan) - summary['missing']} of {len(plan)} planned calls have a record; "
            "fix the cause, then run again with --resume",
            file=sys.stderr,
        )
        return EXIT_STOPPED
    if args.pilot:
        _form_share(plan, records)
        # ADR-074 D5: printed only; no exit code depends on the check.
        _print_pilot_check(plan, records)
    if summary["missing"]:
        print(f"{summary['missing']} calls failed; run again with --resume")
        return EXIT_INCOMPLETE
    if args.m5_sheet is not None:
        assert inputs.seed is not None  # checked by load_inputs before the first call
        sheet, drawn = build_m5_sheet(args.verdicts, args.raw_out, inputs.retrieved, inputs.seed)
        Path(args.m5_sheet).parent.mkdir(parents=True, exist_ok=True)
        Path(args.m5_sheet).write_text(sheet, encoding="utf-8")
        print(f"wrote the M5 sheet with {len(drawn)} claims", file=sys.stderr)
    print(f"all {len(plan)} planned calls have a record", file=sys.stderr)
    return EXIT_OK


def main(
    argv: Sequence[str] | None = None, *, provider: LlmProvider | None = None, sleep: Sleep | None = None
) -> int:
    """Run the CLI. ``provider`` and ``sleep`` are for the tests: they are handed to LlmGateway.

    Without ``sleep`` the gateway keeps its own pause between retries.
    """
    args = _parser().parse_args(argv)
    try:
        return _main(args, provider, sleep)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
