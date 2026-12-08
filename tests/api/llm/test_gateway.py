import logging
import traceback

import pytest

from src.api.services.llm.errors import (
    EgressViolation, LlmConfigError, LlmConnectionError, LlmDisabled, LlmHttpError, LlmSchemaError, LlmTimeout,
)
from src.api.services.llm.gateway import PROVIDER_REGISTRY, LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmResponse, pseudonym
from tests.api.llm.conftest import GOOD, GREENHOUSE, TENANT, Answer, FakeProvider, make_pack, make_req


async def _run(gw, req=None):
    return await gw.complete(req or make_req(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)


async def test_success_parses_into_output_schema(make_gateway):
    fake = FakeProvider()
    resp = await _run(make_gateway(fake))
    assert isinstance(resp.parsed, Answer) and resp.parsed.refs == ["ev1"]
    assert fake.calls == 1


async def test_no_provider_call_when_guard_fails(make_gateway):
    fake = FakeProvider()
    with pytest.raises(EgressViolation):
        await _run(make_gateway(fake), make_req(make_pack(fault_label=TENANT)))
    assert fake.calls == 0


async def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    fake = FakeProvider()
    gw = LlmGateway(LlmSettings.from_env(), provider=fake)
    with pytest.raises(LlmDisabled):
        await _run(gw)
    assert fake.calls == 0


@pytest.mark.parametrize("err", [LlmTimeout("t"), LlmConnectionError("c"), LlmHttpError(429), LlmHttpError(503)])
async def test_retries_then_raises_on_timeout_and_5xx(make_gateway, err):
    fake = FakeProvider([err] * 10)
    gw = make_gateway(fake, max_retries=3)
    with pytest.raises(type(err)):
        await _run(gw)
    assert fake.calls == 3 + 1


async def test_retry_then_success(make_gateway):
    fake = FakeProvider([LlmTimeout("t"), GOOD])
    resp = await _run(make_gateway(fake))
    assert resp.parsed is not None and fake.calls == 2


async def test_no_retry_on_4xx(make_gateway):
    fake = FakeProvider([LlmHttpError(400)] * 5)
    with pytest.raises(LlmHttpError):
        await _run(make_gateway(fake))
    assert fake.calls == 1


async def test_no_retry_on_schema_failure(make_gateway):
    bad = LlmResponse(None, '{"nope":1}', "anthropic", "m", 1, 1, 1, "end_turn")
    fake = FakeProvider([bad] * 5)
    with pytest.raises(LlmSchemaError):
        await _run(make_gateway(fake))
    assert fake.calls == 1


async def test_same_payload_bytes_on_every_retry(make_gateway):
    fake = FakeProvider([LlmTimeout("t"), LlmHttpError(500), GOOD])
    await _run(make_gateway(fake))
    assert fake.calls == 3
    assert len(set(fake.payloads)) == 1 and fake.payloads[0] == make_pack().to_json()


def test_unknown_provider_rejected():
    with pytest.raises(LlmConfigError):
        LlmGateway(LlmSettings(provider="openai", enabled=True))


def test_registry_has_exactly_one_entry():
    assert list(PROVIDER_REGISTRY) == ["anthropic"]


def test_settings_defaults_and_env(monkeypatch):
    for k in ("LLM_ENABLED", "LLM_PROVIDER", "LLM_ANTHROPIC_MODEL", "LLM_MAX_SERIES_LEN", "LLM_LIVE_SETTLE_SECONDS"):
        monkeypatch.delenv(k, raising=False)
    s = LlmSettings.from_env()
    assert (s.enabled, s.provider, s.anthropic_model, s.max_series_len, s.live_settle_seconds) == (
        False, "anthropic", "claude-sonnet-5-5", 8, 300)
    monkeypatch.setenv("LLM_ENABLED", "true")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    assert LlmSettings.from_env().enabled and LlmSettings.from_env().provider == "openai"


async def test_logs_contain_no_prompt_text(make_gateway, caplog):
    secret_system = "SYSTEM-PROMPT-SECRET"
    req = make_req(make_pack(fault_label="FAULT-LABEL-TEXT"))
    req = type(req)(**{**req.__dict__, "system": secret_system})
    fake = FakeProvider([LlmTimeout("t"), GOOD])
    with caplog.at_level(logging.DEBUG, logger="src.api.services.llm"):
        await _run(make_gateway(fake), req)
    text = caplog.text
    assert "outcome=ok" in text and "evidence_hash=" in text
    for forbidden in (secret_system, "FAULT-LABEL-TEXT", "cause_code", "air_temp"):
        assert forbidden not in text


def test_pseudonym_stable_keyed_and_hides_ids(monkeypatch):
    a = pseudonym(TENANT, GREENHOUSE, key="k1")
    assert a == pseudonym(TENANT, GREENHOUSE, key="k1")
    assert a != pseudonym(TENANT, GREENHOUSE, key="k2")
    assert TENANT not in a and len(a) == 24
    monkeypatch.delenv("LLM_PSEUDONYM_KEY", raising=False)
    with pytest.raises(LlmConfigError):
        pseudonym(TENANT, GREENHOUSE)


def test_evidence_pack_forbids_extra_and_dup_refs():
    from pydantic import ValidationError
    from src.api.services.llm.types import EvidencePack, SiteEvidence
    base = make_pack().model_dump()
    with pytest.raises(ValidationError):
        EvidencePack(**base, notes="x")
    with pytest.raises(ValidationError):
        EvidencePack(**{**base, "site": SiteEvidence(ref="ev1")})
    with pytest.raises(ValidationError):
        SiteEvidence(ref="x1")


async def test_schema_error_carries_raw_text_and_metadata(make_gateway):
    bad = LlmResponse(None, '{"nope":1}', "anthropic", "m", 1, 1, 1, "end_turn")
    fake = FakeProvider([bad] * 5)
    with pytest.raises(LlmSchemaError) as e:
        await _run(make_gateway(fake))
    exc = e.value
    assert (exc.raw_text, exc.model, exc.input_tokens, exc.output_tokens) == ('{"nope":1}', "m", 1, 1)
    assert exc.provider == "anthropic" and exc.latency_ms == 1
    assert fake.calls == 1


async def test_schema_error_text_not_in_message_or_logs(make_gateway, caplog):
    bad = LlmResponse(None, '{"secret_answer":1}', "anthropic", "m", 1, 1, 1, "end_turn")
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LlmSchemaError) as e:
        await _run(make_gateway(FakeProvider([bad])))
    assert "secret_answer" not in str(e.value)
    assert "secret_answer" not in caplog.text


async def test_schema_error_traceback_has_no_answer(make_gateway):
    answer = '{"secret_answer":"LEAKED-ANSWER-TEXT"}'
    bad = LlmResponse(None, answer, "anthropic", "m", 1, 1, 1, "end_turn")
    with pytest.raises(LlmSchemaError) as e:
        await _run(make_gateway(FakeProvider([bad])))
    text = "".join(traceback.format_exception(e.value))
    assert "LlmSchemaError" in text
    assert "LEAKED-ANSWER-TEXT" not in text
    assert "secret_answer" not in text
    assert e.value.__cause__ is None
    assert e.value.__context__ is None
    assert e.value.raw_text == answer


def test_negative_max_retries_rejected():
    with pytest.raises(LlmConfigError):
        LlmGateway(LlmSettings(enabled=True, max_retries=-1))


async def test_egress_violation_is_logged(make_gateway, caplog):
    fake = FakeProvider()
    caplog.set_level(logging.DEBUG)
    with pytest.raises(EgressViolation):
        await _run(make_gateway(fake), make_req(make_pack(fault_label=TENANT)))
    assert fake.calls == 0
    lines = [r for r in caplog.records if "llm call" in r.getMessage()]
    assert len(lines) == 1
    assert "outcome=EgressViolation:real_id" in lines[0].getMessage()
    assert "provider=anthropic" in lines[0].getMessage()
    assert TENANT not in caplog.text


async def test_unexpected_provider_error_is_logged(make_gateway, caplog):
    fake = FakeProvider([RuntimeError("BOOM-TEXT")] * 5)
    caplog.set_level(logging.DEBUG)
    with pytest.raises(RuntimeError):
        await _run(make_gateway(fake))
    assert fake.calls == 1
    assert "outcome=RuntimeError" in caplog.text
    assert "BOOM-TEXT" not in caplog.text


async def test_provider_schema_error_logs_its_tokens(make_gateway, caplog):
    err = LlmSchemaError(
        raw_text="SECRET-RAW", provider="anthropic", model="m2", input_tokens=5, output_tokens=6, latency_ms=7,
    )
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LlmSchemaError):
        await _run(make_gateway(FakeProvider([err])))
    assert "model=m2" in caplog.text
    assert "input_tokens=5" in caplog.text
    assert "output_tokens=6" in caplog.text
    assert "SECRET-RAW" not in caplog.text
