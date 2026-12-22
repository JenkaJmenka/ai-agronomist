"""Tests of the AI review runner (ADR-094 sections 4.1 to 4.3) with a fake provider. No key, no paid call."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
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
    """``n_test`` test episodes, given out of onset order, the ``repeats`` indexes with repeat true, ``dev`` dev ones."""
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
    monkeypatch.setenv(run.LIVE_ENV, "1")
    monkeypatch.setenv(run.KEY_ENV, KEY)
    monkeypatch.setenv(run.ID_ENV[0], TENANT)
    monkeypatch.setenv(run.ID_ENV[1], GREENHOUSE)


def _go(s: dict[str, Any], provider: FakeProvider, *extra: str) -> int:
    return run.main(_args(s, "--go", GO, *extra), provider=provider, sleep=_no_sleep)


# ---------------------------------------------------------------------------- tests


def test_plan_is_test_once_and_repeats_twice(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=4, repeats=(1, 3), dev=1)
    by_onset = sorted((e for e in s["episodes"] if e["split"] == "test"), key=lambda e: e["onset"])
    ids = [e["episode_id"] for e in by_onset]
    expected = [(i, 1) for i in ids] + [(ids[1], 2), (ids[3], 2)]
    doc = json.loads(s["ep"].read_text(encoding="utf-8"))
    assert [c.key for c in run.plan_calls(doc)] == expected

    provider = FakeProvider()
    assert _go(s, provider) == 0, capsys.readouterr().err
    assert [(r["episode_id"], r["run"]) for r in _records(tmp_path)] == expected
    onsets = [json.loads(req.payload_json)["episode"]["onset"] for req in provider.requests]
    assert len(provider.requests) == 6
    assert [datetime.fromisoformat(o.replace("Z", "+00:00")) for o in onsets] == [
        datetime.fromisoformat(by_onset[i]["onset"]) for i in (0, 1, 2, 3, 1, 3)
    ]
    dev_id = next(e["episode_id"] for e in s["episodes"] if e["split"] == "dev")
    assert dev_id not in {r["episode_id"] for r in _records(tmp_path)}
    meta = _meta(tmp_path)
    assert meta["calls"] == {"planned": 6, "recorded": 6, "failed": 0}


def _expected_tokens(pack: EvidencePack) -> int:
    schema = math.ceil(len(json.dumps(AiReviewVerdict.model_json_schema())) / 4)
    billed = math.ceil((len(AI_REVIEW_SYSTEM_PROMPT) + len(pack.to_json())) / 4) + schema + 600
    return math.ceil(billed * 162 / 100)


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
    packs = {eid: EvidencePack.model_validate(c) for eid, c in s["cards"].items()}
    first = next(e["episode_id"] for e in s["episodes"] if e["repeat"])
    tokens = sum(_expected_tokens(p) for p in packs.values()) + _expected_tokens(packs[first])
    assert tokens > 0
    bound = (tokens * 4 + 4 * 1024 * 20) / 1_000_000
    assert out.out.splitlines() == [
        "plan: 4 calls (run 1: 3, run 2: 1)",
        f"estimate: input {tokens} tokens at the factor 1.62, output at most {4 * 1024} tokens",
        f"cost bound: USD {bound:.2f} at 4 / 20 per million tokens; ceiling USD 20",
        "dry run: PASS",
    ]
    for name in ("verdicts.jsonl", "raw.jsonl", "meta.json"):
        assert not (tmp_path / name).exists()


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
    # With every piece present the same inputs run.
    if missing == "switch":
        monkeypatch.setenv(run.LIVE_ENV, "1")
    elif missing != "go":
        monkeypatch.setenv(env[missing], {"key": KEY, "tenant": TENANT, "greenhouse": GREENHOUSE}[missing])
    assert _go(s, provider) == 0
    assert len(provider.requests) == 2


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
    assert completes == [{"tenant_id": TENANT, "greenhouse_id": GREENHOUSE}]
    assert len(provider.requests) == 1
    req = provider.requests[0]
    assert req.task == "ai_review"
    assert req.system is AI_REVIEW_SYSTEM_PROMPT
    assert req.output_schema is AiReviewVerdict
    assert req.max_output_tokens == 1024
    assert req.timeout_s == 120.0
    card = next(iter(s["cards"].values()))
    assert req.evidence == EvidencePack.model_validate(card)
    assert req.payload_json == EvidencePack.model_validate(card).to_json()
    assert '"repeats"' in req.payload_json
    meta = _meta(tmp_path)
    assert meta["model"] == read_model(AGENT_FILE)
    assert meta["prompt_version"] == PROMPT_VERSION
    assert meta["max_output_tokens"] == 1024
    [rec] = _records(tmp_path)
    assert rec["status"] == "reviewed" and rec["verdict"] == "likely_false_alarm"
    assert rec["evidence_refs"] == ["ev3", "ev1"] and rec["confidence"] == "medium"


def test_schema_answer_is_not_retried(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=1)
    provider = FakeProvider(lambda n, req: _resp('{"verdict": "maybe"} not the schema', input_tokens=111, output_tokens=22))
    assert _go(s, provider) == 0, capsys.readouterr().err
    assert len(provider.requests) == 1
    [rec] = _records(tmp_path)
    assert rec == {
        "episode_id": s["episodes"][0]["episode_id"], "run": 1, "status": "unknown", "verdict": None,
        "confidence": None, "unknown_reason": "ungrounded_output:schema", "evidence_refs": None,
        "input_tokens": 111, "output_tokens": 22,
    }
    raw = [json.loads(x) for x in (tmp_path / "raw.jsonl").read_text(encoding="utf-8").splitlines()]
    assert raw[0]["raw_text"] == '{"verdict": "maybe"} not the schema'


def test_unknown_evidence_ref_is_unknown(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider(lambda n, req: _resp(_answer(n, refs=["ev99"] if n == 1 else ["ev3"])))
    assert _go(s, provider) == 0, capsys.readouterr().err
    first, second = _records(tmp_path)
    assert first["status"] == "unknown"
    assert first["unknown_reason"] == "ungrounded_output:unknown_evidence_ref"
    assert first["verdict"] is None and first["confidence"] is None and first["evidence_refs"] is None
    assert second["status"] == "reviewed" and second["evidence_refs"] == ["ev3"]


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


def test_records_hold_no_reason_text(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2, repeats=(0,))
    assert _go(s, FakeProvider()) == 0
    err = capsys.readouterr().err
    records = _records(tmp_path)
    assert len(records) == 3
    for rec in records:
        assert tuple(rec) == run.RECORD_KEYS
    raw_text = (tmp_path / "raw.jsonl").read_text(encoding="utf-8")
    assert raw_text.count(REASON_MARK) >= 3, "the reason goes to --raw-out"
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
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _resp(_answer(n)))
    assert _go(s, provider) == 1
    assert "run again with --resume" in capsys.readouterr().out
    assert len(_records(tmp_path)) == 2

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
    files = {n: (tmp_path / n).read_bytes() for n in ("verdicts.jsonl", "raw.jsonl", "meta.json")}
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
    assert meta["calls"] == {"planned": 3, "recorded": 3, "failed": 1}
    assert len(meta["segments_started_utc"]) == 2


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

    # Two failures, one answer, two failures: never three in a row, so the run reaches its end (exit 1).
    t2 = tmp_path / "b"
    t2.mkdir()
    s2 = _setup(t2, n_test=5)
    p2 = FakeProvider(lambda n, req: _resp(_answer(n)) if n == 3 else LlmHttpError(400))
    assert _go(s2, p2) == 1
    assert len(p2.requests) == 5 and len(_records(t2)) == 1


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
    code = _go(s, provider)
    err = capsys.readouterr().err
    assert code == 2
    assert err.startswith("refused:") and "egress guard" in err and "real_id" in err
    assert provider.requests == []
    assert _records(tmp_path) == [] and not (tmp_path / "meta.json").exists()
    assert TENANT not in err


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


def test_dev_episode_or_too_many_calls_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, n_test=2, dev=1)
    assert run.main(_args(s, "--dry-run")) == 0
    capsys.readouterr()
    doc = json.loads(s["ep"].read_text(encoding="utf-8"))
    dev = next(e for e in doc["episodes"] if e["split"] == "dev")
    dev["repeat"] = True
    s["ep"].write_text(json.dumps(doc), encoding="utf-8")
    assert run.main(_args(s, "--dry-run")) == 2
    assert "dev episode" in capsys.readouterr().err

    (tmp_path / "x").mkdir()
    s2 = _setup(tmp_path / "x", n_test=3, repeats=(0,))
    monkeypatch.setattr(run, "MAX_CALLS", 3)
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
    """Three test episodes; the second call fails (HTTP 400, not fatal): exit 1, two records."""
    provider = FakeProvider(lambda n, req: LlmHttpError(400) if n == 2 else _resp(_answer(n)))
    assert _go(s, provider) == 1
    out = capsys.readouterr()
    assert "run again with --resume" in out.out
    assert len(_records(s["tmp"])) == 2 and len(provider.requests) == 3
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
    assert meta["calls"] == {"planned": 3, "recorded": 3, "failed": 1}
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
    assert len(provider.requests) == 2


def test_null_token_count_is_counted_at_its_bound(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=2)
    provider = FakeProvider(
        lambda n, req: _resp(_answer(n), input_tokens=None, output_tokens=None) if n == 1  # type: ignore[arg-type]
        else _resp(_answer(n), input_tokens=1500, output_tokens=60)
    )
    assert _go(s, provider) == 0, capsys.readouterr().err
    first, second = _records(tmp_path)
    # The verdict file keeps the measured values.
    assert (first["input_tokens"], first["output_tokens"]) == (None, None)
    assert (second["input_tokens"], second["output_tokens"]) == (1500, 60)
    est = run.call_input_tokens(EvidencePack.model_validate(s["cards"][first["episode_id"]]))
    assert est > 0
    meta = _meta(tmp_path)
    assert meta["tokens"] == {"input": est + 1500, "output": 1024 + 60, "records_without_counts": 1}
    assert meta["spend_usd"] == pytest.approx(((est + 1500) * 4 + (1024 + 60) * 20) / 1_000_000)


@pytest.mark.parametrize("case", ["torn_half", "whole_without_newline", "not_json_line"])
def test_resume_skips_a_torn_last_line(case: str, tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, n_test=3)
    provider = _segment_one_with_a_failed_call(s, capsys)
    plan = [c.key for c in run.plan_calls(json.loads(s["ep"].read_text(encoding="utf-8")))]
    missing = next(k for k in plan if k not in {(r["episode_id"], r["run"]) for r in _records(tmp_path)})
    line = json.dumps({**_records(tmp_path)[0], "episode_id": missing[0], "run": missing[1]})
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
    keys = [(r["episode_id"], r["run"]) for r in records]
    assert sorted(keys) == sorted(plan) and len(keys) == len(set(keys)) == 3
    # The raw file's torn piece stays on its own line; the new raw line starts on the next one and parses.
    raw_lines = raw.read_text(encoding="utf-8").splitlines()
    assert len(raw_lines) == raw_lines_before + 1
    assert raw_lines[-2] == '{"episode_id": "torn'
    assert json.loads(raw_lines[-1])["episode_id"] == missing[0]
    assert _meta(tmp_path)["calls"]["recorded"] == 3
