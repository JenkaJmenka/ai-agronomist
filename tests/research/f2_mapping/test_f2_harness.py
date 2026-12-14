"""F2 eval harness (ADR-041 §7), CI part: no network, no provider.

The inventory comes from the production path (``run_cold_run_upload`` with
``persist_db`` on ``tests/fixtures/native_july_clearsky.csv``). The tests prove that a
held-out target carries no truth, that every known-role channel is held out once per
variant, that scoring counts exactly what a scripted answer set contains, that every
pack passes ``check_egress``, and that the CLI refuses to call a provider without
``F2_EVAL_LIVE=1``. No agreement figure is expected anywhere.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services.llm import gateway as gateway_mod
from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.f2_evidence import build_mapping_pack
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, LlmResponse, MappingEvidencePack
from src.db.models import Base, SiteChannel
from tests.research.f2_mapping import run_eval
from tests.research.f2_mapping.harness import (
    DEFAULT_CSV,
    SCRATCH_GREENHOUSE,
    SCRATCH_TENANT,
    VARIANTS,
    EvalResult,
    HoldoutPack,
    build_inventory,
    holdout_packs,
    score,
    truth,
)

MAX_ITEMS = LlmSettings().max_series_len
VENDOR_FIELD = "Original Header (unit) [connext2:Compartment 1]"
_COPIED = ("tenant_id", "greenhouse_id", "channel_key", "role", "quantity", "unit", "location", "status",
           "declared_by", "metrics")
# Real site ids for the live-mode tests: never present in a fixture pack.
REAL_TENANT = "tenant-real-7f3a"
REAL_GREENHOUSE = "greenhouse-real-9c1d"


@pytest.fixture(scope="module")
def rows() -> list[SiteChannel]:
    out = build_inventory([DEFAULT_CSV])
    assert out, "production refresh wrote no site_channels rows"
    return out


@pytest.fixture(scope="module")
def rows_with_vendor_field(rows: list[SiteChannel]) -> list[SiteChannel]:
    """The same rows, each with a vendor_field, so the opaque variant has one to drop."""
    return [SiteChannel(**{k: getattr(r, k) for k in _COPIED}, vendor_field=f"{VENDOR_FIELD} {r.channel_key}")
            for r in rows]


def _known_keys(rows: list[SiteChannel]) -> set[str]:
    return {r.channel_key for r in rows if r.role != "unclassified" and r.status in ("measured", "suspect")}


def test_holdout_target_carries_no_truth(rows_with_vendor_field: list[SiteChannel]) -> None:
    by_key = {r.channel_key: r for r in rows_with_vendor_field}
    for variant in VARIANTS:
        packs = holdout_packs(rows_with_vendor_field, variant, MAX_ITEMS)
        assert packs, variant
        for h in packs:
            t_truth = truth(h.key)
            assert t_truth.role != "unclassified", h.key
            assert len(h.pack.targets) == 1
            target = h.pack.targets[0]
            assert (target.role, target.quantity, target.unit, target.location) == (None, None, None, None)
            assert target.status == "unclassified"
            # The true descriptor appears nowhere in the target's serialised form. In the named
            # variant the key is shown on purpose (for gas, declare_interim's quantity is the key).
            dumped = target.model_dump()
            if variant == "named":
                dumped.pop("channel_key")
            for value in (t_truth.role, t_truth.quantity, t_truth.unit, t_truth.location):
                if value is not None:
                    assert value not in dumped.values(), (h.key, value)
            # Not in context, under its real key or a context copy of it.
            context_keys = [c.channel_key for c in h.pack.context]
            assert context_keys, h.key
            assert h.key not in context_keys
            assert target.channel_key not in context_keys
            assert len(h.pack.context) <= MAX_ITEMS
            if variant == "named":
                assert target.channel_key == h.key
                assert target.vendor_field == by_key[h.key].vendor_field
                assert target.vendor_field is not None
            else:
                assert re.fullmatch(r"col_[0-9]+", target.channel_key), target.channel_key
                assert target.channel_key != h.key
                assert target.vendor_field is None
                # Context keys stay real in the opaque variant.
                assert all(c in by_key for c in context_keys)
                assert all(c.vendor_field is not None for c in h.pack.context)
    opaque = [h.pack.targets[0].channel_key for h in holdout_packs(rows_with_vendor_field, "opaque", MAX_ITEMS)]
    assert len(opaque) == len(set(opaque))


def test_every_known_role_channel_is_held_out_once_per_variant(rows: list[SiteChannel]) -> None:
    expected = _known_keys(rows)
    assert expected
    # A channel that is not measured/suspect (here the imputed co2) is never a target.
    assert any(r.status not in ("measured", "suspect") for r in rows)
    for variant in VARIANTS:
        packs = holdout_packs(rows, variant, MAX_ITEMS)
        keys = [h.key for h in packs]
        assert len(keys) == len(set(keys)), variant
        assert set(keys) == expected, variant
        assert all(h.variant == variant for h in packs)
        assert all(len(h.pack.targets) == 1 for h in packs)


def _answer(
    status: str,
    role: str | None = None,
    quantity: str | None = None,
    unit: str | None = None,
    confidence: str | None = None,
    supports: tuple[str, ...] = ("ev1",),
    reason: str | None = None,
) -> dict[str, Any]:
    return {"proposals": [{
        "channel_ref": "ev1", "status": status, "role": role, "quantity": quantity, "unit": unit,
        "location": None, "confidence": confidence, "supports": list(supports), "unknown_reason": reason,
    }]}


def test_score_counts_with_scripted_answers(rows: list[SiteChannel]) -> None:
    named = {h.key: h for h in holdout_packs(rows, "named", MAX_ITEMS)}
    opaque = {h.key: h for h in holdout_packs(rows, "opaque", MAX_ITEMS)}
    assert truth("temperature").role == "indoor_sensor" and truth("temperature").quantity == "air_temperature"
    assert truth("outdoor_temp").role == "exogenous_weather"
    assert truth("wind_speed").role == "exogenous_weather" and truth("wind_speed").quantity == "wind_speed"

    def res(h: HoldoutPack, answer: str | dict[str, Any], tin: int = 0, tout: int = 0) -> EvalResult:
        return EvalResult(holdout=h, answer=answer, input_tokens=tin, output_tokens=tout)

    results = [
        # right, low confidence
        res(named["temperature"], _answer("proposed", "indoor_sensor", "air_temperature", "°C", "low"), 100, 10),
        # wrong role and quantity, high confidence
        res(named["outdoor_temp"], _answer("proposed", "indoor_sensor", "relative_humidity", "%", "high"), 200, 20),
        # wrong role and quantity, low confidence: never confident-wrong (quantity scored, disagrees)
        res(named["wind_speed"], _answer("proposed", "actuator_state", "vent_position", "%", "low"), 300, 30),
        # the model's own unknown
        res(named["humidity"], _answer("unknown", reason="key and stats fit two roles"), 400, 40),
        # validator rejection: a role outside the vocabulary, sent as raw text
        res(named["measured_hd"],
            '{"proposals":[{"channel_ref":"ev1","status":"proposed","role":"plumbus","quantity":null,'
            '"unit":null,"location":null,"confidence":"high","supports":["ev1"],"unknown_reason":null}]}', 500, 50),
        # opaque variant: one right, medium confidence
        res(opaque["temperature"], _answer("proposed", "indoor_sensor", "air_temperature", None, "medium"), 7, 3),
    ]
    scores, per_target = score(results)

    n = scores["named"]
    assert n.targets == 5
    assert n.proposed == 3
    assert n.unknown == 2
    assert n.role_agree == 1
    assert (n.quantity_scored, n.quantity_agree) == (3, 1)
    assert (n.unit_scored, n.unit_agree) == (2, 1)
    assert n.confident_wrong == 1
    assert n.rejections_by_rule == {"vocabulary": 1}
    assert (n.input_tokens, n.output_tokens) == (1500, 150)

    o = scores["opaque"]
    assert (o.targets, o.proposed, o.unknown, o.role_agree, o.confident_wrong) == (1, 1, 0, 1, 0)
    assert (o.quantity_scored, o.quantity_agree, o.unit_scored, o.unit_agree) == (1, 1, 1, 0)
    assert o.rejections_by_rule == {}
    assert (o.input_tokens, o.output_tokens) == (7, 3)

    rows_by = {(r.variant, r.key): r for r in per_target}
    assert len(per_target) == 6
    assert rows_by[("named", "measured_hd")].rule == "vocabulary"
    assert rows_by[("named", "measured_hd")].answer["status"] == "unknown"
    # The rejected proposal's content is kept for the reader (vocabulary gap vs model error).
    assert rows_by[("named", "measured_hd")].answer["raw_proposal"] == {
        "status": "proposed", "role": "plumbus", "quantity": None, "unit": None, "location": None,
        "confidence": "high",
    }
    assert rows_by[("named", "humidity")].rule is None
    assert "raw_proposal" not in rows_by[("named", "humidity")].answer
    assert "raw_proposal" not in rows_by[("named", "temperature")].answer
    assert rows_by[("named", "outdoor_temp")].truth == {
        "role": "exogenous_weather", "quantity": truth("outdoor_temp").quantity,
        "unit": truth("outdoor_temp").unit, "location": truth("outdoor_temp").location,
    }
    assert rows_by[("named", "outdoor_temp")].answer["confidence"] == "high"

    # Structural failures and call failures are counted, never dropped.
    s2, _ = score([res(named["temperature"], "not json"),
                   res(named["humidity"], _answer("proposed", "indoor_sensor", "relative_humidity", "%", "high",
                                                  supports=("ev99",))),
                   EvalResult(holdout=named["light"], answer=None, error="LlmDisabled")])
    assert s2["named"].rejections_by_rule == {"call_error:LlmDisabled": 1, "schema": 1, "unknown_ref": 1}
    assert (s2["named"].targets, s2["named"].proposed, s2["named"].unknown) == (3, 0, 3)


def test_packs_pass_egress(rows_with_vendor_field: list[SiteChannel]) -> None:
    packs = [h for v in VARIANTS for h in holdout_packs(rows_with_vendor_field, v, MAX_ITEMS)]
    assert packs
    for h in packs:
        text = h.pack.to_json()
        check_egress(text, tenant_id=SCRATCH_TENANT, greenhouse_id=SCRATCH_GREENHOUSE,
                     max_series_len=MAX_ITEMS, pack_type=MappingEvidencePack)
        assert SCRATCH_TENANT not in text and SCRATCH_GREENHOUSE not in text
    # The guard does see the scratch ids: a pack that carries one is refused.
    leaky = packs[0].pack.model_copy(deep=True)
    leaky.context[0].channel_key = SCRATCH_TENANT
    with pytest.raises(EgressViolation) as exc:
        check_egress(leaky.to_json(), tenant_id=SCRATCH_TENANT, greenhouse_id=SCRATCH_GREENHOUSE,
                     max_series_len=MAX_ITEMS, pack_type=MappingEvidencePack)
    assert exc.value.rule == "real_id"
    # The live preflight uses the real ids: clean packs pass, one carrying the real id is refused.
    assert run_eval.egress_violations(packs, tenant_id=REAL_TENANT, greenhouse_id=REAL_GREENHOUSE,
                                      max_series_len=MAX_ITEMS) == []
    real_leak = packs[0].pack.model_copy(deep=True)
    real_leak.context[0].vendor_field = f"Air temp [{REAL_GREENHOUSE}]"
    leaky_holdout = HoldoutPack(key=packs[0].key, variant=packs[0].variant, pack=real_leak)
    assert run_eval.egress_violations([packs[1], leaky_holdout], tenant_id=REAL_TENANT,
                                      greenhouse_id=REAL_GREENHOUSE, max_series_len=MAX_ITEMS) == [
        (packs[0].variant, "real_id")]


async def test_replicated_pack_matches_build_mapping_pack(rows_with_vendor_field: list[SiteChannel]) -> None:
    """Parity (code review N3): a named hold-out pack equals what production builds when that
    channel is unclassified on the site, so the eval measures the pack production would send."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool,
                                 connect_args={"check_same_thread": False})
    named = {h.key: h for h in holdout_packs(rows_with_vendor_field, "named", MAX_ITEMS)}
    assert named
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        for key, h in named.items():
            async with factory() as db:
                await db.run_sync(lambda s: s.query(SiteChannel).delete())
                for r in rows_with_vendor_field:
                    copy = SiteChannel(**{k: getattr(r, k) for k in _COPIED}, vendor_field=r.vendor_field)
                    if r.channel_key == key:
                        copy.role, copy.status = "unclassified", "unclassified"
                    db.add(copy)
                await db.commit()
                prod = await build_mapping_pack(db, tenant_id=SCRATCH_TENANT, greenhouse_id=SCRATCH_GREENHOUSE,
                                                channel_keys=[key], max_items=MAX_ITEMS)
            assert prod.context, key
            assert prod.model_dump() == h.pack.model_dump(), key
    finally:
        await engine.dispose()


def _recorder(built: list[str]) -> Callable[[str], Callable[..., Any]]:
    def record(name: str) -> Callable[..., Any]:
        def _f(*args: Any, **kwargs: Any) -> Any:
            built.append(name)
            raise AssertionError(f"{name} must not run without F2_EVAL_LIVE=1")
        return _f
    return record


def test_run_eval_refuses_without_live_flag(monkeypatch: pytest.MonkeyPatch,
                                            capsys: pytest.CaptureFixture[str]) -> None:
    built: list[str] = []
    record = _recorder(built)

    monkeypatch.delenv("F2_EVAL_LIVE", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    monkeypatch.setattr(run_eval, "LlmGateway", record("LlmGateway"))
    monkeypatch.setattr(run_eval, "build_inventory", record("build_inventory"))
    monkeypatch.setitem(gateway_mod.PROVIDER_REGISTRY, "anthropic", record("provider"))

    code = run_eval.main([])

    assert code == 2
    assert built == []
    assert "F2_EVAL_LIVE" in capsys.readouterr().err


@pytest.mark.parametrize("missing", run_eval.ID_ENV)
def test_run_eval_live_refuses_without_real_ids(missing: str, monkeypatch: pytest.MonkeyPatch,
                                                capsys: pytest.CaptureFixture[str]) -> None:
    built: list[str] = []
    record = _recorder(built)
    monkeypatch.setenv("F2_EVAL_LIVE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    monkeypatch.setenv("F2_EVAL_TENANT_ID", REAL_TENANT)
    monkeypatch.setenv("F2_EVAL_GREENHOUSE_ID", REAL_GREENHOUSE)
    monkeypatch.setenv(missing, " ")
    monkeypatch.setattr(run_eval, "LlmGateway", record("LlmGateway"))
    monkeypatch.setattr(run_eval, "build_inventory", record("build_inventory"))
    monkeypatch.setitem(gateway_mod.PROVIDER_REGISTRY, "anthropic", record("provider"))

    assert run_eval.main([]) == 2
    assert built == []
    assert missing in capsys.readouterr().err


def test_run_eval_live_refuses_whole_run_when_a_pack_carries_the_real_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    """Code review N1: the preflight checks the configured real id, before any provider call."""
    built: list[str] = []
    record = _recorder(built)
    out = tmp_path / "f2_mapping_eval.json"
    monkeypatch.setenv("F2_EVAL_LIVE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    # A real channel key of the fixture stands in for a site id that a vendor header carries.
    monkeypatch.setenv("F2_EVAL_TENANT_ID", "temperature")
    monkeypatch.setenv("F2_EVAL_GREENHOUSE_ID", REAL_GREENHOUSE)
    monkeypatch.setattr(run_eval, "LlmGateway", record("LlmGateway"))
    monkeypatch.setitem(gateway_mod.PROVIDER_REGISTRY, "anthropic", record("provider"))
    monkeypatch.setattr(run_eval, "RESULT_PATH", out)

    assert run_eval.main(["--csv", str(DEFAULT_CSV)]) == 2
    assert built == []
    assert not out.exists()
    err = capsys.readouterr().err
    assert "refusing the whole run" in err and "real_id" in err


def test_run_eval_live_path_with_scripted_provider(rows: list[SiteChannel], monkeypatch: pytest.MonkeyPatch,
                                                   tmp_path: Any, capsys: pytest.CaptureFixture[str]) -> None:
    """The live branch end to end with a fake provider (no network): one call per pack, the
    real gateway (guard, schema parse), the score and the result file; raw rows never written."""
    seen: list[LlmRequest] = []
    answers = iter([
        (
            '{"proposals":[{"channel_ref":"ev1","status":"proposed","role":"indoor_sensor",'
            '"quantity":"air_temperature","unit":"°C","location":null,"confidence":"high",'
            '"supports":["ev1"],"unknown_reason":null}]}'
        ),
        "not json",  # LlmSchemaError in the gateway -> counted as schema
        RuntimeError("unwrapped SDK error"),  # not an LlmError: recorded, the run goes on
    ])

    class FakeProvider:
        name = "anthropic"

        async def complete(self, req: LlmRequest) -> LlmResponse:
            seen.append(req)
            text = next(answers, '{"proposals":[]}')
            if isinstance(text, Exception):
                raise text
            return LlmResponse(parsed=None, raw_text=text, provider="anthropic", model="fake-model",
                               input_tokens=11, output_tokens=2, latency_ms=1)

    real_gateway = run_eval.LlmGateway
    settings_seen: list[LlmSettings] = []

    def gateway(settings: LlmSettings) -> Any:
        settings_seen.append(settings)
        return real_gateway(settings, provider=FakeProvider())

    out = tmp_path / "f2_mapping_eval.json"
    monkeypatch.setenv("F2_EVAL_LIVE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-key")
    monkeypatch.setenv("F2_EVAL_TENANT_ID", REAL_TENANT)
    monkeypatch.setenv("F2_EVAL_GREENHOUSE_ID", REAL_GREENHOUSE)
    monkeypatch.delenv("LLM_ENABLED", raising=False)
    monkeypatch.setattr(run_eval, "LlmGateway", gateway)
    monkeypatch.setattr(run_eval, "RESULT_PATH", out)
    monkeypatch.setattr(run_eval, "REPO_ROOT", tmp_path)

    assert run_eval.main(["--csv", str(DEFAULT_CSV)]) == 0

    assert settings_seen and settings_seen[0].enabled is True
    assert "LLM_ENABLED" not in os.environ  # forced on in-process only
    report = json.loads(out.read_text(encoding="utf-8"))
    n_known = len(_known_keys(rows))
    assert len(seen) == 2 * n_known
    assert all(r.task == "f2_map" and r.output_schema.__name__ == "F2Answer" for r in seen)
    assert report["csv_names"] == [DEFAULT_CSV.name]
    assert report["prompt_version"] == run_eval.PROMPT_VERSION
    assert set(report) == {"date", "git_commit", "prompt_version", "model", "models_observed", "csv_names",
                           "per_variant", "per_target"}
    assert report["models_observed"] == ["fake-model"]
    assert set(report["per_variant"]) == set(VARIANTS)
    assert sum(v["targets"] for v in report["per_variant"].values()) == 2 * n_known
    assert sum(v["proposed"] for v in report["per_variant"].values()) == 1
    assert sum(v["input_tokens"] for v in report["per_variant"].values()) == 11 * (2 * n_known - 1)
    rules = [r["rule"] for r in report["per_target"]]
    assert rules.count("schema") == 1 and rules.count("call_error:RuntimeError") == 1
    assert rules.count("not_answered") == 2 * n_known - 3
    assert {tuple(sorted(r)) for r in report["per_target"]} == {("answer", "key", "rule", "truth", "variant")}
    # No raw rows: no reading timestamp, no metrics, no stats in the file.
    text = out.read_text(encoding="utf-8")
    for forbidden in ("2026-07-0", "metrics", "stats", "span_start", "coverage_ratio"):
        assert forbidden not in text, forbidden
    printed = capsys.readouterr().out
    assert "\"opaque\"" in printed and "wrote f2_mapping_eval.json" in printed
