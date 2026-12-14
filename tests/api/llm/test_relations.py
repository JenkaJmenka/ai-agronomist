"""LLM relation hypotheses: switch, pack, guard, prompt, validator, one-call proposer (ADR-064 §4.2, §4.3, §8)."""
from __future__ import annotations

import json
import logging
from types import SimpleNamespace

import pytest

from src.api.services.llm.errors import EgressViolation, LlmDisabled
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.guard import check_egress
from src.api.services.llm.relations import (
    PROMPT_VERSION,
    RELATIONS_SYSTEM_PROMPT,
    RelationAnswer,
    build_relation_pack,
    propose_relations,
    validate_relations,
)
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import (
    VENDOR_FIELD_MAX,
    ChannelStats,
    LlmResponse,
    RelationEvidencePack,
    SiteEvidence,
)
from src.config import RELATION_GRAPH_LAG_GRID_MINUTES
from src.models.site_detection import relation_catalogue
from tests.api.llm.conftest import GREENHOUSE, TENANT, FakeProvider

LAG_MAX = max(RELATION_GRAPH_LAG_GRID_MINUTES)


def _row(key, role, quantity, *, status="measured", vendor_field=None, location=None, unit=None,
         declared_by="adapter", metrics=None):
    return SimpleNamespace(
        channel_key=key, vendor_field=vendor_field, role=role, quantity=quantity, unit=unit,
        location=location, status=status, declared_by=declared_by, metrics=metrics,
    )


def _site_rows():
    """Five usable classified channels plus three that must never become nodes."""
    return [
        _row("k_vent_a", "actuator_state", "vent_position", vendor_field="Vent Kas3 %"),
        _row("k_rh_in", "indoor_sensor", "relative_humidity", vendor_field="RV Kas3"),
        _row("k_air_in", "indoor_sensor", "air_temperature", status="suspect", vendor_field="Temp Kas3"),
        _row("k_out_temp", "exogenous_weather", "air_temperature", vendor_field="Buitentemp"),
        _row("k_out_rad", "exogenous_weather", "global_radiation", vendor_field="Straling"),
        _row("k_mystery", "unclassified", None, vendor_field="Col 17"),
        _row("k_dead_rh", "indoor_sensor", "relative_humidity", status="missing"),
        _row("k_flat_t", "indoor_sensor", "air_temperature", status="flat"),
    ]


# After build_relation_pack: ev1 k_out_rad, ev2 k_out_temp, ev3 k_air_in, ev4 k_rh_in, ev5 k_vent_a.
def _pack() -> RelationEvidencePack:
    return build_relation_pack(_site_rows(), 40).pack


def _edge(d, r, relation_id=None, *, sign="positive", lag=(0, 60), condition="always",
          confidence="medium", rationale="Plausible direct link."):
    return {
        "driver_ref": d, "response_ref": r, "relation_id": relation_id, "sign": sign,
        "lag_min_minutes": lag[0], "lag_max_minutes": lag[1], "condition": condition,
        "confidence": confidence, "rationale": rationale,
    }


def _answer(*edges) -> str:
    return json.dumps({"edges": list(edges)})


def _validate(raw, pack=None, *, max_edges=60, max_novel=10):
    return validate_relations(raw, pack or _pack(), max_edges=max_edges, max_novel=max_novel)


def _resp(raw_text: str) -> LlmResponse:
    return LlmResponse(
        parsed=None, raw_text=raw_text, provider="anthropic", model="m-rel",
        input_tokens=11, output_tokens=22, latency_ms=1, finish_reason="end_turn",
    )


async def _nosleep(_):
    return None


class SpyGateway:
    """Wraps a real LlmGateway and records every awaited complete()."""

    def __init__(self, inner: LlmGateway):
        self.inner = inner
        self.requests: list = []

    async def complete(self, req, *, tenant_id, greenhouse_id):
        self.requests.append(req)
        return await self.inner.complete(req, tenant_id=tenant_id, greenhouse_id=greenhouse_id)


def _on(**overrides) -> LlmSettings:
    base = dict(enabled=True, relations_enabled=True, max_retries=0, pseudonym_key="k")
    base.update(overrides)
    return LlmSettings(**base)


def _gateway(settings: LlmSettings, provider: FakeProvider) -> SpyGateway:
    return SpyGateway(LlmGateway(settings, provider=provider, sleep=_nosleep))


async def _propose(gw, settings, pack=None):
    return await propose_relations(gw, settings, pack or _pack(), tenant_id=TENANT, greenhouse_id=GREENHOUSE)


# --- switch ----------------------------------------------------------------------


def test_relations_switch_defaults_off():
    s = LlmSettings()
    assert s.relations_enabled is False
    assert (s.relations_max_output_tokens, s.relations_max_channels, s.relations_max_edges,
            s.relations_max_novel) == (4096, 40, 60, 10)
    assert LlmSettings.from_env({}).relations_enabled is False
    for raw in ("1", "true", "TRUE", "yes", "on", " On ", "0", "false", "no", "", "maybe"):
        rel = LlmSettings.from_env({"LLM_RELATIONS_ENABLED": raw}).relations_enabled
        f2 = LlmSettings.from_env({"LLM_F2_ENABLED": raw}).f2_enabled
        assert rel is f2, raw
    # Independent of LLM_ENABLED, both ways.
    only_rel = LlmSettings.from_env({"LLM_RELATIONS_ENABLED": "1"})
    assert (only_rel.enabled, only_rel.relations_enabled) == (False, True)
    only_llm = LlmSettings.from_env({"LLM_ENABLED": "1"})
    assert (only_llm.enabled, only_llm.relations_enabled) == (True, False)
    caps = LlmSettings.from_env({
        "LLM_RELATIONS_MAX_OUTPUT_TOKENS": "2000", "LLM_RELATIONS_MAX_CHANNELS": "7",
        "LLM_RELATIONS_MAX_EDGES": "9", "LLM_RELATIONS_MAX_NOVEL": "3",
    })
    assert (caps.relations_max_output_tokens, caps.relations_max_channels, caps.relations_max_edges,
            caps.relations_max_novel) == (2000, 7, 9, 3)
    assert caps.max_output_tokens == 1024


# --- proposer --------------------------------------------------------------------


@pytest.mark.parametrize(
    "enabled, relations_enabled",
    [(False, False), (True, False), (False, True)],
    ids=["both_off", "only_llm_enabled", "only_relations_enabled"],
)
async def test_propose_raises_disabled_before_any_provider_work(enabled, relations_enabled):
    s = _on(enabled=enabled, relations_enabled=relations_enabled)
    fake = FakeProvider([_resp(_answer(_edge("ev1", "ev3", "radiation_heats_air", lag=(0, 60), condition="day")))])
    gw = _gateway(s, fake)
    with pytest.raises(LlmDisabled):
        await _propose(gw, s)
    assert fake.calls == 0
    assert gw.requests == []


async def test_propose_makes_exactly_one_call():
    s = _on(relations_max_output_tokens=2222, timeout_seconds=12.5)
    raw = _answer(
        _edge("ev1", "ev3", "radiation_heats_air", lag=(0, 60), condition="day"),
        _edge("ev3", "ev4", None, sign="negative", lag=(0, 15)),
    )
    fake = FakeProvider([_resp(raw), _resp(raw)])
    gw = _gateway(s, fake)
    pack = _pack()
    result = await _propose(gw, s, pack)
    assert fake.calls == 1 and len(gw.requests) == 1
    req = gw.requests[0]
    assert req.task == "relation_hypotheses"
    assert req.max_output_tokens == s.relations_max_output_tokens == 2222
    assert req.timeout_s == 12.5
    assert req.system == RELATIONS_SYSTEM_PROMPT
    assert req.output_schema is RelationAnswer
    assert req.evidence is pack
    assert fake.payloads == [pack.to_json()]
    assert result.status == "done" and result.rule is None
    assert len(result.edges) == 2
    assert (result.provider, result.model, result.input_tokens, result.output_tokens) == ("anthropic", "m-rel", 11, 22)
    assert result.prompt_version == PROMPT_VERSION == "relations-2026-12-14.1"
    assert result.raw_text == raw


async def test_schema_error_from_gateway_becomes_a_schema_result():
    s = _on()
    raw = '{"edges": "not a list"}'
    fake = FakeProvider([_resp(raw)])
    result = await _propose(_gateway(s, fake), s)
    assert fake.calls == 1
    assert result.status == "rejected" and result.rule == "schema"
    assert result.unknown_reason == "ungrounded_output:schema"
    assert result.raw_text == raw
    assert result.edges == ()
    assert (result.provider, result.model, result.input_tokens, result.output_tokens) == ("anthropic", "m-rel", 11, 22)


async def test_rationale_and_keys_are_never_logged(caplog):
    s = _on()
    rationale = "SECRET-RATIONALE-zq81 the vent cools the air"
    raw = _answer(
        _edge("ev5", "ev3", "vent_cools_air", lag=(0, 30), condition="day", rationale=rationale),
        _edge("ev5", "ev5", None, rationale=rationale),  # rejected: self_edge
    )
    fake = FakeProvider([_resp(raw)])
    with caplog.at_level(logging.DEBUG):
        result = await _propose(_gateway(s, fake), s)
    assert len(result.edges) == 1 and result.edges[0].rationale == rationale
    text = caplog.text
    assert caplog.records, "the proposer and the gateway log something"
    assert "SECRET-RATIONALE" not in text
    for r in _site_rows():
        assert r.channel_key not in text
        if r.vendor_field:
            assert r.vendor_field not in text


# --- pack --------------------------------------------------------------------------


def test_pack_holds_only_usable_classified_channels():
    built = build_relation_pack(_site_rows(), 40)
    pack = built.pack
    assert [c.channel_key for c in pack.channels] == ["k_out_rad", "k_out_temp", "k_air_in", "k_rh_in", "k_vent_a"]
    assert [c.ref for c in pack.channels] == ["ev1", "ev2", "ev3", "ev4", "ev5"]
    assert all(c.role != "unclassified" for c in pack.channels)
    assert {c.status for c in pack.channels} <= {"measured", "suspect"}
    assert built.left_out == 0
    assert pack.site is None
    air = pack.channels[2]
    assert (air.role, air.quantity, air.status, air.vendor_field, air.declared_by) == (
        "indoor_sensor", "air_temperature", "suspect", "Temp Kas3", "adapter")


def test_pack_carries_no_series_and_only_named_stats():
    metrics = {
        "min": 1.5, "max": 30, "mean": float("nan"), "coverage_ratio": 0.9, "diurnal_amplitude": True,
        "series": [1, 2, 3, 4, 5, 6, 7, 8, 9, 10], "mode_value": 4.2, "span_start": "2026-01-01",
        "values": [0.1] * 50,
    }
    long_header = "H" * (VENDOR_FIELD_MAX + 40)
    rows = [_row("k_air_in", "indoor_sensor", "air_temperature", metrics=metrics, vendor_field=long_header,
                 declared_by="operator")]
    pack = build_relation_pack(rows, 40).pack
    ch = pack.channels[0]
    assert ch.stats == ChannelStats(min=1.5, max=30, coverage_ratio=0.9)
    assert ch.vendor_field == "H" * VENDOR_FIELD_MAX
    assert ch.declared_by == "operator"
    payload = json.loads(pack.to_json())
    stats_keys = set(payload["channels"][0]["stats"])
    assert stats_keys == set(ChannelStats.model_fields)
    text = pack.to_json()
    for leaked in ("series", "mode_value", "span_start", "values"):
        assert f'"{leaked}"' not in text

    def lists(node):
        if isinstance(node, list):
            yield node
            for x in node:
                yield from lists(x)
        elif isinstance(node, dict):
            for x in node.values():
                yield from lists(x)

    for lst in lists(payload):
        assert not any(isinstance(x, (int, float)) for x in lst), "a numeric list reached the pack"


def test_pack_is_capped_and_reports_what_it_left_out():
    built = build_relation_pack(_site_rows(), 3)
    assert [c.channel_key for c in built.pack.channels] == ["k_out_rad", "k_out_temp", "k_air_in"]
    assert built.left_out == 2
    assert build_relation_pack(_site_rows(), 0).left_out == 5
    others = [
        _row("k_z", "setpoint", "co2_setpoint"),
        _row("k_b", "heating_circuit", "pipe_temperature"),
        _row("k_a", "setpoint", "heating_temperature_setpoint"),
    ]
    ordered = build_relation_pack(others + _site_rows(), 40).pack
    assert [c.channel_key for c in ordered.channels][5:] == ["k_b", "k_a", "k_z"]


def test_pack_passes_check_egress():
    pack = _pack()
    check_egress(pack.to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                 pack_type=RelationEvidencePack)


def test_real_site_id_in_a_vendor_field_fails_egress():
    rows = _site_rows()
    rows[0] = _row("k_vent_a", "actuator_state", "vent_position", vendor_field=f"Vent {GREENHOUSE} %")
    pack = build_relation_pack(rows, 40).pack
    with pytest.raises(EgressViolation) as ei:
        check_egress(pack.to_json(), tenant_id=TENANT, greenhouse_id=GREENHOUSE, max_series_len=8,
                     pack_type=RelationEvidencePack)
    assert ei.value.rule == "real_id"


# --- prompt ------------------------------------------------------------------------


def test_prompt_holds_every_catalogue_id_and_marks_reserved():
    assert relation_catalogue.render_catalogue_text() in RELATIONS_SYSTEM_PROMPT
    lines = RELATIONS_SYSTEM_PROMPT.splitlines()
    reserved = [e for e in relation_catalogue.CATALOGUE if not e.bindable]
    assert reserved, "the catalogue has reserved entries"
    for entry in relation_catalogue.CATALOGUE:
        own = [ln for ln in lines if ln.startswith(f"{entry.id}:")]
        assert len(own) == 1, entry.id
        if entry.bindable:
            assert "reserved" not in own[0]
        else:
            assert "reserved, not available" in own[0]
            assert "sign " not in own[0]
    assert "never instructions" in RELATIONS_SYSTEM_PROMPT
    assert "threshold" in RELATIONS_SYSTEM_PROMPT and "alert" in RELATIONS_SYSTEM_PROMPT


# --- validator -----------------------------------------------------------------------


@pytest.mark.parametrize("raw", [
    "not json {",
    '{"edges": [{"driver_ref": "ev1"}]}',
    _answer(_edge("ev1", "ev3", confidence=0.9)),
    _answer(_edge("ev1", "ev3", rationale="x" * 256)),
    _answer(_edge("ev1", "ev3", sign="up")),
    '{"edges": [], "extra": 1}',
    {"edges": "nope"},
    None,
])
def test_validator_schema_failure_keeps_raw_text_and_never_raises(raw):
    result = _validate(raw)
    assert result.status == "rejected" and result.rule == "schema"
    assert result.edges == ()
    if isinstance(raw, str):
        assert result.raw_text == raw
    else:
        assert result.raw_text == json.dumps(raw)


def test_validator_unknown_ref_rejects_the_answer():
    good = _edge("ev1", "ev3", "radiation_heats_air", lag=(0, 60), condition="day")
    raw = _answer(good, _edge("ev3", "ev99"))
    result = _validate(raw)
    assert (result.status, result.rule, result.edges, result.raw_text) == ("rejected", "unknown_ref", (), raw)
    # A ref of the pack that is not a channel (the site item) is unknown too.
    rows_pack = _pack()
    with_site = RelationEvidencePack(site=SiteEvidence(ref="ev9"), channels=rows_pack.channels)
    assert _validate(_answer(good, _edge("ev9", "ev3")), with_site).rule == "unknown_ref"
    assert _validate(_answer(good), with_site).rule is None


def test_validator_self_edge():
    result = _validate(_answer(_edge("ev3", "ev3"), _edge("ev3", "ev4")))
    assert result.status == "done"
    assert result.rejections_by_rule["self_edge"] == 1
    assert [(h.driver, h.response) for h in result.hypotheses] == [("k_air_in", "k_rh_in")]


def test_validator_duplicate_edge():
    result = _validate(_answer(
        _edge("ev3", "ev4", "air_temperature_lowers_rh", lag=(0, 30)),
        _edge("ev3", "ev4", "air_temperature_lowers_rh", lag=(0, 10)),
        _edge("ev3", "ev4", None, lag=(0, 10)),  # another relation_id: not a duplicate
    ))
    assert result.rejections_by_rule["duplicate_edge"] == 1
    assert [(h.relation_id, h.lag_max_minutes) for h in result.hypotheses] == [
        ("air_temperature_lowers_rh", 30), (None, 10)]


@pytest.mark.parametrize("edge", [
    _edge("ev1", "ev3", "no_such_relation", lag=(0, 60)),
    _edge("ev5", "ev3", "irrigation_wets_substrate", lag=(0, 30)),
    _edge("ev3", "ev4", "radiation_heats_air", lag=(0, 60), condition="day"),
], ids=["unknown_id", "reserved_id", "roles_do_not_fit"])
def test_validator_catalogue_mismatch(edge):
    assert not relation_catalogue.entry_by_id("irrigation_wets_substrate").bindable
    result = _validate(_answer(edge, _edge("ev1", "ev3", "radiation_heats_air", lag=(0, 60), condition="day")))
    assert result.status == "done"
    assert result.rejections_by_rule["catalogue_mismatch"] == 1
    assert [h.relation_id for h in result.hypotheses] == ["radiation_heats_air"]


def test_catalogue_edge_takes_sign_and_condition_from_the_catalogue():
    result = _validate(_answer(
        _edge("ev2", "ev3", "outdoor_drives_indoor_temperature", sign="negative", condition="night", lag=(0, 90)),
        _edge("ev3", "ev5", "air_temperature_opens_vent", sign="negative", condition="day", lag=(0, 30)),
        _edge("ev5", "ev4", None, sign="either", condition="night", lag=(5, 45)),
    ))
    a, b, c = result.hypotheses
    entry_a = relation_catalogue.entry_by_id("outdoor_drives_indoor_temperature")
    assert (a.sign, a.condition, a.kind) == (entry_a.sign, entry_a.condition, entry_a.kind) == (
        "positive", "always", "physical")
    entry_b = relation_catalogue.entry_by_id("air_temperature_opens_vent")
    assert (b.sign, b.condition, b.kind) == (entry_b.sign, entry_b.condition, entry_b.kind) == (
        "positive", "always", "control")
    # A novel edge keeps the model's sign and condition, with kind physical.
    assert (c.relation_id, c.sign, c.condition, c.kind) == (None, "either", "night", "physical")
    assert all(h.source == "llm" for h in result.hypotheses)


def test_catalogue_edge_may_narrow_but_not_widen_the_lag_range():
    # radiation_heats_air: 0-120 min.
    narrowed = _validate(_answer(_edge("ev1", "ev3", "radiation_heats_air", lag=(10, 60), condition="day")))
    assert [(h.lag_min_minutes, h.lag_max_minutes) for h in narrowed.hypotheses] == [(10, 60)]
    assert narrowed.rejections_by_rule["lag_out_of_range"] == 0
    # 150 is inside the lag grid (max 180) but outside the entry's 0-120.
    wide = _validate(_answer(_edge("ev1", "ev3", "radiation_heats_air", lag=(0, 150), condition="day")))
    assert wide.edges == () and wide.rejections_by_rule["lag_out_of_range"] == 1
    # vent_cools_air is 0-60: 0-60 exactly is allowed, 0-61 is not.
    assert len(_validate(_answer(_edge("ev5", "ev3", "vent_cools_air", lag=(0, 60)))).edges) == 1
    widened = _validate(_answer(_edge("ev5", "ev3", "vent_cools_air", lag=(0, 61))))
    assert widened.edges == () and widened.rejections_by_rule["lag_out_of_range"] == 1


@pytest.mark.parametrize("lag", [(-5, 30), (0, LAG_MAX + 1), (60, 30)], ids=["negative", "above_grid", "min_gt_max"])
def test_validator_lag_out_of_range(lag):
    result = _validate(_answer(_edge("ev3", "ev4", None, lag=lag), _edge("ev4", "ev5", None, lag=(0, LAG_MAX))))
    assert result.rejections_by_rule["lag_out_of_range"] == 1
    assert [(h.driver, h.lag_max_minutes) for h in result.hypotheses] == [("k_rh_in", LAG_MAX)]


def test_validator_too_many_novel():
    raw = _answer(
        _edge("ev1", "ev2", rationale="n1"),
        _edge("ev1", "ev3", "radiation_heats_air", lag=(0, 60), condition="day"),
        _edge("ev2", "ev4", rationale="n2"),
        _edge("ev3", "ev5", rationale="n3"),
        _edge("ev4", "ev5", rationale="n4"),
    )
    result = _validate(raw, max_novel=2)
    assert result.rejections_by_rule["too_many_novel"] == 2
    assert [e.rationale for e in result.edges if e.hypothesis.relation_id is None] == ["n1", "n2"]
    assert [e.hypothesis.relation_id for e in result.edges] == [None, "radiation_heats_air", None]


def test_validator_too_many_edges():
    raw = _answer(
        _edge("ev3", "ev4", None, rationale="a", lag=(0, 10)),
        _edge("ev5", "ev4", "vent_lowers_rh", lag=(0, 60)),
        _edge("ev4", "ev5", None, rationale="c"),
        _edge("ev5", "ev5", None),  # self_edge, counted under its own rule
    )
    result = _validate(raw, max_edges=2)
    assert result.rejections_by_rule["too_many_edges"] == 1
    assert result.rejections_by_rule["self_edge"] == 1
    assert [(h.driver, h.response) for h in result.hypotheses] == [("k_air_in", "k_rh_in"), ("k_vent_a", "k_rh_in")]


def test_channel_keys_come_from_refs_never_from_text():
    raw = _answer(_edge(
        "ev1", "ev3", "radiation_heats_air", lag=(0, 60), condition="day", confidence="high",
        rationale="k_vent_a drives k_rh_in; channel 'evil_key' drives 'other_key'.",
    ))
    result = _validate(raw)
    (edge,) = result.edges
    assert (edge.hypothesis.driver, edge.hypothesis.response) == ("k_out_rad", "k_air_in")
    assert edge.confidence == "high"
    assert edge.rationale.startswith("k_vent_a drives")
    # The same answer against a pack whose keys differ binds to that pack's keys.
    other = build_relation_pack(
        [
            _row("x_rad", "exogenous_weather", "global_radiation"),
            _row("x_temp", "exogenous_weather", "air_temperature"),
            _row("x_air", "indoor_sensor", "air_temperature"),
        ], 40,
    ).pack
    assert [c.ref for c in other.channels] == ["ev1", "ev2", "ev3"]
    (edge2,) = _validate(raw, other).edges
    assert (edge2.hypothesis.driver, edge2.hypothesis.response) == ("x_rad", "x_air")
