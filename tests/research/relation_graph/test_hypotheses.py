"""Tests for the relation-graph harness, part 1 (ADR-064 §4.1, §7, §8, §18.1; task RG-5).

In CI, without the tenant file and without a network: the inventory comes from
``tests/fixtures/native_july_clearsky.csv`` through the production upload path; the LLM tests use a
scripted fake provider injected through ``run_hypotheses.main(provider=...)``, which the runner passes
to ``LlmGateway(provider=...)``. No count is pinned on the fixture: the tests compare each source with
the code it must equal (ADR-064 §11, route 2).
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, get_args

import pytest

from src.api.services import site_inventory
from src.api.services.llm.errors import LlmHttpError
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import ChannelStats, LlmResponse, RelationEvidencePack
from src.db.models import SiteChannel
from src.models.site_detection.contracts import ChannelBinding
from src.config import RELATION_GRAPH_LAG_GRID_MINUTES
from src.models.site_detection.relation_catalogue import CONDITIONS, KINDS, SIGNS, expand_catalogue
from tests.research.f2_mapping import harness
from tests.research.relation_graph import hypotheses as hyp
from tests.research.relation_graph import inventory, run_hypotheses

CSV = harness.REPO_ROOT / "tests" / "fixtures" / "native_july_clearsky.csv"
TENANT = "tenant-real-8812"
GREENHOUSE = "gh-real-4471"
API_KEY = "fake-key-do-not-send-5590"
RATIONALE = "FAKE-RATIONALE-zq81 sunlight warms the air"
MODEL = "claude-test-model"
CSV_ENV_NAME = "PASS1_TENANT_CSV"

_LLM_ENV = (
    "LLM_ENABLED", "LLM_RELATIONS_ENABLED", "LLM_RELATIONS_MAX_CHANNELS", "LLM_RELATIONS_MAX_OUTPUT_TOKENS",
    "LLM_ANTHROPIC_MODEL", "PASS1_TENANT_CSV",
)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _vendor_headers() -> list[str]:
    first = CSV.read_text(encoding="utf-8").splitlines()[0]
    return [h for h in first.split(";")[1:] if h]


def _resp(raw: str, output_tokens: int = 500, input_tokens: int = 3000) -> LlmResponse:
    return LlmResponse(
        parsed=None, raw_text=raw, provider="anthropic", model=MODEL,
        input_tokens=input_tokens, output_tokens=output_tokens, latency_ms=1, finish_reason="end_turn",
    )


def _ref(pack: RelationEvidencePack, role: str, quantity: str) -> str | None:
    for c in pack.channels:
        if c.role == role and c.quantity == quantity:
            return c.ref
    return None


def _edge(d: str, r: str, rid: str | None, sign: str, lo: int, hi: int, cond: str) -> dict[str, Any]:
    return {
        "driver_ref": d, "response_ref": r, "relation_id": rid, "sign": sign,
        "lag_min_minutes": lo, "lag_max_minutes": hi, "condition": cond,
        "confidence": "medium", "rationale": RATIONALE,
    }


def answer_for(pack: RelationEvidencePack, kinds: tuple[str, ...] = ("cat", "novel", "self", "mismatch")) -> str:
    """An answer built from the refs of the pack the provider received (so it works for both variants).

    cat: radiation_heats_air light -> indoor air, written with the WRONG sign (the catalogue's applies);
    novel: screen -> indoor humidity; self: air -> air (self_edge);
    mismatch: radiation_heats_air from humidity (catalogue_mismatch).
    """
    light = _ref(pack, "exogenous_weather", "global_radiation")
    air = _ref(pack, "indoor_sensor", "air_temperature")
    rh = _ref(pack, "indoor_sensor", "relative_humidity")
    screen = _ref(pack, "actuator_state", "screen_position")
    edges: list[dict[str, Any]] = []
    if None in (light, air, rh, screen):
        return json.dumps({"edges": edges})
    table = {
        "cat": _edge(light, air, "radiation_heats_air", "negative", 0, 60, "always"),
        "novel": _edge(screen, rh, None, "negative", 0, 30, "day"),
        "self": _edge(air, air, None, "positive", 0, 15, "always"),
        "mismatch": _edge(rh, air, "radiation_heats_air", "positive", 0, 60, "day"),
    }
    return json.dumps({"edges": [table[k] for k in kinds]})


class ScriptedProvider:
    """Fake LlmProvider: each step is an LlmResponse, an exception, or a callable of the request."""

    name = "anthropic"

    def __init__(self, script: list[Any] | None = None) -> None:
        self.script = list(script or [])
        self.calls = 0
        self.requests: list[Any] = []

    async def complete(self, req: Any) -> LlmResponse:
        self.calls += 1
        self.requests.append(req)
        step = self.script.pop(0) if self.script else (lambda r: _resp(answer_for(r.evidence)))
        if isinstance(step, Exception):
            raise step
        if callable(step):
            step = step(req)
        return step


@pytest.fixture
def clean_env(monkeypatch):
    for name in _LLM_ENV + (
        "RELATION_EVAL_LIVE", "ANTHROPIC_API_KEY", "RELATION_EVAL_TENANT_ID", "RELATION_EVAL_GREENHOUSE_ID",
    ):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


@pytest.fixture
def live_env(clean_env):
    clean_env.setenv("RELATION_EVAL_LIVE", "1")
    clean_env.setenv("ANTHROPIC_API_KEY", API_KEY)
    clean_env.setenv("RELATION_EVAL_TENANT_ID", TENANT)
    clean_env.setenv("RELATION_EVAL_GREENHOUSE_ID", GREENHOUSE)
    return clean_env


@pytest.fixture
def inv_calls(monkeypatch):
    """Counts calls of the production-path inventory builder; the real one still runs."""
    calls: list[list[Any]] = []
    real = harness.abuild_inventory

    async def recording(csv_paths):
        calls.append(list(csv_paths))
        return await real(csv_paths)

    monkeypatch.setattr(harness, "abuild_inventory", recording)
    return calls


@pytest.fixture(scope="module")
def july_rows() -> list[SiteChannel]:
    return inventory.site_rows([CSV])


def _llm(tmp_path: Path, *extra: str, provider: ScriptedProvider, name: str = "llm.json") -> tuple[int, Path]:
    out = tmp_path / name
    code = run_hypotheses.main(
        ["--source", "llm", "--csv", str(CSV), "--out", str(out), *extra], provider=provider
    )
    return code, out


def _keys(node: Any) -> set[str]:
    if isinstance(node, dict):
        out = set(node)
        for v in node.values():
            out |= _keys(v)
        return out
    if isinstance(node, list):
        out: set[str] = set()
        for v in node:
            out |= _keys(v)
        return out
    return set()


# --------------------------------------------------------------------------- #
# Inventory
# --------------------------------------------------------------------------- #


def test_inventory_comes_from_the_production_upload(monkeypatch, inv_calls):
    written: list[tuple[dict[str, Any], list[tuple[str, str | None, str]]]] = []
    real_refresh = site_inventory.refresh_site_inventory

    async def spy(db, **kwargs):
        events = await real_refresh(db, **kwargs)
        written.append((kwargs, list(events)))
        return events

    # cold_run_upload imports refresh_site_inventory from the module at call time.
    monkeypatch.setattr(site_inventory, "refresh_site_inventory", spy)

    rows = inventory.site_rows([CSV])

    assert inv_calls == [[CSV]], "site_rows must call harness.abuild_inventory"
    assert written, "the upload path did not call refresh_site_inventory"
    assert all(kw["tenant_id"] == harness.SCRATCH_TENANT for kw, _ in written)
    assert rows and all(isinstance(r, SiteChannel) for r in rows)
    refreshed = {key for _, events in written for key, _old, _new in events}
    assert {r.channel_key for r in rows} <= refreshed, "every row must be one refresh_site_inventory wrote"
    # The stored inventory keeps the vendor header (PR-23) and the metrics the product computes.
    temp = next(h for h in _vendor_headers() if "Greenhouse Temp" in h)
    by_key = {r.channel_key: r for r in rows}
    assert by_key["temperature"].vendor_field == temp
    assert all(isinstance(r.metrics, dict) and r.metrics for r in rows if r.status == "measured")


def test_nodes_are_usable_classified_channels_only(july_rows):
    extra = [
        SimpleNamespace(channel_key="aaa_unclassified", role="unclassified", quantity=None, unit=None,
                        location=None, status="measured"),
        SimpleNamespace(channel_key="zzz_suspect", role="indoor_sensor", quantity="air_temperature", unit="°C",
                        location=None, status="suspect"),
        SimpleNamespace(channel_key="bbb_missing", role="indoor_sensor", quantity="air_temperature", unit="°C",
                        location=None, status="missing"),
    ]
    got = inventory.nodes([*july_rows, *extra])
    keys = [n.channel_key for n in got]

    assert got and all(isinstance(n, ChannelBinding) for n in got)
    assert keys == sorted(keys)
    assert "aaa_unclassified" not in keys and "bbb_missing" not in keys
    assert "zzz_suspect" in keys
    # The July fixture's co2 column is stored as imputed: never a node.
    co2 = next(r for r in july_rows if r.channel_key == "co2")
    assert co2.status == "imputed" and "co2" not in keys
    assert all(n.status in ("measured", "suspect") and n.role != "unclassified" for n in got)
    by_key = {r.channel_key: r for r in july_rows}
    t = next(n for n in got if n.channel_key == "temperature")
    assert (t.role, t.quantity, t.unit) == (by_key["temperature"].role, by_key["temperature"].quantity,
                                           by_key["temperature"].unit)


# --------------------------------------------------------------------------- #
# Catalogue and control
# --------------------------------------------------------------------------- #


def test_catalogue_source_equals_expand_catalogue(tmp_path, clean_env, july_rows):
    nodes = inventory.nodes(july_rows)
    expected = expand_catalogue(nodes)
    assert expected, "the July fixture must bind at least one catalogue entry"
    assert hyp.from_catalogue(nodes) == expected

    out = tmp_path / "cat.json"
    assert run_hypotheses.main(["--source", "catalogue", "--csv", str(CSV), "--out", str(out)]) == 0
    doc = hyp.from_file(out)
    assert doc.meta.source == "catalogue" and doc.meta.repeat == 1 and doc.meta.variant is None
    assert doc.meta.csv_sha256 == hyp.file_sha256(CSV)
    assert [n.channel_key for n in doc.nodes] == [n.channel_key for n in nodes]
    assert hyp.graph(doc) == expected
    assert all(e.source == "catalogue" and e.relation_id for e in doc.answers[0].edges)


def test_control_is_every_other_ordered_pair_with_either_sign(tmp_path, clean_env, july_rows):
    nodes = inventory.nodes(july_rows)
    keys = [n.channel_key for n in nodes]
    cat = hyp.from_catalogue(nodes)
    ctrl = hyp.control(nodes, exclude=cat)
    cat_pairs = {(h.driver, h.response) for h in cat}
    ctrl_pairs = [(h.driver, h.response) for h in ctrl]
    all_pairs = {(d, r) for d in keys for r in keys if d != r}

    assert ctrl and cat_pairs
    assert len(ctrl_pairs) == len(set(ctrl_pairs)), "one control hypothesis per pair"
    assert cat_pairs.isdisjoint(ctrl_pairs)
    assert cat_pairs | set(ctrl_pairs) == all_pairs
    for h in ctrl:
        assert (h.relation_id, h.sign, h.lag_min_minutes, h.lag_max_minutes, h.condition, h.kind, h.source) == (
            None, "either", 0, max(RELATION_GRAPH_LAG_GRID_MINUTES), "always", "physical", "control"
        )

    out = tmp_path / "ctrl.json"
    assert run_hypotheses.main(["--source", "control", "--csv", str(CSV), "--out", str(out)]) == 0
    doc = hyp.from_file(out)
    assert doc.meta.source == "control"
    assert hyp.graph(doc) == ctrl


# --------------------------------------------------------------------------- #
# LLM source
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "missing", ["RELATION_EVAL_LIVE", "ANTHROPIC_API_KEY", "RELATION_EVAL_TENANT_ID", "RELATION_EVAL_GREENHOUSE_ID"]
)
def test_llm_refuses_without_the_live_switch(tmp_path, live_env, inv_calls, capsys, missing):
    live_env.delenv(missing)
    fake = ScriptedProvider()
    code, out = _llm(tmp_path, provider=fake)

    assert code == 2
    assert fake.calls == 0
    assert inv_calls == []
    assert not out.exists()
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "refused" in err


def test_llm_refuses_when_the_live_switch_is_not_exactly_one(tmp_path, live_env, inv_calls):
    live_env.setenv("RELATION_EVAL_LIVE", "true")
    fake = ScriptedProvider()
    code, out = _llm(tmp_path, provider=fake)
    assert (code, fake.calls, inv_calls, out.exists()) == (2, 0, [], False)


def test_llm_with_fake_provider_writes_validated_edges_only(tmp_path, live_env, inv_calls, july_rows):
    fake = ScriptedProvider([lambda r: _resp(answer_for(r.evidence))])
    code, out = _llm(tmp_path, provider=fake)

    assert code == 0 and fake.calls == 1 and inv_calls == [[CSV]]
    doc = hyp.from_file(out)
    a = doc.answers[0]
    assert a.rule is None and a.error is None
    got = {(e.driver, e.response, e.relation_id): e for e in a.edges}
    assert set(got) == {("light", "temperature", "radiation_heats_air"), ("measured_screen_1", "humidity", None)}
    cat = got[("light", "temperature", "radiation_heats_air")]
    # The catalogue's sign and condition apply, whatever the model wrote.
    assert (cat.sign, cat.condition, cat.kind, cat.source, cat.confidence) == (
        "positive", "day", "physical", "llm", "medium"
    )
    novel = got[("measured_screen_1", "humidity", None)]
    assert (novel.sign, novel.condition, novel.lag_min_minutes, novel.lag_max_minutes) == ("negative", "day", 0, 30)
    assert a.rejections_by_rule["self_edge"] == 1 and a.rejections_by_rule["catalogue_mismatch"] == 1
    assert sum(a.rejections_by_rule.values()) == 2
    assert doc.meta.models_observed == [MODEL]
    assert doc.meta.model_requested == LlmSettings().anthropic_model
    assert (doc.meta.input_tokens, doc.meta.output_tokens) == (3000, 500)
    assert doc.meta.prompt_version == "relations-2026-12-14.2"
    assert doc.meta.variant == "named"
    assert [n.channel_key for n in doc.nodes] == [n.channel_key for n in inventory.nodes(july_rows)]
    assert "agreement" not in json.loads(out.read_text())


def test_llm_settings_are_enabled_in_process_only(tmp_path, live_env):
    before = dict(os.environ)
    fake = ScriptedProvider()
    code, out = _llm(tmp_path, provider=fake)

    assert code == 0
    assert dict(os.environ) == before
    assert "LLM_ENABLED" not in os.environ and "LLM_RELATIONS_ENABLED" not in os.environ
    # The gateway refuses a disabled call (LlmDisabled): one provider call and a read answer prove both
    # switches were on in the settings object of the run.
    assert fake.calls == 1
    doc = hyp.from_file(out)
    assert doc.answers[0].error is None and doc.answers[0].rule is None and doc.answers[0].edges
    req = fake.requests[0]
    assert req.task == "relation_hypotheses"
    assert req.max_output_tokens == LlmSettings().relations_max_output_tokens
    assert req.timeout_s == LlmSettings().relations_timeout_seconds


def test_opaque_variant_sends_no_real_key_and_no_vendor_field(tmp_path, live_env, july_rows):
    fake = ScriptedProvider()
    code, out = _llm(tmp_path, "--variant", "opaque", provider=fake)

    assert code == 0 and fake.calls == 1
    sent = json.loads(fake.requests[0].payload_json)
    real_keys = {r.channel_key for r in july_rows}
    sent_keys = [c["channel_key"] for c in sent["channels"]]
    assert sent_keys and all(k.startswith("col_") and k[4:].isdigit() for k in sent_keys)
    assert real_keys.isdisjoint(sent_keys)
    assert all(c["vendor_field"] is None for c in sent["channels"])
    payload = fake.requests[0].payload_json
    for header in _vendor_headers():
        assert header not in payload
    assert "connext2" not in payload
    # The edges come back under the real keys.
    doc = hyp.from_file(out)
    assert doc.meta.variant == "opaque"
    got = {(e.driver, e.response, e.relation_id) for e in doc.answers[0].edges}
    assert got == {("light", "temperature", "radiation_heats_air"), ("measured_screen_1", "humidity", None)}
    assert all(e.driver in real_keys and e.response in real_keys for e in doc.answers[0].edges)


def test_opaque_rows_map_back_and_keep_descriptors(july_rows):
    copies, back = hyp.opaque(july_rows)
    assert len(copies) == len(july_rows)
    assert sorted(back.values()) == sorted(r.channel_key for r in july_rows)
    for real, copy in zip(july_rows, copies):
        assert back[copy.channel_key] == real.channel_key
        assert copy.vendor_field is None
        assert (copy.role, copy.quantity, copy.status) == (real.role, real.quantity, real.status)
    assert any(r.vendor_field for r in july_rows), "the fixture rows must carry vendor fields to hide"


def test_egress_violation_refuses_the_run_before_any_call(tmp_path, live_env, monkeypatch, capsys):
    real = harness.abuild_inventory

    async def with_id_in_header(csv_paths):
        rows = await real(csv_paths)
        for r in rows:
            if r.channel_key == "temperature":
                r.vendor_field = f"Measured Greenhouse Temp (°C) [{GREENHOUSE}]"
        return rows

    monkeypatch.setattr(harness, "abuild_inventory", with_id_in_header)
    fake = ScriptedProvider()
    code, out = _llm(tmp_path, provider=fake)

    assert code == 2
    assert fake.calls == 0
    assert not out.exists()
    printed = capsys.readouterr()
    assert "check_egress" in printed.err and "real_id" in printed.err
    assert GREENHOUSE not in printed.out + printed.err


def test_failed_call_is_recorded_and_the_run_goes_on(tmp_path, live_env, capsys):
    fake = ScriptedProvider([
        lambda r: _resp(answer_for(r.evidence)),
        RuntimeError("boom-secret-detail-7731"),
        LlmHttpError(400, "bad request"),
        lambda r: _resp(answer_for(r.evidence, ("cat",))),
    ])
    code, out = _llm(tmp_path, "--repeat", "4", provider=fake)

    assert code == 0 and fake.calls == 4
    doc = hyp.from_file(out)
    errors = [a.error for a in doc.answers]
    assert errors == [None, "call_error:RuntimeError", "call_error:LlmHttpError:400", None]
    assert doc.answers[1].edges == [] and doc.answers[2].edges == []
    assert len(doc.answers[0].edges) == 2 and len(doc.answers[3].edges) == 1
    assert doc.meta.answers_read == 2
    assert doc.agreement is not None and doc.agreement.answers == [1, 4]
    assert "boom-secret-detail-7731" not in out.read_text() and "bad request" not in out.read_text()
    printed = capsys.readouterr().out
    assert "answer 2: call_error:RuntimeError" in printed
    assert "boom-secret-detail-7731" not in printed


def test_http_status_is_recorded_without_the_body(tmp_path, live_env):
    fake = ScriptedProvider([LlmHttpError(401, "invalid x-api-key body-9921"), LlmHttpError(400, "bad")])
    code, out = _llm(tmp_path, "--repeat", "2", provider=fake)

    assert code == run_hypotheses.EXIT_NO_ANSWER
    doc = hyp.from_file(out)
    assert [a.error for a in doc.answers] == ["call_error:LlmHttpError:401", "call_error:LlmHttpError:400"]
    assert "body-9921" not in out.read_text()


def test_llm_run_with_no_answer_read_exits_non_zero_and_keeps_the_file(tmp_path, live_env, capsys):
    cap = LlmSettings.from_env().relations_max_output_tokens
    fake = ScriptedProvider([
        RuntimeError("boom"),
        _resp("this is not json", output_tokens=cap),  # at cap: rejected whole
    ])
    code, out = _llm(tmp_path, "--repeat", "2", provider=fake)

    assert code == run_hypotheses.EXIT_NO_ANSWER and code not in (0, 2, 3)
    assert fake.calls == 2
    doc = hyp.from_file(out)
    assert doc.meta.answers_read == 0 and doc.meta.answers_at_cap == 1
    assert doc.meta.output_tokens == cap, "the tokens spent are on record"
    assert doc.answers[0].edges == [] and doc.answers[1].rule == "schema"
    assert "no answer was read" in capsys.readouterr().out

    # One read answer among failures is a good run.
    fake2 = ScriptedProvider([RuntimeError("boom"), lambda r: _resp(answer_for(r.evidence))])
    code2, _ = _llm(tmp_path, "--repeat", "2", provider=fake2, name="llm2.json")
    assert code2 == 0
    assert "no answer was read" not in capsys.readouterr().out


def test_opaque_variant_keeps_the_named_variants_channels_under_the_cap(tmp_path, live_env, july_rows):
    n_nodes = len(inventory.nodes(july_rows))
    cap = 3
    assert n_nodes > cap, "the cap must bite for this test to mean anything"
    live_env.setenv("LLM_RELATIONS_MAX_CHANNELS", str(cap))

    def descriptors(req: Any) -> list[str]:
        return sorted(
            json.dumps([c.role, c.quantity, c.unit, c.location, c.status, c.stats.model_dump(mode="json")])
            for c in req.evidence.channels
        )

    named, opaque = ScriptedProvider(), ScriptedProvider()
    assert _llm(tmp_path, provider=named, name="n.json")[0] == 0
    code, out = _llm(tmp_path, "--variant", "opaque", provider=opaque, name="o.json")
    assert code == 0

    sent = opaque.requests[0].evidence.channels
    assert len(sent) == cap and all(c.channel_key.startswith("col_") and c.vendor_field is None for c in sent)
    assert descriptors(opaque.requests[0]) == descriptors(named.requests[0])
    # The selection is the named variant's: the same real keys, mapped back by select_pack_rows.
    rows, back, left_out = run_hypotheses.select_pack_rows(july_rows, "opaque", cap)
    named_keys = {c.channel_key for c in named.requests[0].evidence.channels}
    assert {back[r.channel_key] for r in rows} == named_keys
    assert left_out == n_nodes - cap
    assert hyp.from_file(out).meta.pack.model_dump() == {"channels": cap, "left_out": n_nodes - cap}


def test_repeat_reports_agreement_and_first_answer_is_the_graph(tmp_path, live_env):
    fake = ScriptedProvider([
        lambda r: _resp(answer_for(r.evidence, ("cat", "novel"))),
        lambda r: _resp(answer_for(r.evidence, ("cat",))),
        lambda r: _resp(answer_for(r.evidence, ("cat",))),
        _resp("this is not json"),  # rule schema: not read, not in the agreement
    ])
    code, out = _llm(tmp_path, "--repeat", "4", provider=fake)

    assert code == 0
    doc = hyp.from_file(out)
    assert doc.meta.repeat == 4 and len(doc.answers) == 4
    assert doc.answers[3].rule == "schema" and doc.answers[3].edges == []
    assert doc.meta.answers_read == 3
    ag = doc.agreement
    assert ag is not None and ag.answers == [1, 2, 3]
    assert {tuple(p.answers): p.jaccard for p in ag.pairs} == {(1, 2): 0.5, (1, 3): 0.5, (2, 3): 1.0}
    assert [(k.driver, k.response, k.relation) for k in ag.in_all] == [
        ("light", "temperature", "radiation_heats_air")
    ]
    g = hyp.graph(doc)
    assert {(h.driver, h.response, h.relation_id) for h in g} == {
        ("light", "temperature", "radiation_heats_air"), ("measured_screen_1", "humidity", None)
    }
    assert g != tuple(hyp.hypothesis_from_edge(e) for e in doc.answers[1].edges)


def test_agreement_function_on_edge_sets():
    a = [SimpleNamespace(driver="x", response="y", relation_id=None),
         SimpleNamespace(driver="x", response="z", relation_id="r1")]
    b = [SimpleNamespace(driver="x", response="y", relation_id=None)]
    ag = hyp.agreement([a, b, []])
    assert {tuple(p.answers): p.jaccard for p in ag.pairs} == {(1, 2): 0.5, (1, 3): 0.0, (2, 3): 0.0}
    assert ag.in_all == []
    assert hyp.agreement([[], []]).pairs[0].jaccard is None
    assert [(k.driver, k.response, k.relation) for k in hyp.agreement([a, b]).in_all] == [("x", "y", "novel")]
    with pytest.raises(ValueError):
        hyp.agreement([a, b], labels=[1])


def test_llm_answer_reports_output_tokens_against_the_cap(tmp_path, live_env, capsys):
    cap = LlmSettings.from_env().relations_max_output_tokens
    cut_off = '{"edges": [{"driver_ref": "ev1", "response_ref": "ev7", "relation_id": "radiation_heats_a'
    fake = ScriptedProvider([
        lambda r: _resp(answer_for(r.evidence), output_tokens=cap // 4),
        _resp(cut_off, output_tokens=cap),
    ])
    code, out = _llm(tmp_path, "--repeat", "2", provider=fake)

    assert code == 0 and fake.calls == 2
    doc = hyp.from_file(out)
    first, second = doc.answers
    assert first.rule is None and first.output_at_cap is False and first.edges
    assert first.output_tokens == cap // 4 and first.max_output_tokens == cap
    assert second.rule == "schema" and second.output_at_cap is True and second.edges == []
    assert second.output_tokens == second.max_output_tokens == cap
    assert second.error is None
    assert doc.meta.answers_at_cap == 1
    assert doc.meta.answers_read == 1
    assert doc.meta.max_output_tokens == cap
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("answer ")]
    assert lines[0] == f"answer 1: output_tokens {cap // 4} of {cap}"
    assert "AT CAP" not in lines[0]
    assert lines[1].startswith(f"answer 2: output_tokens {cap} of {cap}") and "AT CAP" in lines[1]
    # Round trip through the strict loader.
    again = tmp_path / "again.json"
    hyp.to_file(again, doc)
    assert again.read_text() == out.read_text()


def test_pack_uses_the_channel_cap_setting_and_reports_left_out(tmp_path, live_env, july_rows):
    n_nodes = len(inventory.nodes(july_rows))
    live_env.setenv("LLM_RELATIONS_MAX_CHANNELS", "3")
    fake = ScriptedProvider()
    code, out = _llm(tmp_path, provider=fake)

    assert code == 0
    assert len(fake.requests[0].evidence.channels) == 3
    assert len(json.loads(fake.requests[0].payload_json)["channels"]) == 3
    doc = hyp.from_file(out)
    assert doc.meta.pack.model_dump() == {"channels": 3, "left_out": n_nodes - 3}
    assert len(doc.nodes) == n_nodes, "the file's nodes are the inventory's, not the capped pack's"

    live_env.delenv("LLM_RELATIONS_MAX_CHANNELS")
    fake2 = ScriptedProvider()
    code, out2 = _llm(tmp_path, provider=fake2, name="llm2.json")
    assert code == 0
    doc2 = hyp.from_file(out2)
    assert n_nodes <= LlmSettings().relations_max_channels
    assert doc2.meta.pack.left_out == 0
    assert doc2.meta.pack.channels == n_nodes == len(fake2.requests[0].evidence.channels)


# --------------------------------------------------------------------------- #
# The file
# --------------------------------------------------------------------------- #


def test_file_holds_no_vendor_field_no_stats_no_rationale_no_id(tmp_path, live_env, july_rows, capsys):
    fake = ScriptedProvider()
    code, llm_out = _llm(tmp_path, "--repeat", "2", provider=fake)
    assert code == 0
    cat_out = tmp_path / "cat.json"
    assert run_hypotheses.main(["--source", "catalogue", "--csv", str(CSV), "--out", str(cat_out)]) == 0
    printed = capsys.readouterr()

    # The provider did receive the things the file must not hold, so the search below can fail.
    payload = fake.requests[0].payload_json
    assert any(h in payload for h in _vendor_headers())
    assert any(r.vendor_field for r in july_rows)

    forbidden = [*_vendor_headers(), *(r.vendor_field for r in july_rows if r.vendor_field), "connext2",
                 RATIONALE, "FAKE-RATIONALE", TENANT, GREENHOUSE, API_KEY]
    stats_keys = [f'"{name}"' for name in ChannelStats.model_fields]
    for path in (llm_out, cat_out):
        text = path.read_text(encoding="utf-8")
        assert '"edges"' in text and '"nodes"' in text
        for item in forbidden:
            assert item not in text, f"{item!r} in {path.name}"
        for item in stats_keys:
            assert item not in text, f"{item} in {path.name}"
        keys = _keys(json.loads(text))
        assert not keys & {"rationale", "raw_text", "vendor_field", "metrics", "stats"}
        assert not keys & set(ChannelStats.model_fields)
    for item in (RATIONALE, TENANT, GREENHOUSE, API_KEY):
        assert item not in printed.out + printed.err


def test_file_round_trips_and_loader_rejects_unknown_keys(tmp_path, clean_env):
    out = tmp_path / "cat.json"
    assert run_hypotheses.main(["--source", "catalogue", "--csv", str(CSV), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    data = json.loads(text)
    assert text == json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n", "sorted keys"

    doc = hyp.from_file(out)
    again = tmp_path / "again.json"
    hyp.to_file(again, doc)
    assert again.read_text(encoding="utf-8") == text

    def mutated(fn) -> Path:
        d = json.loads(text)
        fn(d)
        p = tmp_path / "bad.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        return p

    bad_edits = [
        lambda d: d.__setitem__("extra", 1),
        lambda d: d["meta"].__setitem__("extra", 1),
        lambda d: d["nodes"][0].__setitem__("vendor_field", "x"),
        lambda d: d["answers"][0].__setitem__("raw_text", "x"),
        lambda d: d["answers"][0]["edges"][0].__setitem__("rationale", "x"),
        lambda d: d["answers"][0].__setitem__("rule", None),  # llm-only key in a catalogue file
        lambda d: d["meta"].__setitem__("repeat", 2),
        lambda d: d["meta"].pop("csv_sha256"),
        lambda d: d.__setitem__("agreement", {"answers": [], "pairs": [], "in_all": []}),
    ]
    for edit in bad_edits:
        with pytest.raises(ValueError):
            hyp.from_file(mutated(edit))


def test_loader_rejects_unknown_edge_values(tmp_path, clean_env):
    # The file's value sets are the catalogue's: a drift in either fails here.
    assert set(get_args(hyp.Sign)) == set(SIGNS)
    assert set(get_args(hyp.Condition)) == set(CONDITIONS)
    assert set(get_args(hyp.Kind)) == set(KINDS)

    out = tmp_path / "ctrl.json"
    assert run_hypotheses.main(["--source", "control", "--csv", str(CSV), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    hyp.from_file(out)
    for field, value in (("sign", "positve"), ("condition", "dusk"), ("kind", "magic")):
        d = json.loads(text)
        d["answers"][0]["edges"][0][field] = value
        p = tmp_path / "bad.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        with pytest.raises(ValueError):
            hyp.from_file(p)


def test_llm_file_loader_requires_the_llm_keys(tmp_path, live_env):
    code, out = _llm(tmp_path, provider=ScriptedProvider())
    assert code == 0
    text = out.read_text(encoding="utf-8")
    hyp.from_file(out)
    for edit in (
        lambda d: d["answers"][0].pop("output_at_cap"),
        lambda d: d["meta"].pop("answers_at_cap"),
        lambda d: d["answers"][0]["edges"][0].pop("confidence"),
        lambda d: d["answers"][0]["edges"][0].__setitem__("source", "catalogue"),
        lambda d: d["meta"].__setitem__("variant", None),
    ):
        d = json.loads(text)
        edit(d)
        p = tmp_path / "bad.json"
        p.write_text(json.dumps(d), encoding="utf-8")
        with pytest.raises(ValueError):
            hyp.from_file(p)


def test_blocked_without_a_csv(tmp_path, clean_env, capsys, inv_calls):
    out = tmp_path / "x.json"
    assert run_hypotheses.main(["--source", "catalogue", "--out", str(out)]) == 3
    assert capsys.readouterr().out.strip() == "blocked: PASS1_TENANT_CSV is unset or names no file"
    assert not out.exists() and inv_calls == []

    clean_env.setenv("PASS1_TENANT_CSV", str(tmp_path / "no-such.csv"))
    assert run_hypotheses.main(["--source", "control", "--out", str(out)]) == 3
    assert not out.exists() and inv_calls == []

    # A --csv that names no file is reported as the --csv source, not the env variable.
    capsys.readouterr()
    missing = tmp_path / "missing.csv"
    assert run_hypotheses.main(["--source", "catalogue", "--csv", str(missing), "--out", str(out)]) == 3
    line = capsys.readouterr().out.strip()
    assert line == f"blocked: --csv {missing} names no file" and CSV_ENV_NAME not in line
    assert not out.exists() and inv_calls == []

    # PASS1_TENANT_CSV naming a file is used when --csv is absent.
    clean_env.setenv("PASS1_TENANT_CSV", str(CSV))
    assert run_hypotheses.main(["--source", "catalogue", "--out", str(out)]) == 0
    assert hyp.from_file(out).meta.csv_sha256 == hyp.file_sha256(CSV)


def test_blocked_llm_without_a_csv_makes_no_call(tmp_path, live_env, inv_calls):
    fake = ScriptedProvider()
    out = tmp_path / "x.json"
    assert run_hypotheses.main(["--source", "llm", "--out", str(out)], provider=fake) == 3
    assert (fake.calls, inv_calls, out.exists()) == (0, [], False)


def test_cli_rejects_llm_flags_for_static_sources(tmp_path, clean_env):
    for extra in (["--variant", "opaque"], ["--repeat", "2"]):
        with pytest.raises(SystemExit) as exc:
            run_hypotheses.main(["--source", "catalogue", "--csv", str(CSV), "--out", str(tmp_path / "x"), *extra])
        assert exc.value.code == 2
    with pytest.raises(SystemExit):
        run_hypotheses.main(["--source", "llm", "--repeat", "0", "--out", str(tmp_path / "x")])
