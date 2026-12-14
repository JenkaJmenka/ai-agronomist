"""F2 mapping pack types, guard allowlist per pack class, gateway and LLM_F2_ENABLED (ADR-041 §5.2, §5.8)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.guard import PACK_TYPES, allowed_keys, check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import (
    ChannelStats,
    EvidencePack,
    LlmRequest,
    LlmResponse,
    MappingChannel,
    MappingEvidencePack,
    RelationEvidencePack,
    SiteEvidence,
)
from tests.api.llm.conftest import GREENHOUSE, TENANT, FakeProvider

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "llm"
GOLDEN = sorted(FIXTURES.glob("*.json"))


def _chan(ref: str, key: str, **kw) -> MappingChannel:
    base = dict(
        ref=ref, channel_key=key, status="unclassified", declared_by="adapter",
        stats=ChannelStats(min=1.0, max=30.0, mean=20.0, span_hours=100.0),
    )
    base.update(kw)
    return MappingChannel(**base)


def mapping_pack(**target_kw) -> MappingEvidencePack:
    return MappingEvidencePack(
        site=SiteEvidence(ref="ev3", crop="tomato"),
        targets=[_chan("ev1", target_kw.pop("channel_key", "temp_a"), **target_kw)],
        context=[_chan("ev2", "outside_temp", role="exogenous_weather", quantity="air_temperature",
                       status="measured")],
    )


# --- types ------------------------------------------------------------------


def test_golden_fixtures_exist():
    assert len(GOLDEN) >= 3


def test_mapping_pack_refs_must_be_unique():
    with pytest.raises(ValidationError):
        MappingEvidencePack(targets=[_chan("ev1", "a")], context=[_chan("ev1", "b", role="derived")])


def test_mapping_pack_rejects_extra_keys():
    with pytest.raises(ValidationError):
        MappingChannel(ref="ev1", channel_key="a", status="x", declared_by="adapter", stats=ChannelStats(),
                       series=[1, 2])
    with pytest.raises(ValidationError):
        ChannelStats(mode_value=3.0)


def test_vendor_field_capped_at_128():
    _chan("ev1", "a", vendor_field="x" * 128)
    with pytest.raises(ValidationError):
        _chan("ev1", "a", vendor_field="x" * 129)


def test_mapping_pack_to_json_is_canonical():
    pack = mapping_pack()
    text = pack.to_json()
    assert ": " not in text and ", " not in text
    assert text == json.dumps(json.loads(text), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert text.index('"context"') < text.index('"site"') < text.index('"targets"')
    assert text == MappingEvidencePack.model_validate_json(text).to_json()
    assert pack.refs() == ["ev1", "ev2", "ev3"]


# --- guard ------------------------------------------------------------------


@pytest.mark.parametrize("path", GOLDEN, ids=lambda p: p.stem)
def test_f1_golden_pack_passes_with_default_pack_type(path):
    check_egress(path.read_text(encoding="utf-8"), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8)


def test_default_allowlist_is_the_f1_pack():
    assert allowed_keys() == allowed_keys(EvidencePack)
    assert "episode" in allowed_keys() and "targets" not in allowed_keys()
    assert {"targets", "context", "vendor_field", "diurnal_corr_light"} <= allowed_keys(MappingEvidencePack)
    assert "episode" not in allowed_keys(MappingEvidencePack)


def test_mapping_pack_passes_as_mapping_pack():
    check_egress(mapping_pack().to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                 pack_type=MappingEvidencePack)


def test_mapping_pack_rejected_as_evidence_pack():
    with pytest.raises(EgressViolation) as ei:
        check_egress(mapping_pack().to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8)
    assert ei.value.rule == "unknown_key"
    with pytest.raises(EgressViolation) as ei:
        check_egress(mapping_pack().to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                     pack_type=EvidencePack)
    assert ei.value.rule == "unknown_key"


def test_f1_golden_pack_rejected_as_mapping_pack():
    text = GOLDEN[0].read_text(encoding="utf-8")
    with pytest.raises(EgressViolation) as ei:
        check_egress(text, tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                     pack_type=MappingEvidencePack)
    assert ei.value.rule == "unknown_key"


def test_mapping_pack_with_real_greenhouse_id_in_key_rejected():
    assert len(GREENHOUSE) >= 4
    pack = mapping_pack(channel_key=f"{GREENHOUSE}_temp")
    with pytest.raises(EgressViolation) as ei:
        check_egress(pack.to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                     pack_type=MappingEvidencePack)
    assert ei.value.rule == "real_id"


def test_mapping_pack_with_email_in_vendor_field_rejected():
    pack = mapping_pack(vendor_field="Temp (owner jan.devries@farm.nl)")
    with pytest.raises(EgressViolation) as ei:
        check_egress(pack.to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                     pack_type=MappingEvidencePack)
    assert ei.value.rule == "email"


def test_pack_registry_is_closed():
    assert PACK_TYPES == frozenset({EvidencePack, MappingEvidencePack, RelationEvidencePack})


class _WiderPack(EvidencePack):
    """A subclass may declare fields extra='forbid' does not stop; the guard must still refuse it."""

    secret_note: str = ""


class _OwnPack(BaseModel):
    note: str = ""


@pytest.mark.parametrize("pack_type", [_WiderPack, _OwnPack], ids=["evidence_subclass", "foreign_model"])
def test_unregistered_pack_type_rejected(pack_type):
    # Each payload passes every rule under its own class's allowlist: only the registry refuses it.
    text = GOLDEN[0].read_text(encoding="utf-8") if pack_type is _WiderPack else _OwnPack().model_dump_json()
    with pytest.raises(EgressViolation) as ei:
        check_egress(text, tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8, pack_type=pack_type)
    assert ei.value.rule == "unknown_pack"
    with pytest.raises(EgressViolation) as ei:
        allowed_keys(pack_type)
    assert ei.value.rule == "unknown_pack"


async def test_gateway_refuses_unregistered_pack_before_provider(make_gateway):
    fake = FakeProvider()
    golden = EvidencePack.model_validate_json(GOLDEN[0].read_text(encoding="utf-8"))
    wider = _WiderPack(**golden.model_dump(), secret_note="x")
    req = LlmRequest(task="f1_explain", system="sys", evidence=wider, output_schema=_MapAnswer,
                     max_output_tokens=100, timeout_s=5.0)
    with pytest.raises(EgressViolation) as ei:
        await make_gateway(fake).complete(req, tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert ei.value.rule == "unknown_pack"
    assert fake.calls == 0


# --- gateway ----------------------------------------------------------------


class _MapAnswer(BaseModel):
    proposals: list[dict]


async def test_gateway_sends_mapping_pack(make_gateway):
    ok = LlmResponse(None, '{"proposals":[]}', "anthropic", "m", 1, 1, 1, "end_turn")
    fake = FakeProvider([ok])
    pack = mapping_pack()
    req = LlmRequest(task="f2_map", system="sys", evidence=pack, output_schema=_MapAnswer,
                     max_output_tokens=100, timeout_s=5.0)
    resp = await make_gateway(fake).complete(req, tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert fake.calls == 1
    assert fake.payloads == [pack.to_json()]
    assert isinstance(resp.parsed, _MapAnswer)


async def test_gateway_guards_mapping_pack_before_provider(make_gateway):
    fake = FakeProvider()
    req = LlmRequest(task="f2_map", system="sys", evidence=mapping_pack(channel_key=f"{GREENHOUSE}_t"),
                     output_schema=_MapAnswer, max_output_tokens=100, timeout_s=5.0)
    with pytest.raises(EgressViolation) as ei:
        await make_gateway(fake).complete(req, tenant_id=TENANT, greenhouse_id=GREENHOUSE)
    assert ei.value.rule == "real_id"
    assert fake.calls == 0


# --- settings ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, False), ("", False), ("false", False), ("0", False), ("true", True), ("1", True), (" YES ", True),
     ("on", True)],
)
def test_llm_f2_enabled_parsing(raw, expected):
    env = {} if raw is None else {"LLM_F2_ENABLED": raw}
    assert LlmSettings.from_env(env).f2_enabled is expected


def test_llm_f2_enabled_independent_of_llm_enabled():
    s = LlmSettings.from_env({"LLM_ENABLED": "true"})
    assert s.enabled is True and s.f2_enabled is False
    assert LlmSettings().f2_enabled is False
