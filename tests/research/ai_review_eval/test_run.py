"""Tests of the two-arm AI review runner (ADR-094 4.1-4.3, ADR-096 4) with a fake provider. No key, no paid call."""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from src.api.services.llm import gateway as gateway_mod
from src.api.services.llm.ai_review import AI_REVIEW_SYSTEM_PROMPT, PROMPT_VERSION, AiReviewVerdict
from src.api.services.llm.errors import LlmHttpError
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.types import (
    ChannelWindow,
    EpisodeEvidence,
    EvidencePack,
    LlmRequest,
    LlmResponse,
    RepeatCount,
    RepeatEvidence,
    WindowStats,
)
from tests.research.ai_review_eval import run
from tests.research.kb_eval.run_ab import AGENT_FILE, REPO_ROOT, read_model

TENANT = "tenant-real-7f3a9"
GREENHOUSE = "greenhouse-real-2c81d"
KEY = "sk-test-not-a-real-key-0000"
GO = "GO-WORDS-yes-run-it-4417"
REASON_MARK = "REASON-MARK"
SPEND_NOTE = (
    "spend_usd covers recorded answers only; a failed call may still be billed by the provider; "
    "the provider's bill is the authority."
)
TORN_WARNING = "warning: the last line of --verdicts has no newline; it is skipped and its call is made again"
FILES = ("verdicts.jsonl", "raw.jsonl", "meta.json")
T0 = datetime(2025, 3, 1, 4, 0, tzinfo=UTC)
ARMS = ("with_repeats", "no_repeats")


# ---------------------------------------------------------------------------- inputs


def _pack(onset: datetime, *, channel: str = "humidity", repeats: bool = True) -> EvidencePack:
    rep = RepeatEvidence(
        ref="ev3", detector_id="stuck_tolerant", channel="humidity",
        window_start=onset - timedelta(days=180), window_end=onset + timedelta(days=180),
        source="site_detector_episodes", includes_shadow=True,
        same_detector=RepeatCount(count=4, earlier_count=2), same_level=RepeatCount(count=2, earlier_count=1),
        level_rule="frozen_level_within_dwell_width", no_level_reason=None, others_without_level=1,
    )
    return EvidencePack(
        episode=EpisodeEvidence(
            ref="ev1", path="upload", detector_ids=["stuck_tolerant"], channels=["humidity"], onset=onset,
            end=onset + timedelta(hours=3), duration_minutes=180.0, ongoing=False,
        ),
        channel_windows=[ChannelWindow(ref="ev2", channel=channel, episode=WindowStats(min=80.0, max=80.1, mean=80.05, count=36))],
        repeats=rep if repeats else None,
    )


def _bare(card: dict[str, Any]) -> EvidencePack:
    """The no_repeats pack built independently of the runner: the card dict without its key ``repeats``."""
    return EvidencePack.model_validate({k: v for k, v in card.items() if k != "repeats"})


def _episode(i: int, onset: datetime, *, split: str = "test", repeat: bool = False, label: str = "false") -> dict[str, Any]:
    return {
        "episode_id": f"humidity|{onset.isoformat()}", "channel": "humidity", "onset": onset.isoformat(),
        "end": (onset + timedelta(hours=3)).isoformat(), "label": label, "split": split, "repeat": repeat,
        "arm_order": ["no_kb", "kb"],
    }


def _write_inputs(tmp: Path, episodes: list[dict[str, Any]], cards: dict[str, Any]) -> tuple[Path, Path]:
    ep_path = tmp / "episodes.json"
    ep_path.write_text(json.dumps({"source": {"tenant_sha256": "0" * 64}, "seed": 1, "episodes": episodes}), encoding="utf-8")
    card_path = tmp / "cards.json"
    card_path.write_text(json.dumps({"meta": {}, "cards": cards}), encoding="utf-8")
    return ep_path, card_path


def _setup(tmp: Path, n_test: int = 3, repeats: tuple[int, ...] = (), dev: int = 0) -> dict[str, Any]:
    """``n_test`` test episodes, given out of onset order, the ``repeats`` indexes with repeat true, ``dev`` dev ones
    (also given out of onset order, all before the test episodes)."""
    episodes = []
    for i in reversed(range(n_test)):
        episodes.append(_episode(i, T0 + timedelta(days=i), repeat=i in repeats))
    for j in range(dev):
        episodes.append(_episode(100 + j, T0 - timedelta(days=10 + j), split="dev"))
    cards = {e["episode_id"]: _pack(datetime.fromisoformat(e["onset"])).model_dump(mode="json") for e in episodes}
    ep_path, card_path = _write_inputs(tmp, episodes, cards)
    return {"episodes": episodes, "cards": cards, "ep": ep_path, "card": card_path, "tmp": tmp}


def _args(s: dict[str, Any], *extra: str) -> list[str]:
    tmp = s["tmp"]
    return [
        "--episodes", str(s["ep"]), "--cards", str(s["card"]), "--verdicts", str(tmp / "verdicts.jsonl"),
        "--meta-out", str(tmp / "meta.json"), "--raw-out", str(tmp / "raw.jsonl"), *extra,
    ]


def _records(tmp: Path) -> list[dict[str, Any]]:
    path = tmp / "verdicts.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _meta(tmp: Path) -> dict[str, Any]:
    return json.loads((tmp / "meta.json").read_text(encoding="utf-8"))


def _ids(s: dict[str, Any], split: str) -> list[str]:
    return [e["episode_id"] for e in sorted((e for e in s["episodes"] if e["split"] == split), key=lambda e: e["onset"])]


# ---------------------------------------------------------------------------- fake provider


def _answer(n: int, *, refs: list[str] | None = None, verdict: str = "likely_false_alarm") -> str:
    return json.dumps({
        "verdict": verdict, "reason": f"{REASON_MARK}-{n} the level repeats.", "confidence": "medium",
        "evidence_refs": refs or ["ev3", "ev1"],
    })


def _resp(text: str, *, input_tokens: int = 1500, output_tokens: int = 60) -> LlmResponse:
    return LlmResponse(
        parsed=None, raw_text=text, provider="fake", model="fake-model",
        input_tokens=input_tokens, output_tokens=output_tokens, latency_ms=1,
    )


def _grounded(n: int, req: LlmRequest, **kw: Any) -> LlmResponse:
    """An answer that cites only refs of the pack sent: ev3 (the repeats item) only when the pack has it."""
    refs = ["ev3", "ev1"] if req.evidence.repeats is not None else ["ev1"]
    return _resp(_answer(n, refs=refs), **kw)


class FakeProvider:
    name = "fake"

    def __init__(self, behave: Callable[[int, LlmRequest], LlmResponse | BaseException] | None = None) -> None:
        self.requests: list[LlmRequest] = []
        self.behave = behave or _grounded

    async def complete(self, req: LlmRequest) -> LlmResponse:
        self.requests.append(req)
        out = self.behave(len(self.requests), req)
        if isinstance(out, BaseException):
            raise out
        return out


async def _no_sleep(_s: float) -> None:
    return None


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "LLM_ENABLED", "LLM_MAX_SERIES_LEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(run.LIVE_ENV, "1")
    monkeypatch.setenv(run.KEY_ENV, KEY)
    monkeypatch.setenv(run.ID_ENV[0], TENANT)
    monkeypatch.setenv(run.ID_ENV[1], GREENHOUSE)


def _go(s: dict[str, Any], provider: FakeProvider, *extra: str) -> int:
    return run.main(_args(s, "--go", GO, *extra), provider=provider, sleep=_no_sleep)


def _onset_of(req: LlmRequest) -> datetime:
    return datetime.fromisoformat(json.loads(req.payload_json)["episode"]["onset"].replace("Z", "+00:00"))


def _by_arm(**values: Any) -> dict[str, Any]:
    return {arm: values[arm] for arm in ARMS}


# ---------------------------------------------------------------------------- tests


def test_arms_constant() -> None:
    assert run.ARMS == ARMS
    assert run.MAX_CALLS == 344 and run.CEILING_USD == 20
    assert run.RECORD_KEYS == (
        "episode_id", "arm", "run", "status", "verdict", "confidence", "unknown_reason", "evidence_refs",
        "input_tokens", "output_tokens",
    )
    assert "arms" in run.IDENTITY_KEYS and {"price_input", "price_output"} <= set(run.IDENTITY_KEYS)


def test_plan_is_two_arms_all_episodes_and_test_repeats(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    """Replaces test_plan_is_test_once_and_repeats_twice (ADR-096 4.2: both arms, dev episodes read once)."""
    s = _setup(tmp_path, n_test=4, repeats=(1, 3), dev=2)
    test, dev = _ids(s, "test"), _ids(s, "dev")
    assert len(test) == 4 and len(dev) == 2
    one_arm = [(i, 1) for i in test] + [(test[1], 2), (test[3], 2)] + [(i, 1) for i in dev]
    expected = [(eid, arm, r) for arm in ARMS for eid, r in one_arm]
    assert len(expected) == 16
    doc = json.loads(s["ep"].read_text(encoding="utf-8"))
    assert [c.key for c in run.plan_calls(doc)] == expected

    provider = FakeProvider()
    assert _go(s, provider) == 0, capsys.readouterr().err
    assert [(r["episode_id"], r["arm"], r["run"]) for r in _records(tmp_path)] == expected
    assert len(provider.requests) == 16
    onset = {e["episode_id"]: datetime.fromisoformat(e["onset"]) for e in s["episodes"]}
    assert [_onset_of(req) for req in provider.requests] == [onset[eid] for eid, _a, _r in expected]
    # The first eight requests carry the repeats item, the last eight do not.
    assert [req.evidence.repeats is not None for req in provider.requests] == [True] * 8 + [False] * 8
    assert all(r["status"] == "reviewed" for r in _records(tmp_path))
    meta = _meta(tmp_path)
    assert meta["calls"] == {
        "planned": 16, "recorded": 16, "failed": 0,
        "planned_by_arm": _by_arm(with_repeats=8, no_repeats=8),
        "recorded_by_arm": _by_arm(with_repeats=8, no_repeats=8),
    }
    assert meta["arms"] == list(ARMS)
    assert meta["estimate"]["by_arm"]["with_repeats"]["test_run_1"] == 4
    assert meta["estimate"]["by_arm"]["with_repeats"]["test_run_2"] == 2
    assert meta["estimate"]["by_arm"]["no_repeats"]["dev_run_1"] == 2


def _expected_tokens(pack: EvidencePack) -> int:
    schema = math.ceil(len(json.dumps(AiReviewVerdict.model_json_schema())) / 4)
    billed = math.ceil((len(AI_REVIEW_SYSTEM_PROMPT) + len(pack.to_json())) / 4) + schema + 600
    return math.ceil(billed * 162 / 100)


def _expected_lines(s: dict[str, Any], *, test_run_2: int, pin: int = 4, pout: int = 20) -> list[str]:
    """The dry-run stdout computed here from the cards, without the runner's helpers."""
    test, dev = _ids(s, "test"), _ids(s, "dev")
    repeat = [e["episode_id"] for e in s["episodes"] if e["repeat"]]
    calls = test + repeat + dev
    n = len(calls)
    tokens = {
        "with_repeats": sum(_expected_tokens(EvidencePack.model_validate(s["cards"][e])) for e in calls),
        "no_repeats": sum(_expected_tokens(_bare(s["cards"][e])) for e in calls),
    }
    assert 0 < tokens["no_repeats"] < tokens["with_repeats"]
    bound = {arm: Fraction(tokens[arm] * pin + n * 1024 * pout, 1_000_000) for arm in ARMS}
    run_bound = bound["with_repeats"] + bound["no_repeats"]
    detail = f"(test run 1: {len(test)}, test run 2: {test_run_2}, dev run 1: {len(dev)})"
    return [
        f"plan: {2 * n} calls; arm with_repeats {n} {detail}; arm no_repeats {n} {detail}",
        *(f"estimate: arm {arm} input {tokens[arm]} tokens at the factor 1.62, output at most {n * 1024} tokens" for arm in ARMS),
        (
            f"cost bound: arm with_repeats USD {float(bound['with_repeats']):.2f}, arm no_repeats USD "
            f"{float(bound['no_repeats']):.2f}, run USD {float(run_bound):.2f} at {pin} / {pout} per million tokens; "
            "ceiling USD 20 per run"
        ),
        "dry run: PASS",
    ]


def test_dry_run_builds_no_provider_and_needs_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in (run.LIVE_ENV, run.KEY_ENV, *run.ID_ENV):
        monkeypatch.delenv(name, raising=False)
    built: list[str] = []

    def no_provider(_settings: Any) -> Any:
        built.append("provider")
        raise AssertionError("a dry run builds no provider")

    class NoGateway:
        def __init__(self, *a: Any, **k: Any) -> None:
            built.append("gateway")
            raise AssertionError("a dry run builds no gateway")

    monkeypatch.setitem(gateway_mod.PROVIDER_REGISTRY, "anthropic", no_provider)
    monkeypatch.setattr(run, "LlmGateway", NoGateway)
    s = _setup(tmp_path, n_test=3, repeats=(0,))
    code = run.main(_args(s, "--dry-run"))
    out = capsys.readouterr()
    assert code == 0, out.err
    assert built == []
    assert out.out.splitlines() == _expected_lines(s, test_run_2=1)
    assert out.out.splitlines()[0].startswith("plan: 8 calls; arm with_repeats 4 (test run 1: 3, test run 2: 1, dev run 1: 0)")
    for name in FILES:
        assert not (tmp_path / name).exists()


def test_dry_run_prints_both_arms(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3, repeats=(0, 2), dev=2)
    assert run.main(_args(s, "--dry-run")) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == _expected_lines(s, test_run_2=2)
    assert lines[0] == (
        "plan: 14 calls; arm with_repeats 7 (test run 1: 3, test run 2: 2, dev run 1: 2); "
        "arm no_repeats 7 (test run 1: 3, test run 2: 2, dev run 1: 2)"
    )
    assert [line.split(" input ")[0] for line in lines if line.startswith("estimate:")] == [
        "estimate: arm with_repeats", "estimate: arm no_repeats",
    ]
    # A segment's dry run prints the same whole-run plan and bounds.
    for arm in ARMS:
        assert run.main(_args(s, "--dry-run", "--arm", arm)) == 0
        assert capsys.readouterr().out.splitlines() == lines
    # An unknown arm is refused by the parser.
    with pytest.raises(SystemExit) as exc:
        run.main(_args(s, "--dry-run", "--arm", "with_repeats_playbook"))
    assert exc.value.code == 2
    assert "--arm" in capsys.readouterr().err


def test_dry_run_refuses_a_plan_above_the_ceiling(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    # At the default price the plan is far below the ceiling: the same plan passes.
    assert run.main(_args(s, "--dry-run")) == 0
    assert "dry run: PASS" in capsys.readouterr().out
    code = run.main(_args(s, "--dry-run", "--price-input", "5000"))
    out = capsys.readouterr()
    assert code == 2
    assert out.err.startswith("refused:") and "ceiling" in out.err
    assert "dry run: PASS" not in out.out


def _arm_bounds(s: dict[str, Any], calls: list[str], pin: Fraction) -> dict[str, Fraction]:
    out = {}
    for arm in ARMS:
        packs = [EvidencePack.model_validate(s["cards"][e]) if arm == "with_repeats" else _bare(s["cards"][e]) for e in calls]
        out[arm] = sum((Fraction(_expected_tokens(p)) * pin + 1024 * 20 for p in packs), Fraction(0)) / 1_000_000
    return out


def test_pre_check_refuses_an_arm_above_the_ceiling(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    # The fake cards are small, so the input price scales the bound of the same cards: an exact fraction puts one
    # arm's bound exactly on the ceiling.
    s = _setup(tmp_path, n_test=2)
    calls = _ids(s, "test")
    tok = {arm: sum(_expected_tokens(EvidencePack.model_validate(s["cards"][e]) if arm == "with_repeats"
                                     else _bare(s["cards"][e])) for e in calls) for arm in ARMS}
    out_usd = len(calls) * 1024 * 20

    # 1. The no_repeats arm's bound is exactly USD 20, the with_repeats arm's is above: refused, nothing called.
    p1 = Fraction(20 * 1_000_000 - out_usd, tok["no_repeats"])
    b1 = _arm_bounds(s, calls, p1)
    assert b1["no_repeats"] == 20 < b1["with_repeats"]
    price1 = f"{p1.numerator}/{p1.denominator}"
    provider = FakeProvider()
    assert run.main(_args(s, "--dry-run", "--price-input", price1)) == 2
    out = capsys.readouterr()
    assert "dry run: PASS" not in out.out
    assert out.err.startswith("refused:") and "arm with_repeats" in out.err and "no_repeats" not in out.err
    for extra in ([], ["--arm", "no_repeats"]):
        assert _go(s, provider, "--price-input", price1, *extra) == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and "arm with_repeats" in err and "ceiling" in err
        assert provider.requests == []
        assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()

    # 2. Each arm's bound is at or below USD 20 but the run's bound is about 40: the run starts.
    p2 = Fraction(20 * 1_000_000 - out_usd, tok["with_repeats"])
    b2 = _arm_bounds(s, calls, p2)
    assert b2["no_repeats"] < b2["with_repeats"] == 20 < b2["with_repeats"] + b2["no_repeats"]
    price2 = f"{p2.numerator}/{p2.denominator}"
    assert run.main(_args(s, "--dry-run", "--price-input", price2)) == 0
    out = capsys.readouterr().out
    assert "dry run: PASS" in out
    run_usd = float(re.search(r"run USD ([0-9.]+)", out).group(1))  # type: ignore[union-attr]
    assert run_usd > 20
    # ADR-097 N2: the number of calls made, computed here by the ceiling rule without the runner's spend or bound
    # helpers. A call is made only when the spend of the records already made (at the fake provider's reported
    # tokens) plus this call's bound (the expected input tokens of the pack sent times price2, plus 1024 output
    # tokens times 20, per million) is at or below USD 20; the first call that would pass it stops the run.
    fake_in, fake_out = 1500, 60  # the fake provider's reported tokens (_resp's defaults, via _grounded)
    reported = _resp("{}")
    assert (reported.input_tokens, reported.output_tokens) == (fake_in, fake_out)
    plan = [(arm, e) for arm in ARMS for e in calls]  # no repeats, no dev: run 1 of the test episodes by onset
    expected, spent = 0, Fraction(0)
    for arm, e in plan:
        pack = EvidencePack.model_validate(s["cards"][e]) if arm == "with_repeats" else _bare(s["cards"][e])
        bound = (Fraction(_expected_tokens(pack)) * p2 + 1024 * 20) / 1_000_000
        if spent + bound > 20:
            break
        expected += 1
        spent += (fake_in * p2 + fake_out * 20) / Fraction(1_000_000)
    assert 0 < expected < len(plan)
    code = _go(s, provider, "--price-input", price2)
    err = capsys.readouterr().err
    assert code == 3, err
    # The run's bound is printed, not refused; the spend is held by the check before every call.
    assert f"run USD {run_usd:.2f}" in err
    assert "stopped: ceiling" in err
    assert len(provider.requests) == expected


@pytest.mark.parametrize("missing", ["switch", "key", "tenant", "greenhouse", "go"])
def test_live_needs_switch_key_ids_and_go(
    missing: str, tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    env = {"switch": run.LIVE_ENV, "key": run.KEY_ENV, "tenant": run.ID_ENV[0], "greenhouse": run.ID_ENV[1]}
    if missing == "switch":
        monkeypatch.setenv(run.LIVE_ENV, "0")
    elif missing != "go":
        monkeypatch.delenv(env[missing])
    provider = FakeProvider()
    extra = ["--go", "   "] if missing == "go" else ["--go", GO]
    code = run.main(_args(s, *extra), provider=provider, sleep=_no_sleep)
    err = capsys.readouterr().err
    assert code == 2
    assert err.startswith("refused:")
    assert provider.requests == []
    assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()
    for secret in (KEY, TENANT, GREENHOUSE, GO):
        assert secret not in err
    # With every piece present the same inputs run: two episodes in two arms.
    if missing == "switch":
        monkeypatch.setenv(run.LIVE_ENV, "1")
    elif missing != "go":
        monkeypatch.setenv(env[missing], {"key": KEY, "tenant": TENANT, "greenhouse": GREENHOUSE}[missing])
    assert _go(s, provider) == 0
    assert len(provider.requests) == 4


def test_request_is_the_products(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=1)
    completes: list[dict[str, Any]] = []
    real_complete = LlmGateway.complete

    async def spy(self: LlmGateway, req: LlmRequest, **kw: Any) -> LlmResponse:
        completes.append(kw)
        return await real_complete(self, req, **kw)

    monkeypatch.setattr(LlmGateway, "complete", spy)
    provider = FakeProvider()
    assert _go(s, provider) == 0, capsys.readouterr().err
    assert completes == [{"tenant_id": TENANT, "greenhouse_id": GREENHOUSE}] * 2
    assert len(provider.requests) == 2
    card = next(iter(s["cards"].values()))
    expected = {"with_repeats": EvidencePack.model_validate(card), "no_repeats": _bare(card)}
    records = _records(tmp_path)
    assert [r["arm"] for r in records] == list(ARMS)
    for req, rec in zip(provider.requests, records, strict=True):
        assert req.task == "ai_review"
        assert req.system is AI_REVIEW_SYSTEM_PROMPT
        assert req.output_schema is AiReviewVerdict
        assert req.max_output_tokens == 1024
        assert req.timeout_s == 120.0
        assert req.evidence == expected[rec["arm"]]
        assert req.payload_json == expected[rec["arm"]].to_json()
        assert ('"repeats"' in req.payload_json) is (rec["arm"] == "with_repeats")
        assert rec["status"] == "reviewed" and rec["verdict"] == "likely_false_alarm" and rec["confidence"] == "medium"
    assert records[0]["evidence_refs"] == ["ev3", "ev1"]
    assert records[1]["evidence_refs"] == ["ev1"]
    meta = _meta(tmp_path)
    assert meta["model"] == read_model(AGENT_FILE)
    assert meta["prompt_version"] == PROMPT_VERSION
    assert meta["max_output_tokens"] == 1024


def test_no_repeats_arm_sends_the_card_without_repeats(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(0,), dev=1)
    provider = FakeProvider()
    assert _go(s, provider) == 0, capsys.readouterr().err
    records = _records(tmp_path)
    # One record per request, in the same order: the record names the arm of each request.
    assert len(records) == len(provider.requests) == 8
    sent: dict[str, dict[tuple[str, int], LlmRequest]] = {arm: {} for arm in ARMS}
    for req, rec in zip(provider.requests, records, strict=True):
        sent[rec["arm"]][(rec["episode_id"], rec["run"])] = req
    assert set(sent["with_repeats"]) == set(sent["no_repeats"]) and len(sent["no_repeats"]) == 4
    for key, bare in sent["no_repeats"].items():
        full = sent["with_repeats"][key]
        assert full.evidence == EvidencePack.model_validate(s["cards"][key[0]])
        assert full.evidence.repeats is not None and "repeats" in json.loads(full.evidence.to_json())
        assert bare.evidence.repeats is None
        assert "repeats" not in json.loads(bare.evidence.to_json())
        assert "repeats" not in json.loads(bare.payload_json)
        assert bare.evidence.model_dump(exclude={"repeats"}) == full.evidence.model_dump(exclude={"repeats"})
        assert bare.evidence.refs() == [r for r in full.evidence.refs() if r != full.evidence.repeats.ref]
        assert bare.evidence == _bare(s["cards"][key[0]])


def test_schema_answer_is_not_retried(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    provider = FakeProvider(lambda n, req: _resp('{"verdict": "maybe"} not the schema', input_tokens=111, output_tokens=22))
    assert _go(s, provider) == 0, capsys.readouterr().err
    # One gateway request per planned call: one per arm.
    assert len(provider.requests) == 2
    eid = s["episodes"][0]["episode_id"]
    assert _records(tmp_path) == [
        {
            "episode_id": eid, "arm": arm, "run": 1, "status": "unknown", "verdict": None,
            "confidence": None, "unknown_reason": "ungrounded_output:schema", "evidence_refs": None,
            "input_tokens": 111, "output_tokens": 22,
        }
        for arm in ARMS
    ]
    raw = [json.loads(x) for x in (tmp_path / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["raw_text"] for r in raw] == ['{"verdict": "maybe"} not the schema'] * 2
    assert [r["arm"] for r in raw] == list(ARMS)


def test_unknown_evidence_ref_is_unknown(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider(lambda n, req: _resp(_answer(n, refs=["ev99"] if n == 1 else ["ev3"])))
    assert _go(s, provider) == 0, capsys.readouterr().err
    first, second, third, fourth = _records(tmp_path)
    assert first["status"] == "unknown"
    assert first["unknown_reason"] == "ungrounded_output:unknown_evidence_ref"
    assert first["verdict"] is None and first["confidence"] is None and first["evidence_refs"] is None
    assert second["status"] == "reviewed" and second["evidence_refs"] == ["ev3"]
    # In arm no_repeats the repeats ref is not in the pack: the product's rule makes the answer unknown.
    for rec in (third, fourth):
        assert rec["arm"] == "no_repeats"
        assert rec["status"] == "unknown" and rec["unknown_reason"] == "ungrounded_output:unknown_evidence_ref"


def test_spend_ceiling_stops_the_run(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    big_in, out_tok = 4_995_000, 100
    provider = FakeProvider(lambda n, req: _resp(_answer(n), input_tokens=big_in, output_tokens=out_tok))
    spent = (big_in * 4 + out_tok * 20) / 1_000_000
    pack = EvidencePack.model_validate(next(iter(s["cards"].values())))
    bound = (run.call_input_tokens(pack) * 4 + 1024 * 20) / 1_000_000
    # The first call fits; after it, the recorded spend plus the next bound passes the ceiling.
    assert bound <= 20 < spent + bound
    assert spent < 20

    code = _go(s, provider)
    err = capsys.readouterr().err
    assert code == 3
    assert "stopped: ceiling" in err
    assert len(provider.requests) == 1
    assert len(_records(tmp_path)) == 1
    meta = _meta(tmp_path)
    assert meta["stop"].startswith("stopped: ceiling")
    assert meta["calls"]["recorded"] == 1
    assert meta["spend_usd"] == pytest.approx(spent)
    assert meta["tokens"] == {"input": big_in, "output": out_tok, "records_without_counts": 0}
    # ADR-095 N3: the caveat is the last stderr line of a run that stopped itself (exit 3).
    assert err.splitlines()[-1] == SPEND_NOTE

    # A second segment counts the first segment's answers: it stops before its first call.
    code = _go(s, provider, "--resume")
    err = capsys.readouterr().err
    assert code == 3 and "stopped: ceiling" in err
    assert err.splitlines()[-1] == SPEND_NOTE
    assert len(provider.requests) == 1
    assert len(_records(tmp_path)) == 1


def test_arm_segment_makes_only_its_calls(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(0,), dev=1)
    provider = FakeProvider()
    assert _go(s, provider, "--arm", "with_repeats") == 0, capsys.readouterr().err
    assert len(provider.requests) == 4
    assert all(req.evidence.repeats is not None for req in provider.requests)
    assert [r["arm"] for r in _records(tmp_path)] == ["with_repeats"] * 4
    meta = _meta(tmp_path)
    assert meta["calls"]["planned"] == 8 and meta["calls"]["recorded"] == 4
    assert meta["calls"]["planned_by_arm"] == _by_arm(with_repeats=4, no_repeats=4)
    assert meta["calls"]["recorded_by_arm"] == _by_arm(with_repeats=4, no_repeats=0)
    assert meta["by_arm"]["no_repeats"] == {"input": 0, "output": 0, "spend_usd": 0.0}
    first_spend = meta["by_arm"]["with_repeats"]["spend_usd"]
    assert first_spend > 0

    # Without --resume the second segment is refused: one verdict file holds the run.
    assert _go(s, provider, "--arm", "no_repeats") == 2
    assert "pass --resume" in capsys.readouterr().err
    assert len(provider.requests) == 4

    assert _go(s, provider, "--arm", "no_repeats", "--resume") == 0, capsys.readouterr().err
    assert len(provider.requests) == 8
    assert all(req.evidence.repeats is None for req in provider.requests[4:])
    records = _records(tmp_path)
    assert [r["arm"] for r in records] == ["with_repeats"] * 4 + ["no_repeats"] * 4
    assert [(r["episode_id"], r["run"]) for r in records[:4]] == [(r["episode_id"], r["run"]) for r in records[4:]]
    meta = _meta(tmp_path)
    assert meta["calls"]["recorded"] == 8
    assert meta["calls"]["recorded_by_arm"] == _by_arm(with_repeats=4, no_repeats=4)
    assert len(meta["segments_started_utc"]) == 2
    assert meta["by_arm"]["with_repeats"]["spend_usd"] == first_spend
    assert meta["by_arm"]["no_repeats"]["spend_usd"] > 0
    assert meta["spend_usd"] == pytest.approx(first_spend + meta["by_arm"]["no_repeats"]["spend_usd"])
    assert meta["tokens"]["input"] == sum(meta["by_arm"][a]["input"] for a in ARMS) == 8 * 1500

    # A third segment of either arm finds nothing to do.
    assert _go(s, provider, "--resume") == 0
    assert len(provider.requests) == 8


def test_ceiling_is_per_run_across_arms(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    big_in, out_tok = 4_995_000, 100
    provider = FakeProvider(lambda n, req: _grounded(n, req, input_tokens=big_in, output_tokens=out_tok))
    spent = Fraction(big_in * 4 + out_tok * 20, 1_000_000)
    card = next(iter(s["cards"].values()))
    bound_nr = Fraction(_expected_tokens(_bare(card)) * 4 + 1024 * 20, 1_000_000)
    # The no_repeats spend alone (none) plus its bound fits; the run's spend plus the bound does not.
    assert 0 + bound_nr <= 20 < spent + bound_nr
    assert spent < 20

    assert _go(s, provider, "--arm", "with_repeats") == 0, capsys.readouterr().err
    assert len(provider.requests) == 1
    assert _meta(tmp_path)["by_arm"]["with_repeats"]["spend_usd"] == pytest.approx(float(spent))

    code = _go(s, provider, "--arm", "no_repeats", "--resume")
    err = capsys.readouterr().err
    assert code == 3, err
    assert "stopped: ceiling" in err
    assert err.splitlines()[-1] == SPEND_NOTE
    # No provider call above the line.
    assert len(provider.requests) == 1
    assert [r["arm"] for r in _records(tmp_path)] == ["with_repeats"]
    meta = _meta(tmp_path)
    assert meta["stop"].startswith("stopped: ceiling")
    assert meta["by_arm"]["no_repeats"]["spend_usd"] == 0.0
    assert meta["spend_usd"] == pytest.approx(float(spent))
    assert meta["calls"]["recorded_by_arm"] == _by_arm(with_repeats=1, no_repeats=0)


def test_records_hold_no_reason_text(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(0,))
    assert _go(s, FakeProvider()) == 0
    err = capsys.readouterr().err
    records = _records(tmp_path)
    assert len(records) == 6
    for rec in records:
        assert tuple(rec) == run.RECORD_KEYS
    raw_text = (tmp_path / "raw.jsonl").read_text(encoding="utf-8")
    assert raw_text.count(REASON_MARK) >= 6, "the reason goes to --raw-out"
    raw = [json.loads(x) for x in raw_text.splitlines()]
    assert all(r["reason"].startswith(REASON_MARK) for r in raw)
    assert REASON_MARK not in (tmp_path / "verdicts.jsonl").read_text(encoding="utf-8")
    meta_text = (tmp_path / "meta.json").read_text(encoding="utf-8")
    assert REASON_MARK not in meta_text
    assert _meta(tmp_path)["go"] == GO
    for secret in (KEY, TENANT, GREENHOUSE, GO, REASON_MARK):
        assert secret not in err
    assert KEY not in meta_text and TENANT not in meta_text and GREENHOUSE not in meta_text


def test_resume_refuses_another_experiment(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    # Segment 1: the second call fails (HTTP 400, not retried, not fatal); exit 1.
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _grounded(n, req))
    assert _go(s, provider) == 1
    assert "run again with --resume" in capsys.readouterr().out
    assert len(_records(tmp_path)) == 5

    # Without --resume a non-empty verdict file is refused.
    calls_before = len(provider.requests)
    assert _go(s, provider) == 2
    assert "refused:" in capsys.readouterr().err
    assert len(provider.requests) == calls_before

    # Another experiment: the card file changed, so cards_sha256 differs.
    cards = dict(s["cards"])
    first = next(iter(cards))
    cards[first] = {**cards[first], "lstm": None}
    s["card"].write_text(json.dumps({"meta": {"other": True}, "cards": cards}), encoding="utf-8")
    files = {n: (tmp_path / n).read_bytes() for n in FILES}
    assert _go(s, provider, "--resume") == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "cards_sha256" in err
    assert len(provider.requests) == calls_before
    assert {n: (tmp_path / n).read_bytes() for n in files} == files

    # The same experiment continues: only the missing call is made.
    s["card"].write_text(json.dumps({"meta": {}, "cards": s["cards"]}), encoding="utf-8")
    assert _go(s, provider, "--resume") == 0, capsys.readouterr().err
    assert len(provider.requests) == calls_before + 1
    meta = _meta(tmp_path)
    assert meta["calls"] == {
        "planned": 6, "recorded": 6, "failed": 1,
        "planned_by_arm": _by_arm(with_repeats=3, no_repeats=3),
        "recorded_by_arm": _by_arm(with_repeats=3, no_repeats=3),
    }
    assert len(meta["segments_started_utc"]) == 2


def test_resume_refuses_a_one_arm_meta(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _grounded(n, req))
    assert _go(s, provider) == 1
    capsys.readouterr()
    calls_before = len(provider.requests)
    meta = _meta(tmp_path)
    assert meta["arms"] == list(ARMS)

    # The meta of the one-arm runner (AG3-1) has no key 'arms'; a meta naming one arm is another experiment too.
    for earlier in ({k: v for k, v in meta.items() if k != "arms"}, {**meta, "arms": ["with_repeats"]}):
        (tmp_path / "meta.json").write_text(json.dumps(earlier), encoding="utf-8")
        files = {n: (tmp_path / n).read_bytes() for n in FILES}
        assert _go(s, provider, "--resume") == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and "differs in arms" in err, err
        assert len(provider.requests) == calls_before
        assert {n: (tmp_path / n).read_bytes() for n in FILES} == files

    # The two-arm meta resumes.
    (tmp_path / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert _go(s, provider, "--resume") == 0, capsys.readouterr().err
    assert len(provider.requests) == calls_before + 1


def test_stops_after_three_failed_calls_in_a_row(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=5)
    provider = FakeProvider(lambda n, req: LlmHttpError(400, "SECRET-EXC-TEXT"))
    assert _go(s, provider) == 3
    err = capsys.readouterr().err
    assert "stopped: 3 calls failed in a row" in err
    assert len(provider.requests) == 3
    assert _records(tmp_path) == []
    assert _meta(tmp_path)["calls"]["failed"] == 3
    assert "SECRET-EXC-TEXT" not in err

    # Two failures, one answer, repeated: never three in a row, so the run reaches its end (exit 1).
    t2 = tmp_path / "b"
    t2.mkdir()
    s2 = _setup(t2, n_test=5)
    p2 = FakeProvider(lambda n, req: _grounded(n, req) if n % 3 == 0 else LlmHttpError(400))
    assert _go(s2, p2) == 1
    assert len(p2.requests) == 10 and len(_records(t2)) == 3


@pytest.mark.parametrize(
    "error, cause",
    [(LlmHttpError(401, "SECRET-EXC-TEXT"), "stopped: HTTP 401"), (RuntimeError("SECRET-EXC-TEXT"), "stopped: unexpected RuntimeError")],
)
def test_fatal_failures_stop_at_once(
    error: BaseException, cause: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=3)
    provider = FakeProvider(lambda n, req: _resp(_answer(n)) if n == 1 else error)
    assert _go(s, provider) == 3
    err = capsys.readouterr().err
    assert cause in err and "SECRET-EXC-TEXT" not in err
    assert len(provider.requests) == 2
    assert len(_records(tmp_path)) == 1
    assert _meta(tmp_path)["stop"].startswith(cause)


def test_egress_guard_runs_before_the_first_call(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    # The LAST card of the plan carries the real tenant id: the first call would pass the gateway's guard.
    last = max(s["episodes"], key=lambda e: e["onset"])
    s["cards"][last["episode_id"]] = _pack(datetime.fromisoformat(last["onset"]), channel=TENANT).model_dump(mode="json")
    s["card"].write_text(json.dumps({"meta": {}, "cards": s["cards"]}), encoding="utf-8")
    provider = FakeProvider()
    for extra in ([], ["--arm", "no_repeats"]):
        code = _go(s, provider, *extra)
        err = capsys.readouterr().err
        assert code == 2
        assert err.startswith("refused:") and "egress guard" in err and "real_id" in err
        assert provider.requests == []
        assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()
        assert TENANT not in err


def test_egress_guard_checks_the_packs_of_both_arms(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2, dev=1)
    seen: list[tuple[str, bool]] = []
    real = run.check_egress_all

    def spy(plan: Any, inputs: Any, **kw: Any) -> None:
        arms = {c.arm for c in plan}
        assert len(arms) == 1
        seen.extend((eid, inputs.packs[eid].repeats is not None) for eid in dict.fromkeys(c.episode_id for c in plan))
        real(plan, inputs, **kw)

    monkeypatch.setattr(run, "check_egress_all", spy)
    provider = FakeProvider()
    assert _go(s, provider, "--arm", "with_repeats") == 0, capsys.readouterr().err
    ids = _ids(s, "test") + _ids(s, "dev")
    # Every pack of both arms, before any call, also in a segment of one arm.
    assert seen == [(e, True) for e in ids] + [(e, False) for e in ids]


@pytest.mark.parametrize("case", ["repeats_null", "repeats_missing", "no_card"])
def test_card_without_repeats_is_refused(
    case: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    eid = s["episodes"][0]["episode_id"]
    if case == "repeats_null":
        s["cards"][eid] = _pack(T0, repeats=False).model_dump(mode="json")
        assert s["cards"][eid]["repeats"] is None
    elif case == "repeats_missing":
        s["cards"][eid] = {k: v for k, v in s["cards"][eid].items() if k != "repeats"}
    else:
        del s["cards"][eid]
    s["card"].write_text(json.dumps({"meta": {}, "cards": s["cards"]}), encoding="utf-8")
    provider = FakeProvider()
    assert run.main(_args(s, "--dry-run")) == 2
    assert eid in capsys.readouterr().err
    assert _go(s, provider) == 2
    assert capsys.readouterr().err.startswith("refused:")
    assert provider.requests == []


def test_too_many_calls_or_dev_repeat_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Replaces test_dev_episode_or_too_many_calls_is_refused: a dev episode is planned now (ADR-096 4.2)."""
    s = _setup(tmp_path, n_test=2, dev=1)
    assert run.main(_args(s, "--dry-run")) == 0
    assert "dev run 1: 1" in capsys.readouterr().out
    doc = json.loads(s["ep"].read_text(encoding="utf-8"))
    dev = next(e for e in doc["episodes"] if e["split"] == "dev")
    dev["repeat"] = True
    s["ep"].write_text(json.dumps(doc), encoding="utf-8")
    assert run.main(_args(s, "--dry-run")) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "dev episode with repeat true" in err

    # A split other than dev or test.
    dev["repeat"], dev["split"] = False, "holdout"
    s["ep"].write_text(json.dumps(doc), encoding="utf-8")
    assert run.main(_args(s, "--dry-run")) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "'holdout'" in err

    (tmp_path / "x").mkdir()
    s2 = _setup(tmp_path / "x", n_test=3, repeats=(0,))
    # The plan has 2 x 4 = 8 calls: at MAX_CALLS it runs, one above it is refused.
    monkeypatch.setattr(run, "MAX_CALLS", 8)
    assert run.main(_args(s2, "--dry-run")) == 0
    capsys.readouterr()
    monkeypatch.setattr(run, "MAX_CALLS", 7)
    assert run.main(_args(s2, "--dry-run")) == 2
    assert "MAX_CALLS" in capsys.readouterr().err


def test_cards_or_raw_out_inside_the_repository_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    inside = REPO_ROOT / "tests" / "research" / "ai_review_eval" / "_refused_raw.jsonl"
    args = _args(s, "--dry-run")
    args[args.index("--raw-out") + 1] = str(inside)
    assert run.main(args) == 2
    assert "--raw-out" in capsys.readouterr().err
    assert not inside.exists()


@pytest.mark.parametrize("case", ["episodes_missing", "episodes_not_json", "cards_not_json", "cards_no_object", "card_invalid"])
def test_unreadable_inputs_are_refused(case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    if case == "episodes_missing":
        s["ep"].unlink()
    elif case == "episodes_not_json":
        s["ep"].write_text("{not json", encoding="utf-8")
    elif case == "cards_not_json":
        s["card"].write_text("{not json", encoding="utf-8")
    elif case == "cards_no_object":
        s["card"].write_text(json.dumps({"cards": []}), encoding="utf-8")
    else:
        eid = s["episodes"][0]["episode_id"]
        s["card"].write_text(json.dumps({"cards": {eid: {**s["cards"][eid], "extra": 1}}}), encoding="utf-8")
    assert run.main(_args(s, "--dry-run")) == 2
    assert capsys.readouterr().err.startswith("refused:")


# ---------------------------------------------------------------------------- ADR-095 (AG3-3)


def _bytes(tmp: Path) -> dict[str, bytes]:
    return {n: (tmp / n).read_bytes() for n in FILES}


def _segment_one_with_a_failed_call(s: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> FakeProvider:
    """Three test episodes in two arms; the second call fails (HTTP 400, not fatal): exit 1, five records."""
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _grounded(n, req))
    assert _go(s, provider) == 1
    out = capsys.readouterr()
    assert "run again with --resume" in out.out
    assert len(_records(s["tmp"])) == 5 and len(provider.requests) == 6
    # ADR-095 N3: exit 1 also ends with the caveat on stderr.
    assert out.err.splitlines()[-1] == SPEND_NOTE
    return provider


def test_spend_note_text() -> None:
    assert run.SPEND_NOTE == SPEND_NOTE


def test_resume_refuses_another_price(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    provider = _segment_one_with_a_failed_call(s, capsys)
    meta = _meta(tmp_path)
    assert (meta["price_input"], meta["price_output"]) == (4.0, 20.0)
    assert {"price_input", "price_output"} <= set(run.IDENTITY_KEYS)
    calls_before = len(provider.requests)
    files = _bytes(tmp_path)

    for flag, key, value in (("--price-input", "price_input", "3"), ("--price-output", "price_output", "30")):
        assert _go(s, provider, "--resume", flag, value) == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and key in err, err
        other = "price_output" if key == "price_input" else "price_input"
        assert other not in err
        assert len(provider.requests) == calls_before
        assert _bytes(tmp_path) == files

    # At the first price the same experiment continues: only the missing call is made.
    assert _go(s, provider, "--resume") == 0
    err = capsys.readouterr().err
    assert err.splitlines()[-1] == SPEND_NOTE
    assert len(provider.requests) == calls_before + 1
    meta = _meta(tmp_path)
    assert meta["calls"] == {
        "planned": 6, "recorded": 6, "failed": 1,
        "planned_by_arm": _by_arm(with_repeats=3, no_repeats=3),
        "recorded_by_arm": _by_arm(with_repeats=3, no_repeats=3),
    }
    assert (meta["price_input"], meta["price_output"]) == (4.0, 20.0)


@pytest.mark.parametrize("flag", ["--price-input", "--price-output"])
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "-inf", "1/0"])
def test_price_must_be_positive_and_finite(
    value: str, flag: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider()
    for extra in (["--dry-run"], ["--go", GO]):
        with pytest.raises(SystemExit) as exc:
            run.main(_args(s, *extra, f"{flag}={value}"), provider=provider, sleep=_no_sleep)
        assert exc.value.code == 2
        err = capsys.readouterr().err
        assert flag in err and ("above 0" in err or "finite number" in err), err
        assert provider.requests == []
        assert not (tmp_path / "meta.json").exists() and _records(tmp_path) == []
    # A positive price on the same inputs runs.
    assert _go(s, provider, f"{flag}=0.5") == 0
    assert len(provider.requests) == 4


def test_null_token_count_is_counted_at_its_bound(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    # The first call of each arm (n 1 and 3) has no counts; the others have measured ones.
    provider = FakeProvider(
        lambda n, req: _grounded(n, req, input_tokens=None, output_tokens=None) if n in (1, 3)  # type: ignore[arg-type]
        else _grounded(n, req, input_tokens=1500, output_tokens=60)
    )
    assert _go(s, provider) == 0, capsys.readouterr().err
    w1, w2, n1, n2 = _records(tmp_path)
    # The verdict file keeps the measured values.
    assert (w1["input_tokens"], w1["output_tokens"]) == (None, None)
    assert (n1["input_tokens"], n1["output_tokens"]) == (None, None)
    assert (w2["input_tokens"], w2["output_tokens"]) == (n2["input_tokens"], n2["output_tokens"]) == (1500, 60)
    assert w1["episode_id"] == n1["episode_id"] and (w1["arm"], n1["arm"]) == ARMS
    card = s["cards"][w1["episode_id"]]
    # A null input count is the estimate of the pack of the record's arm.
    est_w = run.call_input_tokens(EvidencePack.model_validate(card))
    est_n = run.call_input_tokens(_bare(card))
    assert est_w == _expected_tokens(EvidencePack.model_validate(card)) and est_n == _expected_tokens(_bare(card))
    assert 0 < est_n < est_w
    meta = _meta(tmp_path)
    assert meta["tokens"] == {"input": est_w + est_n + 3000, "output": 2 * 1024 + 120, "records_without_counts": 2}
    assert meta["by_arm"]["with_repeats"]["input"] == est_w + 1500
    assert meta["by_arm"]["no_repeats"]["input"] == est_n + 1500
    assert meta["by_arm"]["no_repeats"]["output"] == 1024 + 60
    assert meta["spend_usd"] == pytest.approx(((est_w + est_n + 3000) * 4 + (2 * 1024 + 120) * 20) / 1_000_000)
    assert meta["by_arm"]["no_repeats"]["spend_usd"] == pytest.approx(((est_n + 1500) * 4 + (1024 + 60) * 20) / 1_000_000)


@pytest.mark.parametrize("case", ["torn_half", "whole_without_newline", "not_json_line"])
def test_resume_skips_a_torn_last_line(case: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    provider = _segment_one_with_a_failed_call(s, capsys)
    plan = [c.key for c in run.plan_calls(json.loads(s["ep"].read_text(encoding="utf-8")))]
    done = {(r["episode_id"], r["arm"], r["run"]) for r in _records(tmp_path)}
    missing = next(k for k in plan if k not in done)
    line = json.dumps({**_records(tmp_path)[0], "episode_id": missing[0], "arm": missing[1], "run": missing[2]})
    verdicts, raw = tmp_path / "verdicts.jsonl", tmp_path / "raw.jsonl"
    calls_before = len(provider.requests)

    if case == "not_json_line":
        with open(verdicts, "a", encoding="utf-8") as fh:
            fh.write("not json\n")
        files = _bytes(tmp_path)
        assert _go(s, provider, "--resume") == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and "is not JSON" in err
        assert TORN_WARNING not in err
        assert len(provider.requests) == calls_before
        assert _bytes(tmp_path) == files
        return

    torn = line[: len(line) // 2] if case == "torn_half" else line
    with open(verdicts, "a", encoding="utf-8") as fh:
        fh.write(torn)
    with open(raw, "a", encoding="utf-8") as fh:
        fh.write('{"episode_id": "torn')
    raw_lines_before = len(raw.read_text(encoding="utf-8").splitlines())

    assert _go(s, provider, "--resume") == 0
    err = capsys.readouterr().err
    assert err.splitlines().count(TORN_WARNING) == 1, err
    assert torn not in err and missing[0] not in err.replace(TORN_WARNING, "")
    assert err.splitlines()[-1] == SPEND_NOTE
    # Only the call without a record is made again.
    assert len(provider.requests) == calls_before + 1
    text = verdicts.read_text(encoding="utf-8")
    assert text.endswith("\n")
    records = [json.loads(x) for x in text.splitlines()]
    keys = [(r["episode_id"], r["arm"], r["run"]) for r in records]
    assert sorted(keys) == sorted(plan) and len(keys) == len(set(keys)) == 6
    # The raw file's torn piece stays on its own line; the new raw line starts on the next one and parses.
    raw_lines = raw.read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == raw_lines_before + 1
    assert raw_lines[-2] == '{"episode_id": "torn'
    assert json.loads(raw_lines[-1])["episode_id"] == missing[0]
    assert _meta(tmp_path)["calls"]["recorded"] == 6


# ---------------------------------------------------------------------------- ADR-113 D6 (PC-2): --ceiling-usd


def _decimal(x: Fraction) -> str:
    """An exact decimal text of a fraction whose denominator divides 10**6 (every bound and spend here)."""
    assert (x * 1_000_000).denominator == 1, x
    whole, rest = divmod(x.numerator * (1_000_000 // x.denominator), 1_000_000)
    return f"{whole}.{rest:06d}".rstrip("0").rstrip(".")


def _pack_of(s: dict[str, Any], eid: str, arm: str) -> EvidencePack:
    return EvidencePack.model_validate(s["cards"][eid]) if arm == "with_repeats" else _bare(s["cards"][eid])


def test_ceiling_flag_stops_the_run_at_the_lower_ceiling(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    rep_in, rep_out = 1_000_000, 60  # the fake provider's reported tokens: each record costs about USD 4
    plan = [(arm, e) for arm in ARMS for e in _ids(s, "test")]
    assert len(plan) == 6
    spend_one = Fraction(rep_in * 4 + rep_out * 20, 1_000_000)
    bounds = [Fraction(_expected_tokens(_pack_of(s, e, arm)) * 4 + 1024 * 20, 1_000_000) for arm, e in plan]
    # Exactly k calls fit under the ceiling computed here: call k exactly reaches it, call k + 1 would pass it.
    k = 2
    ceiling = (k - 1) * spend_one + bounds[k - 1]
    assert ceiling < k * spend_one + bounds[k] and ceiling < 20
    text = _decimal(ceiling)
    assert Fraction(text) == ceiling

    provider = FakeProvider(lambda n, req: _grounded(n, req, input_tokens=rep_in, output_tokens=rep_out))
    code = _go(s, provider, "--ceiling-usd", text)
    err = capsys.readouterr().err
    assert code == 3, err
    assert len(provider.requests) == k
    assert len(_records(tmp_path)) == k
    stop_lines = [line for line in err.splitlines() if "stopped: ceiling" in line]
    assert len(stop_lines) == 1 and f"ceiling USD {text} per run" in stop_lines[0], err
    assert f"ceiling USD {text} per run" in _meta(tmp_path)["stop"]
    # The printed line before the calls names the effective ceiling, not the constant.
    assert f"; ceiling USD {text} per run" in err and "ceiling USD 20 " not in err

    # The same inputs without the flag (ceiling USD 20) make more than k calls.
    (tmp_path / "b").mkdir()
    s2 = _setup(tmp_path / "b", n_test=3)
    p2 = FakeProvider(lambda n, req: _grounded(n, req, input_tokens=rep_in, output_tokens=rep_out))
    _go(s2, p2)
    capsys.readouterr()
    assert len(p2.requests) > k


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "abc", "20.000001", "21"])
def test_ceiling_flag_must_be_above_zero_and_at_most_the_constant(
    value: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider()
    for extra in (["--dry-run"], ["--go", GO]):
        with pytest.raises(SystemExit) as exc:
            run.main(_args(s, *extra, f"--ceiling-usd={value}"), provider=provider, sleep=_no_sleep)
        assert exc.value.code == 2
        err = capsys.readouterr().err
        assert "--ceiling-usd" in err and "can only be lowered" in err and "CEILING_USD 20" in err, err
        assert provider.requests == []
        for name in FILES:
            assert not (tmp_path / name).exists()
    # At the constant itself the same inputs run.
    assert _go(s, provider, "--ceiling-usd", "20") == 0, capsys.readouterr().err
    assert len(provider.requests) == 4


def test_pre_check_uses_the_ceiling_flag(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    bound = _arm_bounds(s, _ids(s, "test"), Fraction(4))
    # The flag lies at the no_repeats arm's bound: the with_repeats arm's bound is above it and below USD 20.
    flag = _decimal(bound["no_repeats"])
    assert Fraction(flag) == bound["no_repeats"] < bound["with_repeats"] < 20
    provider = FakeProvider()

    assert run.main(_args(s, "--dry-run", "--ceiling-usd", flag)) == 2
    out = capsys.readouterr()
    assert "dry run: PASS" not in out.out
    assert f"ceiling USD {flag} per run" in out.out
    assert out.err.startswith("refused:") and "arm with_repeats" in out.err and "no_repeats" not in out.err
    assert f"above the ceiling USD {flag}" in out.err
    for extra in ([], ["--arm", "no_repeats"]):
        assert _go(s, provider, "--ceiling-usd", flag, *extra) == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and "arm with_repeats" in err and f"ceiling USD {flag}" in err, err
        assert provider.requests == []
        assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()

    # At the with_repeats arm's bound the dry run passes; without the flag the live run makes every call.
    wr = _decimal(bound["with_repeats"])
    assert run.main(_args(s, "--dry-run", "--ceiling-usd", wr)) == 0
    assert "dry run: PASS" in capsys.readouterr().out
    assert _go(s, provider) == 0, capsys.readouterr().err
    assert len(provider.requests) == 4


def test_ceiling_is_in_the_meta_and_the_identity(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    assert "ceiling_usd" in run.IDENTITY_KEYS
    s = _setup(tmp_path, n_test=3)
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _grounded(n, req))
    assert _go(s, provider, "--ceiling-usd", "12.5") == 1
    capsys.readouterr()
    assert _meta(tmp_path)["ceiling_usd"] == 12.5
    calls_before = len(provider.requests)
    files = _bytes(tmp_path)

    for extra in (["--ceiling-usd", "12"], []):
        assert _go(s, provider, "--resume", *extra) == 2
        err = capsys.readouterr().err
        assert err.startswith("refused:") and "differs in ceiling_usd;" in err, err
        assert len(provider.requests) == calls_before
        assert _bytes(tmp_path) == files

    # The same ceiling continues: only the missing call is made, the meta keeps the flag's value.
    assert _go(s, provider, "--resume", "--ceiling-usd", "12.5") == 0, capsys.readouterr().err
    assert len(provider.requests) == calls_before + 1
    meta = _meta(tmp_path)
    assert meta["ceiling_usd"] == 12.5 and meta["calls"]["recorded"] == 6


def test_default_ceiling_writes_twenty_and_resumes(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    provider = _segment_one_with_a_failed_call(s, capsys)
    meta = _meta(tmp_path)
    assert meta["ceiling_usd"] == 20 and type(meta["ceiling_usd"]) is int
    assert '"ceiling_usd": 20,' in (tmp_path / "meta.json").read_text(encoding="utf-8")
    calls_before = len(provider.requests)
    assert _go(s, provider, "--resume") == 0, capsys.readouterr().err
    assert len(provider.requests) == calls_before + 1
    meta = _meta(tmp_path)
    assert meta["ceiling_usd"] == 20 and meta["calls"]["recorded"] == 6
    # A whole-number flag is written as an int, and equals the default's identity.
    assert _go(s, provider, "--resume", "--ceiling-usd", "20.0") == 0
    assert type(_meta(tmp_path)["ceiling_usd"]) is int
