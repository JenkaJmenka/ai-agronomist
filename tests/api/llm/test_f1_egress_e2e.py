"""F1 egress end to end: a planted identifier or raw series never reaches the provider (ADR-018 §4.2, §4.3).

Real path: persisted episode -> enqueue_explanations -> handle_llm_explain ->
build_f1_evidence -> LlmGateway (guard) -> recording fake provider. No network.
Each negative test also checks that the planted value really is in the built
pack, so it is the guard that stops it, not the builder dropping it.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
import pytest_asyncio

from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.guard import check_egress
from src.db.models import OperationalConfig
from tests.fixtures.llm.f1_harness import (
    EPISODE_ID,
    GH,
    ONSET,
    TENANT,
    RecordingProvider,
    chan,
    episode,
    incident,
    llm_env,
    make_factory,
    readings,
    run_pipeline,
    seed,
)

EMAIL = "owner@farm.example"


@pytest.fixture(autouse=True)
def _llm_on(monkeypatch):
    llm_env(monkeypatch)


@pytest_asyncio.fixture
async def factory(tmp_path):
    engine, f = await make_factory(tmp_path / "f1d_egress.db")
    yield f
    await engine.dispose()


async def _clean_site(factory, *extra):
    await seed(factory, episode(), chan("air_temp"), *readings(["air_temp"]), *extra)


async def _pack_json(factory) -> str:
    async with factory() as db:
        pack = await build_f1_evidence(db, episode_id=EPISODE_ID, tenant_id=TENANT, greenhouse_id=GH)
    return pack.to_json()


def _guard_rule(payload: str) -> str:
    with pytest.raises(EgressViolation) as exc:
        check_egress(payload, tenant_id=TENANT, greenhouse_id=GH)
    return exc.value.rule


def _assert_blocked(row, provider: RecordingProvider) -> None:
    assert provider.calls == 0, "the provider received a payload the guard must have stopped"
    assert provider.payloads == []
    assert row.status == "failed"
    assert row.error == "egress_violation"


async def test_clean_episode_reaches_provider_once(factory, monkeypatch):
    """Positive control: the same path with nothing planted sends exactly one payload."""
    await _clean_site(
        factory,
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH,
                          config_json={"setpoints": {"air_temp": {"day": [18, 24]}}}),
        incident(ONSET + dt.timedelta(minutes=30)),
    )
    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)

    assert provider.calls == 1
    payload = provider.payloads[0]
    assert payload is not None and payload.startswith("{")
    sent = json.loads(payload)
    assert sent["episode"]["ref"] == "ev1"
    assert [i["channel_key"] for i in sent["inventory"]["items"]] == ["air_temp"]
    assert sent["setpoints"] and sent["baseline_hypothesis"]["cause_code"] == "ventilation_failure"
    assert TENANT not in payload and GH not in payload and EPISODE_ID not in payload
    assert row.status == "explained" and row.error is None
    assert row.evidence == sent  # the stored evidence is what was sent


async def test_planted_tenant_id_never_reaches_provider(factory, monkeypatch):
    await _clean_site(factory, chan(TENANT, status="placeholder"))
    assert _guard_rule(await _pack_json(factory)) == "real_id"  # it is in the pack

    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)
    _assert_blocked(row, provider)


async def test_planted_greenhouse_id_never_reaches_provider(factory, monkeypatch):
    await seed(
        factory, episode(), chan("air_temp", location=f"{GH}_bay_2"), *readings(["air_temp"]),
    )
    assert _guard_rule(await _pack_json(factory)) == "real_id"

    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)
    _assert_blocked(row, provider)


async def test_planted_email_never_reaches_provider(factory, monkeypatch):
    """An email in the site config (a setpoint key) travels as Setpoint.channel."""
    await _clean_site(
        factory,
        OperationalConfig(tenant_id=TENANT, greenhouse_id=GH,
                          config_json={"setpoints": {EMAIL: {"day": [18, 24]}}}),
    )
    assert EMAIL in await _pack_json(factory)
    assert _guard_rule(await _pack_json(factory)) == "email"

    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)
    _assert_blocked(row, provider)


async def test_vendor_field_email_is_dropped_by_typed_build(factory, monkeypatch):
    """vendor_field is not an EvidencePack field (§4.1): the pack is clean and is sent without it."""
    await seed(
        factory, episode(), chan("air_temp", vendor_field=f"Temp {EMAIL}", status_reason=TENANT),
        *readings(["air_temp"]),
    )
    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)
    assert provider.calls == 1
    assert EMAIL not in provider.payloads[0] and TENANT not in provider.payloads[0]
    assert row.status == "explained"


async def test_raw_series_never_reaches_provider(factory, monkeypatch):
    """A raw series hidden in a site channel key (InventoryItem.channel_key), which the typed build carries."""
    series = [round(20.0 + k / 10, 1) for k in range(12)]
    assert len(series) > 8
    planted = json.dumps(series)
    await _clean_site(factory, chan(planted, status="placeholder"))
    payload = await _pack_json(factory)
    assert planted in [i["channel_key"] for i in json.loads(payload)["inventory"]["items"]]
    assert _guard_rule(payload) == "numeric_array"

    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)
    _assert_blocked(row, provider)


async def test_series_in_incident_text_is_dropped_by_the_builder(factory, monkeypatch):
    """Series in the Incident's free-text keys never travel: the builder writes evidence from templates only."""
    as_array = [round(517.31 + k * 3.07, 2) for k in range(12)]
    as_prose = [round(913.57 + k * 2.13, 2) for k in range(12)]
    prose = ", ".join(str(v) for v in as_prose)
    await _clean_site(
        factory,
        incident(ONSET + dt.timedelta(minutes=30), details={
            "pattern_type": "dependency", "fault_type": "temp_band_high",
            "evidence": [json.dumps(as_array)],
            "reasoning": f"Temperature read {prose}",
            "pattern_explanation": f"Series {prose}",
        }),
    )
    provider = RecordingProvider()
    row = await run_pipeline(factory, monkeypatch, provider)

    assert provider.calls == 1
    payload = provider.payloads[0]
    sent = json.loads(payload)
    # The Incident was read (so the drop is the builder's, not a missed lookup).
    assert sent["baseline_hypothesis"]["evidence"] == [
        "Rule-based pattern: dependency", "Rule-based fault type: temp_band_high",
    ]
    for v in as_array + as_prose:
        assert str(v) not in payload, f"{v} from the Incident text reached the provider"
    assert row.status == "explained" and row.error is None
