"""Deterministic citation validator for the agronomist agent's answer (ADR-066 section 9.1).

Pure: no database, no I/O. The rules run in a fixed order; the first that fails
turns the answer into ``cannot_tell`` with the rule's name as the reason.
Nothing is repaired, nothing is asked again, and the raw answer is kept.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, ValidationError

from src.api.services.kb.retrieve import RetrievalResult, RetrievedItem

Verdict = Literal["plausible_fault", "likely_false_alarm", "cannot_tell"]
CANNOT_TELL: Verdict = "cannot_tell"
VERDICTS_NEEDING_A_CLAIM: frozenset[str] = frozenset({"plausible_fault", "likely_false_alarm"})

# Reasons, in the order the rules run.
SCHEMA = "schema"
UNCITED_CLAIM = "uncited_claim"
UNKNOWN_CITATION = "unknown_citation"
UNREVIEWED_CITATION = "unreviewed_citation"
UNCHECKED_LICENCE_CITATION = "unchecked_licence_citation"
UNKNOWN_EVIDENCE_REF = "unknown_evidence_ref"
NO_CLAIM = "no_claim"
RULES: tuple[str, ...] = (
    SCHEMA,
    UNCITED_CLAIM,
    UNKNOWN_CITATION,
    UNREVIEWED_CITATION,
    UNCHECKED_LICENCE_CITATION,
    UNKNOWN_EVIDENCE_REF,
    NO_CLAIM,
)


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    chunk_ids: list[str]
    evidence_refs: list[str]


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    chunk_ids: list[str]


class AlertCheck(BaseModel):
    """The one JSON object the agent answers with."""

    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    claims: list[Claim]
    checks: list[Check]
    kb_gap: Optional[str] = None


@dataclass(frozen=True)
class CheckedAlert:
    """The stored result: ``reason`` is None or the name of the first failing rule."""

    verdict: Verdict
    reason: Optional[str]
    answer: Optional[AlertCheck]
    raw: Union[str, dict[str, Any]]


def _parse(raw: Any) -> Optional[AlertCheck]:
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(data, dict):
            return None
        return AlertCheck.model_validate(data)
    except (ValueError, ValidationError):
        return None


def _first_failing_rule(
    answer: AlertCheck,
    *,
    retrieved: RetrievalResult,
    evidence_refs: set[str],
    allow_unreviewed: bool,
    allow_unchecked_licence: bool,
) -> Optional[str]:
    cited_lists = [claim.chunk_ids for claim in answer.claims] + [
        check.chunk_ids for check in answer.checks
    ]
    if any(not chunk_ids for chunk_ids in cited_lists):
        return UNCITED_CLAIM

    by_citation: dict[str, RetrievedItem] = {item.citation: item for item in retrieved.items}
    cited = [citation for chunk_ids in cited_lists for citation in chunk_ids]
    if any(citation not in by_citation for citation in cited):
        return UNKNOWN_CITATION

    cited_items = [by_citation[citation] for citation in cited]
    if not allow_unreviewed and any(item.review_status != "reviewed" for item in cited_items):
        return UNREVIEWED_CITATION
    if not allow_unchecked_licence and any(
        item.licence_status != "checked" for item in cited_items
    ):
        return UNCHECKED_LICENCE_CITATION

    if any(ref not in evidence_refs for claim in answer.claims for ref in claim.evidence_refs):
        return UNKNOWN_EVIDENCE_REF

    if answer.verdict in VERDICTS_NEEDING_A_CLAIM and not answer.claims:
        return NO_CLAIM
    return None


def validate_alert_check(
    raw: Union[str, dict[str, Any]],
    *,
    retrieved: RetrievalResult,
    evidence_refs: set[str],
    allow_unreviewed: bool = False,
    allow_unchecked_licence: bool = False,
) -> CheckedAlert:
    """Apply the rules of ADR-066 section 9.1 to one answer against this call's retrieved set."""
    answer = _parse(raw)
    if answer is None:
        return CheckedAlert(verdict=CANNOT_TELL, reason=SCHEMA, answer=None, raw=raw)
    reason = _first_failing_rule(
        answer,
        retrieved=retrieved,
        evidence_refs=evidence_refs,
        allow_unreviewed=allow_unreviewed,
        allow_unchecked_licence=allow_unchecked_licence,
    )
    verdict: Verdict = CANNOT_TELL if reason is not None else answer.verdict
    return CheckedAlert(verdict=verdict, reason=reason, answer=answer, raw=raw)
