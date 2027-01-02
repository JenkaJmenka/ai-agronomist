"""Cut-off check: re-ask once each round-2 run-1 answer lost at the cap, with the forced answer tool (ADR-120 §6).

    python -m tests.research.kb_retest.cutoff_check \\
        --round2-verdicts tests/research/results/kb_retest2_verdicts.jsonl \\
        --round2-diagnosis tests/research/results/kb_retest2_diagnosis.json \\
        --round2-meta tests/research/results/kb_retest2_run_meta.json \\
        --kb-text tests/research/results/kb_retest2_kb_text.json \\
        --episodes FILE --cards FILE --round2-raw FILE --out-json FILE --raw-out FILE --probe-model MODEL \\
        [--dry-run] [--go TEXT] [--price-input USD] [--price-output USD]

Question (ADR-120 §6): with the forced tool, do the answers that were cut off come back whole?

SELECTION (``lost_pairs``): the ``(episode_id, arm)`` of every record of the round-2 verdict file with run 1,
status ``unknown``, unknown_reason ``ungrounded_output:schema`` and an int ``output_tokens`` >=
``run.MAX_OUTPUT_TOKENS``, in file order. Refused when a pair appears twice, an arm is not in ``run.ARMS``,
nothing is selected, or the count per arm differs from ``unknown_classes[arm]["1"]["at_cap"]`` of the round-2
diagnosis. The inputs must be round 2's: the SHA-256 of ``--episodes`` and ``--cards`` and the note text hash
equal ``episodes_sha256``, ``cards_sha256`` and ``kb_text_sha256`` of the round-2 meta, whose ``round`` is 2.
PROVIDER GUARD (also in a dry run): ``"ai_review"`` is in ``FORCED_TOOL_TASKS`` of the Anthropic provider,
``run.TASK`` is ``"ai_review"`` and PROBE_AUTO_TASK is NOT in ``FORCED_TOOL_TASKS`` (ADR-122 D3), else refused
before anything is read.

PRE-CHECK (free; needs ``--round2-raw``, required for a live run): per selected pair, its round-2 run-1 raw line is
``text`` (raw_text is not a JSON object), ``json_object`` or ``missing``. A selected key twice is refused.

TWO PROBES FIRST (ADR-122 D3, replacing ADR-120's one probe after the main calls): before any main call, two tiny
requests on ``--probe-model``, in the order forced then auto, each exactly ONE ``provider.complete`` straight on the
probe model's AnthropicProvider (not through LlmGateway, no retry). Both send PROBE_SYSTEM, the user text
PROBE_USER (fixed, no tenant data, no card), the tool ``answer`` with the AiReviewVerdict schema and
max_output_tokens PROBE_MAX_TOKENS; they differ only in task: probe ``forced`` sends ``run.TASK`` (tool_choice
``{"type": "tool", "name": "answer"}``, as the product sends it), probe ``auto`` sends PROBE_AUTO_TASK (tool_choice
``{"type": "auto"}``). Probe word: ``accepted`` (an answer or an LlmSchemaError, i.e. HTTP 200), ``http_400``,
``failed:<class name>`` (any other error) or ``not_run`` (the ceiling refused it). The auto probe runs whatever the
forced probe's word is.

DECISION (ADR-122 D4), from the two probe words:

    forced      auto        reading             main calls
    accepted    accepted    ADR-120 section 6   run as below
    http_400    accepted    FORCED REJECTED     none; exit 3
    http_400    http_400    BOTH REJECTED       none; exit 3
    any other pair          NO READING          none; exit 3

``FORCED REJECTED`` says the probe model refuses the forced tool choice; it says nothing about the main model.
``BOTH REJECTED`` is an account-side refusal; the two error texts say which. The stop line names both words
(``stopped: probes forced=<word> auto=<word>``) unless the ceiling stopped first.

PLAN of the main calls: one main call per selected pair in selection order, through ``run.ask``
(``run.build_request``, task ``ai_review``, ``LlmSchemaError`` read as unknown / ungrounded_output:schema, never
asked again) on one ``LlmGateway`` with run.py's settings (enabled, the agronomist agent's model,
MAX_OUTPUT_TOKENS, TIMEOUT_SECONDS, MAX_RETRIES). Before EVERY call (probes included) the recorded spend (the
probes' measured tokens included) plus the bound of the next call must not pass CEILING_USD, else ``stopped:
ceiling`` and no further call; a probe's bound is ``run.call_input_tokens``'s rule on PROBE_SYSTEM and PROBE_USER
with PROBE_MAX_TOKENS as output (ADR-122 D6). A probe with an HTTP or other error adds nothing to the spend. An HTTP
400 stops the main calls; an EgressViolation or an unexpected exception stops everything; any other LlmError is a
failed call without a record (the runner never retries), and MAX_CONSECUTIVE_FAILED in a row stop the main calls.

ERROR TEXT (ADR-122 D5): for each probe with an LlmHttpError and for the LlmHttpError that stops the main calls,
``status_code``, ``error_type`` and ``error_message`` are taken from the exception (the provider's fields, at most
300 characters; line breaks replaced by spaces) into ``probes.<forced|auto>`` / ``stop_error`` of ``--out-json``
and onto stderr; the stop line is ``stopped: http 400 on <where>: <error_type>: <error_message>`` when either is set.

READING (main calls only, ADR-120 section 6 unchanged): lost = recorded main calls with status unknown and
unknown_reason ungrounded_output:schema. ``CUTOFF GONE``: no stop of the main calls, every planned main call
recorded, lost <= LOST_MAX; ``CUTOFF NOT GONE``: the same with lost > LOST_MAX; ``NO READING`` otherwise.
MECHANISM, beside the word and never changing it: ``shown`` when the mean output tokens per recorded main call is
<= MECHANISM_MEAN_MAX in every arm with a recorded call, else ``not shown``.

``--out-json`` holds counts only (no verdict, confidence, reason, raw text, episode id or tenant id; the API's
error type and message are its one text exception); ``--raw-out`` (outside the repository, empty) gets one line per
answered call with arm, ``probe_forced``, ``probe_auto`` or ``main`` and raw_text.

TEST SEAM: ``main(argv, provider_factory=..., sleep=...)``. ``provider_factory(model)`` returns the provider of that
model: the main gateway's and the probes' (the tests pass a real AnthropicProvider with a fake client); ``sleep``
goes to LlmGateway. Both default to None: the gateway builds its AnthropicProvider from the settings, the probes
an AnthropicProvider with the settings' key and ``--probe-model``.

Exit codes as run.py: 0 every planned call recorded (or a dry run that passed); 1 failed calls remain; 2 refused,
nothing was called; 3 the check stopped itself. Nothing under ``src/`` imports this module.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import hashlib
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any

from src.api.services.llm.ai_review import UNKNOWN_EVIDENCE_REF, UNKNOWN_SCHEMA, AiReviewVerdict
from src.api.services.llm.errors import EgressViolation, LlmConfigError, LlmError, LlmHttpError, LlmSchemaError
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.providers import anthropic as anthropic_provider
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack, LlmProvider, LlmRequest
from tests.research.kb_eval import run_ab
from tests.research.kb_eval import score as kb_score
from tests.research.kb_retest import run
from tests.research.product.run_real_data_recheck import inside_repository

# ADR-120 section 6: the hard ceiling in USD for the whole check (probe included), the pre-registered reading
# (CUTOFF GONE at most LOST_MAX lost) and the mechanism line (mean output tokens per recorded main call per arm).
CEILING_USD = 3
LOST_MAX = 1
MECHANISM_MEAN_MAX = 400

# ADR-122 D3/D4: the two tiny probes before the main calls (forced with run.TASK, auto with PROBE_AUTO_TASK), their
# output cap, their fixed one-line texts (no tenant data, no card) and the two reading words they can give.
PROBE_MAX_TOKENS = 64
PROBE_AUTO_TASK = "f1_explain"
PROBE_SYSTEM = "You are a connectivity check of the answer tool. There is no real case to review."
PROBE_USER = "Connectivity check only: call the answer tool once with the shortest valid answer object."
FORCED_REJECTED, BOTH_REJECTED = "FORCED REJECTED", "BOTH REJECTED"

MAX_CONSECUTIVE_FAILED = 3
RULE = "A number of this check changes no prompt, cap, schema, constant or flag (ADR-120 section 6)."
GONE, NOT_GONE, NO_READING = "CUTOFF GONE", "CUTOFF NOT GONE", "NO READING"
SHOWN, NOT_SHOWN = "shown", "not shown"
ACCEPTED, HTTP_400, NOT_RUN = "accepted", "http_400", "not_run"
FORCED, AUTO = "forced", "auto"
PRECHECK_CLASSES = ("text", "json_object", "missing")
REVIEWED = "reviewed"
UNKNOWN = "unknown"

EXIT_OK = run.EXIT_OK
EXIT_INCOMPLETE = run.EXIT_INCOMPLETE
EXIT_REFUSED = run.EXIT_REFUSED
EXIT_STOPPED = run.EXIT_STOPPED

Refused = run.Refused
ProviderFactory = Callable[[str], LlmProvider]
Pair = tuple[str, str]


# ---------------------------------------------------------------------------- reading files


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _read_json(path: Path, flag: str) -> dict[str, Any]:
    try:
        doc = json.loads(Path(path).read_bytes())
    except OSError:
        raise Refused(f"{flag} {path} is not readable") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise Refused(f"{flag} {path} is not JSON") from None
    if not isinstance(doc, dict):
        raise Refused(f"{flag} {path} is not a JSON object")
    return doc


def _read_jsonl(path: Path, flag: str) -> list[dict[str, Any]]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise Refused(f"{flag} {path} is not readable") from None
    out: list[dict[str, Any]] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            doc = json.loads(line)
        except json.JSONDecodeError:
            raise Refused(f"{flag} {Path(path).name}:{lineno} is not JSON") from None
        if not isinstance(doc, dict):
            raise Refused(f"{flag} {Path(path).name}:{lineno} is not a JSON object")
        out.append(doc)
    return out


# ---------------------------------------------------------------------------- selection and identity


def lost_pairs(records: Sequence[Mapping[str, Any]]) -> list[Pair]:
    """The ``(episode_id, arm)`` of every run-1 schema unknown at the cap, in file order (ADR-120 section 6).

    Refused when a selected pair appears twice, a selected arm is not in ``run.ARMS`` or nothing is selected.
    """
    pairs: list[Pair] = []
    for r in records:
        tokens = run._int(r.get("output_tokens"))
        if (
            run._int(r.get("run")) == 1
            and r.get("status") == UNKNOWN
            and r.get("unknown_reason") == UNKNOWN_SCHEMA
            and tokens is not None
            and tokens >= run.MAX_OUTPUT_TOKENS
        ):
            pair = (str(r.get("episode_id")), str(r.get("arm")))
            if pair[1] not in run.ARMS:
                raise Refused(f"a selected record has arm {pair[1]!r}, not one of {list(run.ARMS)}")
            if pair in pairs:
                raise Refused("a selected (episode, arm) pair appears twice in the round-2 verdict file")
            pairs.append(pair)
    if not pairs:
        raise Refused("nothing is selected: no run-1 schema unknown at the cap in the round-2 verdict file")
    return pairs


def selected_by_arm(pairs: Sequence[Pair]) -> dict[str, int]:
    return {arm: sum(1 for _, a in pairs if a == arm) for arm in run.ARMS}


def check_diagnosis(pairs: Sequence[Pair], diagnosis: Mapping[str, Any]) -> None:
    """The selected count per arm equals ``unknown_classes[arm]["1"]["at_cap"]`` of the round-2 diagnosis."""
    counts = selected_by_arm(pairs)
    classes = diagnosis.get("unknown_classes")
    for arm in run.ARMS:
        try:
            at_cap = run._int(classes[arm]["1"]["at_cap"])  # type: ignore[index]
        except (KeyError, TypeError):
            at_cap = None
        if at_cap is None:
            raise Refused(f"--round2-diagnosis has no integer unknown_classes[{arm}]['1']['at_cap']")
        if at_cap != counts[arm]:
            raise Refused(f"arm {arm}: {counts[arm]} selected, but the diagnosis counts {at_cap} at the cap in run 1")


def check_identity(meta: Mapping[str, Any], inputs: run.Inputs) -> None:
    """The episodes, cards and note text are round 2's (their hashes in the round-2 meta)."""
    if run._int(meta.get("round")) != 2:
        raise Refused(f"--round2-meta has round {meta.get('round')!r}, not 2")
    for key, value, flag in (
        ("episodes_sha256", inputs.episodes_sha256, "--episodes"),
        ("cards_sha256", inputs.cards_sha256, "--cards"),
        ("kb_text_sha256", inputs.kb_text_sha256, "--kb-text"),
    ):
        if meta.get(key) != value:
            raise Refused(f"{flag}: its SHA-256 is not {key} of --round2-meta; not round 2's input")


def check_provider() -> None:
    """ADR-120 D1: the product provider forces the answer tool for the task the runner sends."""
    if run.TASK != "ai_review" or "ai_review" not in anthropic_provider.FORCED_TOOL_TASKS:
        raise Refused("the provider does not force the answer tool for task ai_review (FORCED_TOOL_TASKS); nothing was called")


def check_probe_task() -> None:
    """ADR-122 D3: the auto probe's task must get tool_choice auto, so it must not be a forced task."""
    if PROBE_AUTO_TASK in anthropic_provider.FORCED_TOOL_TASKS:
        raise Refused(f"PROBE_AUTO_TASK {PROBE_AUTO_TASK!r} is in FORCED_TOOL_TASKS; the auto probe would be forced; nothing was called")


def precheck(pairs: Sequence[Pair], raw_records: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Per arm, the selected pairs whose round-2 run-1 raw answer is text, a JSON object, or missing."""
    wanted = set(pairs)
    raw_of: dict[Pair, Any] = {}
    for r in raw_records:
        if run._int(r.get("run")) != 1:
            continue
        key = (str(r.get("episode_id")), str(r.get("arm")))
        if key not in wanted:
            continue
        if key in raw_of:
            raise Refused("--round2-raw holds the run-1 raw answer of a selected pair twice")
        raw_of[key] = r.get("raw_text")
    out = {arm: dict.fromkeys(PRECHECK_CLASSES, 0) for arm in run.ARMS}
    for pair in pairs:
        if pair not in raw_of:
            cls = "missing"
        else:
            cls = "json_object" if _is_json_object(raw_of[pair]) else "text"
        out[pair[1]][cls] += 1
    return out


def _is_json_object(raw: Any) -> bool:
    if not isinstance(raw, str):
        return False
    try:
        return isinstance(json.loads(raw), dict)
    except json.JSONDecodeError:
        return False


# ---------------------------------------------------------------------------- reading


def lost_count(main_records: Sequence[Mapping[str, Any]]) -> int:
    return sum(1 for r in main_records if r.get("status") == UNKNOWN and r.get("unknown_reason") == UNKNOWN_SCHEMA)


def reading_word(planned: int, main_records: Sequence[Mapping[str, Any]], main_stop: str | None) -> str:
    """ADR-120 section 6, from the main calls only."""
    if main_stop is not None or len(main_records) != planned:
        return NO_READING
    return GONE if lost_count(main_records) <= LOST_MAX else NOT_GONE


def probe_reading(forced: str, auto: str) -> str | None:
    """ADR-122 D4: None when both probes were accepted (the main calls decide), else the reading of the pair."""
    if forced == ACCEPTED and auto == ACCEPTED:
        return None
    if forced == HTTP_400 and auto == ACCEPTED:
        return FORCED_REJECTED
    if forced == HTTP_400 and auto == HTTP_400:
        return BOTH_REJECTED
    return NO_READING


def overall_reading(
    planned: int, main_records: Sequence[Mapping[str, Any]], main_stop: str | None, forced: str, auto: str
) -> str:
    """The probes' reading when they were not both accepted, else ADR-120 section 6's reading of the main calls."""
    word = probe_reading(forced, auto)
    return word if word is not None else reading_word(planned, main_records, main_stop)


def mechanism_word(by_arm: Mapping[str, Mapping[str, Any]]) -> str:
    """``shown`` when every arm with a recorded main call has a mean output <= MECHANISM_MEAN_MAX."""
    arms = [a for a in by_arm.values() if a["recorded"] > 0]
    if not arms:
        return NOT_SHOWN
    return SHOWN if all(a["output_tokens_sum"] <= MECHANISM_MEAN_MAX * a["recorded"] for a in arms) else NOT_SHOWN


def counts_by_arm(main_records: Sequence[Mapping[str, Any]], inputs: run.Inputs) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for arm in run.ARMS:
        recs = [r for r in main_records if r.get("arm") == arm]
        tokens = [run.record_tokens(r, inputs) for r in recs]  # type: ignore[arg-type]
        measured = [run._int(r.get("output_tokens")) for r in recs]
        out[arm] = {
            "recorded": len(recs),
            "lost": lost_count(recs),
            "at_cap": sum(1 for t in measured if t is not None and t >= run.MAX_OUTPUT_TOKENS),
            "unknown_evidence_ref": sum(1 for r in recs if r.get("unknown_reason") == UNKNOWN_EVIDENCE_REF),
            "reviewed": sum(1 for r in recs if r.get("status") == REVIEWED),
            "input_tokens_sum": sum(i for i, _ in tokens),
            "output_tokens_sum": sum(o for _, o in tokens),
            "output_tokens_max": max((o for _, o in tokens), default=None),
        }
    return out


# ---------------------------------------------------------------------------- the calls


def _new_probe(task: str) -> dict[str, Any]:
    tool_choice = "tool" if task in anthropic_provider.FORCED_TOOL_TASKS else "auto"
    return {
        "tool_choice": tool_choice, "result": NOT_RUN, "status": None, "error_type": None, "error_message": None,
        "input_tokens": None, "output_tokens": None,
    }


@dataclass
class State:
    # Main-call records: episode_id and arm (for the spend rule), status, unknown_reason and the token counts.
    main: list[dict[str, Any]] = field(default_factory=list)
    # ADR-122 D3/D7: the two probes, each {tool_choice, result, status, error_type, error_message, tokens}.
    probes: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {FORCED: _new_probe(run.TASK), AUTO: _new_probe(PROBE_AUTO_TASK)}
    )
    # The measured spend of the probes (ADR-122 D6); a probe with an error adds nothing.
    probe_spend: Fraction = Fraction(0)
    failed: int = 0
    main_stop: str | None = None
    stop: str | None = None
    # ADR-122 D5: {status, error_type, error_message} of the LlmHttpError that stopped the main calls.
    stop_error: dict[str, Any] | None = None


def _record(pair: Pair, fields: Mapping[str, Any]) -> dict[str, Any]:
    keys = ("status", "unknown_reason", "input_tokens", "output_tokens")
    return {"episode_id": pair[0], "arm": pair[1], **{k: fields.get(k) for k in keys}}


def _spend(state: State, inputs: run.Inputs, pin: Fraction, pout: Fraction) -> Fraction:
    return run.spend(state.main, inputs, pin, pout) + state.probe_spend  # type: ignore[arg-type]


def probe_input_tokens() -> int:
    """ADR-122 D6: ``run.call_input_tokens``'s rule applied to PROBE_SYSTEM and PROBE_USER instead of system and card."""
    billed = run._ceil_div(len(PROBE_SYSTEM) + len(PROBE_USER), run.CHARS_PER_TOKEN) + run.schema_tokens() + run.TOOL_OVERHEAD_TOKENS
    return run._ceil_div(billed * run.INPUT_TOKEN_FACTOR_PERCENT, 100)


def probe_bound(pin: Fraction, pout: Fraction) -> Fraction:
    """The bound of ONE probe: its input estimate at the input price plus PROBE_MAX_TOKENS at the output price."""
    return (probe_input_tokens() * pin + PROBE_MAX_TOKENS * pout) / run.MILLION


def _over_ceiling(spent: Fraction, bound: Fraction, what: str) -> str | None:
    """None when the next call fits under CEILING_USD, else the stop line."""
    if spent + bound > CEILING_USD:
        return (
            f"stopped: ceiling; recorded spend USD {run._usd(spent)} plus the bound USD {run._usd(bound)} of {what} "
            f"would pass the ceiling USD {CEILING_USD}"
        )
    return None


def _ceiling_line(state: State, inputs: run.Inputs, pair: Pair, pin: Fraction, pout: Fraction, what: str) -> str | None:
    return _over_ceiling(_spend(state, inputs, pin, pout), run.call_bound(inputs.tokens[pair], pin, pout), what)


def _one_line(value: str | None) -> str | None:
    return None if value is None else value.replace("\r", " ").replace("\n", " ")


def api_error(exc: LlmHttpError) -> dict[str, Any]:
    """ADR-122 D5: status, error_type and error_message of the LlmHttpError's own fields, line breaks as spaces."""
    return {
        "status": exc.status_code,
        "error_type": _one_line(exc.error_type),
        "error_message": _one_line(exc.error_message),
    }


def _error_suffix(err: Mapping[str, Any]) -> str:
    """``: <error_type>: <error_message>`` when either is set, else empty (the stop line as before)."""
    if err["error_type"] is None and err["error_message"] is None:
        return ""
    return f": {err['error_type']}: {err['error_message']}"


def probe_request(task: str, pack: EvidencePack) -> LlmRequest:
    """One probe request (ADR-122 D3). The evidence is not sent: the provider sends ``payload_json`` only."""
    return LlmRequest(
        task=task,  # type: ignore[arg-type]
        system=PROBE_SYSTEM,
        evidence=pack,
        output_schema=AiReviewVerdict,
        max_output_tokens=PROBE_MAX_TOKENS,
        timeout_s=run.TIMEOUT_SECONDS,
        payload_json=PROBE_USER,
    )


async def run_probes(
    probe_provider: LlmProvider, pack: EvidencePack, inputs: run.Inputs, *, price_input: Fraction,
    price_output: Fraction, rf: Any, state: State,
) -> None:
    """The forced probe, then the auto probe: one ``complete`` each on the probe model's provider, no retry."""
    pin, pout = price_input, price_output
    for name, task in ((FORCED, run.TASK), (AUTO, PROBE_AUTO_TASK)):
        probe = state.probes[name]
        line = _over_ceiling(_spend(state, inputs, pin, pout), probe_bound(pin, pout), f"the {name} probe")
        if line is not None:
            probe["result"] = NOT_RUN
            state.stop = state.stop or line
            continue
        raw_text: str | None
        try:
            resp = await probe_provider.complete(probe_request(task, pack))
        except LlmSchemaError as exc:  # HTTP 200 without the tool block: the request shape was accepted
            probe["result"] = ACCEPTED
            probe["input_tokens"], probe["output_tokens"] = exc.input_tokens, exc.output_tokens
            raw_text = exc.raw_text
        except LlmHttpError as exc:
            err = api_error(exc)
            probe.update(err)
            probe["result"] = HTTP_400 if exc.status_code == 400 else f"failed:{type(exc).__name__}"
            print(f"probe {name}: HTTP {err['status']}: {err['error_type']}: {err['error_message']}", file=sys.stderr)
            continue
        except Exception as exc:
            probe["result"] = f"failed:{type(exc).__name__}"
            print(f"probe {name}: {type(exc).__name__}", file=sys.stderr)
            continue
        else:
            probe["result"] = ACCEPTED
            probe["input_tokens"], probe["output_tokens"] = resp.input_tokens, resp.output_tokens
            raw_text = resp.raw_text
        # A measured count is spent as measured; a missing one at the probe's bound (conservative).
        i = run._int(probe["input_tokens"])
        o = run._int(probe["output_tokens"])
        i = probe_input_tokens() if i is None else i
        o = PROBE_MAX_TOKENS if o is None else o
        state.probe_spend += (i * pin + o * pout) / run.MILLION
        rf.write(json.dumps({"arm": None, "run": f"probe_{name}", "raw_text": raw_text}) + "\n")
        rf.flush()


async def run_check(
    pairs: Sequence[Pair],
    inputs: run.Inputs,
    main_gateway: LlmGateway,
    probe_provider: LlmProvider,
    *,
    tenant_id: str,
    greenhouse_id: str,
    price_input: Fraction,
    price_output: Fraction,
    raw_path: Path,
    state: State,
) -> None:
    """The two probes, then (only when both were accepted) the main calls in selection order; fills ``state``."""
    pin, pout = price_input, price_output
    total = len(pairs)
    with open(raw_path, "a", encoding="utf-8") as rf:
        await run_probes(
            probe_provider, inputs.packs[pairs[0][0]], inputs, price_input=pin, price_output=pout, rf=rf, state=state,
        )
        forced, auto = state.probes[FORCED]["result"], state.probes[AUTO]["result"]
        if probe_reading(forced, auto) is not None:
            # ADR-122 D4: no main call unless both probes were accepted.
            state.stop = state.stop or f"stopped: probes forced={forced} auto={auto}"
            return

        in_a_row = 0
        for n, pair in enumerate(pairs, start=1):
            where = f"main call {n} of {total} (arm {pair[1]})"
            line = _ceiling_line(state, inputs, pair, pin, pout, where)
            if line is not None:
                state.main_stop = state.stop = line
                return
            try:
                fields, raw = await run.ask(
                    main_gateway, inputs.systems[pair[1]], inputs.packs[pair[0]],
                    tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                )
            except EgressViolation as exc:
                state.main_stop = state.stop = f"stopped: egress violation, rule {exc.rule}, on {where}"
                return
            except LlmHttpError as exc:
                state.failed += 1
                err = api_error(exc)
                suffix = _error_suffix(err)
                print(f"call failed: {where}: {run_ab._failure_kind(exc)}{suffix}", file=sys.stderr)
                if exc.status_code == 400:
                    state.stop_error = err
                    state.main_stop = state.stop = f"stopped: http 400 on {where}{suffix}"
                    return
                in_a_row += 1
                if in_a_row >= MAX_CONSECUTIVE_FAILED:
                    state.stop_error = err
                    state.main_stop = state.stop = f"stopped: {in_a_row} calls failed in a row (last: {run_ab._failure_kind(exc)})"
                    return
                continue
            except LlmError as exc:
                state.failed += 1
                print(f"call failed: {where}: {run_ab._failure_kind(exc)}", file=sys.stderr)
                in_a_row += 1
                if in_a_row >= MAX_CONSECUTIVE_FAILED:
                    state.main_stop = state.stop = f"stopped: {in_a_row} calls failed in a row (last: {type(exc).__name__})"
                    return
                continue
            except Exception as exc:
                state.main_stop = state.stop = f"stopped: unexpected {type(exc).__name__} on {where}"
                return
            in_a_row = 0
            rf.write(json.dumps({"arm": pair[1], "run": "main", "raw_text": raw["raw_text"]}) + "\n")
            rf.flush()
            state.main.append(_record(pair, fields))


# ---------------------------------------------------------------------------- main


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--round2-verdicts", required=True, type=Path, help="the committed kb_retest2_verdicts.jsonl")
    p.add_argument("--round2-diagnosis", required=True, type=Path, help="the committed kb_retest2_diagnosis.json")
    p.add_argument("--round2-meta", required=True, type=Path, help="the committed kb_retest2_run_meta.json")
    p.add_argument("--kb-text", required=True, type=Path, help="the committed kb_retest2_kb_text.json")
    p.add_argument("--episodes", required=True, type=Path, help="round 2's episode file")
    p.add_argument("--cards", required=True, type=Path, help="round 2's card file; outside the repository")
    p.add_argument("--round2-raw", type=Path, default=None, help="round 2's raw file; outside the repository")
    p.add_argument("--out-json", required=True, type=Path, help="the counts-only result")
    p.add_argument("--raw-out", required=True, type=Path, help="raw answers of this check; outside the repository")
    p.add_argument("--probe-model", required=True, help="the model named as LLM_ANTHROPIC_MODEL on Railway")
    p.add_argument("--go", default=None, help="the go words; required for a live run, written to --out-json")
    p.add_argument("--dry-run", action="store_true", help="selection, pre-check and cost bound; no key, no call")
    p.add_argument("--price-input", type=run._price, default=Fraction(run.DEFAULT_PRICE_INPUT), help="USD per million input tokens")
    p.add_argument("--price-output", type=run._price, default=Fraction(run.DEFAULT_PRICE_OUTPUT), help="USD per million output tokens")
    return p


def _check_out_paths(args: argparse.Namespace, *, live: bool) -> None:
    run._check_paths(args)  # --cards and --raw-out outside the repository
    if args.round2_raw is not None and inside_repository(Path(args.round2_raw)):
        raise Refused(f"--round2-raw {args.round2_raw} lies inside the repository; it holds model text")
    inputs = [args.round2_verdicts, args.round2_diagnosis, args.round2_meta, args.kb_text, args.episodes, args.cards]
    if args.round2_raw is not None:
        inputs.append(args.round2_raw)
    resolved = {Path(p).resolve() for p in inputs}
    for flag, path in (("--out-json", args.out_json), ("--raw-out", args.raw_out)):
        if Path(path).resolve() in resolved:
            raise Refused(f"{flag} {path} is one of the input files")
    if Path(args.out_json).resolve() == Path(args.raw_out).resolve():
        raise Refused("--out-json and --raw-out are the same file")
    if live and run._non_empty(args.raw_out):
        raise Refused(f"--raw-out {args.raw_out} exists and is not empty")


def _write_json(path: Path, doc: Mapping[str, Any]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(path).with_name(Path(path).name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def _precheck_line(pre: Mapping[str, Mapping[str, int]]) -> str:
    return "precheck: " + "; ".join(
        f"arm {arm} " + ", ".join(f"{c} {pre[arm][c]}" for c in PRECHECK_CLASSES) for arm in run.ARMS
    )


def _main(args: argparse.Namespace, provider_factory: ProviderFactory | None, sleep: run.Sleep | None) -> int:
    started = datetime.now(UTC).isoformat()
    pin, pout = args.price_input, args.price_output
    check_provider()
    check_probe_task()
    ids = None if args.dry_run else run._live_ids(args.go)
    if not args.dry_run and args.round2_raw is None:
        raise Refused("a live run needs --round2-raw for the free pre-check")
    _check_out_paths(args, live=not args.dry_run)

    pairs = lost_pairs(_read_jsonl(args.round2_verdicts, "--round2-verdicts"))
    check_diagnosis(pairs, _read_json(args.round2_diagnosis, "--round2-diagnosis"))
    meta = _read_json(args.round2_meta, "--round2-meta")
    inputs, _ = run.load_inputs(argparse.Namespace(episodes=args.episodes, cards=args.cards, kb_text=args.kb_text, round=2))
    check_identity(meta, inputs)
    if any(eid not in inputs.packs for eid, _ in pairs):
        raise Refused("a selected episode is not in --episodes or has no card")
    pre = precheck(pairs, _read_jsonl(args.round2_raw, "--round2-raw")) if args.round2_raw is not None else None
    selected = selected_by_arm(pairs)

    arm_bound = {
        arm: sum((run.call_bound(inputs.tokens[p], pin, pout) for p in pairs if p[1] == arm), Fraction(0))
        for arm in run.ARMS
    }
    probes_bound = 2 * probe_bound(pin, pout)
    total_bound = sum(arm_bound.values(), Fraction(0)) + probes_bound

    if args.dry_run:
        print("selected: " + ", ".join(f"arm {arm} {selected[arm]}" for arm in run.ARMS) + f"; total {len(pairs)}")
        if pre is not None:
            print(_precheck_line(pre))
        print(
            "cost bound: " + ", ".join(f"arm {arm} USD {run._usd(arm_bound[arm])}" for arm in run.ARMS)
            + f", probes USD {run._usd(probes_bound)}, total USD {run._usd(total_bound)} at {run._num(pin)} / "
            f"{run._num(pout)} per million tokens; ceiling USD {CEILING_USD}"
        )
        if total_bound > CEILING_USD:
            raise Refused(f"the cost bound USD {run._usd(total_bound)} is above the ceiling USD {CEILING_USD}")
        print("dry run: PASS")
        return EXIT_OK

    assert ids is not None and pre is not None
    tenant_id, greenhouse_id = ids
    model = run.read_model(run.AGENT_FILE)
    try:
        env_settings = LlmSettings.from_env()
    except ValueError:
        raise Refused("an LLM_* environment variable that must be a number does not parse") from None
    settings = dataclasses.replace(
        env_settings, enabled=True, anthropic_model=model, max_output_tokens=run.MAX_OUTPUT_TOKENS,
        timeout_seconds=run.TIMEOUT_SECONDS, max_retries=run.MAX_RETRIES,
    )
    run_ab.check_egress_all(
        [run.Call(eid, arm, 1) for eid, arm in pairs], inputs,  # type: ignore[arg-type]
        tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len,
    )

    def gateway(s: LlmSettings) -> LlmGateway:
        provider = provider_factory(s.anthropic_model) if provider_factory is not None else None
        kw: dict[str, Any] = {} if sleep is None else {"sleep": sleep}
        return LlmGateway(s, provider=provider, **kw)

    try:
        main_gateway = gateway(settings)
    except LlmConfigError:
        raise Refused("LLM_PROVIDER names a provider the gateway does not support; nothing was called") from None
    # ADR-122 D3: the probes go straight to the probe model's provider, not through a gateway.
    try:
        probe_provider: LlmProvider = (
            provider_factory(args.probe_model) if provider_factory is not None
            else anthropic_provider.AnthropicProvider(api_key=settings.anthropic_api_key, model=args.probe_model)
        )
    except LlmConfigError:
        raise Refused("the probe model's provider cannot be built (ANTHROPIC_API_KEY); nothing was called") from None

    commit, tracked_changes = run.run_state()
    source = {
        key: {"name": Path(path).name, "sha256": _sha256_file(path)}
        for key, path in (
            ("verdicts", args.round2_verdicts), ("diagnosis", args.round2_diagnosis),
            ("meta", args.round2_meta), ("kb_text", args.kb_text),
        )
    }
    state = State()
    go = args.go.strip()

    def result() -> dict[str, Any]:
        by_arm = counts_by_arm(state.main, inputs)
        return {
            "source": source,
            "model": model,
            "probe_model": args.probe_model,
            "forced_tool_tasks": sorted(anthropic_provider.FORCED_TOOL_TASKS),
            "max_output_tokens": run.MAX_OUTPUT_TOKENS,
            "prompt_versions": dict(run.PROMPT_VERSIONS_OF_ROUND[2]),
            "go": go,
            "go_recorded_utc": started,
            "started_utc": started,
            "commit": commit,
            "tracked_changes_at_run": tracked_changes,
            "ceiling_usd": CEILING_USD,
            "price_input": float(pin),
            "price_output": float(pout),
            "selected": selected,
            "precheck": pre,
            "calls": {"planned": len(pairs), "recorded": len(state.main), "failed": state.failed},
            "by_arm": by_arm,
            "lost": lost_count(state.main),
            "spend_usd": round(float(_spend(state, inputs, pin, pout)), 6),
            "stop": state.stop,
            "stop_error": state.stop_error,
            "probes": {
                "model": args.probe_model, "max_tokens": PROBE_MAX_TOKENS,
                FORCED: dict(state.probes[FORCED]), AUTO: dict(state.probes[AUTO]),
            },
            "reading": overall_reading(
                len(pairs), state.main, state.main_stop, state.probes[FORCED]["result"], state.probes[AUTO]["result"],
            ),
            "mechanism": mechanism_word(by_arm),
            "constants": {
                "CEILING_USD": CEILING_USD, "LOST_MAX": LOST_MAX, "MECHANISM_MEAN_MAX": MECHANISM_MEAN_MAX,
                "PROBE_MAX_TOKENS": PROBE_MAX_TOKENS,
            },
            "rule": RULE,
        }

    print(_precheck_line(pre), file=sys.stderr)
    print(f"cost bound: total USD {run._usd(total_bound)} (probes included); ceiling USD {CEILING_USD}", file=sys.stderr)
    Path(args.raw_out).parent.mkdir(parents=True, exist_ok=True)
    _write_json(args.out_json, result())
    try:
        asyncio.run(run_check(
            pairs, inputs, main_gateway, probe_provider, tenant_id=tenant_id, greenhouse_id=greenhouse_id,
            price_input=pin, price_output=pout, raw_path=args.raw_out, state=state,
        ))
    finally:
        doc = result()
        _write_json(args.out_json, doc)

    print(f"cutoff check: reading={doc['reading']} lost={doc['lost']} of {len(state.main)} mechanism={doc['mechanism']}")
    print(f"probes: model={args.probe_model} forced={state.probes[FORCED]['result']} auto={state.probes[AUTO]['result']}")
    if state.stop is not None:
        print(state.stop, file=sys.stderr)
        code = EXIT_STOPPED
    elif len(state.main) < len(pairs):
        code = EXIT_INCOMPLETE
    else:
        code = EXIT_OK
    print(run.SPEND_NOTE, file=sys.stderr)
    return code


def main(
    argv: Sequence[str] | None = None,
    *,
    provider_factory: ProviderFactory | None = None,
    sleep: run.Sleep | None = None,
) -> int:
    """Run the CLI. ``provider_factory(model)`` and ``sleep`` are the test seam (see the module docstring)."""
    args = _parser().parse_args(argv)
    try:
        return _main(args, provider_factory, sleep)
    except (Refused, run_ab.Refused, kb_score.Refused) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
