"""The A/B runner of the KB keep-gate (ADR-072 sections 3, 4.3 to 4.6 and 6; ADR-066 sections 9.1 and 10; task KB-11).

For every test episode it asks the agronomist's model once in arm ``no_kb`` and once in arm ``kb`` on
the same alert card, checks each answer by the citation rules and appends one record per call in the
shape the scorer reads (``score.py``). The prompt is the pre-registered one of ADR-072 section 4.4.

    python -m tests.research.kb_eval.run_ab --episodes FILE --retrieval FILE --cards FILE \\
        --verdicts FILE --meta-out FILE --raw-out FILE [--m5-sheet FILE] [--dry-run] [--pilot] [--resume]

``--dry-run`` needs no key, builds no provider and prints the planned calls, characters and estimated
input tokens per arm. A live run needs ``KB_EVAL_LIVE=1``, ``ANTHROPIC_API_KEY`` and the site's real ids
in ``KB_EVAL_TENANT_ID`` and ``KB_EVAL_GREENHOUSE_ID``; the caps, the embedder of the retrieval file, the
model line of the agent file and the egress guard on every card of the plan are all checked before the
first call. Calls go one after another through ``LlmGateway`` only (the precedent is
``tests/research/f2_mapping/run_eval.py``). A failed call writes no record; ``--resume`` makes it again.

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
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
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
    validate_alert_check,
)
from src.api.services.kb.retrieve import RetrievalResult, RetrievedItem
from src.api.services.llm.errors import EgressViolation, LlmSchemaError
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack, LlmProvider, LlmRequest
from tests.research.kb_eval import score
from tests.research.product.run_real_data_recheck import inside_repository

REPO_ROOT = Path(__file__).resolve().parents[3]
AGENT_FILE = REPO_ROOT / ".claude" / "agents" / "agronomist.md"

PROMPT_VERSION = "kb-eval-2026-12-15.1"

# ADR-072 section 4.4, word for word.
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

NO_KB_TAIL = """\
No knowledge chunks are given. `chunk_ids` is an empty list in every claim and every check."""

KB_TAIL = """\
Knowledge chunks follow. Each starts with its citation in square brackets. They are unreviewed drafts.
Every claim and every check must name in `chunk_ids` at least one citation, copied exactly, of a chunk
that supports it. Do not make a claim that no chunk supports. If no claim is left, answer cannot_tell."""

MAX_OUTPUT_TOKENS = 2048
TIMEOUT_SECONDS = 120.0
MAX_RETRIES = 2
# The hard caps of ADR-072 section 6, checked before the first call of every live run.
MAX_CALLS = 210
MAX_EST_INPUT_TOKENS = 2000000
CHARS_PER_TOKEN = 4
FORM_REASONS = ("schema", "uncited_claim", "unknown_citation", "unknown_evidence_ref")
LIVE_ENV = "KB_EVAL_LIVE"
KEY_ENV = "ANTHROPIC_API_KEY"
ID_ENV = ("KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID")
VOYAGE_PREFIX = "voyage:"
TASK = "f1_explain"
ARMS = ("no_kb", "kb")
PILOT_PER_LABEL = 2
M5_SAMPLE = 20

EXIT_OK = 0
EXIT_INCOMPLETE = 1
EXIT_REFUSED = 2


class Refused(Exception):
    """The run cannot start or must stop; the message is one line and holds no key and no real id."""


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


def estimate(plan: Sequence[Call], inputs: Inputs) -> dict[str, dict[str, int]]:
    """Per arm and in total: calls, sum and largest of (system prompt + card JSON) characters, tokens."""
    out: dict[str, dict[str, int]] = {}
    card_chars = {eid: len(pack.to_json()) for eid, pack in inputs.packs.items()}
    for name in (*ARMS, "total"):
        sizes = [
            len(system_prompt(c.arm, inputs.retrieved[c.episode_id])) + card_chars[c.episode_id]
            for c in plan
            if name == "total" or c.arm == name
        ]
        total = sum(sizes)
        out[name] = {
            "calls": len(sizes),
            "chars_sum": total,
            "chars_max": max(sizes, default=0),
            "est_input_tokens": math.ceil(total / CHARS_PER_TOKEN),
        }
    return out


def _print_estimate(est: Mapping[str, Mapping[str, int]]) -> None:
    for name, e in est.items():
        print(
            f"{name}: calls {e['calls']}, characters sum {e['chars_sum']}, largest {e['chars_max']}, "
            f"estimated input tokens {e['est_input_tokens']}"
        )
    t = est["total"]
    print(
        f"caps: calls {t['calls']} of at most {MAX_CALLS}; estimated input tokens {t['est_input_tokens']} "
        f"of at most {MAX_EST_INPUT_TOKENS}"
    )


def check_caps(est: Mapping[str, Mapping[str, int]]) -> None:
    t = est["total"]
    if t["calls"] > MAX_CALLS:
        raise Refused(f"{t['calls']} planned calls exceed MAX_CALLS={MAX_CALLS}; nothing was called")
    if t["est_input_tokens"] > MAX_EST_INPUT_TOKENS:
        raise Refused(
            f"{t['est_input_tokens']} estimated input tokens exceed MAX_EST_INPUT_TOKENS={MAX_EST_INPUT_TOKENS}; "
            "nothing was called"
        )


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


def judge(arm: str, raw_text: str, pack: EvidencePack, retrieved: RetrievalResult) -> tuple[str, str | None, list]:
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


# ---------------------------------------------------------------------------- inputs


def _load_json(path: Path, what: str) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise Refused(f"{what} {path} does not exist") from exc
    except json.JSONDecodeError as exc:
        raise Refused(f"{what} {path} is not JSON ({exc.msg})") from exc


def load_inputs(args: argparse.Namespace, *, pilot: bool) -> tuple[Inputs, list[Call]]:
    episode_doc = _load_json(args.episodes, "episode file")
    retrieval_doc = _load_json(args.retrieval, "retrieval file")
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
) -> tuple[dict[str, int], set[str]]:
    failed = dict.fromkeys(ARMS, 0)
    models: set[str] = set()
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
                resp = await gateway.complete(req, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
            except LlmSchemaError as exc:
                raw_text = exc.raw_text or ""
                input_tokens, output_tokens, model = exc.input_tokens, exc.output_tokens, exc.model
                verdict, reason, cited = CANNOT_TELL, SCHEMA, []
            except EgressViolation as exc:
                raise Refused(
                    f"egress violation, rule {exc.rule}, on {call.episode_id} arm {call.arm}; the run stopped"
                ) from None
            except Exception as exc:  # noqa: BLE001 -- a failed call stores nothing; --resume makes it again
                failed[call.arm] += 1
                print(
                    f"call failed: {call.episode_id} arm {call.arm} run {call.run}: {type(exc).__name__}",
                    file=sys.stderr,
                )
                continue
            else:
                raw_text = resp.raw_text
                input_tokens, output_tokens, model = resp.input_tokens, resp.output_tokens, resp.model
                verdict, reason, cited = judge(call.arm, raw_text, pack, retrieved)
            if model:
                models.add(model)
            rf.write(json.dumps({"episode_id": call.episode_id, "arm": call.arm, "run": call.run, "raw_text": raw_text}) + "\n")
            rf.flush()
            record = {
                "episode_id": call.episode_id,
                "arm": call.arm,
                "run": call.run,
                "verdict": verdict,
                "reason": reason,
                "cited": cited,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
            }
            vf.write(json.dumps({k: record[k] for k in score.RECORD_KEYS}) + "\n")
            vf.flush()
    return failed, models


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


def _summary(plan: Sequence[Call], records: Sequence[Mapping[str, Any]], failed: Mapping[str, int]) -> dict[str, Any]:
    planned = {c.key for c in plan}
    mine = {_key(r): r for r in records if _key(r) in planned}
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


# ---------------------------------------------------------------------------- M5 sheet


def m5_claims(verdicts_path: Path, raw_path: Path) -> list[tuple[str, int, Any]]:
    """``(episode_id, position, claim)`` of every claim of arm kb, run 1, whose stored reason is null."""
    raw: dict[tuple[str, str, int], str] = {_key(r): r["raw_text"] for r in read_records(raw_path)}
    out: list[tuple[str, int, Any]] = []
    for rec in read_records(verdicts_path):
        if rec["arm"] != "kb" or rec["run"] != 1 or rec["reason"] is not None:
            continue
        text = raw.get(_key(rec))
        if text is None:
            continue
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
    ap.add_argument("--resume", action="store_true", help="skip every call already in --verdicts")
    return ap


def _form_share(plan: Sequence[Call], records: Sequence[Mapping[str, Any]]) -> None:
    planned = {c.key for c in plan}
    for arm in ARMS:
        recs = [r for r in records if _key(r) in planned and r["arm"] == arm]
        lost = sum(1 for r in recs if r["reason"] in FORM_REASONS)
        share = (100.0 * lost / len(recs)) if recs else 0.0
        print(f"pilot arm {arm}: {lost} of {len(recs)} records lost to form ({share:.1f} %)")


def _main(args: argparse.Namespace, provider: LlmProvider | None) -> int:
    started = datetime.now(UTC).isoformat()
    ids: tuple[str, str] | None = None
    if not args.dry_run:
        ids = _live_ids()
    if args.pilot and args.m5_sheet is not None:
        raise Refused("--m5-sheet is for a normal run only, not with --pilot")
    _check_paths(args)
    inputs, plan = load_inputs(args, pilot=args.pilot)
    est = estimate(plan, inputs)
    if args.dry_run:
        _print_estimate(est)
        return EXIT_OK

    assert ids is not None
    retrieval_meta = inputs.retrieval_doc.get("meta") or {}
    embedder = str(retrieval_meta.get("embedder_model_id") or "")
    if not embedder.startswith(VOYAGE_PREFIX):
        raise Refused(f"the retrieval file's embedder {embedder!r} is not voyage:...; hash-test vectors carry no meaning")
    check_caps(est)
    if not args.resume:
        for flag, path in (("--verdicts", args.verdicts), ("--raw-out", args.raw_out)):
            if _non_empty(path):
                raise Refused(f"{flag} {path} exists and is not empty; pass --resume to continue it")
    model = read_model(AGENT_FILE)
    settings = dataclasses.replace(
        LlmSettings.from_env(),
        enabled=True,
        anthropic_model=model,
        timeout_seconds=TIMEOUT_SECONDS,
        max_retries=MAX_RETRIES,
    )
    tenant_id, greenhouse_id = ids
    check_egress_all(plan, inputs, tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len)

    done = {_key(r) for r in read_records(args.verdicts)} if args.resume else set()
    for path in (args.verdicts, args.raw_out, args.meta_out):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    gateway = LlmGateway(settings, provider=provider)
    failed, models = asyncio.run(
        _run_calls(
            plan,
            inputs,
            gateway,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            done=done,
            verdicts_path=args.verdicts,
            raw_path=args.raw_out,
        )
    )

    records = read_records(args.verdicts)
    summary = _summary(plan, records, failed)
    if args.resume and Path(args.meta_out).is_file():
        try:
            models |= set(json.loads(Path(args.meta_out).read_text(encoding="utf-8")).get("models_answered") or [])
        except (json.JSONDecodeError, AttributeError):
            pass
    status = _git("status", "--porcelain", "--untracked-files=no")
    meta = {
        "commit": _git("rev-parse", "HEAD"),
        "tracked_changes_at_run": None if status is None else bool(status),
        "pilot": bool(args.pilot),
        "model": model,
        "models_answered": sorted(models),
        "prompt_version": PROMPT_VERSION,
        "embedder_model_id": retrieval_meta.get("embedder_model_id"),
        "limits": retrieval_meta.get("limits"),
        "cards_sha256": inputs.cards_sha256,
        "episodes_source": inputs.episode_doc.get("source"),
        "calls": summary["calls"],
        "tokens": summary["tokens"],
        "reasons": summary["reasons"],
        "started_utc": started,
        "ended_utc": datetime.now(UTC).isoformat(),
    }
    Path(args.meta_out).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    if args.pilot:
        _form_share(plan, records)
    if summary["missing"]:
        print(f"{summary['missing']} calls failed; run again with --resume")
        return EXIT_INCOMPLETE
    if args.m5_sheet is not None:
        sheet, drawn = build_m5_sheet(args.verdicts, args.raw_out, inputs.retrieved, int(inputs.episode_doc["seed"]))
        Path(args.m5_sheet).parent.mkdir(parents=True, exist_ok=True)
        Path(args.m5_sheet).write_text(sheet, encoding="utf-8")
        print(f"wrote the M5 sheet with {len(drawn)} claims", file=sys.stderr)
    print(f"all {len(plan)} planned calls have a record", file=sys.stderr)
    return EXIT_OK


def main(argv: Sequence[str] | None = None, *, provider: LlmProvider | None = None) -> int:
    """Run the CLI. ``provider`` is for the tests: it is handed to LlmGateway instead of the real one."""
    args = _parser().parse_args(argv)
    try:
        return _main(args, provider)
    except Refused as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED


if __name__ == "__main__":
    raise SystemExit(main())
