"""The citation validator of ADR-066 section 9.1 (KB-3): one test per rule, plus the passing cases."""

from __future__ import annotations

import copy
import json

import pytest

from src.api.services.kb.citations import RULES, validate_alert_check
from src.api.services.kb.retrieve import RetrievalResult, RetrievedItem


def item(
    chunk_id: str,
    *,
    version: int = 1,
    review_status: str = "reviewed",
    licence_status: str = "checked",
) -> RetrievedItem:
    return RetrievedItem(
        chunk_id=chunk_id, version=version, content_hash="0" * 64, collection="alert_playbooks",
        title=chunk_id, body="body", source="test fixture", licence="own",
        licence_status=licence_status, review_status=review_status, stale_review=False,
        distance=None, citation=f"{chunk_id}@{version}",
    )


PLAYBOOK = "alert_playbooks/flat#rest"
RELATION = "sensor_relations/rh_temp#night"
UNREVIEWED = "fault_patterns/rh#stuck"
UNCHECKED = "crop_climate/tomato#night"
NOT_RETRIEVED = "crop_climate/tomato#day"

RETRIEVED = RetrievalResult(
    items=[
        item(PLAYBOOK, version=2),
        item(RELATION),
        item(UNREVIEWED, review_status="unreviewed"),
        item(UNCHECKED, licence_status="unchecked"),
    ]
)
EVIDENCE = {"ev1", "ev2"}


def answer(**overrides) -> dict:
    base = {
        "verdict": "likely_false_alarm",
        "claims": [
            {"text": "Humidity rests at the limit at night.", "chunk_ids": [f"{PLAYBOOK}@2"],
             "evidence_refs": ["ev1"]},
        ],
        "checks": [{"text": "Look at the fogging schedule.", "chunk_ids": [f"{RELATION}@1"]}],
        "kb_gap": None,
    }
    base.update(overrides)
    return base


def check(raw, **kwargs):
    return validate_alert_check(raw, retrieved=RETRIEVED, evidence_refs=EVIDENCE, **kwargs)


def cites(citation: str, *, in_check: bool = False) -> dict:
    if in_check:
        return answer(checks=[{"text": "Look.", "chunk_ids": [citation]}])
    return answer(claims=[{"text": "A claim.", "chunk_ids": [f"{PLAYBOOK}@2", citation],
                           "evidence_refs": ["ev1"]}])


def test_rules_are_in_the_order_of_the_spec():
    assert RULES == (
        "schema", "uncited_claim", "unknown_citation", "unreviewed_citation",
        "unchecked_licence_citation", "unknown_evidence_ref", "no_claim",
    )


def test_valid_answer_keeps_verdict():
    for verdict in ("likely_false_alarm", "plausible_fault"):
        result = check(answer(verdict=verdict))
        assert result.verdict == verdict
        assert result.reason is None
        assert result.answer is not None and result.answer.verdict == verdict
    # A valid cannot_tell stays cannot_tell with no reason, also without claims.
    result = check(answer(verdict="cannot_tell", claims=[], checks=[], kb_gap="no night band"))
    assert (result.verdict, result.reason) == ("cannot_tell", None)
    # A JSON string is accepted as well as a dict.
    assert check(json.dumps(answer())).verdict == "likely_false_alarm"


@pytest.mark.parametrize(
    "raw",
    [
        "not json at all",
        "[1, 2, 3]",
        json.dumps(answer(verdict="probably_fine")),
        json.dumps({k: v for k, v in answer().items() if k != "claims"}),
        answer(extra_field="free text"),
        answer(claims=[{"text": "x", "chunk_ids": "alert_playbooks/flat#rest@2",
                        "evidence_refs": []}]),
        answer(claims=[{"text": "x", "chunk_ids": [f"{PLAYBOOK}@2"]}]),
        42,
    ],
)
def test_schema_gives_cannot_tell(raw):
    result = check(raw)
    assert (result.verdict, result.reason) == ("cannot_tell", "schema")
    assert result.answer is None
    assert result.raw is raw


@pytest.mark.parametrize("in_check", [False, True])
def test_uncited_claim_gives_cannot_tell(in_check):
    if in_check:
        raw = answer(checks=[{"text": "Look at the vents.", "chunk_ids": []}])
    else:
        raw = answer(claims=[{"text": "It is a rest.", "chunk_ids": [], "evidence_refs": ["ev1"]}])
    result = check(raw)
    assert (result.verdict, result.reason) == ("cannot_tell", "uncited_claim")
    assert result.answer is not None


@pytest.mark.parametrize("in_check", [False, True])
def test_unknown_citation_gives_cannot_tell(in_check):
    result = check(cites("alert_playbooks/invented#chunk@1", in_check=in_check))
    assert (result.verdict, result.reason) == ("cannot_tell", "unknown_citation")


def test_citation_of_existing_but_not_retrieved_chunk_is_unknown():
    # NOT_RETRIEVED may well exist in the KB; this call did not retrieve it.
    result = check(cites(f"{NOT_RETRIEVED}@1"))
    assert (result.verdict, result.reason) == ("cannot_tell", "unknown_citation")


@pytest.mark.parametrize("citation", [f"{PLAYBOOK}@1", f"{PLAYBOOK}@3", PLAYBOOK, f"{PLAYBOOK}@"])
def test_wrong_version_is_unknown_citation(citation):
    # PLAYBOOK was retrieved at version 2; another version or none is unknown.
    result = check(cites(citation))
    assert (result.verdict, result.reason) == ("cannot_tell", "unknown_citation")


@pytest.mark.parametrize("in_check", [False, True])
def test_unreviewed_citation_gives_cannot_tell(in_check):
    result = check(cites(f"{UNREVIEWED}@1", in_check=in_check))
    assert (result.verdict, result.reason) == ("cannot_tell", "unreviewed_citation")


def test_unreviewed_allowed_only_with_flag():
    raw = cites(f"{UNREVIEWED}@1")
    assert check(raw).reason == "unreviewed_citation"
    allowed = check(raw, allow_unreviewed=True)
    assert (allowed.verdict, allowed.reason) == ("likely_false_alarm", None)
    # The licence switch does not allow an unreviewed citation.
    assert check(raw, allow_unchecked_licence=True).reason == "unreviewed_citation"


@pytest.mark.parametrize("in_check", [False, True])
def test_unchecked_licence_citation_gives_cannot_tell(in_check):
    # UNCHECKED is retrieved and reviewed; only its licence is unchecked.
    result = check(cites(f"{UNCHECKED}@1", in_check=in_check))
    assert (result.verdict, result.reason) == ("cannot_tell", "unchecked_licence_citation")
    # Allowing unreviewed citations does not change that.
    assert check(cites(f"{UNCHECKED}@1", in_check=in_check),
                 allow_unreviewed=True).reason == "unchecked_licence_citation"


def test_unchecked_licence_allowed_only_with_flag():
    raw = cites(f"{UNCHECKED}@1")
    assert check(raw).reason == "unchecked_licence_citation"
    allowed = check(raw, allow_unchecked_licence=True)
    assert (allowed.verdict, allowed.reason) == ("likely_false_alarm", None)


def test_unknown_evidence_ref_gives_cannot_tell():
    raw = answer(claims=[{"text": "Night rest.", "chunk_ids": [f"{PLAYBOOK}@2"],
                          "evidence_refs": ["ev1", "ev9"]}])
    result = check(raw)
    assert (result.verdict, result.reason) == ("cannot_tell", "unknown_evidence_ref")


@pytest.mark.parametrize("verdict", ["plausible_fault", "likely_false_alarm"])
def test_no_claim_gives_cannot_tell(verdict):
    result = check(answer(verdict=verdict, claims=[]))
    assert (result.verdict, result.reason) == ("cannot_tell", "no_claim")


def test_first_failing_rule_wins():
    # Uncited claim and unknown evidence ref at once: the earlier rule is the reason.
    raw = answer(claims=[
        {"text": "a", "chunk_ids": [], "evidence_refs": ["ev9"]},
        {"text": "b", "chunk_ids": [f"{UNREVIEWED}@1"], "evidence_refs": []},
    ])
    assert check(raw).reason == "uncited_claim"
    raw = answer(claims=[
        {"text": "b", "chunk_ids": [f"{UNCHECKED}@1"], "evidence_refs": ["ev9"]},
        {"text": "c", "chunk_ids": [f"{UNREVIEWED}@1"], "evidence_refs": []},
    ])
    assert check(raw).reason == "unreviewed_citation"


def test_raw_answer_is_kept():
    as_dict = cites(f"{NOT_RETRIEVED}@1")
    snapshot = copy.deepcopy(as_dict)
    result = check(as_dict)
    assert result.reason == "unknown_citation"
    assert result.raw is as_dict
    assert as_dict == snapshot  # nothing repaired
    assert result.answer is not None
    assert result.answer.claims[0].chunk_ids == [f"{PLAYBOOK}@2", f"{NOT_RETRIEVED}@1"]

    as_text = json.dumps(answer(claims=[]))
    result = check(as_text)
    assert result.reason == "no_claim"
    assert result.raw == as_text
    assert result.raw is as_text
