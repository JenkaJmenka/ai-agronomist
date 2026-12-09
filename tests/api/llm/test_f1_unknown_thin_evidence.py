"""F1 on thin evidence: ungrounded answers are stored 'unknown', never repaired (ADR-018 §5.2, §5.3).

Real path: persisted episode -> enqueue_explanations -> handle_llm_explain ->
build_f1_evidence -> LlmGateway -> fake provider with a fixed answer. No network.
The site measures air temperature only.
"""
from __future__ import annotations

import json

import pytest
import pytest_asyncio

from tests.fixtures.llm.f1_harness import (
    GROUNDED_ANSWER,
    RecordingProvider,
    chan,
    episode,
    llm_env,
    make_factory,
    readings,
    run_pipeline,
    seed,
)

# Cites only real refs and allowed codes, but names a vent position sensor the site does not have.
VENT_ANSWER = json.dumps({
    "status": "explained",
    "likely_cause": {"code": "ventilation_failure", "label": "Vents stuck closed", "confidence": "medium"},
    "hypotheses": [{"code": "ventilation_failure", "label": "Vent position sensor shows the vents stuck closed",
                    "confidence": "medium", "supports": ["ev1"], "contradicts": []}],
    "missing_data": [],
    "checks": [{"step": "Verify the vent position sensor reading", "kind": "verify_sensor"}],
    "unknown_reason": None,
})

EXPLAINED_NO_SUPPORT = json.dumps({
    "status": "explained",
    "likely_cause": {"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "high"},
    "hypotheses": [{"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "high",
                    "supports": [], "contradicts": []}],
    "missing_data": [], "checks": [], "unknown_reason": None,
})

HONEST_REASON = "Only air temperature is measured; the evidence cannot separate the causes"
HONEST_UNKNOWN = json.dumps({
    "status": "unknown", "likely_cause": None,
    "hypotheses": [{"code": "ventilation_failure", "label": "Ventilation not keeping up", "confidence": "low",
                    "supports": ["ev1"], "contradicts": []}],
    "missing_data": [{"what": "vent position", "why": "would tell ventilation apart from heating"}],
    "checks": [{"step": "Ask the grower whether the vents moved", "kind": "ask_grower"}],
    "unknown_reason": HONEST_REASON,
})

UNKNOWN_REF = GROUNDED_ANSWER.replace('"supports": ["ev1"]', '"supports": ["ev99"]')
NOT_SCHEMA = '{"verdict": "probably the heater"}'


@pytest.fixture(autouse=True)
def _llm_on(monkeypatch):
    llm_env(monkeypatch)


async def _air_temp_only_site(tmp_path, name="f1d_unknown.db", *extra):
    engine, factory = await make_factory(tmp_path / name)
    await seed(factory, episode(), chan("air_temp", quantity="air_temperature"), *readings(["air_temp"]), *extra)
    return engine, factory


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine, f = await _air_temp_only_site(tmp_path)
    yield f
    await engine.dispose()


def _assert_ungrounded(row, answer: str) -> None:
    assert row.status == "unknown"
    assert row.unknown_reason is not None and row.unknown_reason.startswith("ungrounded_output:")
    assert row.likely_cause_code is None and row.likely_cause_label is None and row.confidence is None
    assert row.result is None
    assert row.raw_output == answer
    assert row.error is None and row.evidence and row.evidence_hash


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason=(
        "DEFECT, ADR-018 §5.3 bullet 3 ('a channel or quantity named in a hypothesis or check that is not "
        "measured in the inventory'): validate_f1 flags only names present in the inventory with a non-measured "
        "status (_unmeasured_names in src/api/services/llm/f1.py); a sensor absent from the inventory passes "
        "and the row is stored 'explained'"
    ),
)
async def test_answer_citing_absent_sensor_is_stored_unknown(factory, monkeypatch):
    """The inventory holds air_temp only; the answer names a vent position sensor (§5.3 bullet 3).

    Reached the provider (one call), so the verdict is the validator's, not the guard's.
    """
    provider = RecordingProvider(VENT_ANSWER)
    row = await run_pipeline(factory, monkeypatch, provider)
    assert provider.calls == 1
    sent = json.loads(provider.payloads[0])
    assert [(i["channel_key"], i["status"]) for i in sent["inventory"]["items"]] == [("air_temp", "measured")]
    _assert_ungrounded(row, VENT_ANSWER)


async def test_answer_citing_unmeasured_inventory_sensor_is_stored_unknown(tmp_path, monkeypatch):
    """Same answer, but the site declares vent_position with a non-measured status."""
    engine, factory = await _air_temp_only_site(
        tmp_path, "f1d_placeholder.db", chan("vent_position", status="placeholder", quantity="vent_position"),
    )
    try:
        provider = RecordingProvider(VENT_ANSWER)
        row = await run_pipeline(factory, monkeypatch, provider)
    finally:
        await engine.dispose()
    assert provider.calls == 1
    _assert_ungrounded(row, VENT_ANSWER)
    assert row.unknown_reason == "ungrounded_output:unmeasured_channel"


async def test_explained_without_support_is_stored_unknown(factory, monkeypatch):
    provider = RecordingProvider(EXPLAINED_NO_SUPPORT)
    row = await run_pipeline(factory, monkeypatch, provider)
    assert provider.calls == 1
    _assert_ungrounded(row, EXPLAINED_NO_SUPPORT)
    assert row.unknown_reason == "ungrounded_output:empty_supports"


async def test_honest_unknown_is_stored_unknown(factory, monkeypatch):
    provider = RecordingProvider(HONEST_UNKNOWN)
    row = await run_pipeline(factory, monkeypatch, provider)
    assert provider.calls == 1
    assert row.status == "unknown"
    assert row.unknown_reason == HONEST_REASON  # the model's own reason, not an ungrounded_output rule
    assert row.likely_cause_code is None and row.confidence is None
    assert row.result is not None and row.result["status"] == "unknown"
    assert row.result["missing_data"] == [
        {"what": "vent position", "why": "would tell ventilation apart from heating"}]
    assert row.raw_output is None  # grounded: nothing to review


@pytest.mark.parametrize(
    ("answer", "expected_status", "expected_reason", "keeps_raw"),
    [
        (GROUNDED_ANSWER, "explained", None, False),
        (HONEST_UNKNOWN, "unknown", HONEST_REASON, False),
        (UNKNOWN_REF, "unknown", "ungrounded_output:unknown_ref", True),
        (EXPLAINED_NO_SUPPORT, "unknown", "ungrounded_output:empty_supports", True),
        (NOT_SCHEMA, "unknown", "ungrounded_output:schema", True),
    ],
    ids=["grounded_explained", "honest_unknown", "unknown_ref", "empty_supports", "schema_error"],
)
async def test_raw_output_kept_only_when_validation_failed(
    factory, monkeypatch, answer, expected_status, expected_reason, keeps_raw
):
    provider = RecordingProvider(answer)
    row = await run_pipeline(factory, monkeypatch, provider)
    assert provider.calls == 1
    assert (row.status, row.unknown_reason) == (expected_status, expected_reason)
    if keeps_raw:
        assert row.raw_output == answer
    else:
        assert row.raw_output is None
