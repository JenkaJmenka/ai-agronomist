"""The two-arm interleaved runner of the KB retest (ADR-103 sections 4, 7.3, 7.5; task KBR-5).

Every test uses a fake provider that captures the requests: no key, no paid call, no tenant file. Expected
values (plan order, token estimates, bounds) are computed here from the inputs, not by the runner's helpers.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from src.api.services.llm import gateway as gateway_mod
from src.api.services.llm.ai_review import AiReviewVerdict
from src.api.services.llm.errors import LlmHttpError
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
from tests.research.kb_eval.run_ab import AGENT_FILE, read_model
from tests.research.kb_retest import run
from tests.research.kb_retest.prompts import (
    KB2_VERSION,
    KB_VERSION,
    NEUTRAL2_VERSION,
    NEUTRAL_VERSION,
    kb2_prompt,
    kb_prompt,
    neutral2_prompt,
    neutral_prompt,
)

TENANT = "tenant-real-7f3a9"
GREENHOUSE = "greenhouse-real-2c81d"
KEY = "sk-test-not-a-real-key-0000"
GO = "GO-WORDS-yes-run-it-4417"
REASON_MARK = "REASON-MARK"
SPEND_NOTE = (
    "spend_usd covers recorded answers only; a failed call may still be billed by the provider; "
    "the provider's bill is the authority."
)
FILES = ("verdicts.jsonl", "raw.jsonl", "meta.json")
T0 = datetime(2025, 3, 1, 4, 0, tzinfo=UTC)
ARMS = ("neutral", "neutral_kb")
RECORD_KEYS = [
    "episode_id", "arm", "run", "status", "verdict", "confidence", "unknown_reason", "evidence_refs",
    "input_tokens", "output_tokens",
]
NOTES_TEXT = "[N1] Note one title\nNote one body.\nBasis: AGRO-KB1 §1.\n\n[N2] Note two title\nNote two body.\nBasis: AGRO-KB1 §2."


# ---------------------------------------------------------------------------- inputs


def _card(onset: datetime) -> dict[str, Any]:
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
        channel_windows=[ChannelWindow(ref="ev2", channel="humidity", episode=WindowStats(min=80.0, max=80.1, mean=80.05, count=36))],
        repeats=rep,
    ).model_dump(mode="json")


def _episode(onset: datetime, *, split: str = "test", repeat: bool = False, label: str = "false") -> dict[str, Any]:
    return {
        "episode_id": f"humidity|{onset.isoformat()}", "channel": "humidity", "onset": onset.isoformat(),
        "end": (onset + timedelta(hours=3)).isoformat(), "label": label, "split": split, "repeat": repeat,
    }


def _kb_doc(text: str = NOTES_TEXT, *, sha: str | None = None, notes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "meta": {"kb_version": KB_VERSION},
        "notes": notes if notes is not None else [
            {"note_id": "N1", "chunk_id": "alert_playbooks/stuck-tolerant-relative-humidity#one", "version": 1,
             "content_hash": "a" * 64, "title": "Note one title", "review_status": "unreviewed"},
            {"note_id": "N2", "chunk_id": "alert_playbooks/stuck-tolerant-relative-humidity#two", "version": 1,
             "content_hash": "b" * 64, "title": "Note two title", "review_status": "unreviewed"},
        ],
        "text": text,
        "text_sha256": sha if sha is not None else hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def _setup(tmp: Path, n_test: int = 3, repeats: tuple[int, ...] = (), dev: int = 0) -> dict[str, Any]:
    """``n_test`` test episodes and ``dev`` dev episodes, written out of onset order; ``repeats`` test indexes repeat."""
    episodes = [_episode(T0 + timedelta(days=i), repeat=i in repeats) for i in reversed(range(n_test))]
    episodes += [_episode(T0 - timedelta(days=10 + j), split="dev") for j in range(dev)]
    cards = {e["episode_id"]: _card(datetime.fromisoformat(e["onset"])) for e in episodes}
    ep_path, card_path, kb_path = tmp / "episodes.json", tmp / "cards.json", tmp / "kb_text.json"
    ep_path.write_text(json.dumps({"seed": 1, "episodes": episodes}), encoding="utf-8")
    card_path.write_text(json.dumps({"meta": {}, "cards": cards}), encoding="utf-8")
    kb_path.write_text(json.dumps(_kb_doc()), encoding="utf-8")
    return {"episodes": episodes, "cards": cards, "ep": ep_path, "card": card_path, "kb": kb_path, "tmp": tmp}


def _args(s: dict[str, Any], *extra: str) -> list[str]:
    tmp = s["tmp"]
    return [
        "--episodes", str(s["ep"]), "--cards", str(s["card"]), "--kb-text", str(s["kb"]),
        "--verdicts", str(tmp / "verdicts.jsonl"), "--meta-out", str(tmp / "meta.json"),
        "--raw-out", str(tmp / "raw.jsonl"), *extra,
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


def _expected_tokens(system: str, card: dict[str, Any]) -> int:
    pack = EvidencePack.model_validate(card)
    schema = math.ceil(len(json.dumps(AiReviewVerdict.model_json_schema())) / 4)
    billed = math.ceil((len(system) + len(pack.to_json())) / 4) + schema + 600
    return math.ceil(billed * 162 / 100)


def _systems() -> dict[str, str]:
    return {"neutral": neutral_prompt(), "neutral_kb": kb_prompt(NOTES_TEXT)}


# ---------------------------------------------------------------------------- fake provider


def _answer(n: int, verdict: str = "likely_false_alarm") -> str:
    return json.dumps({
        "verdict": verdict, "reason": f"{REASON_MARK}-{n} the level repeats [N1].", "confidence": "medium",
        "evidence_refs": ["ev3", "ev1"],
    })


def _resp(text: str, *, input_tokens: int = 1500, output_tokens: int = 60) -> LlmResponse:
    return LlmResponse(
        parsed=None, raw_text=text, provider="fake", model="fake-model",
        input_tokens=input_tokens, output_tokens=output_tokens, latency_ms=1,
    )


class FakeProvider:
    name = "fake"

    def __init__(self, behave: Callable[[int, LlmRequest], LlmResponse | BaseException] | None = None) -> None:
        self.requests: list[LlmRequest] = []
        self.behave = behave or (lambda n, req: _resp(_answer(n)))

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
    monkeypatch.setenv("KB_RETEST_LIVE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("KB_EVAL_TENANT_ID", TENANT)
    monkeypatch.setenv("KB_EVAL_GREENHOUSE_ID", GREENHOUSE)


def _go(s: dict[str, Any], provider: FakeProvider, *extra: str) -> int:
    return run.main(_args(s, "--go", GO, *extra), provider=provider, sleep=_no_sleep)


def _arm_of(req: LlmRequest) -> str:
    systems = _systems()
    matches = [arm for arm, text in systems.items() if req.system == text]
    assert len(matches) == 1, "a request's system prompt is neither arm's prompt"
    return matches[0]


def _onset_id(req: LlmRequest) -> str:
    onset = json.loads(req.payload_json)["episode"]["onset"].replace("Z", "+00:00")
    return f"humidity|{datetime.fromisoformat(onset).isoformat()}"


# ---------------------------------------------------------------------------- tests


def test_constants() -> None:
    assert run.ARMS == ARMS
    assert (run.MAX_CALLS, run.CEILING_USD, run.MAX_OUTPUT_TOKENS, run.LIVE_ENV) == (344, 20, 1024, "KB_RETEST_LIVE")
    assert (run.TIMEOUT_SECONDS, run.MAX_RETRIES, run.MAX_CONSECUTIVE_FAILED) == (120.0, 2, 3)
    assert (run.DEFAULT_PRICE_INPUT, run.DEFAULT_PRICE_OUTPUT) == (4, 20)


def test_plan_interleaves_and_alternates(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3, repeats=(0, 2), dev=2)
    test, dev = _ids(s, "test"), _ids(s, "dev")
    units = [(e, 1) for e in test] + [(test[0], 2), (test[2], 2)] + [(e, 1) for e in dev]
    assert len(units) == 7
    expected = []
    for i, (eid, r) in enumerate(units):
        order = ["neutral", "neutral_kb"] if i % 2 == 0 else ["neutral_kb", "neutral"]
        expected += [(eid, arm, r) for arm in order]
    # The first four units, written out: test e0, e1, e2 run 1, then e0 run 2; the arm order alternates.
    assert expected[:8] == [
        (test[0], "neutral", 1), (test[0], "neutral_kb", 1),
        (test[1], "neutral_kb", 1), (test[1], "neutral", 1),
        (test[2], "neutral", 1), (test[2], "neutral_kb", 1),
        (test[0], "neutral_kb", 2), (test[0], "neutral", 2),
    ]
    doc = json.loads(s["ep"].read_text(encoding="utf-8"))
    assert [c.key for c in run.plan_calls(doc)] == expected

    provider = FakeProvider()
    assert _go(s, provider) == 0, capsys.readouterr().err
    # The calls are made in plan order: the record order and the request order (arm read from the system prompt,
    # episode from the card sent) are both the plan.
    assert [(r["episode_id"], r["arm"], r["run"]) for r in _records(tmp_path)] == expected
    assert [(_onset_id(q), _arm_of(q)) for q in provider.requests] == [(e, a) for e, a, _r in expected]
    meta = _meta(tmp_path)
    assert meta["calls"] == {
        "planned": 14, "recorded": 14, "failed": 0,
        "planned_by_arm": {"neutral": 7, "neutral_kb": 7}, "recorded_by_arm": {"neutral": 7, "neutral_kb": 7},
    }
    assert meta["arms"] == list(ARMS)
    assert meta["estimate"]["by_arm"]["neutral"]["test_run_2"] == 2
    assert meta["estimate"]["by_arm"]["neutral_kb"]["dev_run_1"] == 2


def test_requests_use_the_arm_prompt_and_the_same_card(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(1,), dev=1)
    provider = FakeProvider()
    assert _go(s, provider) == 0, capsys.readouterr().err
    records = _records(tmp_path)
    assert len(records) == len(provider.requests) == 8
    expected_system = _systems()
    assert expected_system["neutral"] != expected_system["neutral_kb"]
    assert NOTES_TEXT in expected_system["neutral_kb"] and NOTES_TEXT not in expected_system["neutral"]
    sent: dict[str, dict[tuple[str, int], LlmRequest]] = {arm: {} for arm in ARMS}
    for req, rec in zip(provider.requests, records, strict=True):
        assert req.system == expected_system[rec["arm"]], f"arm {rec['arm']} sent another system prompt"
        assert req.task == "ai_review"
        assert req.output_schema is AiReviewVerdict
        assert req.max_output_tokens == 1024 and req.timeout_s == 120.0
        card = s["cards"][rec["episode_id"]]
        assert req.evidence == EvidencePack.model_validate(card)
        assert req.payload_json == EvidencePack.model_validate(card).to_json()
        assert req.evidence.repeats is not None
        sent[rec["arm"]][(rec["episode_id"], rec["run"])] = req
    assert set(sent["neutral"]) == set(sent["neutral_kb"]) and len(sent["neutral"]) == 4
    for key, req in sent["neutral"].items():
        # The same card bytes in both arms.
        assert sent["neutral_kb"][key].payload_json == req.payload_json
    meta = _meta(tmp_path)
    assert meta["model"] == read_model(AGENT_FILE)
    assert meta["prompt_versions"] == {"neutral": NEUTRAL_VERSION, "neutral_kb": KB_VERSION}
    assert meta["kb_text_sha256"] == hashlib.sha256(NOTES_TEXT.encode("utf-8")).hexdigest()
    assert meta["kb_notes"] == [
        "alert_playbooks/stuck-tolerant-relative-humidity#one@1", "alert_playbooks/stuck-tolerant-relative-humidity#two@1",
    ]
    assert meta["max_output_tokens"] == 1024


def _expected_dry_lines(s: dict[str, Any], *, pin: int = 4, pout: int = 20) -> list[str]:
    test, dev = _ids(s, "test"), _ids(s, "dev")
    calls = test + [e["episode_id"] for e in s["episodes"] if e["repeat"]] + dev
    n = len(calls)
    systems = _systems()
    tokens = {arm: sum(_expected_tokens(systems[arm], s["cards"][e]) for e in calls) for arm in ARMS}
    assert 0 < tokens["neutral"] < tokens["neutral_kb"]
    bound = {arm: Fraction(tokens[arm] * pin + n * 1024 * pout, 1_000_000) for arm in ARMS}
    return [
        f"plan: {2 * n} calls; arm neutral {n}; arm neutral_kb {n}",
        *(f"estimate: arm {arm} input {tokens[arm]} tokens at the factor 1.62, output at most {n * 1024} tokens" for arm in ARMS),
        (
            f"cost bound: arm neutral USD {float(bound['neutral']):.2f}, arm neutral_kb USD {float(bound['neutral_kb']):.2f}, "
            f"run USD {float(bound['neutral'] + bound['neutral_kb']):.2f} at {pin} / {pout} per million tokens; "
            "ceiling USD 20 per run"
        ),
        "dry run: PASS",
    ]


def test_dry_run_builds_no_provider_and_needs_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("KB_RETEST_LIVE", "ANTHROPIC_API_KEY", "KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID"):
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
    s = _setup(tmp_path, n_test=3, repeats=(1,), dev=2)
    code = run.main(_args(s, "--dry-run"))
    out = capsys.readouterr()
    assert code == 0, out.err
    assert built == []
    assert out.out.splitlines() == _expected_dry_lines(s)
    assert out.out.splitlines()[0] == "plan: 12 calls; arm neutral 6; arm neutral_kb 6"
    for name in FILES:
        assert not (tmp_path / name).exists()


@pytest.mark.parametrize("missing", ["switch", "key", "tenant", "greenhouse", "go"])
def test_live_needs_switch_key_ids_and_go(
    missing: str, tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    env = {"switch": "KB_RETEST_LIVE", "key": "ANTHROPIC_API_KEY", "tenant": "KB_EVAL_TENANT_ID", "greenhouse": "KB_EVAL_GREENHOUSE_ID"}
    if missing == "switch":
        # The switch of the older runner does not open this one.
        monkeypatch.setenv("KB_RETEST_LIVE", "0")
        monkeypatch.setenv("AI_REVIEW_EVAL_LIVE", "1")
    elif missing != "go":
        monkeypatch.delenv(env[missing])
    provider = FakeProvider()
    extra = ["--go", "   "] if missing == "go" else ["--go", GO]
    code = run.main(_args(s, *extra), provider=provider, sleep=_no_sleep)
    err = capsys.readouterr().err
    assert code == 2
    assert err.startswith("refused:")
    assert (env[missing] in err) if missing != "go" else ("--go" in err)
    assert provider.requests == []
    assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()
    for secret in (KEY, TENANT, GREENHOUSE, GO):
        assert secret not in err
    # With every piece present the same inputs run: two episodes in two arms.
    if missing == "switch":
        monkeypatch.setenv("KB_RETEST_LIVE", "1")
    elif missing != "go":
        monkeypatch.setenv(env[missing], {"key": KEY, "tenant": TENANT, "greenhouse": GREENHOUSE}[missing])
    assert _go(s, provider) == 0
    assert len(provider.requests) == 4


def test_pre_check_refuses_an_arm_above_the_ceiling(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    # The arm neutral_kb carries the notes, so its prompt is longer and its bound higher at the same price.
    s = _setup(tmp_path, n_test=2)
    calls = _ids(s, "test")
    systems = _systems()
    tok = {arm: sum(_expected_tokens(systems[arm], s["cards"][e]) for e in calls) for arm in ARMS}
    out_usd = len(calls) * 1024 * 20

    def bounds(p: Fraction) -> dict[str, Fraction]:
        return {arm: (tok[arm] * p + out_usd) / 1_000_000 for arm in ARMS}

    # 1. Arm neutral's bound exactly USD 20, arm neutral_kb's above: refused before any call, dry run and live.
    p1 = Fraction(20 * 1_000_000 - out_usd, tok["neutral"])
    assert bounds(p1)["neutral"] == 20 < bounds(p1)["neutral_kb"]
    price1 = f"{p1.numerator}/{p1.denominator}"
    provider = FakeProvider()
    assert run.main(_args(s, "--dry-run", "--price-input", price1)) == 2
    out = capsys.readouterr()
    assert "dry run: PASS" not in out.out
    assert out.err.startswith("refused:") and "arm neutral_kb" in out.err and "ceiling" in out.err
    assert "arm neutral " not in out.err
    assert _go(s, provider, "--price-input", price1) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "arm neutral_kb" in err
    assert provider.requests == []
    assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()

    # 2. Arm neutral_kb's bound exactly USD 20 (at the ceiling is allowed), the run's about 40: the run starts.
    p2 = Fraction(20 * 1_000_000 - out_usd, tok["neutral_kb"])
    b2 = bounds(p2)
    assert b2["neutral"] < b2["neutral_kb"] == 20 < b2["neutral"] + b2["neutral_kb"]
    price2 = f"{p2.numerator}/{p2.denominator}"
    assert run.main(_args(s, "--dry-run", "--price-input", price2)) == 0
    assert "dry run: PASS" in capsys.readouterr().out
    code = _go(s, provider, "--price-input", price2)
    capsys.readouterr()
    assert code in (0, 3)
    assert len(provider.requests) >= 1


def test_ceiling_is_per_run_across_arms(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    # One test episode: unit 0 is neutral, then neutral_kb. The neutral answer reports a huge input count.
    s = _setup(tmp_path, n_test=1)
    card = next(iter(s["cards"].values()))
    out_tok = 100
    bound_kb = Fraction(_expected_tokens(_systems()["neutral_kb"], card) * 4 + 1024 * 20, 1_000_000)
    # big_in puts the recorded spend plus the neutral_kb bound exactly on USD 20; one more token passes it.
    exact_in = (20 * 1_000_000 - out_tok * 20 - _expected_tokens(_systems()["neutral_kb"], card) * 4 - 1024 * 20) // 4
    assert Fraction(exact_in * 4 + out_tok * 20, 1_000_000) + bound_kb == 20

    big_in = exact_in + 1
    spent = Fraction(big_in * 4 + out_tok * 20, 1_000_000)
    # The neutral_kb arm alone (no spend) plus its bound fits; the run's spend plus the bound does not.
    assert 0 + bound_kb <= 20 < spent + bound_kb and spent < 20
    provider = FakeProvider(lambda n, req: _resp(_answer(n), input_tokens=big_in, output_tokens=out_tok))
    code = _go(s, provider)
    err = capsys.readouterr().err
    assert code == 3, err
    assert "stopped: ceiling" in err
    assert err.splitlines()[-1] == SPEND_NOTE
    # No provider call above the line: only the neutral call was made.
    assert len(provider.requests) == 1 and _arm_of(provider.requests[0]) == "neutral"
    assert [r["arm"] for r in _records(tmp_path)] == ["neutral"]
    meta = _meta(tmp_path)
    assert meta["stop"].startswith("stopped: ceiling")
    assert meta["spend_usd"] == pytest.approx(float(spent))
    assert meta["by_arm"]["neutral_kb"]["spend_usd"] == 0.0
    assert meta["calls"]["recorded_by_arm"] == {"neutral": 1, "neutral_kb": 0}
    # A resume stops again before any call: the spend has not changed.
    assert _go(s, provider, "--resume") == 3
    assert "stopped: ceiling" in capsys.readouterr().err
    assert len(provider.requests) == 1

    # Exactly on the ceiling is allowed: both calls are made.
    tmp2 = tmp_path / "exact"
    tmp2.mkdir()
    s2 = _setup(tmp2, n_test=1)
    provider2 = FakeProvider(lambda n, req: _resp(_answer(n), input_tokens=exact_in, output_tokens=out_tok))
    assert _go(s2, provider2) == 0, capsys.readouterr().err
    assert [_arm_of(q) for q in provider2.requests] == ["neutral", "neutral_kb"]


def test_schema_answer_is_not_retried(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    provider = FakeProvider(lambda n, req: _resp('{"verdict": "maybe"} not the schema', input_tokens=111, output_tokens=22))
    assert _go(s, provider) == 0, capsys.readouterr().err
    # One gateway request per planned call: one per arm, never asked again.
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


def test_records_hold_no_reason_text(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(0,))
    assert _go(s, FakeProvider()) == 0
    err = capsys.readouterr().err
    records = _records(tmp_path)
    assert len(records) == 6
    for rec in records:
        assert list(rec) == RECORD_KEYS
        assert rec["status"] == "reviewed" and rec["verdict"] == "likely_false_alarm"
    verdict_text = (tmp_path / "verdicts.jsonl").read_text(encoding="utf-8")
    meta_text = (tmp_path / "meta.json").read_text(encoding="utf-8")
    assert REASON_MARK not in verdict_text and REASON_MARK not in meta_text and REASON_MARK not in err
    assert "[N1]" not in verdict_text
    # The reason and the raw answer go to --raw-out only.
    raw = [json.loads(x) for x in (tmp_path / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(raw) == 6 and all(r["reason"].startswith(REASON_MARK) for r in raw)
    # No secret anywhere but the meta's go words.
    for text in (verdict_text, err):
        for secret in (KEY, TENANT, GREENHOUSE, GO):
            assert secret not in text
    assert KEY not in meta_text and TENANT not in meta_text and GREENHOUSE not in meta_text


def test_resume_refuses_another_kb_text(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    # Segment 1: the second call fails (HTTP 400, not retried, not fatal); exit 1.
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _resp(_answer(n)))
    assert _go(s, provider) == 1
    capsys.readouterr()
    assert len(_records(tmp_path)) == 3
    calls_before = len(provider.requests)

    # Another note text (valid hash of its own): another experiment, refused before any file is touched.
    other = NOTES_TEXT.replace("Note two body.", "Note two body, edited.")
    s["kb"].write_text(json.dumps(_kb_doc(other)), encoding="utf-8")
    files = {n: (tmp_path / n).read_bytes() for n in FILES}
    assert _go(s, provider, "--resume") == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "kb_text_sha256" in err
    assert len(provider.requests) == calls_before
    assert {n: (tmp_path / n).read_bytes() for n in FILES} == files

    # The same note text continues: only the missing call is made, with the first text's prompt.
    s["kb"].write_text(json.dumps(_kb_doc()), encoding="utf-8")
    assert _go(s, provider, "--resume") == 0, capsys.readouterr().err
    assert len(provider.requests) == calls_before + 1
    assert provider.requests[-1].system in _systems().values()
    meta = _meta(tmp_path)
    assert meta["calls"]["recorded"] == 4 and meta["calls"]["failed"] == 1
    assert len(meta["segments_started_utc"]) == 2


@pytest.mark.parametrize("case", ["repeats_null", "repeats_missing", "no_card"])
def test_card_without_repeats_is_refused(
    case: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    cards = dict(s["cards"])
    eid = _ids(s, "test")[1]
    if case == "repeats_null":
        cards[eid] = {**cards[eid], "repeats": None}
    elif case == "repeats_missing":
        cards[eid] = {k: v for k, v in cards[eid].items() if k != "repeats"}
    else:
        del cards[eid]
    s["card"].write_text(json.dumps({"meta": {}, "cards": cards}), encoding="utf-8")
    provider = FakeProvider()
    for extra in (["--dry-run"], ["--go", GO]):
        code = run.main(_args(s, *extra), provider=provider, sleep=_no_sleep)
        out = capsys.readouterr()
        assert code == 2
        assert out.err.startswith("refused:") and eid in out.err
        assert ("no card" in out.err) if case == "no_card" else ("'repeats'" in out.err)
        assert "dry run: PASS" not in out.out
    assert provider.requests == []
    for name in FILES:
        assert not (tmp_path / name).exists()


@pytest.mark.parametrize("case", ["wrong_sha", "empty_notes", "no_notes"])
def test_kb_text_with_a_wrong_sha_is_refused(
    case: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=1)
    # The same file with a good hash runs (dry run).
    assert run.main(_args(s, "--dry-run")) == 0
    capsys.readouterr()
    if case == "wrong_sha":
        doc = _kb_doc(sha=hashlib.sha256(b"another text").hexdigest())
    elif case == "empty_notes":
        doc = _kb_doc(notes=[])
    else:
        doc = {k: v for k, v in _kb_doc().items() if k != "notes"}
    s["kb"].write_text(json.dumps(doc), encoding="utf-8")
    provider = FakeProvider()
    for extra in (["--dry-run"], ["--go", GO]):
        code = run.main(_args(s, *extra), provider=provider, sleep=_no_sleep)
        out = capsys.readouterr()
        assert code == 2
        assert out.err.startswith("refused:") and "--kb-text" in out.err
        assert ("text_sha256" in out.err) if case == "wrong_sha" else ("no notes" in out.err)
        assert "dry run: PASS" not in out.out
    assert provider.requests == []
    for name in FILES:
        assert not (tmp_path / name).exists()


def test_too_many_calls_or_bad_split_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    s = _setup(tmp_path, n_test=3)
    monkeypatch.setattr(run, "MAX_CALLS", 5)
    assert run.main(_args(s, "--dry-run")) == 2
    assert "above MAX_CALLS 5" in capsys.readouterr().err
    monkeypatch.setattr(run, "MAX_CALLS", 6)
    assert run.main(_args(s, "--dry-run")) == 0
    capsys.readouterr()
    for bad in ({"split": "holdout"}, {"split": "dev", "repeat": True}):
        eps = [dict(e) for e in s["episodes"]]
        eps[0].update(bad)
        s["ep"].write_text(json.dumps({"episodes": eps}), encoding="utf-8")
        assert run.main(_args(s, "--dry-run")) == 2
        assert capsys.readouterr().err.startswith("refused:")


def test_cards_or_raw_out_inside_the_repository_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    inside = Path(run.__file__).resolve().parent / "not-written-cards.json"
    args = _args(s, "--dry-run")
    args[args.index("--cards") + 1] = str(inside)
    assert run.main(args) == 2
    assert "--cards" in capsys.readouterr().err
    assert not inside.exists()


# ---------------------------------------------------------------------------- runner rules reused from ai_review_eval


TORN_WARNING = "warning: the last line of --verdicts has no newline; it is skipped and its call is made again"


def test_stops_after_three_failed_calls_in_a_row(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    provider = FakeProvider(lambda n, req: LlmHttpError(400, "SECRET-EXC-TEXT"))
    assert _go(s, provider) == 3
    err = capsys.readouterr().err
    assert "stopped: 3 calls failed in a row" in err and "SECRET-EXC-TEXT" not in err
    assert err.splitlines()[-1] == SPEND_NOTE
    assert len(provider.requests) == 3 and _records(tmp_path) == []
    assert _meta(tmp_path)["calls"]["failed"] == 3

    # One failure, then answers: never three in a row, so the run reaches its end with exit 1.
    t2 = tmp_path / "b"
    t2.mkdir()
    s2 = _setup(t2, n_test=2)
    p2 = FakeProvider(lambda n, req: LlmHttpError(400) if n == 1 else _resp(_answer(n)))
    assert _go(s2, p2) == 1
    assert "run again with --resume" in capsys.readouterr().out
    assert len(p2.requests) == 4 and len(_records(t2)) == 3


@pytest.mark.parametrize(
    ("error", "cause"),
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
    assert len(provider.requests) == 2 and len(_records(tmp_path)) == 1
    assert _meta(tmp_path)["stop"].startswith(cause)


def test_egress_guard_runs_before_the_first_call(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    # The LAST card of the plan carries the real tenant id as its channel.
    last = max(s["episodes"], key=lambda e: e["onset"])
    card = s["cards"][last["episode_id"]]
    card["channel_windows"][0]["channel"] = TENANT
    s["card"].write_text(json.dumps({"meta": {}, "cards": s["cards"]}), encoding="utf-8")
    provider = FakeProvider()
    code = _go(s, provider)
    err = capsys.readouterr().err
    assert code == 2
    assert err.startswith("refused:") and "egress guard" in err
    assert provider.requests == []
    assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()
    assert TENANT not in err


def test_non_empty_verdicts_need_resume_and_a_meta(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    provider = FakeProvider()
    assert _go(s, provider) == 0
    capsys.readouterr()
    assert _go(s, provider) == 2
    assert "pass --resume" in capsys.readouterr().err
    # A resume whose meta is gone, or is not JSON, is refused: the records' experiment is unknown.
    meta_bytes = (tmp_path / "meta.json").read_bytes()
    (tmp_path / "meta.json").unlink()
    assert _go(s, provider, "--resume") == 2
    assert "does not exist" in capsys.readouterr().err
    (tmp_path / "meta.json").write_text("{not json", encoding="utf-8")
    assert _go(s, provider, "--resume") == 2
    assert "not a JSON object" in capsys.readouterr().err
    (tmp_path / "meta.json").write_bytes(meta_bytes)
    # A complete run resumes to nothing more.
    assert _go(s, provider, "--resume") == 0
    assert len(provider.requests) == 2


@pytest.mark.parametrize("case", ["torn_half", "whole_without_newline"])
def test_resume_skips_a_torn_last_line(case: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _resp(_answer(n)))
    assert _go(s, provider) == 1
    capsys.readouterr()
    plan = [c.key for c in run.plan_calls(json.loads(s["ep"].read_text(encoding="utf-8")))]
    done = {(r["episode_id"], r["arm"], r["run"]) for r in _records(tmp_path)}
    missing = next(k for k in plan if k not in done)
    line = json.dumps({**_records(tmp_path)[0], "episode_id": missing[0], "arm": missing[1], "run": missing[2]})
    torn = line[: len(line) // 2] if case == "torn_half" else line
    with open(tmp_path / "verdicts.jsonl", "a", encoding="utf-8") as fh:
        fh.write(torn)
    with open(tmp_path / "raw.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"episode_id": "torn')
    calls_before = len(provider.requests)
    assert _go(s, provider, "--resume") == 0
    err = capsys.readouterr().err
    assert err.splitlines().count(TORN_WARNING) == 1 and err.splitlines()[-1] == SPEND_NOTE
    assert len(provider.requests) == calls_before + 1
    text = (tmp_path / "verdicts.jsonl").read_text(encoding="utf-8")
    keys = [(r["episode_id"], r["arm"], r["run"]) for r in map(json.loads, text.splitlines())]
    assert text.endswith("\n") and sorted(keys) == sorted(plan) and len(set(keys)) == 4
    raw_lines = (tmp_path / "raw.jsonl").read_text(encoding="utf-8").splitlines()
    assert raw_lines[-2] == '{"episode_id": "torn' and json.loads(raw_lines[-1])["episode_id"] == missing[0]


@pytest.mark.parametrize(
    "case",
    ["episodes_missing", "episodes_not_json", "cards_not_json", "cards_no_object", "card_invalid",
     "kb_missing", "kb_not_json", "kb_no_text", "kb_bad_note", "kb_blank_text"],
)
def test_unreadable_inputs_are_refused(case: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    eid = s["episodes"][0]["episode_id"]
    if case == "episodes_missing":
        s["ep"].unlink()
    elif case == "episodes_not_json":
        s["ep"].write_text("{not json", encoding="utf-8")
    elif case == "cards_not_json":
        s["card"].write_text("{not json", encoding="utf-8")
    elif case == "cards_no_object":
        s["card"].write_text(json.dumps({"cards": []}), encoding="utf-8")
    elif case == "card_invalid":
        s["card"].write_text(json.dumps({"cards": {eid: {**s["cards"][eid], "extra": 1}}}), encoding="utf-8")
    elif case == "kb_missing":
        s["kb"].unlink()
    elif case == "kb_not_json":
        s["kb"].write_text("{not json", encoding="utf-8")
    elif case == "kb_no_text":
        s["kb"].write_text(json.dumps({k: v for k, v in _kb_doc().items() if k != "text"}), encoding="utf-8")
    elif case == "kb_bad_note":
        s["kb"].write_text(json.dumps(_kb_doc(notes=[{"chunk_id": "x"}])), encoding="utf-8")
    else:
        s["kb"].write_text(json.dumps(_kb_doc("   ")), encoding="utf-8")
    assert run.main(_args(s, "--dry-run")) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:")
    assert ("--kb-text" in err) if case.startswith("kb_") else ("--kb-text" not in err)


# ---------------------------------------------------------------------------- round 2 (ADR-110 section 7, KB2-3)


def _systems2() -> dict[str, str]:
    return {"neutral": neutral2_prompt(), "neutral_kb": kb2_prompt(NOTES_TEXT)}


def _round_of(req: LlmRequest) -> tuple[int, str]:
    """(round, arm) of a request, read from its system prompt; exactly one of the four prompts matches."""
    matches = [
        (rnd, arm)
        for rnd, systems in ((1, _systems()), (2, _systems2()))
        for arm, text in systems.items()
        if req.system == text
    ]
    assert len(matches) == 1, "a request's system prompt is none of the four prompts"
    return matches[0]


def test_run_round2_uses_round2_prompts(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(0,), dev=1)
    provider = FakeProvider()
    assert _go(s, provider, "--round", "2") == 0, capsys.readouterr().err
    records = _records(tmp_path)
    assert len(records) == len(provider.requests) == 8
    expected = _systems2()
    # The four prompts are distinct, so a request names its round and arm by its system prompt alone.
    assert len({*expected.values(), *_systems().values()}) == 4
    assert NOTES_TEXT in expected["neutral_kb"] and NOTES_TEXT not in expected["neutral"]
    for req, rec in zip(provider.requests, records, strict=True):
        assert req.system == expected[rec["arm"]], f"round 2 arm {rec['arm']} sent another system prompt"
        assert _round_of(req) == (2, rec["arm"])
    assert {rec["arm"] for rec in records} == set(ARMS)
    meta = _meta(tmp_path)
    assert meta["round"] == 2
    assert meta["prompt_versions"] == {"neutral": NEUTRAL2_VERSION, "neutral_kb": KB2_VERSION}
    assert run.PROMPT_VERSIONS_2 == {"neutral": "kb-retest-2026-12-24.neutral.2", "neutral_kb": "kb-retest-2026-12-24.kb.2"}
    # The round-1 versions are kept as they were.
    assert run.PROMPT_VERSIONS == {"neutral": NEUTRAL_VERSION, "neutral_kb": KB_VERSION}


def test_run_default_is_round1(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    sent: dict[str, list[tuple[str, str]]] = {}
    metas: dict[str, dict[str, Any]] = {}
    for name, extra in (("default", ()), ("explicit", ("--round", "1"))):
        tmp = tmp_path / name
        tmp.mkdir()
        s = _setup(tmp, n_test=2, repeats=(1,))
        provider = FakeProvider()
        assert _go(s, provider, *extra) == 0, capsys.readouterr().err
        records = _records(tmp)
        assert len(records) == len(provider.requests) == 6
        for req, rec in zip(provider.requests, records, strict=True):
            assert req.system == _systems()[rec["arm"]]
            assert _round_of(req) == (1, rec["arm"])
        sent[name] = [(req.system, req.payload_json) for req in provider.requests]
        metas[name] = _meta(tmp)
    assert sent["default"] == sent["explicit"]
    for meta in metas.values():
        assert meta["round"] == 1
        assert meta["prompt_versions"] == {"neutral": NEUTRAL_VERSION, "neutral_kb": KB_VERSION}
    # The parser's default is round 1, and only 1 and 2 are accepted.
    assert run._parser().parse_args(_args(_setup(tmp_path, n_test=1))).round == 1
    with pytest.raises(SystemExit) as exc:
        run._parser().parse_args(_args(_setup(tmp_path, n_test=1), "--round", "3"))
    assert exc.value.code == 2


@pytest.mark.parametrize(("first", "second"), [("1", "2"), ("2", "1")])
def test_resume_refuses_another_round(
    first: str, second: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2)
    # Segment 1 in round ``first``: the second call fails (HTTP 400, not retried, not fatal); exit 1.
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _resp(_answer(n)))
    assert _go(s, provider, "--round", first) == 1
    capsys.readouterr()
    assert len(_records(tmp_path)) == 3
    calls_before = len(provider.requests)
    files = {n: (tmp_path / n).read_bytes() for n in FILES}

    # The other round: another experiment, refused before any call and before any file is touched.
    assert _go(s, provider, "--resume", "--round", second) == 2
    err = capsys.readouterr().err
    assert err.startswith("refused:") and "prompt_versions" in err
    assert len(provider.requests) == calls_before
    assert {n: (tmp_path / n).read_bytes() for n in FILES} == files

    # The same round continues: only the missing call is made, with that round's prompt.
    assert _go(s, provider, "--resume", "--round", first) == 0, capsys.readouterr().err
    assert len(provider.requests) == calls_before + 1
    assert _round_of(provider.requests[-1])[0] == int(first)
    meta = _meta(tmp_path)
    assert meta["round"] == int(first) and meta["calls"]["recorded"] == 4


def test_round2_keeps_plan_cap_and_ceiling(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    # The full plan shape of ADR-103 D7: 78 test episodes (17 with repeat) and 77 dev episodes, 344 calls.
    s = _setup(tmp_path, n_test=78, repeats=tuple(range(17)), dev=77)
    doc = json.loads(s["ep"].read_text(encoding="utf-8"))
    test, dev = _ids(s, "test"), _ids(s, "dev")
    units = [(e, 1) for e in test] + [(e, 2) for e in test[:17]] + [(e, 1) for e in dev]
    expected_plan = []
    for i, (eid, r) in enumerate(units):
        order = ["neutral", "neutral_kb"] if i % 2 == 0 else ["neutral_kb", "neutral"]
        expected_plan += [(eid, arm, r) for arm in order]
    assert len(expected_plan) == 344 == run.MAX_CALLS

    # The dry run of round 2: 344 calls, the round-2 estimate (computed here from the round-2 prompts) and bound.
    calls = [eid for eid, _r in units]
    tokens = {arm: sum(_expected_tokens(_systems2()[arm], s["cards"][e]) for e in calls) for arm in ARMS}
    bound = {arm: Fraction(tokens[arm] * 4 + 172 * 1024 * 20, 1_000_000) for arm in ARMS}
    assert run.main(_args(s, "--dry-run", "--round", "2")) == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "plan: 344 calls; arm neutral 172; arm neutral_kb 172",
        *(f"estimate: arm {arm} input {tokens[arm]} tokens at the factor 1.62, output at most {172 * 1024} tokens" for arm in ARMS),
        (
            f"cost bound: arm neutral USD {float(bound['neutral']):.2f}, arm neutral_kb USD {float(bound['neutral_kb']):.2f}, "
            f"run USD {float(bound['neutral'] + bound['neutral_kb']):.2f} at 4 / 20 per million tokens; ceiling USD 20 per run"
        ),
        "dry run: PASS",
    ]

    # The live run of round 2: every planned call in plan order, each with the product cap 1024.
    provider = FakeProvider(lambda n, req: _resp(_answer(n), input_tokens=100, output_tokens=10))
    assert _go(s, provider, "--round", "2") == 0, capsys.readouterr().err
    assert [c.key for c in run.plan_calls(doc)] == expected_plan
    assert [(r["episode_id"], r["arm"], r["run"]) for r in _records(tmp_path)] == expected_plan
    assert len(provider.requests) == 344
    assert all(req.max_output_tokens == 1024 for req in provider.requests)
    assert all(_round_of(req)[0] == 2 for req in provider.requests)
    meta = _meta(tmp_path)
    assert meta["calls"]["planned"] == 344 and meta["calls"]["recorded"] == 344
    assert meta["max_output_tokens"] == 1024 and meta["ceiling_usd"] == 20 and meta["round"] == 2

    # The ceiling stop as in round 1: the recorded spend (both arms) plus the next call's bound passes USD 20.
    tmp2 = tmp_path / "ceiling"
    tmp2.mkdir()
    s2 = _setup(tmp2, n_test=1)
    card = next(iter(s2["cards"].values()))
    out_tok = 100
    kb_tokens = _expected_tokens(_systems2()["neutral_kb"], card)
    exact_in = (20 * 1_000_000 - out_tok * 20 - kb_tokens * 4 - 1024 * 20) // 4
    assert Fraction(exact_in * 4 + out_tok * 20, 1_000_000) + Fraction(kb_tokens * 4 + 1024 * 20, 1_000_000) == 20
    p2 = FakeProvider(lambda n, req: _resp(_answer(n), input_tokens=exact_in + 1, output_tokens=out_tok))
    code = _go(s2, p2, "--round", "2")
    err = capsys.readouterr().err
    assert code == 3, err
    assert "stopped: ceiling" in err and err.splitlines()[-1] == SPEND_NOTE
    assert len(p2.requests) == 1 and _round_of(p2.requests[0]) == (2, "neutral")
    assert _meta(tmp2)["stop"].startswith("stopped: ceiling")
    # Exactly on the ceiling both calls are made.
    tmp3 = tmp_path / "exact"
    tmp3.mkdir()
    s3 = _setup(tmp3, n_test=1)
    p3 = FakeProvider(lambda n, req: _resp(_answer(n), input_tokens=exact_in, output_tokens=out_tok))
    assert _go(s3, p3, "--round", "2") == 0, capsys.readouterr().err
    assert [_round_of(q) for q in p3.requests] == [(2, "neutral"), (2, "neutral_kb")]
