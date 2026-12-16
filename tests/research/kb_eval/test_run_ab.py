"""Tests of the KB keep-gate A/B runner (task KB-11, ADR-072 sections 3, 4.3 to 4.6 and 6).

Every LlmGateway the runner builds here gets a fake provider: no test reaches a real provider, reads a
real key or a real id. The inputs (episode file, retrieval file, card file) are built in the tests.
"""

from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import math
import random
import re
import types
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from typing import Any, NoReturn

import pytest
from pydantic import ValidationError

from src.api.services.kb.embedder import HASH_TEST_MODEL_ID
from src.api.services.kb.retrieve import RetrievalResult, RetrievedItem
from src.api.services.kb.citations import AlertCheck, Check, Claim
from src.api.services.llm import gateway as gateway_module
from src.api.services.llm.errors import (
    EgressViolation,
    LlmConfigError,
    LlmDisabled,
    LlmHttpError,
    LlmSchemaError,
    LlmTimeout,
)
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.providers.anthropic import AnthropicProvider
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import (
    ChannelWindow,
    EpisodeEvidence,
    EvidencePack,
    LlmRequest,
    LlmResponse,
    WindowStats,
)
from tests.research.kb_eval import gate, gitinfo, run_ab, score
from tests.research.product.run_real_data_recheck import inside_repository

SEED = 4242
TENANT = "tenant-real-7f3a9c"
GREENHOUSE = "greenhouse-real-91bc2e"
KEY = "sk-fake-test-key-0b7d"
SHA = "a" * 64
CARD_MARKER = 73.918274  # a card value that must never reach --verdicts or --meta-out
START = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
LIVE_VARS = (run_ab.LIVE_ENV, run_ab.KEY_ENV, *run_ab.ID_ENV)


# ---------------------------------------------------------------------------- inputs


def _onset(hours: int) -> str:
    return (START + timedelta(hours=hours)).isoformat()


# (name, label, split, repeat, arm_order, onset hour). The dev onsets are not in file order on
# purpose: the pilot picks the first 2 of each label by onset.
EPISODES = [
    ("T1", "true", "test", True, ["kb", "no_kb"], 100),
    ("T2", "false", "test", False, ["no_kb", "kb"], 110),
    ("T3", "false", "test", True, ["no_kb", "kb"], 120),
    ("T4", "unclear", "test", False, ["kb", "no_kb"], 130),
    ("Dt1", "true", "dev", False, ["no_kb", "kb"], 13),
    ("Dt2", "true", "dev", False, ["kb", "no_kb"], 11),
    ("Dt3", "true", "dev", False, ["no_kb", "kb"], 12),
    ("Df1", "false", "dev", False, ["kb", "no_kb"], 21),
    ("Df2", "false", "dev", False, ["no_kb", "kb"], 23),
    ("Df3", "false", "dev", False, ["kb", "no_kb"], 22),
    ("Du1", "unclear", "dev", False, ["no_kb", "kb"], 33),
    ("Du2", "unclear", "dev", False, ["kb", "no_kb"], 32),
    ("Du3", "unclear", "dev", False, ["no_kb", "kb"], 31),
]


def eid(name: str) -> str:
    hours = {n: h for n, *_, h in EPISODES}[name]
    return f"humidity|{_onset(hours)}"


NAME_OF = {eid(n): n for n, *_ in EPISODES}
TEST_NAMES = [n for n, _, split, *_ in EPISODES if split == "test"]


def episode_doc() -> dict[str, Any]:
    return {
        "source": {"path": "tests/research/results/x.json", "commit": "c0ffee", "tenant_sha256": SHA},
        "seed": SEED,
        "episodes": [
            {
                "episode_id": eid(n),
                "channel": "humidity",
                "onset": _onset(h),
                "end": _onset(h + 2),
                "label": label,
                "split": split,
                "repeat": repeat,
                "arm_order": order,
            }
            for n, label, split, repeat, order, h in EPISODES
        ],
    }


def item(chunk_id: str, *, review: str, licence: str, collection: str = "alert_playbooks") -> RetrievedItem:
    body = f"BODY of {chunk_id}: what a stuck humidity sensor looks like."
    return RetrievedItem(
        chunk_id=chunk_id,
        version=1,
        content_hash=hashlib.sha256(body.encode()).hexdigest(),
        collection=collection,
        title=f"TITLE of {chunk_id}",
        body=body,
        source="kb/test.md",
        licence="CC-BY-4.0",
        licence_status=licence,
        review_status=review,
        stale_review=False,
        distance=None if collection == "alert_playbooks" else 0.25,
        citation=f"{chunk_id}@1",
    )


# Query 0: T*, D*t and D*f; query 1: the unclear episodes.
RESULT_0 = RetrievalResult(
    items=[
        item("pb-reviewed", review="reviewed", licence="checked"),
        item("cc-unreviewed", review="unreviewed", licence="unchecked", collection="crop_climate"),
        item("fp-third", review="unreviewed", licence="checked", collection="fault_patterns"),
    ]
)
RESULT_1 = RetrievalResult(items=[item("pb-other", review="unreviewed", licence="unchecked")])
OTHER_SET_CITATION = "pb-other@1"  # in the retrieval file, never in the set of query 0


def retrieval_doc(embedder: str = "voyage:test") -> dict[str, Any]:
    return {
        "meta": {"embedder_model_id": embedder, "limits": {"max_playbook": 16, "k": 6}},
        "queries": [
            {"query_text": "q0", "result": RESULT_0.model_dump(mode="json")},
            {"query_text": "q1", "result": RESULT_1.model_dump(mode="json")},
        ],
        "episodes": {eid(n): (1 if n in ("T4", "Du1", "Du2", "Du3") else 0) for n, *_ in EPISODES},
    }


def retrieved_of(name: str) -> RetrievalResult:
    return RESULT_1 if name in ("T4", "Du1", "Du2", "Du3") else RESULT_0


def pack(name: str, *, channel: str = "humidity") -> EvidencePack:
    hours = {n: h for n, *_, h in EPISODES}[name]
    onset = START + timedelta(hours=hours)
    return EvidencePack(
        episode=EpisodeEvidence(
            ref="ev1", path="upload", detector_ids=["stuck_tolerant"], channels=["humidity"],
            onset=onset, end=onset + timedelta(hours=2), duration_minutes=120.0, ongoing=False,
        ),
        channel_windows=[
            ChannelWindow(
                ref="ev2", channel=channel,
                episode=WindowStats(min=80.0, max=80.0, mean=CARD_MARKER, count=24, span_minutes=120.0),
            )
        ],
    )


def card_doc(packs: dict[str, EvidencePack] | None = None) -> dict[str, Any]:
    packs = packs or {n: pack(n) for n, *_ in EPISODES}
    return {
        "meta": {"tenant_sha256": SHA, "builder": "build_f1_evidence"},
        "cards": {eid(n): p.model_dump(mode="json") for n, p in packs.items()},
    }


class World:
    """The input and output files of one run, all under tmp_path (outside the repository)."""

    def __init__(
        self: World,
        tmp: Path,
        *,
        episodes: dict[str, Any] | None = None,
        retrieval: dict[str, Any] | None = None,
        cards: dict[str, Any] | None = None,
    ) -> None:
        self.dir = tmp
        self.episodes = tmp / "episodes.json"
        self.retrieval = tmp / "retrieval.json"
        self.cards = tmp / "cards.json"
        self.verdicts = tmp / "verdicts.jsonl"
        self.meta = tmp / "meta.json"
        self.raw = tmp / "raw.jsonl"
        self.sheet = tmp / "m5.md"
        self.episodes.write_text(json.dumps(episodes or episode_doc()), encoding="utf-8")
        self.retrieval.write_text(json.dumps(retrieval or retrieval_doc()), encoding="utf-8")
        self.cards.write_text(json.dumps(cards or card_doc()), encoding="utf-8")

    def argv(self: World, *extra: str, **override: Path) -> list[str]:
        paths = {
            "--episodes": self.episodes, "--retrieval": self.retrieval, "--cards": self.cards,
            "--verdicts": self.verdicts, "--meta-out": self.meta, "--raw-out": self.raw,
        }
        paths.update({f"--{k.replace('_', '-')}": v for k, v in override.items()})
        out: list[str] = []
        for flag, path in paths.items():
            out += [flag, str(path)]
        return out + list(extra)

    def records(self: World) -> list[dict[str, Any]]:
        if not self.verdicts.exists():
            return []
        return [json.loads(line) for line in self.verdicts.read_text(encoding="utf-8").splitlines() if line.strip()]

    def by_key(self: World) -> dict[tuple[str, str, int], dict[str, Any]]:
        return {(NAME_OF[r["episode_id"]], r["arm"], r["run"]): r for r in self.records()}


# ---------------------------------------------------------------------------- answers and the fake


def answer(
    verdict: str,
    claims: Sequence[tuple[str, Sequence[str], Sequence[str]]] = (),
    checks: Sequence[tuple[str, Sequence[str]]] = (),
    kb_gap: str | None = None,
) -> str:
    return json.dumps(
        {
            "verdict": verdict,
            "claims": [{"text": t, "chunk_ids": list(c), "evidence_refs": list(r)} for t, c, r in claims],
            "checks": [{"text": t, "chunk_ids": list(c)} for t, c in checks],
            "kb_gap": kb_gap,
        }
    )


def good(name: str, arm: str, verdict: str = "likely_false_alarm", text: str = "The level stays flat.") -> str:
    """A valid answer for the arm: kb cites the first chunk of its set, no_kb cites nothing."""
    citation = [retrieved_of(name).items[0].citation] if arm == "kb" else []
    return answer(verdict, claims=[(text, citation, ["ev1", "ev2"])], checks=[("Look at the vent.", citation)])


Responder = Callable[[str, str, LlmRequest], "str | BaseException"]


class FakeProvider:
    """Records each request and returns the raw text the test chose for (episode name, arm), or raises."""

    name = "fake"

    def __init__(
        self: FakeProvider,
        respond: Responder | None = None,
        *,
        model: str = "fake-model-1",
        output_tokens: Callable[[str, str], int] | None = None,
    ) -> None:
        self.respond = respond or (lambda name, arm, req: good(name, arm))
        self.model = model
        # The output_tokens of the answer for (episode name, arm); 50 unless the test chooses.
        self.output_tokens = output_tokens or (lambda name, arm: 50)
        self.requests: list[LlmRequest] = []
        self.calls: list[tuple[str, str]] = []

    @staticmethod
    def arm_of(req: LlmRequest) -> str:
        return "kb" if run_ab.KB_TAIL in req.system else "no_kb"

    async def complete(self: FakeProvider, req: LlmRequest) -> LlmResponse:
        name = NAME_OF[f"humidity|{req.evidence.episode.onset.isoformat()}"]
        arm = self.arm_of(req)
        self.requests.append(req)
        self.calls.append((name, arm))
        out = self.respond(name, arm, req)
        if isinstance(out, BaseException):
            raise out
        return LlmResponse(
            parsed=None, raw_text=out, provider="fake", model=self.model,
            input_tokens=1000 + len(self.calls), output_tokens=self.output_tokens(name, arm), latency_ms=3,
        )


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(run_ab.LIVE_ENV, "1")
    monkeypatch.setenv(run_ab.KEY_ENV, KEY)
    monkeypatch.setenv(run_ab.ID_ENV[0], TENANT)
    monkeypatch.setenv(run_ab.ID_ENV[1], GREENHOUSE)


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


class Pauses:
    """A gateway ``sleep`` that records each pause and does not wait."""

    def __init__(self: Pauses) -> None:
        self.seen: list[float] = []

    async def __call__(self: Pauses, seconds: float) -> None:
        self.seen.append(seconds)


def run(
    world: World,
    provider: FakeProvider | None,
    *extra: str,
    pauses: Pauses | None = None,
    gateway_sleep: bool = True,
    **override: Path,
) -> int:
    """``run_ab.main`` on the world's files. The gateway gets a Pauses (no wait) unless gateway_sleep is False."""
    argv = world.argv(*extra, **override)
    if not gateway_sleep:
        return run_ab.main(argv, provider=provider)
    return run_ab.main(argv, provider=provider, sleep=pauses if pauses is not None else Pauses())


EXPECTED_PLAN = [
    ("T1", "kb", 1), ("T1", "no_kb", 1),
    ("T2", "no_kb", 1), ("T2", "kb", 1),
    ("T3", "no_kb", 1), ("T3", "kb", 1),
    ("T4", "kb", 1), ("T4", "no_kb", 1),
    ("T1", "kb", 2), ("T1", "no_kb", 2),
    ("T3", "no_kb", 2), ("T3", "kb", 2),
]


# ---------------------------------------------------------------------------- prompt and plan


def test_constants_are_the_adr_values() -> None:
    assert run_ab.PROMPT_VERSION == "kb-eval-2026-12-16.1"
    assert (run_ab.MAX_CALLS, run_ab.MAX_EST_INPUT_TOKENS, run_ab.CHARS_PER_TOKEN) == (210, 3300000, 4)
    assert (run_ab.MAX_OUTPUT_TOKENS, run_ab.TIMEOUT_SECONDS, run_ab.MAX_RETRIES) == (4096, 240.0, 2)
    assert run_ab.INPUT_TOKEN_FACTOR_PERCENT == 162
    assert run_ab.FORM_LOST_MAX == gate.FORM_LOST_MAX == Fraction(1, 5)
    assert run_ab.FORM_REASONS == ("schema", "uncited_claim", "unknown_citation", "unknown_evidence_ref")
    assert run_ab.ID_ENV == ("KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID")
    assert run_ab.BASE_PROMPT.startswith("You are an AI greenhouse agronomist.")
    assert "4. `kb_gap` is one sentence on knowledge you needed and did not have, or null." in run_ab.BASE_PROMPT.splitlines()
    assert run_ab.BASE_PROMPT.endswith("An answer with another key is rejected.")


def test_prompts_are_base_plus_tail_and_only_kb_holds_chunks(world: World, live: None) -> None:
    fake = FakeProvider()
    assert run(world, fake) == 0
    t1 = {fake.arm_of(r): r.system for r in fake.requests if NAME_OF[f"humidity|{r.evidence.episode.onset.isoformat()}"] == "T1"}
    assert set(t1) == {"no_kb", "kb"}
    assert t1["no_kb"] == run_ab.BASE_PROMPT + "\n\n" + run_ab.NO_KB_TAIL
    head = run_ab.BASE_PROMPT + "\n\n" + run_ab.KB_TAIL
    assert t1["kb"].startswith(head)
    expected_tail = "".join(f"\n\n[{i.citation}] {i.title}\n{i.body}" for i in RESULT_0.items)
    assert t1["kb"][len(head):] == expected_tail
    positions = [t1["kb"].index(f"[{i.citation}] {i.title}\n{i.body}") for i in RESULT_0.items]
    assert positions == sorted(positions) and len(positions) == 3
    for i in RESULT_0.items:
        assert i.body not in t1["no_kb"]
        assert i.citation not in t1["no_kb"]


def test_both_arms_send_the_same_card(world: World, live: None) -> None:
    fake = FakeProvider()
    assert run(world, fake) == 0
    for name in TEST_NAMES:
        reqs = [r for r in fake.requests if NAME_OF[f"humidity|{r.evidence.episode.onset.isoformat()}"] == name]
        no_kb = [r for r in reqs if fake.arm_of(r) == "no_kb"]
        kb = [r for r in reqs if fake.arm_of(r) == "kb"]
        assert no_kb and kb
        assert no_kb[0].payload_json is not None
        assert no_kb[0].payload_json == kb[0].payload_json == pack(name).to_json()
        assert no_kb[0].evidence == kb[0].evidence


def test_plan_is_test_episodes_in_arm_order_then_repeats(world: World, live: None) -> None:
    fake = FakeProvider()
    assert run(world, fake) == 0
    assert [(NAME_OF[r["episode_id"]], r["arm"], r["run"]) for r in world.records()] == EXPECTED_PLAN
    assert fake.calls == [(n, a) for n, a, _ in EXPECTED_PLAN]


def test_pilot_plans_two_development_episodes_per_label_and_no_test_episode(world: World, live: None, capsys) -> None:
    fake = FakeProvider()
    assert run(world, fake, "--pilot") == 0
    # By onset: true Dt2 (11), Dt3 (12); false Df1 (21), Df3 (22); unclear Du3 (31), Du2 (32).
    chosen = {"Dt2", "Dt3", "Df1", "Df3", "Du3", "Du2"}
    keys = [(NAME_OF[r["episode_id"]], r["arm"], r["run"]) for r in world.records()]
    assert len(keys) == 12
    assert {k[0] for k in keys} == chosen
    assert {k[2] for k in keys} == {1}
    assert all(name not in TEST_NAMES for name, _ in fake.calls)
    orders = {n: order for n, _, _, _, order, _ in EPISODES}
    for name in chosen:
        assert [a for n, a, _ in keys if n == name] == orders[name]
    out = capsys.readouterr().out
    assert "pilot arm no_kb: 0 of 6 records lost to form" in out
    assert "pilot arm kb: 0 of 6 records lost to form" in out


def test_pilot_prints_the_share_lost_to_form(world: World, live: None, capsys) -> None:
    fake = FakeProvider(lambda name, arm, req: "not json" if (name, arm) in {("Dt2", "kb"), ("Df1", "kb")} else good(name, arm))
    assert run(world, fake, "--pilot") == 0
    out = capsys.readouterr().out
    assert "pilot arm kb: 2 of 6 records lost to form (33.3 %)" in out
    assert "pilot arm no_kb: 0 of 6 records lost to form (0.0 %)" in out


def test_dry_run_calls_nothing_and_needs_no_key(world: World, monkeypatch, capsys) -> None:
    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)

    def no_gateway(*a: Any, **k: Any) -> NoReturn:
        raise AssertionError("a dry run built a gateway")

    monkeypatch.setattr(run_ab, "LlmGateway", no_gateway)
    fake = FakeProvider()
    assert run(world, fake, "--dry-run") == 0
    assert fake.calls == []
    assert not world.verdicts.exists() and not world.raw.exists() and not world.meta.exists()
    out = capsys.readouterr().out
    for arm in ("no_kb", "kb", "total"):
        planned = [(n, a) for n, a, _ in EXPECTED_PLAN if arm in ("total", a)]
        sizes = [len(run_ab.system_prompt(a, retrieved_of(n))) + len(pack(n).to_json()) for n, a in planned]
        assert sizes
        line = (
            f"{arm}: calls {len(planned)}, characters sum {sum(sizes)}, largest {max(sizes)}, "
            f"estimated input tokens {-(-sum(sizes) // 4)}"
        )
        assert line in out.splitlines()
    assert "calls 6," in out and "total: calls 12," in out


def test_dry_run_accepts_a_hash_test_retrieval_file(tmp_path: Path, monkeypatch, capsys) -> None:
    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)
    w = World(tmp_path, retrieval=retrieval_doc(embedder=HASH_TEST_MODEL_ID))
    assert run(w, FakeProvider(), "--dry-run") == 0
    assert "total: calls 12," in capsys.readouterr().out


@pytest.mark.parametrize("cap", ["MAX_CALLS", "MAX_EST_INPUT_TOKENS"])
def test_plan_over_a_cap_is_refused_before_any_call(world: World, live: None, monkeypatch, capsys, cap: str) -> None:
    fake = FakeProvider()
    monkeypatch.setattr(run_ab, cap, 11 if cap == "MAX_CALLS" else 10)
    assert run(world, fake) == 2
    assert fake.calls == []
    assert world.records() == []
    assert cap in capsys.readouterr().err
    # The same inputs under the real caps run: the refusal came from the cap.
    monkeypatch.undo()
    for name, value in ((run_ab.LIVE_ENV, "1"), (run_ab.KEY_ENV, KEY), (run_ab.ID_ENV[0], TENANT), (run_ab.ID_ENV[1], GREENHOUSE)):
        monkeypatch.setenv(name, value)
    assert run(world, fake) == 0
    assert len(fake.calls) == 12


@pytest.mark.parametrize("missing", LIVE_VARS)
def test_live_needs_the_switch_the_key_and_both_ids(world: World, live: None, monkeypatch, capsys, missing: str) -> None:
    monkeypatch.delenv(missing)
    fake = FakeProvider()
    assert run(world, fake) == 2
    err = capsys.readouterr().err
    assert missing in err
    for value in (KEY, TENANT, GREENHOUSE):
        assert value not in err
    assert fake.calls == []
    assert not world.verdicts.exists()


def test_live_switch_must_be_one(world: World, live: None, monkeypatch, capsys) -> None:
    monkeypatch.setenv(run_ab.LIVE_ENV, "true")
    fake = FakeProvider()
    assert run(world, fake) == 2
    assert run_ab.LIVE_ENV in capsys.readouterr().err
    assert fake.calls == []


def test_live_refuses_a_hash_test_retrieval_file(tmp_path: Path, live: None, capsys) -> None:
    w = World(tmp_path, retrieval=retrieval_doc(embedder=HASH_TEST_MODEL_ID))
    fake = FakeProvider()
    assert run(w, fake) == 2
    err = capsys.readouterr().err
    assert "voyage" in err and HASH_TEST_MODEL_ID in err
    assert fake.calls == []
    assert w.records() == []


def test_egress_violation_stops_before_the_first_call(tmp_path: Path, live: None, capsys) -> None:
    packs = {n: pack(n) for n, *_ in EPISODES}
    packs["T3"] = pack("T3", channel=TENANT)  # the third episode of the plan holds the real tenant id
    w = World(tmp_path, cards=card_doc(packs))
    fake = FakeProvider()
    assert run(w, fake) == 2
    err = capsys.readouterr().err
    assert "real_id" in err
    assert TENANT not in err
    assert fake.calls == []
    assert w.records() == []


def test_egress_violation_during_the_run_stops_it(world: World, live: None, capsys) -> None:
    fake = FakeProvider(lambda name, arm, req: EgressViolation("email") if name == "T2" else good(name, arm))
    assert run(world, fake) == 2
    assert "email" in capsys.readouterr().err
    assert [(NAME_OF[r["episode_id"]], r["arm"]) for r in world.records()] == [("T1", "kb"), ("T1", "no_kb")]
    assert ("T3", "no_kb") not in fake.calls


def test_model_is_read_from_the_agent_file(world: World, live: None, monkeypatch, tmp_path: Path) -> None:
    agent = tmp_path / "agent.md"
    agent.write_text("---\nname: agronomist\nmodel: test-agronomist-model-x9\n---\nbody\n", encoding="utf-8")
    monkeypatch.setattr(run_ab, "AGENT_FILE", agent)
    seen: list[tuple[Any, Any]] = []

    class Recording(LlmGateway):
        def __init__(
            self: Recording, settings: LlmSettings | None = None, *, provider: Any = None, **kw: Any
        ) -> None:
            seen.append((settings, provider))
            super().__init__(settings, provider=provider, **kw)

    monkeypatch.setattr(run_ab, "LlmGateway", Recording)
    fake = FakeProvider()
    assert run(world, fake) == 0
    assert len(seen) == 1
    settings, provider = seen[0]
    assert provider is fake
    assert settings.anthropic_model == "test-agronomist-model-x9"
    assert (settings.enabled, settings.timeout_seconds, settings.max_retries) == (True, 240.0, 2)
    assert settings.anthropic_api_key == KEY  # from the environment, never typed in run_ab.py
    assert json.loads(world.meta.read_text())["model"] == "test-agronomist-model-x9"
    assert {r.max_output_tokens for r in fake.requests} == {4096}
    assert {r.timeout_s for r in fake.requests} == {240.0}
    assert {r.task for r in fake.requests} == {"f1_explain"}


def test_agent_file_without_a_model_line_is_refused(world: World, live: None, monkeypatch, tmp_path: Path, capsys) -> None:
    agent = tmp_path / "agent.md"
    agent.write_text("---\nname: agronomist\n---\nmodel: below-the-frontmatter\n", encoding="utf-8")
    monkeypatch.setattr(run_ab, "AGENT_FILE", agent)
    fake = FakeProvider()
    assert run(world, fake) == 2
    assert "model:" in capsys.readouterr().err
    assert fake.calls == []


def test_the_real_agent_file_has_a_model_line() -> None:
    model = run_ab.read_model(run_ab.AGENT_FILE)
    assert model and " " not in model


# ---------------------------------------------------------------------------- answer checks


def test_valid_answers_keep_their_verdict_in_both_arms(world: World, live: None) -> None:
    fake = FakeProvider(lambda n, arm, req: good(n, arm, "plausible_fault" if arm == "kb" else "likely_false_alarm"))
    assert run(world, fake) == 0
    recs = world.by_key()
    assert len(recs) == 12
    for name in TEST_NAMES:
        assert (recs[(name, "kb", 1)]["verdict"], recs[(name, "kb", 1)]["reason"]) == ("plausible_fault", None)
        assert (recs[(name, "no_kb", 1)]["verdict"], recs[(name, "no_kb", 1)]["reason"]) == ("likely_false_alarm", None)
        assert recs[(name, "kb", 1)]["cited"][0]["citation"] == retrieved_of(name).items[0].citation
        assert recs[(name, "no_kb", 1)]["cited"] == []


def test_kb_answer_without_citation_is_uncited_claim(world: World, live: None) -> None:
    uncited = answer("plausible_fault", claims=[("Flat for hours.", [], ["ev1"])])
    fake = FakeProvider(lambda n, arm, req: uncited if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, fake) == 0
    rec = world.by_key()[("T2", "kb", 1)]
    assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "uncited_claim", [])
    assert world.by_key()[("T3", "kb", 1)]["reason"] is None


def test_kb_answer_with_a_citation_outside_the_retrieved_set_is_unknown_citation(world: World, live: None) -> None:
    outside = answer("likely_false_alarm", claims=[("Seen before.", ["pb-reviewed@1", OTHER_SET_CITATION], ["ev1"])])
    fake = FakeProvider(lambda n, arm, req: outside if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, fake) == 0
    rec = world.by_key()[("T2", "kb", 1)]
    assert (rec["verdict"], rec["reason"]) == ("cannot_tell", "unknown_citation")
    # Only the citation that is in the retrieved set is listed.
    assert [c["citation"] for c in rec["cited"]] == ["pb-reviewed@1"]


def test_kb_answer_citing_unreviewed_and_unchecked_chunks_is_kept_and_listed_in_cited(world: World, live: None) -> None:
    raw = answer(
        "likely_false_alarm",
        claims=[("Night humidity sits at one level.", ["cc-unreviewed@1", "cc-unreviewed@1"], ["ev2"])],
        checks=[("Check the vent log.", ["fp-third@1", "pb-reviewed@1"])],
    )
    fake = FakeProvider(lambda n, arm, req: raw if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, fake) == 0
    rec = world.by_key()[("T2", "kb", 1)]
    assert (rec["verdict"], rec["reason"]) == ("likely_false_alarm", None)
    assert rec["cited"] == [
        {"citation": "cc-unreviewed@1", "collection": "crop_climate", "review_status": "unreviewed", "licence_status": "unchecked"},
        {"citation": "fp-third@1", "collection": "fault_patterns", "review_status": "unreviewed", "licence_status": "checked"},
        {"citation": "pb-reviewed@1", "collection": "alert_playbooks", "review_status": "reviewed", "licence_status": "checked"},
    ]


def test_no_kb_answer_with_a_citation_is_unknown_citation(world: World, live: None) -> None:
    cites = answer("plausible_fault", claims=[("Flat line.", ["pb-reviewed@1"], ["ev1"])])
    check_cites = answer("plausible_fault", claims=[("Flat line.", [], ["ev1"])], checks=[("Look.", ["x@1"])])
    raws = {("T2", "no_kb"): cites, ("T3", "no_kb"): check_cites}
    fake = FakeProvider(lambda n, arm, req: raws.get((n, arm)) or good(n, arm, "plausible_fault"))
    assert run(world, fake) == 0
    recs = world.by_key()
    for name in ("T2", "T3"):
        rec = recs[(name, "no_kb", 1)]
        assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "unknown_citation", [])
    assert (recs[("T4", "no_kb", 1)]["verdict"], recs[("T4", "no_kb", 1)]["reason"]) == ("plausible_fault", None)


def test_no_kb_answer_with_an_unknown_evidence_ref_is_cannot_tell(world: World, live: None) -> None:
    raw = answer("likely_false_alarm", claims=[("Baseline is the same.", [], ["ev1", "ev99"])])
    fake = FakeProvider(lambda n, arm, req: raw if (n, arm) == ("T2", "no_kb") else good(n, arm))
    assert run(world, fake) == 0
    rec = world.by_key()[("T2", "no_kb", 1)]
    assert (rec["verdict"], rec["reason"]) == ("cannot_tell", "unknown_evidence_ref")


def test_no_kb_verdict_without_a_claim_is_no_claim(world: World, live: None) -> None:
    raws = {
        ("T2", "no_kb"): answer("likely_false_alarm"),
        ("T3", "no_kb"): answer("plausible_fault"),
        ("T4", "no_kb"): answer("cannot_tell"),
    }
    fake = FakeProvider(lambda n, arm, req: raws.get((n, arm)) or good(n, arm))
    assert run(world, fake) == 0
    recs = world.by_key()
    assert (recs[("T2", "no_kb", 1)]["verdict"], recs[("T2", "no_kb", 1)]["reason"]) == ("cannot_tell", "no_claim")
    assert (recs[("T3", "no_kb", 1)]["verdict"], recs[("T3", "no_kb", 1)]["reason"]) == ("cannot_tell", "no_claim")
    assert (recs[("T4", "no_kb", 1)]["verdict"], recs[("T4", "no_kb", 1)]["reason"]) == ("cannot_tell", None)


def test_no_kb_rules_run_in_their_order() -> None:
    p = pack("T2")
    both = answer("likely_false_alarm", claims=[("x", ["c@1"], ["ev99"])])
    assert run_ab.judge("no_kb", both, p, RESULT_0)[:2] == ("cannot_tell", "unknown_citation")
    assert run_ab.judge("no_kb", "{}", p, RESULT_0) == ("cannot_tell", "schema", [])


def test_unparsable_answer_is_schema_with_its_tokens(world: World, live: None) -> None:
    fake = FakeProvider(lambda n, arm, req: "Sorry, no JSON here." if n == "T2" else good(n, arm))
    assert run(world, fake) == 0
    recs = world.by_key()
    for arm in ("no_kb", "kb"):
        rec = recs[("T2", arm, 1)]
        assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "schema", [])
        assert rec["input_tokens"] > 1000 and rec["output_tokens"] == 50
    raw = [json.loads(line) for line in world.raw.read_text().splitlines()]
    s = "Sorry, no JSON here."
    # ADR-076 A2: schema below the cap in both arms, so each T2 call was retried once (section 4.2).
    assert [(r["arm"], r["raw_text"], r["attempt"]) for r in raw if NAME_OF[r["episode_id"]] == "T2"] == [
        ("no_kb", s, 1), ("no_kb", s, 2), ("kb", s, 1), ("kb", s, 2)
    ]
    assert "fake-model-1" in json.loads(world.meta.read_text())["models_answered"]


def test_failed_call_writes_no_record_and_resume_calls_only_the_missing(world: World, live: None, capsys) -> None:
    first = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, first) == 1
    assert "1 calls failed; run again with --resume" in capsys.readouterr().out
    keys = world.by_key()
    assert ("T2", "kb", 1) not in keys
    assert len(keys) == 11 and len(world.records()) == 11
    assert first.calls.count(("T2", "kb")) == run_ab.MAX_RETRIES + 1
    meta = json.loads(world.meta.read_text())
    assert meta["calls"]["kb"] == {"planned": 6, "recorded": 5, "failed": 1}

    second = FakeProvider()
    assert run(world, second, "--resume") == 0
    assert second.calls == [("T2", "kb")]
    keys = world.by_key()
    assert len(keys) == 12 and len(world.records()) == 12
    assert keys[("T2", "kb", 1)]["reason"] is None
    assert json.loads(world.meta.read_text())["calls"]["kb"] == {"planned": 6, "recorded": 6, "failed": 0}


def test_existing_verdict_file_without_resume_is_refused(world: World, live: None, capsys) -> None:
    line = json.dumps({"episode_id": eid("T1"), "arm": "kb", "run": 1}) + "\n"
    world.verdicts.write_text(line, encoding="utf-8")
    fake = FakeProvider()
    assert run(world, fake) == 2
    assert "--resume" in capsys.readouterr().err
    assert fake.calls == []
    assert world.verdicts.read_text(encoding="utf-8") == line


def test_existing_raw_file_without_resume_is_refused(world: World, live: None) -> None:
    world.raw.write_text("{}\n", encoding="utf-8")
    fake = FakeProvider()
    assert run(world, fake) == 2
    assert fake.calls == []
    assert world.raw.read_text(encoding="utf-8") == "{}\n"


# ---------------------------------------------------------------------------- records, meta, paths


def test_records_have_exactly_the_scorer_keys_and_the_scorer_accepts_the_file(world: World, live: None) -> None:
    fake = FakeProvider(lambda n, arm, req: good(n, arm, "likely_false_alarm" if arm == "kb" else "plausible_fault"))
    assert run(world, fake) == 0
    lines = world.verdicts.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 12
    for line in lines:
        assert list(json.loads(line)) == list(score.RECORD_KEYS)
    report = score.score_files(world.episodes, world.verdicts)
    assert set(score.LINE_NAMES) <= set(report["lines"])
    assert report["m1"]["kb"]["false"]["likely_false_alarm"] == 2
    assert report["m1"]["no_kb"]["false"]["plausible_fault"] == 2


def test_verdict_file_holds_no_claim_text(world: World, live: None) -> None:
    marker = "MARKER-claim-text-5d1e"
    fake = FakeProvider(lambda n, arm, req: good(n, arm, text=f"The level is flat {marker}."))
    assert run(world, fake, "--m5-sheet", str(world.sheet)) == 0
    assert marker in world.raw.read_text(encoding="utf-8")
    assert marker in world.sheet.read_text(encoding="utf-8")
    for path in (world.verdicts, world.meta):
        text = path.read_text(encoding="utf-8")
        assert text
        assert marker not in text
        assert str(CARD_MARKER) not in text


@pytest.mark.parametrize(
    ("flag", "pilot"),
    [("cards", False), ("raw_out", False), ("m5_sheet", False), ("verdicts", True), ("meta_out", True)],
)
def test_paths_for_cards_raw_and_sheet_inside_the_repository_are_refused(
    world: World, monkeypatch, capsys, flag: str, pilot: bool
) -> None:
    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)
    inside = run_ab.REPO_ROOT / "tests" / "research" / "kb_eval" / f"_kb11_never_written_{flag}.json"
    assert inside_repository(inside)
    extra = ["--dry-run"] + (["--pilot"] if pilot else [])
    if flag == "m5_sheet":
        override = {}
        extra += ["--m5-sheet", str(inside)]
    else:
        override = {flag: inside}
    assert run(world, FakeProvider(), *extra, **override) == 2
    err = capsys.readouterr().err
    assert f"--{flag.replace('_', '-')}" in err and "inside the repository" in err
    assert not inside.exists()
    # The same dry run with the path outside the repository passes.
    assert run(world, FakeProvider(), *extra[: 2 if pilot else 1]) == 0


def test_verdicts_and_meta_of_a_normal_run_may_lie_in_the_repository(world: World, monkeypatch) -> None:
    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)
    inside = run_ab.REPO_ROOT / "tests" / "research" / "kb_eval" / "_kb11_never_written.jsonl"
    assert run(world, FakeProvider(), "--dry-run", verdicts=inside, meta_out=inside) == 0
    assert not inside.exists()


def test_m5_sheet_with_pilot_is_refused(world: World, live: None) -> None:
    fake = FakeProvider()
    assert run(world, fake, "--pilot", "--m5-sheet", str(world.sheet)) == 2
    assert fake.calls == [] and not world.sheet.exists()


@pytest.mark.parametrize("what", ["card", "query", "sha"])
def test_inputs_that_do_not_cover_the_plan_are_refused(tmp_path: Path, live: None, capsys, what: str) -> None:
    cards, retrieval = card_doc(), retrieval_doc()
    if what == "card":
        del cards["cards"][eid("T3")]
    elif what == "query":
        del retrieval["episodes"][eid("T3")]
    else:
        cards["meta"]["tenant_sha256"] = "b" * 64
    w = World(tmp_path, cards=cards, retrieval=retrieval)
    fake = FakeProvider()
    assert run(w, fake) == 2
    err = capsys.readouterr().err
    assert {"card": "no card", "query": "no query", "sha": "tenant_sha256"}[what] in err
    assert len(err.strip().splitlines()) == 1
    assert fake.calls == [] and w.records() == []


def test_meta_holds_no_key_and_no_real_id(world: World, live: None, capsys) -> None:
    fake = FakeProvider()
    assert run(world, fake) == 0
    text = world.meta.read_text(encoding="utf-8")
    for value in (KEY, TENANT, GREENHOUSE):
        assert value not in text
    out = capsys.readouterr()
    for value in (KEY, TENANT, GREENHOUSE):
        assert value not in out.out and value not in out.err
    meta = json.loads(text)
    assert meta["prompt_version"] == "kb-eval-2026-12-16.1"
    assert meta["pilot"] is False
    assert meta["embedder_model_id"] == "voyage:test"
    assert meta["limits"] == {"max_playbook": 16, "k": 6}
    assert meta["cards_sha256"] == hashlib.sha256(world.cards.read_bytes()).hexdigest()
    assert meta["episodes_source"] == episode_doc()["source"]
    assert meta["calls"] == {arm: {"planned": 6, "recorded": 6, "failed": 0} for arm in ("no_kb", "kb")}
    assert meta["tokens"]["kb"]["output"] == 300 and meta["tokens"]["no_kb"]["input"] > 6000
    assert meta["reasons"] == {"no_kb": {"(none)": 6}, "kb": {"(none)": 6}}
    assert meta["models_answered"] == ["fake-model-1"]
    assert meta["started_utc"] <= meta["ended_utc"]
    for name in run_ab.ID_ENV + (run_ab.KEY_ENV,):
        assert name not in meta


# ---------------------------------------------------------------------------- M5 sheet


def _m5_files(tmp: Path, n_valid: int) -> tuple[Path, Path, dict[str, RetrievalResult]]:
    """n_valid valid claims of arm kb, run 1, spread over test episodes, plus claims that must not count."""
    verdicts, raw = tmp / "v.jsonl", tmp / "r.jsonl"
    vlines, rlines = [], []
    names = [f"E{i:02d}" for i in range(12)]
    left = n_valid
    for i, name in enumerate(names):
        k = min(left, 3)
        left -= k
        claims = [(f"VALID {name} claim {j}", ["pb-reviewed@1"], ["ev1"]) for j in range(k)]
        # Each excluded claim cites a retrieved chunk and parses; only its record's key or reason excludes it.
        # The record with a reason is of another episode, since (episode, kb, 1) holds the valid claims.
        extras = [
            (f"R{name}", "kb", 1, "uncited_claim", f"EXCLUDED reason {name}"),
            (name, "no_kb", 1, None, f"EXCLUDED no_kb {name}"),
            (name, "kb", 2, None, f"EXCLUDED run2 {name}"),
        ]
        rows = [(name, "kb", 1, None, claims)] + [
            (e, a, r, reason, [(t, ["pb-reviewed@1"], ["ev1"])]) for e, a, r, reason, t in extras
        ]
        for episode, arm, run_no, reason, cl in rows:
            key = {"episode_id": episode, "arm": arm, "run": run_no}
            vlines.append(json.dumps({**key, "verdict": "cannot_tell" if reason else "likely_false_alarm", "reason": reason,
                                      "cited": [], "input_tokens": 1, "output_tokens": 1}))
            rlines.append(json.dumps({**key, "raw_text": answer("likely_false_alarm", claims=cl)}))
    verdicts.write_text("\n".join(vlines) + "\n")
    raw.write_text("\n".join(rlines) + "\n")
    return verdicts, raw, {e: RESULT_0 for name in names for e in (name, f"R{name}")}


def test_m5_sheet_is_a_fixed_draw_of_at_most_twenty_valid_kb_claims(tmp_path: Path) -> None:
    v, r, retrieved = _m5_files(tmp_path, 30)
    sheet, drawn = run_ab.build_m5_sheet(v, r, retrieved, SEED)
    again, drawn_again = run_ab.build_m5_sheet(v, r, retrieved, SEED)
    assert len(drawn) == 20 and len(set(drawn)) == 20
    assert drawn == drawn_again and sheet == again
    population = sorted((f"E{i // 3:02d}", i % 3) for i in range(30))
    assert drawn == random.Random(SEED).sample(population, 20)
    first = sheet.splitlines()[0]
    assert "30 valid claims" in first and "20 are on this sheet" in first
    assert sheet.count("supported (yes/no):") == 20
    assert "EXCLUDED" not in sheet
    eid0, pos0 = drawn[0]
    assert f"VALID {eid0} claim {pos0}" in sheet
    pb = RESULT_0.items[0]
    assert f"[{pb.citation}] {pb.title}" in sheet and pb.body in sheet

    five = tmp_path / "five"
    five.mkdir()
    v5, r5, retrieved5 = _m5_files(five, 5)
    sheet5, drawn5 = run_ab.build_m5_sheet(v5, r5, retrieved5, SEED)
    assert len(drawn5) == 5
    assert sheet5.splitlines()[0].startswith("5 valid claims")
    assert sheet5.count("supported (yes/no):") == 5
    assert "EXCLUDED" not in sheet5


def test_m5_sheet_is_written_by_a_complete_run(world: World, live: None) -> None:
    fake = FakeProvider(lambda n, arm, req: good(n, arm, text=f"claim of {n} {arm}"))
    assert run(world, fake, "--m5-sheet", str(world.sheet)) == 0
    sheet = world.sheet.read_text(encoding="utf-8")
    # 4 test episodes, one valid claim each in arm kb run 1; run 2 and arm no_kb never count.
    assert sheet.splitlines()[0].startswith("4 valid claims of arm kb, run 1 existed; 4 are on this sheet")
    for name in TEST_NAMES:
        assert f"claim of {name} kb" in sheet
    assert "no_kb" not in sheet.split("\n", 1)[1]


def test_m5_sheet_is_not_written_when_calls_failed(world: World, live: None) -> None:
    fake = FakeProvider(lambda n, arm, req: LlmTimeout("x") if (n, arm) == ("T4", "no_kb") else good(n, arm))
    assert run(world, fake, "--m5-sheet", str(world.sheet)) == 1
    assert not world.sheet.exists()
    assert run(world, FakeProvider(), "--m5-sheet", str(world.sheet), "--resume") == 0
    assert world.sheet.read_text(encoding="utf-8").startswith("4 valid claims")



# ---------------------------------------------------------------------------- KB-11r (ADR-073 C1 to C7)


def _files(world: World) -> dict[str, bytes | None]:
    """The bytes of the verdict, raw and meta files (None for a missing file)."""
    return {p.name: (p.read_bytes() if p.exists() else None) for p in (world.verdicts, world.raw, world.meta)}


def _first_run_with_one_failed_call(world: World) -> FakeProvider:
    """A run in which ("T2", "kb") always times out: exit 1, 11 records and a meta."""
    first = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, first) == 1
    assert len(world.records()) == 11 and world.meta.exists()
    return first


def _plan_and_estimate(world: World, *extra: str) -> tuple[list[run_ab.Call], dict[str, dict[str, int]]]:
    args = run_ab._parser().parse_args(world.argv(*extra))
    inputs, plan = run_ab.load_inputs(args, pilot=args.pilot)
    return plan, run_ab.estimate(plan, inputs)


def _per_call_overhead() -> int:
    """ADR-073 C4 computed here: the schema at 4 characters a token plus 600."""
    return math.ceil(len(json.dumps(AlertCheck.model_json_schema())) / 4) + 600


@pytest.mark.parametrize(
    "key", ["cards_sha256", "retrieval_sha256", "model", "prompt_version", "commit", "pilot"]
)
def test_resume_refuses_another_experiment(
    world: World, live: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], key: str
) -> None:
    assert key in run_ab.IDENTITY_KEYS
    _first_run_with_one_failed_call(world)
    capsys.readouterr()
    before = _files(world)
    assert all(before.values())
    cards_text, retrieval_text = world.cards.read_text(), world.retrieval.read_text()
    real_agent, real_version, real_state = run_ab.AGENT_FILE, run_ab.PROMPT_VERSION, gitinfo.run_state
    extra: tuple[str, ...] = ()
    if key == "cards_sha256":
        cards = json.loads(cards_text)
        cards["cards"][eid("T1")]["channel_windows"][0]["episode"]["mean"] = 74.5
        world.cards.write_text(json.dumps(cards), encoding="utf-8")
    elif key == "retrieval_sha256":
        changed = json.loads(retrieval_text)
        changed["queries"][0]["query_text"] = "q0, made again after kb/ changed"
        assert changed["meta"] == json.loads(retrieval_text)["meta"]  # same embedder and limits
        world.retrieval.write_text(json.dumps(changed), encoding="utf-8")
    elif key == "model":
        agent = tmp_path / "other_agent.md"
        agent.write_text("---\nname: agronomist\nmodel: another-model-z7\n---\n", encoding="utf-8")
        monkeypatch.setattr(run_ab, "AGENT_FILE", agent)
    elif key == "prompt_version":
        monkeypatch.setattr(run_ab, "PROMPT_VERSION", "kb-eval-2099-01-01.9")
    elif key == "commit":
        monkeypatch.setattr(gitinfo, "run_state", lambda: ("f" * 40, False))
    else:
        extra = ("--pilot",)

    second = FakeProvider()
    assert run(world, second, "--resume", *extra) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1
    assert err[0].startswith("refused: --resume:")
    assert f"differs in {key};" in err[0]  # this key and no other
    assert second.calls == []
    assert _files(world) == before

    # The same resume without the change continues: only the failed call is made.
    world.cards.write_text(cards_text, encoding="utf-8")
    world.retrieval.write_text(retrieval_text, encoding="utf-8")
    monkeypatch.setattr(run_ab, "AGENT_FILE", real_agent)
    monkeypatch.setattr(run_ab, "PROMPT_VERSION", real_version)
    monkeypatch.setattr(gitinfo, "run_state", real_state)
    third = FakeProvider()
    assert run(world, third, "--resume") == 0
    assert third.calls == [("T2", "kb")]


@pytest.mark.parametrize("fault", ["not json", "a list", "no cards_sha256", "deleted"])
def test_resume_refuses_an_unreadable_or_missing_meta(
    world: World, live: None, tmp_path: Path, capsys: pytest.CaptureFixture[str], fault: str
) -> None:
    _first_run_with_one_failed_call(world)
    capsys.readouterr()
    good_meta = world.meta.read_bytes()
    if fault == "not json":
        world.meta.write_text("not json", encoding="utf-8")
    elif fault == "a list":
        world.meta.write_text("[]", encoding="utf-8")
    elif fault == "no cards_sha256":
        meta = json.loads(good_meta)
        del meta["cards_sha256"]
        world.meta.write_text(json.dumps(meta), encoding="utf-8")
    else:
        world.meta.unlink()
    before = _files(world)
    assert before["verdicts.jsonl"] and before["raw.jsonl"]

    second = FakeProvider()
    assert run(world, second, "--resume") == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and err[0].startswith("refused: --resume:")
    if fault == "no cards_sha256":
        assert "lacks cards_sha256" in err[0]
    assert second.calls == []
    assert _files(world) == before

    # With the earlier meta back, the same resume runs the one missing call.
    world.meta.write_bytes(good_meta)
    third = FakeProvider()
    assert run(world, third, "--resume") == 0
    assert third.calls == [("T2", "kb")]

    # --resume with no verdict, raw and meta file is a normal start of the whole plan.
    fresh_dir = tmp_path / "fresh"
    fresh_dir.mkdir()
    fresh = World(fresh_dir)
    fourth = FakeProvider()
    assert run(fresh, fourth, "--resume") == 0
    assert fourth.calls == [(n, a) for n, a, _ in EXPECTED_PLAN]


def test_meta_is_written_before_the_first_call(world: World, live: None) -> None:
    seen: list[dict[str, Any]] = []

    def respond(name: str, arm: str, req: LlmRequest) -> str:
        if not seen:
            seen.append(json.loads(world.meta.read_text(encoding="utf-8")))
        return good(name, arm)

    assert not world.meta.exists()
    assert run(world, FakeProvider(respond)) == 0
    assert len(seen) == 1
    early = seen[0]
    assert set(run_ab.IDENTITY_KEYS) <= set(early)
    assert early["calls"] == {arm: {"planned": 6, "recorded": 0, "failed": 0} for arm in run_ab.ARMS}
    assert early["stopped"] is None and early["ended_utc"] is None
    final = json.loads(world.meta.read_text(encoding="utf-8"))
    assert {k: early[k] for k in run_ab.IDENTITY_KEYS} == {k: final[k] for k in run_ab.IDENTITY_KEYS}
    assert final["retrieval_sha256"] == hashlib.sha256(world.retrieval.read_bytes()).hexdigest()
    assert final["episodes_sha256"] == hashlib.sha256(world.episodes.read_bytes()).hexdigest()
    assert final["calls"]["kb"]["recorded"] == 6


def test_resume_keeps_the_first_start(world: World, live: None) -> None:
    _first_run_with_one_failed_call(world)
    first = json.loads(world.meta.read_text(encoding="utf-8"))
    assert first["segments_started_utc"] == [first["started_utc"]]
    assert run(world, FakeProvider(), "--resume") == 0
    meta = json.loads(world.meta.read_text(encoding="utf-8"))
    assert meta["started_utc"] == first["started_utc"]
    segments = meta["segments_started_utc"]
    assert len(segments) == 2
    assert segments[0] == meta["started_utc"]
    assert segments[0] <= segments[1] <= meta["ended_utc"]
    assert segments[1] >= first["ended_utc"]


FATAL = {
    "http401": (lambda: LlmHttpError(401, "SECRET-TEXT"), "HTTP 401"),
    "http403": (lambda: LlmHttpError(403, "SECRET-TEXT"), "HTTP 403"),
    "config": (lambda: LlmConfigError("SECRET-TEXT"), "LlmConfigError"),
    "disabled": (lambda: LlmDisabled("SECRET-TEXT"), "LlmDisabled"),
    "attribute": (lambda: AttributeError("SECRET-TEXT"), "unexpected AttributeError at test_run_ab.py:"),
    "module": (lambda: ModuleNotFoundError("SECRET-TEXT"), "unexpected ModuleNotFoundError at test_run_ab.py:"),
}


@pytest.mark.parametrize("kind", list(FATAL))
def test_fatal_errors_stop_the_run_at_once(world: World, live: None, capsys: pytest.CaptureFixture[str], kind: str) -> None:
    make, cause = FATAL[kind]
    calls: list[int] = []

    def respond(name: str, arm: str, req: LlmRequest) -> str | BaseException:
        calls.append(1)
        return make() if len(calls) >= 3 else good(name, arm)

    fake = FakeProvider(respond)
    assert run(world, fake, "--m5-sheet", str(world.sheet)) == run_ab.EXIT_STOPPED == 3
    out, err = capsys.readouterr()
    assert len(fake.calls) == 3
    assert [(NAME_OF[r["episode_id"]], r["arm"], r["run"]) for r in world.records()] == EXPECTED_PLAN[:2]
    stopped = [line for line in err.splitlines() if line.startswith("stopped:")]
    assert len(stopped) == 1
    assert stopped[0].startswith(f"stopped: {cause}")
    assert "2 of 12 planned calls have a record" in stopped[0] and "--resume" in stopped[0]
    meta_text = world.meta.read_text(encoding="utf-8")
    for text in (out, err, meta_text):
        assert "SECRET-TEXT" not in text
    meta = json.loads(meta_text)
    assert meta["stopped"] is not None and stopped[0].startswith(f"stopped: {meta['stopped']};")
    assert sum(meta["calls"][arm]["recorded"] for arm in run_ab.ARMS) == 2
    assert not world.sheet.exists()
    assert "calls failed; run again" not in out
    if cause.startswith("unexpected"):
        assert re.search(r"at test_run_ab\.py:\d+;", stopped[0])
        assert "call failed:" not in err  # not an LlmError: not a failed call
    else:
        assert "call failed:" in err

    second = FakeProvider()
    assert run(world, second, "--resume", "--m5-sheet", str(world.sheet)) == 0
    assert second.calls == [(n, a) for n, a, _ in EXPECTED_PLAN[2:]]
    assert world.sheet.read_text(encoding="utf-8").startswith("4 valid claims")
    assert json.loads(world.meta.read_text(encoding="utf-8"))["stopped"] is None


@pytest.mark.parametrize(
    ("make", "attempts", "last"),
    [
        (lambda: LlmHttpError(400, "bad"), 1, "LlmHttpError HTTP 400"),
        (lambda: LlmHttpError(500, "busy"), run_ab.MAX_RETRIES + 1, "LlmHttpError HTTP 500"),
        (lambda: LlmTimeout("slow"), run_ab.MAX_RETRIES + 1, "LlmTimeout"),
    ],
    ids=["http400", "http500", "timeout"],
)
def test_three_failed_calls_in_a_row_stop_the_run(
    world: World, live: None, capsys: pytest.CaptureFixture[str], make: Callable[[], BaseException], attempts: int, last: str
) -> None:
    fake = FakeProvider(lambda n, arm, req: make())
    assert run(world, fake) == 3
    n = run_ab.MAX_CONSECUTIVE_FAILED
    assert n == 3
    first_calls = [(name, arm) for name, arm, _ in EXPECTED_PLAN[:n]]
    assert fake.calls == [c for c in first_calls for _ in range(attempts)]
    assert world.records() == []
    err = capsys.readouterr().err
    stopped = [line for line in err.splitlines() if line.startswith("stopped:")]
    assert len(stopped) == 1
    assert stopped[0].startswith(f"stopped: {n} calls failed in a row (last: {last}); 0 of 12 planned calls")
    assert sum(1 for line in err.splitlines() if line.startswith("call failed:")) == n
    assert json.loads(world.meta.read_text(encoding="utf-8"))["stopped"] == f"{n} calls failed in a row (last: {last})"


@pytest.mark.parametrize("record", ["valid", "not json"])
def test_a_record_resets_the_failure_count(world: World, live: None, capsys: pytest.CaptureFixture[str], record: str) -> None:
    calls: list[int] = []
    previous: list[tuple[LlmRequest, str | BaseException]] = []

    def respond(name: str, arm: str, req: LlmRequest) -> str | BaseException:
        # ADR-076: a form retry is the identical request; it gets the first attempt's answer and is not counted.
        # This rule (a request equal to the previous one is a retry) holds only while no two consecutive
        # planned calls have the same (episode_id, arm): asserted on EXPECTED_PLAN below (ADR-076 A8).
        if previous and previous[-1][0] == req:
            return previous[-1][1]
        calls.append(1)
        if len(calls) % 3 != 0:  # failed, failed, record, ...; HTTP 400 is not retried
            out: str | BaseException = LlmHttpError(400, "bad")
        else:
            out = good(name, arm) if record == "valid" else "not json"
        previous.append((req, out))
        return out

    assert all(a[:2] != b[:2] for a, b in pairwise(EXPECTED_PLAN))
    fake = FakeProvider(respond)
    assert run(world, fake) == 1
    planned = [(n, a) for n, a, _ in EXPECTED_PLAN]
    if record == "valid":
        assert fake.calls == planned
    else:
        assert fake.calls == [c for i, c in enumerate(planned, start=1) for _ in range(2 if i % 3 == 0 else 1)]
    assert len(world.records()) == 4
    assert {r["reason"] for r in world.records()} == ({None} if record == "valid" else {"schema"})
    out, err = capsys.readouterr()
    assert "8 calls failed; run again with --resume" in out.splitlines()
    assert "stopped:" not in err
    assert json.loads(world.meta.read_text(encoding="utf-8"))["stopped"] is None


def test_estimate_counts_the_tool_schema_overhead(world: World, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    per_call = _per_call_overhead()
    assert (run_ab.TOOL_OVERHEAD_TOKENS, run_ab.CHARS_PER_TOKEN) == (600, 4)
    assert run_ab.tool_overhead_tokens_per_call() == per_call > 600
    _, est = _plan_and_estimate(world)
    for name, calls in (("no_kb", 6), ("kb", 6), ("total", 12)):
        e = est[name]
        planned = [(n, a) for n, a, _ in EXPECTED_PLAN if name in ("total", a)]
        sizes = [len(run_ab.system_prompt(a, retrieved_of(n))) + len(pack(n).to_json()) for n, a in planned]
        assert e["calls"] == calls
        assert e["est_input_tokens"] == math.ceil(sum(sizes) / 4)
        assert e["tool_overhead_tokens"] == calls * per_call
        assert e["est_billed_input_tokens"] == e["est_input_tokens"] + e["tool_overhead_tokens"]
        assert e["est_scaled_input_tokens"] == -(-e["est_billed_input_tokens"] * 162 // 100)

    fake = FakeProvider()
    # The cap reads the scaled estimate; the system prompt and card alone, scaled, are refused: the
    # tool overhead is still counted.
    monkeypatch.setattr(run_ab, "MAX_EST_INPUT_TOKENS", -(-est["total"]["est_input_tokens"] * 162 // 100))
    assert run(world, fake) == 2
    assert "MAX_EST_INPUT_TOKENS=" in capsys.readouterr().err
    assert fake.calls == [] and not world.verdicts.exists()
    monkeypatch.setattr(run_ab, "MAX_EST_INPUT_TOKENS", est["total"]["est_scaled_input_tokens"])
    assert run(world, fake) == 0
    assert len(fake.calls) == 12


def test_dry_run_prints_the_billed_estimate(world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)
    assert run(world, FakeProvider(), "--dry-run") == 0
    per_call = _per_call_overhead()
    expected_old, expected_new = [], []
    billed = {}
    for arm in ("no_kb", "kb", "total"):
        planned = [(n, a) for n, a, _ in EXPECTED_PLAN if arm in ("total", a)]
        sizes = [len(run_ab.system_prompt(a, retrieved_of(n))) + len(pack(n).to_json()) for n, a in planned]
        tokens = math.ceil(sum(sizes) / 4)
        overhead = len(planned) * per_call
        billed[arm] = tokens + overhead
        expected_old.append(
            f"{arm}: calls {len(planned)}, characters sum {sum(sizes)}, largest {max(sizes)}, estimated input tokens {tokens}"
        )
        expected_new.append(f"{arm}: tool overhead {overhead} tokens, estimated billed input tokens {billed[arm]}")
    scaled = {arm: -(-billed[arm] * 162 // 100) for arm in billed}
    expected_scaled = [f"{arm}: estimated input tokens at the measured factor 1.62: {scaled[arm]}" for arm in billed]
    output = f"output: at most {12 * 4096} tokens (12 calls of at most 4096)"
    caps = (
        f"caps: calls 12 of at most 210; estimated input tokens at the measured factor {scaled['total']} "
        "of at most 3300000"
    )
    # ADR-076 section 6.3: the bound with form retries, from single-call estimates; 12 calls, so r = 12.
    inputs, plan = run_ab.load_inputs(run_ab._parser().parse_args(world.argv("--dry-run")), pilot=False)
    singles = sorted((run_ab.estimate([c], inputs)["total"]["est_scaled_input_tokens"] for c in plan), reverse=True)
    assert len(singles) == 12 and all(x > 0 for x in singles)
    with_retries = scaled["total"] + sum(singles[:12])
    retries = (
        f"form retries: at most 12 of at most 95; with them, estimated input tokens at the measured factor "
        f"{with_retries} of at most 5800000, output at most {24 * 4096} tokens"
    )
    assert capsys.readouterr().out.splitlines() == expected_old + expected_new + expected_scaled + [output, caps, retries]


def test_meta_holds_the_estimate_and_the_run_prints_measured_against_estimated(
    world: World, live: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    plan, est = _plan_and_estimate(world)
    assert run(world, FakeProvider()) == 0
    assert json.loads(world.meta.read_text(encoding="utf-8"))["estimate"] == est
    err = capsys.readouterr().err.splitlines()
    for arm in run_ab.ARMS:
        measured = sum(r["input_tokens"] for r in world.records() if r["arm"] == arm)
        assert measured > 6000
        line = f"input tokens arm {arm}: measured {measured}, estimated {est[arm]['est_billed_input_tokens']} for 6 recorded calls"
        assert line in err

    # With a failed call the estimate is of exactly the recorded calls.
    sub = tmp_path / "failed"
    sub.mkdir()
    w = World(sub)
    _first_run_with_one_failed_call(w)
    sub_plan, _ = _plan_and_estimate(w)
    args = run_ab._parser().parse_args(w.argv())
    inputs, _ = run_ab.load_inputs(args, pilot=False)
    recorded = [c for c in sub_plan if c.key != (eid("T2"), "kb", 1)]
    sub_est = run_ab.estimate(recorded, inputs)
    assert sub_est["kb"]["calls"] == 5
    measured_kb = sum(r["input_tokens"] for r in w.records() if r["arm"] == "kb")
    err = capsys.readouterr().err.splitlines()
    assert (
        f"input tokens arm kb: measured {measured_kb}, estimated {sub_est['kb']['est_billed_input_tokens']} "
        "for 5 recorded calls"
    ) in err
    assert json.loads(w.meta.read_text(encoding="utf-8"))["estimate"] == est


@pytest.mark.parametrize("seed", ["missing", "abc", 1.5, True, None], ids=["missing", "str", "float", "bool", "null"])
def test_m5_sheet_needs_an_integer_seed_before_any_call(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str], seed: Any
) -> None:
    doc = episode_doc()
    if seed == "missing":
        del doc["seed"]
    else:
        doc["seed"] = seed
    w = World(tmp_path, episodes=doc)
    fake = FakeProvider()
    assert run(w, fake, "--m5-sheet", str(w.sheet)) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "seed" in err[0] and err[0].startswith("refused:")
    assert fake.calls == []
    assert not w.verdicts.exists() and not w.meta.exists()
    # The same episode file without --m5-sheet runs.
    assert run(w, fake) == 0
    assert len(fake.calls) == 12


def test_bad_llm_environment_is_a_one_line_refusal(
    world: World, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeProvider()
    for name, value in (("LLM_MAX_SERIES_LEN", "abc-SECRET"), ("LLM_PROVIDER", "other-SECRET")):
        monkeypatch.setenv(name, value)
        assert run(world, fake) == 2
        out, err = capsys.readouterr()
        lines = err.strip().splitlines()
        assert len(lines) == 1 and lines[0].startswith("refused:")
        assert ("LLM_" if name == "LLM_MAX_SERIES_LEN" else "LLM_PROVIDER") in lines[0]
        assert value not in err and value not in out and "SECRET" not in err
        assert "Traceback" not in err
        assert fake.calls == []
        assert not world.verdicts.exists() and not world.meta.exists()
        monkeypatch.delenv(name)
    assert run(world, fake) == 0
    assert len(fake.calls) == 12


def test_gateway_gets_the_injected_sleep(world: World, live: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[dict[str, Any]] = []

    class Recording(LlmGateway):
        def __init__(self: Recording, settings: LlmSettings | None = None, **kw: Any) -> None:
            seen.append(dict(kw))
            super().__init__(settings, **kw)

    monkeypatch.setattr(run_ab, "LlmGateway", Recording)
    pauses = Pauses()
    fake = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, fake, pauses=pauses) == 1
    base = gateway_module.DEFAULT_BACKOFF_BASE_S
    assert base > 0
    assert pauses.seen == [base, 2 * base]
    assert seen[-1]["sleep"] is pauses

    # Without a sleep, main builds the gateway without that keyword (it keeps its own pause).
    other = tmp_path / "plain"
    other.mkdir()
    assert run(World(other), FakeProvider(), gateway_sleep=False) == 0
    assert len(seen) == 2
    assert "sleep" not in seen[-1] and "provider" in seen[-1]


# ---------------------------------------------------------------------------- KB-11p (ADR-074 D1 to D5)


PILOT_NAMES = ["Dt2", "Dt3", "Df1", "Df3", "Du3", "Du2"]  # the pilot's 6 development episodes, by onset


def _backticked(text: str) -> list[str]:
    return re.findall(r"`([^`]+)`", text)


def _name_of_request(req: LlmRequest) -> str:
    return NAME_OF[f"humidity|{req.evidence.episode.onset.isoformat()}"]


def test_prompt_names_exactly_the_schema_keys(world: World, live: None) -> None:
    lines = run_ab.BASE_PROMPT.splitlines()
    heads = [i for i, line in enumerate(lines) if line.startswith("Answer format. ")]
    assert len(heads) == 1
    block = lines[heads[0]:]
    keyed = [line for line in block[1:] if line.startswith("- `")]
    # The answer's keys, in order, are the fields of AlertCheck read from the model.
    assert len(keyed) == 4
    assert [_backticked(line)[0] for line in keyed] == list(AlertCheck.model_fields)
    by_key = {_backticked(line)[0]: line for line in keyed}
    claim_keys = _backticked(by_key["claims"].split("keys:", 1)[1])
    check_keys = _backticked(by_key["checks"].split("keys:", 1)[1])
    assert claim_keys and len(claim_keys) == len(set(claim_keys))
    assert check_keys and len(check_keys) == len(set(check_keys))
    assert set(claim_keys) == set(Claim.model_fields)
    assert set(check_keys) == set(Check.model_fields)
    assert "evidence_refs" not in by_key["checks"]
    assert "An item of `checks` has no `evidence_refs`: only an item of `claims` names card items." in lines

    # Both system prompts the runner sends for one episode hold the block.
    fake = FakeProvider()
    assert run(world, fake) == 0
    t1 = {fake.arm_of(r): r.system for r in fake.requests if _name_of_request(r) == "T1"}
    assert set(t1) == {"no_kb", "kb"}
    text = "\n".join(block)
    assert len(block) == 8
    for system in t1.values():
        assert text in system


def _with_evidence_refs_under_checks(name: str, arm: str) -> str:
    """good(name, arm) with the key evidence_refs added to its one check item (the first pilot's failure)."""
    doc = json.loads(good(name, arm))
    assert len(doc["checks"]) == 1
    doc["checks"][0]["evidence_refs"] = ["ev1"]
    return json.dumps(doc)


def test_answer_with_evidence_refs_under_checks_keeps_its_verdict_in_both_arms(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-075 D1 to D3: the key is dropped in both arms, the answer is judged, the raw answer is kept."""
    bad = {arm: _with_evidence_refs_under_checks("T2", arm) for arm in ("no_kb", "kb")}
    for arm in ("no_kb", "kb"):
        # Without the extra key the answer is valid, so the key alone makes it fail the strict schema.
        AlertCheck.model_validate_json(good("T2", arm))
        with pytest.raises(ValidationError):
            AlertCheck.model_validate_json(bad[arm])
    fake = FakeProvider(lambda n, arm, req: bad[arm] if n == "T2" else good(n, arm))
    assert run(world, fake) == 0
    recs = world.by_key()
    assert len(recs) == 12
    for arm in ("no_kb", "kb"):
        rec = recs[("T2", arm, 1)]
        assert (rec["verdict"], rec["reason"]) == ("likely_false_alarm", None)
        assert recs[("T3", arm, 1)]["reason"] is None
    kb_cited = recs[("T2", "kb", 1)]["cited"]
    assert [c["citation"] for c in kb_cited] == [retrieved_of("T2").items[0].citation]
    assert recs[("T2", "no_kb", 1)]["cited"] == []

    # --raw-out holds the answers as the fake gave them, with the key.
    lines = world.raw.read_text(encoding="utf-8").splitlines()
    for arm in ("no_kb", "kb"):
        expected = json.dumps({"episode_id": eid("T2"), "arm": arm, "run": 1, "raw_text": bad[arm]})
        assert lines.count(expected) == 1
    # N3 (KB-11t): the raw_text the runner wrote, read back from --raw-out, keeps the key.
    written = {(r["episode_id"], r["arm"], r["run"]): r["raw_text"] for r in map(json.loads, lines)}
    for arm in ("no_kb", "kb"):
        stored = written[(eid("T2"), arm, 1)]
        assert stored == bad[arm]
        assert "evidence_refs" in json.loads(stored)["checks"][0]

    meta = json.loads(world.meta.read_text(encoding="utf-8"))
    assert meta["answer_reading"] == run_ab.ANSWER_READING == "drop-unknown-check-keys.1"
    assert meta["dropped_check_keys"] == {
        arm: {"records": 1, "evidence_refs": 1, "other": 0, "not_schema": 1} for arm in ("no_kb", "kb")
    }
    err = capsys.readouterr().err.splitlines()
    for arm in ("no_kb", "kb"):
        assert f"dropped keys arm {arm}: evidence_refs 1, other 0, in 1 of 6 records; not schema 1" in err


def test_cap_reads_the_estimate_at_the_measured_factor(
    world: World, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, est = _plan_and_estimate(world)
    for name in ("no_kb", "kb", "total"):
        billed = est[name]["est_billed_input_tokens"]
        assert billed > 0
        assert est[name]["est_scaled_input_tokens"] == -(-billed * 162 // 100)
        assert est[name]["est_scaled_input_tokens"] > billed
    scaled, billed = est["total"]["est_scaled_input_tokens"], est["total"]["est_billed_input_tokens"]

    for cap in (scaled - 1, billed):
        fake = FakeProvider()
        monkeypatch.setattr(run_ab, "MAX_EST_INPUT_TOKENS", cap)
        assert run(world, fake) == 2
        err = capsys.readouterr().err
        assert f"MAX_EST_INPUT_TOKENS={cap}" in err
        assert f"{scaled} estimated input tokens at the measured factor exceed" in err
        assert fake.calls == []
        assert not world.verdicts.exists() and not world.meta.exists()

    fake = FakeProvider()
    monkeypatch.setattr(run_ab, "MAX_EST_INPUT_TOKENS", scaled)
    assert run(world, fake) == 0
    assert fake.calls == [(n, a) for n, a, _ in EXPECTED_PLAN]
    assert len(world.records()) == 12


def _pilot_plan(names: Sequence[str]) -> list[run_ab.Call]:
    return [run_ab.Call(eid(n), arm, 1) for n in names for arm in run_ab.ARMS]


def _records(plan: Sequence[run_ab.Call], reasons: dict[tuple[str, str], str | None] | None = None) -> list[dict[str, Any]]:
    """One record per planned call; reasons maps (episode name, arm) to its reason (default None)."""
    reasons = reasons or {}
    return [
        {
            "episode_id": c.episode_id, "arm": c.arm, "run": c.run, "verdict": "cannot_tell",
            "reason": reasons.get((NAME_OF[c.episode_id], c.arm)), "cited": [], "input_tokens": 1, "output_tokens": 1,
        }
        for c in plan
    ]


def test_pilot_form_check_rule() -> None:
    plan = _pilot_plan(PILOT_NAMES)
    assert len(plan) == 12
    check = run_ab.pilot_form_check

    assert check(plan, _records(plan)) == (True, [])
    one_each = {("Dt2", "kb"): "schema", ("Df1", "no_kb"): "schema"}
    assert check(plan, _records(plan, one_each)) == (True, [])

    passed, reasons = check(plan, _records(plan, {("Dt2", "kb"): "schema", ("Df1", "kb"): "schema"}))
    assert passed is False
    assert reasons == ["arm kb: 2 of 6 records lost to form"]
    assert not any("arm no_kb" in r for r in reasons)

    # Exactly one fifth: 1 of 5 per arm passes.
    five = _pilot_plan(PILOT_NAMES[:5])
    assert check(five, _records(five, {("Dt2", "kb"): "schema", ("Dt3", "no_kb"): "schema"})) == (True, [])

    for reason in run_ab.FORM_REASONS:
        assert check(plan, _records(plan, {("Dt2", "kb"): reason, ("Df1", "kb"): reason})) == (
            False,
            ["arm kb: 2 of 6 records lost to form"],
        )
    assert check(plan, _records(plan, {("Dt2", "kb"): "no_claim", ("Df1", "kb"): "no_claim"})) == (True, [])

    # A planned call without a record fails the check.
    without_one = [r for r in _records(plan) if (NAME_OF[r["episode_id"]], r["arm"]) != ("Du2", "no_kb")]
    assert len(without_one) == 11
    assert check(plan, without_one) == (False, ["1 planned calls have no record"])

    # Records of calls that are not planned are not counted.
    extra = _records(_pilot_plan(["T1", "T2"]), {("T1", "kb"): "schema", ("T2", "kb"): "schema"})
    assert check(plan, _records(plan) + extra) == (True, [])

    # An arm with no record fails: with its calls planned, and with no call of it planned.
    only_no_kb = [r for r in _records(plan) if r["arm"] == "no_kb"]
    assert check(plan, only_no_kb) == (False, ["arm kb: 0 of 0 records lost to form", "6 planned calls have no record"])
    no_kb_plan = [c for c in plan if c.arm == "no_kb"]
    assert check(no_kb_plan, only_no_kb) == (False, ["arm kb: 0 of 0 records lost to form"])


def test_pilot_prints_the_form_check_and_the_records_at_the_cap(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    def pilot(sub: str, respond: Responder | None = None, output_tokens: Callable[[str, str], int] | None = None) -> tuple[int, list[str]]:
        """A pilot run in its own directory: the exit code and the stdout lines."""
        (tmp_path / sub).mkdir()
        fake = FakeProvider(respond, output_tokens=output_tokens)
        code = run(World(tmp_path / sub), fake, "--pilot")
        assert {n for n, _ in fake.calls} == set(PILOT_NAMES)
        return code, capsys.readouterr().out.splitlines()

    # All answers valid.
    code, out = pilot("valid")
    assert code == 0
    assert "pilot form check: PASS" in out
    for arm in ("no_kb", "kb"):
        assert f"pilot arm {arm}: 0 of 6 records at the output cap of 4096 tokens" in out
    share = out.index("pilot arm kb: 0 of 6 records lost to form (0.0 %)")
    at_cap = out.index("pilot arm no_kb: 0 of 6 records at the output cap of 4096 tokens")
    assert share < at_cap < out.index("pilot form check: PASS") == len(out) - 1

    # Two kb answers lost to form: FAIL, and the exit code is unchanged.
    code, out = pilot("two_kb", lambda n, arm, req: "not json" if (n, arm) in {("Dt2", "kb"), ("Df1", "kb")} else good(n, arm))
    assert code == 0
    assert "pilot form check: FAIL (arm kb: 2 of 6 records lost to form)" in out
    assert "pilot form check: PASS" not in out

    # One lost answer in each arm: PASS.
    code, out = pilot("one_each", lambda n, arm, req: "not json" if (n, arm) in {("Dt2", "kb"), ("Df1", "no_kb")} else good(n, arm))
    assert code == 0
    assert "pilot form check: PASS" in out
    assert "pilot arm kb: 1 of 6 records lost to form (16.7 %)" in out

    # A failed call: exit 1, the FAIL line names the call without a record and comes before the calls-failed line.
    code, out = pilot("timeout", lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("Dt3", "no_kb") else good(n, arm))
    assert code == 1
    fail = [line for line in out if line.startswith("pilot form check: ")]
    assert fail == ["pilot form check: FAIL (1 planned calls have no record)"]
    assert out.index(fail[0]) < out.index("1 calls failed; run again with --resume")
    assert "pilot arm no_kb: 0 of 5 records at the output cap of 4096 tokens" in out

    # Records at the cap are counted (4095 is below it) and do not change the word.
    tokens = {("Dt2", "kb"): 4096, ("Du2", "kb"): 4096, ("Df1", "kb"): 4095, ("Dt3", "no_kb"): 4095}
    code, out = pilot("at_cap", output_tokens=lambda n, arm: tokens.get((n, arm), 50))
    assert code == 0
    assert "pilot arm kb: 2 of 6 records at the output cap of 4096 tokens" in out
    assert "pilot arm no_kb: 0 of 6 records at the output cap of 4096 tokens" in out
    assert "pilot form check: PASS" in out


def test_normal_run_prints_no_pilot_line(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    complete, failed, pilot = (tmp_path / s for s in ("complete", "failed", "pilot"))
    for d in (complete, failed, pilot):
        d.mkdir()
    # Every answer lost to form, so a pilot would print a FAIL line.
    lost = FakeProvider(lambda n, arm, req: "not json")
    assert run(World(complete), lost) == 0
    assert len(lost.calls) == 24
    out = capsys.readouterr().out.splitlines()
    assert not any(line.startswith("pilot") for line in out)

    # A normal run with a failed call prints its stdout line, and still no pilot line.
    fake = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else "not json")
    assert run(World(failed), fake) == 1
    out = capsys.readouterr().out.splitlines()
    assert out == ["1 calls failed; run again with --resume"]

    # The same answers in a pilot do print the pilot lines.
    assert run(World(pilot), FakeProvider(lambda n, arm, req: "not json"), "--pilot") == 0
    out = capsys.readouterr().out.splitlines()
    assert sum(line.startswith("pilot") for line in out) == 5
    assert "pilot form check: FAIL (arm no_kb: 6 of 6 records lost to form; arm kb: 6 of 6 records lost to form)" in out


# ---------------------------------------------------------------------------- KB-11q (ADR-074 section 7.1)


def test_planned_records_keeps_the_last_record_of_a_key() -> None:
    plan = _pilot_plan(["Dt2", "Dt3"])
    base = _records(plan)
    assert len(base) == 4
    other = _records(_pilot_plan(["T1"]))[0]  # a record of a call that is not planned
    later = dict(base[0], reason="schema")  # a second record of the key of base[0]
    records = [base[3], other, base[1], base[0], base[2], later]

    mine = run_ab._planned_records(plan, records)
    key = run_ab._key
    assert key(other) not in mine
    assert list(mine) == [key(base[3]), key(base[1]), key(base[0]), key(base[2])]
    assert len(mine) == 4
    assert mine[key(base[0])] is later
    assert mine[key(base[0])]["reason"] == "schema"
    for r in (base[1], base[2], base[3]):
        assert mine[key(r)] is r
    assert run_ab._planned_records(plan, []) == {}
    assert run_ab._planned_records(plan, [other]) == {}


def test_pilot_share_and_form_check_count_a_duplicated_record_once(capsys: pytest.CaptureFixture[str]) -> None:
    plan = _pilot_plan(PILOT_NAMES)
    assert len(plan) == 12
    twice = {("Dt2", "kb"), ("Df1", "kb")}

    def second(records: list[dict[str, Any]], reason: str | None) -> list[dict[str, Any]]:
        return [dict(r, reason=reason) for r in records if (NAME_OF[r["episode_id"]], r["arm"]) in twice]

    # One valid record per planned call, then a later `schema` record for (Dt2, kb) and (Df1, kb).
    valid = _records(plan)
    records = valid + second(valid, "schema")
    assert len(records) == 14
    assert run_ab._form_counts(plan, records) == {"no_kb": (0, 6), "kb": (2, 6)}
    assert list(run_ab._form_counts(plan, records)) == list(run_ab.ARMS)

    run_ab._form_share(plan, records)
    assert capsys.readouterr().out.splitlines() == [
        "pilot arm no_kb: 0 of 6 records lost to form (0.0 %)",
        "pilot arm kb: 2 of 6 records lost to form (33.3 %)",
    ]
    assert run_ab.pilot_form_check(plan, records) == (False, ["arm kb: 2 of 6 records lost to form"])
    run_ab._print_pilot_check(plan, records)
    assert capsys.readouterr().out.splitlines() == [
        "pilot arm no_kb: 0 of 6 records at the output cap of 4096 tokens",
        "pilot arm kb: 0 of 6 records at the output cap of 4096 tokens",
        "pilot form check: FAIL (arm kb: 2 of 6 records lost to form)",
    ]

    # The other way round: the first records are `schema`, the later ones valid; the last record counts.
    first_lost = _records(plan, dict.fromkeys(twice, "schema"))
    records = first_lost + second(first_lost, None)
    assert len(records) == 14
    assert run_ab._form_counts(plan, records) == {"no_kb": (0, 6), "kb": (0, 6)}
    run_ab._form_share(plan, records)
    assert capsys.readouterr().out.splitlines() == [
        "pilot arm no_kb: 0 of 6 records lost to form (0.0 %)",
        "pilot arm kb: 0 of 6 records lost to form (0.0 %)",
    ]
    assert run_ab.pilot_form_check(plan, records) == (True, [])
    run_ab._print_pilot_check(plan, records)
    assert capsys.readouterr().out.splitlines()[-1] == "pilot form check: PASS"


WAIT_WARNING = (
    "warning: a dead connection looks like a long silent wait: up to 240 s per request, 3 requests per call, "
    "and the run stops itself only after 3 failed calls in a row, about 36 minutes"
)


def test_wait_warning_is_built_from_the_constants(monkeypatch: pytest.MonkeyPatch) -> None:
    assert run_ab._wait_warning() == WAIT_WARNING

    monkeypatch.setattr(run_ab, "TIMEOUT_SECONDS", 60.0)
    monkeypatch.setattr(run_ab, "MAX_RETRIES", 1)
    monkeypatch.setattr(run_ab, "MAX_CONSECUTIVE_FAILED", 2)
    line = run_ab._wait_warning()
    assert line.startswith("warning: a dead connection looks like a long silent wait: ")
    assert "up to 60 s per request, 2 requests per call" in line
    assert "after 2 failed calls in a row" in line
    assert line.endswith("about 4 minutes")

    monkeypatch.undo()
    monkeypatch.setattr(run_ab, "TIMEOUT_SECONDS", 50.0)
    line = run_ab._wait_warning()
    assert "up to 50 s per request, 3 requests per call" in line
    assert "after 3 failed calls in a row" in line
    assert line.endswith("about 8 minutes")  # 50 * 3 * 3 / 60 = 7.5, rounded up


def test_live_run_prints_the_wait_warning_once_before_the_first_call(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    line = run_ab._wait_warning()
    assert line == WAIT_WARNING

    def no_warning_on_stdout(out: str) -> None:
        assert not any(x.startswith("warning") for x in out.splitlines())

    # A normal run: the line is on stderr before the first provider call, with the meta written.
    (tmp_path / "normal").mkdir()
    normal = World(tmp_path / "normal")
    seen: list[tuple[str, str, bool]] = []

    def respond(name: str, arm: str, req: LlmRequest) -> str:
        if not seen:
            early = capsys.readouterr()
            seen.append((early.out, early.err, normal.meta.exists()))
        return good(name, arm)

    fake = FakeProvider(respond)
    assert run(normal, fake) == 0
    assert len(fake.calls) == 12 and len(seen) == 1
    early_out, early_err, meta_existed = seen[0]
    assert early_err.splitlines().count(line) == 1
    assert meta_existed is True
    rest = capsys.readouterr()
    assert (early_err + rest.err).splitlines().count(line) == 1
    no_warning_on_stdout(early_out + rest.out)

    # A pilot run in another directory.
    (tmp_path / "pilot").mkdir()
    fake = FakeProvider()
    assert run(World(tmp_path / "pilot"), fake, "--pilot") == 0
    assert len(fake.calls) == 12
    got = capsys.readouterr()
    assert got.err.splitlines().count(line) == 1
    no_warning_on_stdout(got.out)

    # A run with one failed call, then its --resume: once each.
    (tmp_path / "resume").mkdir()
    resumed = World(tmp_path / "resume")
    _first_run_with_one_failed_call(resumed)
    got = capsys.readouterr()
    assert got.err.splitlines().count(line) == 1
    no_warning_on_stdout(got.out)
    fake = FakeProvider()
    assert run(resumed, fake, "--resume") == 0
    assert fake.calls == [("T2", "kb")]
    got = capsys.readouterr()
    assert got.err.splitlines().count(line) == 1
    no_warning_on_stdout(got.out)

    # A dry run prints it in neither stream.
    (tmp_path / "dry").mkdir()
    fake = FakeProvider()
    assert run(World(tmp_path / "dry"), fake, "--dry-run") == 0
    got = capsys.readouterr()
    assert got.out.strip()  # the dry run printed its estimate
    assert line not in got.out and line not in got.err
    assert fake.calls == []

    # A run refused because KB_EVAL_LIVE is unset prints it in neither stream.
    (tmp_path / "refused").mkdir()
    monkeypatch.delenv(run_ab.LIVE_ENV)
    fake = FakeProvider()
    assert run(World(tmp_path / "refused"), fake) == run_ab.EXIT_REFUSED
    got = capsys.readouterr()
    assert got.err.startswith("refused: ")
    assert line not in got.out and line not in got.err
    assert fake.calls == []


# ---------------------------------------------------------------------------- KB-11s (ADR-075 D1 to D5)


A_CITATION = RESULT_0.items[0].citation  # pb-reviewed@1
B_CITATION = RESULT_0.items[2].citation  # fp-third@1


def _doc(
    verdict: str = "likely_false_alarm",
    claims: Sequence[dict[str, Any]] = (),
    checks: Sequence[Any] = (),
    **top: Any,
) -> str:
    """An answer built key by key, so a test can put any key on any item."""
    return json.dumps({"verdict": verdict, "claims": list(claims), "checks": list(checks), "kb_gap": None, **top})


def _claim(chunk_ids: Sequence[str] = (), refs: Sequence[str] = ("ev1",), text: str = "The level stays flat.", **extra: Any) -> dict[str, Any]:
    return {"text": text, "chunk_ids": list(chunk_ids), "evidence_refs": list(refs), **extra}


def _check(chunk_ids: Sequence[str] = (), text: str = "Look at the vent.", **extra: Any) -> dict[str, Any]:
    return {"text": text, "chunk_ids": list(chunk_ids), **extra}


def _meta(world: World) -> dict[str, Any]:
    return json.loads(world.meta.read_text(encoding="utf-8"))


def _zero() -> dict[str, int]:
    return {"evidence_refs": 0, "other": 0}


def test_drop_unknown_check_keys_rule() -> None:
    drop = run_ab.drop_unknown_check_keys
    assert list(inspect.signature(drop).parameters) == ["raw_text"]
    assert run_ab.DROPPED_NAMED == ("evidence_refs",) and run_ab.DROPPED_OTHER == "other"

    # A valid answer comes back as the very same string, with both counts zero.
    valid = good("T2", "kb")
    text, counts = drop(valid)
    assert text is valid
    assert counts == _zero()

    # Two check items with evidence_refs, one of them also with `note`.
    original = {
        "verdict": "likely_false_alarm",
        "claims": [_claim(["c@1"], ["ev1", "ev2"])],
        "checks": [
            _check(["c@1"], text="first", evidence_refs=["ev1"]),
            _check(["d@1"], text="second", evidence_refs=["ev2", "ev3"], note="n"),
            _check(["e@1"], text="third"),
        ],
        "kb_gap": "gap",
    }
    raw = json.dumps(original)
    with pytest.raises(ValidationError):
        AlertCheck.model_validate_json(raw)
    text, counts = drop(raw)
    assert counts == {"evidence_refs": 2, "other": 1}
    expected = json.loads(raw)
    del expected["checks"][0]["evidence_refs"]
    del expected["checks"][1]["evidence_refs"]
    del expected["checks"][1]["note"]
    assert json.loads(text) == expected
    assert json.loads(text) != original
    AlertCheck.model_validate_json(text)

    # An unknown key on a claim item, or at the top level, is left; the answer still fails the schema.
    for unchanged in (
        _doc(claims=[_claim(["c@1"], note="x")], checks=[_check(["c@1"])]),
        _doc(claims=[_claim(["c@1"])], checks=[_check(["c@1"])], extra_top="x"),
    ):
        text, counts = drop(unchanged)
        assert text is unchanged
        assert counts == _zero()
        with pytest.raises(ValidationError):
            AlertCheck.model_validate_json(text)

    # Not JSON, not an object, no `checks`, `checks` not a list, items that are not objects.
    for other in ("not json", "[]", "{}", json.dumps({"checks": "x"}), json.dumps({"checks": ["a", 1]})):
        text, counts = drop(other)
        assert text is other
        assert counts == _zero()

    # A check item with an unknown key that lacks chunk_ids loses the key, is counted, and still fails.
    lacking = _doc(claims=[_claim(["c@1"])], checks=[{"text": "t", "evidence_refs": ["ev1"]}])
    text, counts = drop(lacking)
    assert counts == {"evidence_refs": 1, "other": 0}
    assert json.loads(text)["checks"] == [{"text": "t"}]
    with pytest.raises(ValidationError):
        AlertCheck.model_validate_json(text)

    # The kept keys are the fields of Check, read from the model.
    fields = list(Check.model_fields)
    assert fields
    assert "evidence_refs" not in fields
    item_doc = {name: f"value of {name}" for name in fields}
    full = json.dumps({"checks": [{**item_doc, "zz": 1, "evidence_refs": []}]})
    text, counts = drop(full)
    assert counts == {"evidence_refs": 1, "other": 1}
    assert json.loads(text)["checks"] == [item_doc]
    assert list(json.loads(text)["checks"][0]) == fields


def test_a_dropped_key_is_never_a_citation_and_never_support(world: World, live: None) -> None:
    retrieved = {i.citation for i in retrieved_of("T2").items}
    # Both A and B are in the retrieved set of T2 and T3, so B would be listed if it were read.
    assert A_CITATION != B_CITATION and {A_CITATION, B_CITATION} <= retrieved
    assert retrieved_of("T3") is retrieved_of("T2")
    t4 = retrieved_of("T4").items[0].citation
    answers = {
        # (1) kb: a citation under an unknown key of a check is not read.
        ("T2", "kb"): _doc(
            claims=[_claim([A_CITATION])],
            checks=[_check([A_CITATION], evidence_refs=["ev999"], citations=[B_CITATION])],
        ),
        # (2) kb: a check with an empty chunk_ids list is still uncited, whatever another key holds.
        ("T3", "kb"): _doc(claims=[_claim([A_CITATION])], checks=[_check([], sources=[A_CITATION])]),
        # (3) no_kb: a citation under an unknown key of a check is not a citation.
        ("T2", "no_kb"): _doc(claims=[_claim()], checks=[_check([], citations=[A_CITATION])]),
        # (4) both arms: an unknown ref in a claim is still unknown_evidence_ref.
        ("T3", "no_kb"): _doc(claims=[_claim([], ["ev999"])], checks=[_check([], evidence_refs=["ev1"])]),
        ("T4", "kb"): _doc(claims=[_claim([t4], ["ev999"])], checks=[_check([t4], evidence_refs=["ev1"])]),
        # (5) a second schema fault (an unknown key on a claim) stays schema.
        ("T4", "no_kb"): _doc(claims=[_claim(note="x")], checks=[_check([], evidence_refs=["ev1"])]),
    }
    for raw in answers.values():
        with pytest.raises(ValidationError):
            AlertCheck.model_validate_json(raw)
    fake = FakeProvider(lambda n, arm, req: answers.get((n, arm)) or good(n, arm))
    assert run(world, fake) == 0
    recs = world.by_key()
    assert len(recs) == 12

    one = recs[("T2", "kb", 1)]
    assert (one["verdict"], one["reason"]) == ("likely_false_alarm", None)
    assert [c["citation"] for c in one["cited"]] == [A_CITATION]
    assert B_CITATION not in json.dumps(one)
    assert (recs[("T3", "kb", 1)]["verdict"], recs[("T3", "kb", 1)]["reason"]) == ("cannot_tell", "uncited_claim")
    three = recs[("T2", "no_kb", 1)]
    assert (three["verdict"], three["reason"], three["cited"]) == ("likely_false_alarm", None, [])
    for key in (("T3", "no_kb", 1), ("T4", "kb", 1)):
        assert (recs[key]["verdict"], recs[key]["reason"]) == ("cannot_tell", "unknown_evidence_ref")
    five = recs[("T4", "no_kb", 1)]
    assert (five["verdict"], five["reason"], five["cited"]) == ("cannot_tell", "schema", [])

    # T3 is repeated: run 2 gets the same answers as run 1 and the same records.
    for arm in ("no_kb", "kb"):
        assert {k: recs[("T3", arm, 2)][k] for k in ("verdict", "reason")} == {
            k: recs[("T3", arm, 1)][k] for k in ("verdict", "reason")
        }
    # no_kb: T2 (other 1, kept), T3 twice (evidence_refs 1, unknown_evidence_ref), T4 (evidence_refs 1, schema).
    # kb: T2 (evidence_refs 1, other 1), T3 twice (other 1), T4 (evidence_refs 1); none is schema.
    assert _meta(world)["dropped_check_keys"] == {
        "no_kb": {"records": 4, "evidence_refs": 3, "other": 1, "not_schema": 3},
        "kb": {"records": 4, "evidence_refs": 2, "other": 3, "not_schema": 4},
    }


def test_other_dropped_key_names_are_written_nowhere(world: World, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    name = "SECRETKEYNAME77"
    doc = json.loads(good("T2", "kb"))
    doc["checks"][0][name] = ["x"]
    odd = json.dumps(doc)
    fake = FakeProvider(lambda n, arm, req: odd if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, fake) == 0
    rec = world.by_key()[("T2", "kb", 1)]
    assert (rec["verdict"], rec["reason"]) == ("likely_false_alarm", None)
    dropped = _meta(world)["dropped_check_keys"]
    assert dropped["kb"] == {"records": 1, "evidence_refs": 0, "other": 1, "not_schema": 1}
    assert dropped["no_kb"] == {"records": 0, "evidence_refs": 0, "other": 0, "not_schema": 0}
    assert name in world.raw.read_text(encoding="utf-8")
    for path in (world.verdicts, world.meta):
        text = path.read_text(encoding="utf-8")
        assert text and name not in text
    out, err = capsys.readouterr()
    assert "dropped keys arm kb: evidence_refs 0, other 1, in 1 of 6 records; not schema 1" in err.splitlines()
    assert name not in out and name not in err


def test_m5_sheet_holds_the_claims_of_an_answer_with_a_dropped_check_key(
    world: World, live: None, tmp_path: Path
) -> None:
    value = "DROPPEDVALUE55"
    citation = retrieved_of("T2").items[0].citation
    t2_kb = _doc(
        claims=[_claim([citation], ["ev1"], text="claim of T2 kb")],
        checks=[_check([citation], evidence_refs=[value])],
    )
    with pytest.raises(ValidationError):
        AlertCheck.model_validate_json(t2_kb)
    fake = FakeProvider(lambda n, arm, req: t2_kb if (n, arm) == ("T2", "kb") else good(n, arm, text=f"claim of {n} {arm}"))
    assert run(world, fake, "--m5-sheet", str(world.sheet)) == 0
    assert world.by_key()[("T2", "kb", 1)]["reason"] is None
    sheet = world.sheet.read_text(encoding="utf-8")
    assert sheet.splitlines()[0].startswith("4 valid claims of arm kb, run 1 existed")
    assert "claim of T2 kb" in sheet
    assert value not in sheet
    assert value in world.raw.read_text(encoding="utf-8")
    for path in (world.verdicts, world.meta):
        text = path.read_text(encoding="utf-8")
        assert text and value not in text

    # m5_claims on files of the _m5_files kind: the record kept after a drop gives its claims.
    sub = tmp_path / "m5"
    sub.mkdir()
    verdicts, raw = sub / "v.jsonl", sub / "r.jsonl"
    rows = [("E00", t2_kb), ("E01", answer("likely_false_alarm", claims=[("VALID E01", [citation], ["ev1"])]))]
    vlines, rlines = [], []
    for episode, text in rows:
        key = {"episode_id": episode, "arm": "kb", "run": 1}
        vlines.append(json.dumps({**key, "verdict": "likely_false_alarm", "reason": None, "cited": [],
                                  "input_tokens": 1, "output_tokens": 1}))
        rlines.append(json.dumps({**key, "raw_text": text}))
    verdicts.write_text("\n".join(vlines) + "\n")
    raw.write_text("\n".join(rlines) + "\n")
    claims = run_ab.m5_claims(verdicts, raw)
    assert [(e, p, c.text) for e, p, c in claims] == [("E00", 0, "claim of T2 kb"), ("E01", 0, "VALID E01")]
    assert claims[0][2].chunk_ids == [citation]


def test_dropped_counts_cover_every_segment_of_a_resumed_run(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[tuple[str, str], int] = {}

    def first_respond(n: str, arm: str, req: LlmRequest) -> str | BaseException:
        if (n, arm) == ("T2", "kb"):
            return LlmTimeout("slow")
        seen[(n, arm)] = seen.get((n, arm), 0) + 1
        # Only the first answer of T1 in each arm (run 1) carries the key.
        if n == "T1" and seen[(n, arm)] == 1:
            return _with_evidence_refs_under_checks(n, arm)
        return good(n, arm)

    assert run(world, FakeProvider(first_respond)) == 1
    assert len(world.records()) == 11
    assert _meta(world)["dropped_check_keys"] == {
        arm: {"records": 1, "evidence_refs": 1, "other": 0, "not_schema": 1} for arm in ("no_kb", "kb")
    }
    capsys.readouterr()

    second = FakeProvider(lambda n, arm, req: _with_evidence_refs_under_checks(n, arm))
    assert run(world, second, "--resume") == 0
    assert second.calls == [("T2", "kb")]
    assert _meta(world)["dropped_check_keys"] == {
        "no_kb": {"records": 1, "evidence_refs": 1, "other": 0, "not_schema": 1},
        "kb": {"records": 2, "evidence_refs": 2, "other": 0, "not_schema": 2},
    }
    err = capsys.readouterr().err.splitlines()
    assert "dropped keys arm kb: evidence_refs 2, other 0, in 2 of 6 records; not schema 2" in err
    assert "dropped keys arm no_kb: evidence_refs 1, other 0, in 1 of 6 records; not schema 1" in err


def test_strict_answers_report_zero_dropped_keys(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    zero = {"records": 0, "evidence_refs": 0, "other": 0, "not_schema": 0}
    (tmp_path / "live").mkdir()
    w = World(tmp_path / "live")
    early: list[dict[str, Any]] = []

    def respond(name: str, arm: str, req: LlmRequest) -> str:
        if not early:
            early.append(_meta(w))
        return good(name, arm)

    assert run(w, FakeProvider(respond)) == 0
    assert len(early) == 1
    assert early[0]["answer_reading"] == run_ab.ANSWER_READING
    assert early[0]["dropped_check_keys"] == {arm: zero for arm in run_ab.ARMS}
    meta = _meta(w)
    assert meta["answer_reading"] == run_ab.ANSWER_READING
    assert meta["dropped_check_keys"] == {arm: zero for arm in run_ab.ARMS}
    assert list(meta)[-5:] == ["stopped", "answer_reading", "dropped_check_keys", "form_retry_rule", "form_retry"]
    out, err = capsys.readouterr()
    assert out == ""
    lines = [line for line in err.splitlines() if line.startswith("dropped keys")]
    assert lines == [
        f"dropped keys arm {arm}: evidence_refs 0, other 0, in 0 of 6 records; not schema 0" for arm in run_ab.ARMS
    ]

    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "dry").mkdir()
    assert run(World(tmp_path / "dry"), FakeProvider(), "--dry-run") == 0
    out, err = capsys.readouterr()
    assert out.strip()
    for stream in (out, err):
        assert not any(line.startswith("dropped keys") for line in stream.splitlines())


def test_pilot_passes_when_every_no_kb_answer_has_evidence_refs_under_checks(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeProvider(
        lambda n, arm, req: _with_evidence_refs_under_checks(n, arm) if arm == "no_kb" else good(n, arm)
    )
    assert run(world, fake, "--pilot") == 0
    assert {n for n, _ in fake.calls} == set(PILOT_NAMES) and len(fake.calls) == 12
    out = capsys.readouterr().out.splitlines()
    assert "pilot arm no_kb: 0 of 6 records lost to form (0.0 %)" in out
    assert "pilot form check: PASS" in out
    assert sum(line.startswith("pilot") for line in out) == 5
    dropped = _meta(world)["dropped_check_keys"]
    assert dropped["no_kb"] == {"records": 6, "evidence_refs": 6, "other": 0, "not_schema": 6}
    assert dropped["kb"]["records"] == 0


# ---------------------------------------------------------------------------- KB-11t (ADR-075 section 10)


class _AnthropicFakeClient:
    """A client object for the REAL AnthropicProvider: ``messages.create`` answers by (episode, arm).

    ``reply(name, arm)`` gives the content blocks of the message. No network: the provider calls only this.
    """

    def __init__(self: _AnthropicFakeClient, reply: Callable[[str, str], list[Any]]) -> None:
        self.reply = reply
        self.calls: list[tuple[str, str]] = []
        self.messages = types.SimpleNamespace(create=self._create)

    async def _create(self: _AnthropicFakeClient, **kwargs: Any) -> Any:
        arm = "kb" if run_ab.KB_TAIL in kwargs["system"] else "no_kb"
        doc = json.loads(kwargs["messages"][0]["content"])
        onset = datetime.fromisoformat(doc["episode"]["onset"]).astimezone(UTC)
        name = NAME_OF[f"humidity|{onset.isoformat()}"]
        self.calls.append((name, arm))
        content = self.reply(name, arm)
        tool = any(b.type == "tool_use" for b in content)
        return types.SimpleNamespace(
            content=content,
            usage=types.SimpleNamespace(input_tokens=900, output_tokens=40),
            model="fake-client-model",
            stop_reason="tool_use" if tool else "end_turn",
        )


def _text_block(text: str) -> Any:
    return types.SimpleNamespace(type="text", text=text)


def _tool_use_block(doc: Any) -> Any:
    return types.SimpleNamespace(type="tool_use", id="toolu_fake", name="answer", input=doc)


NOT_VALIDATED = "not a validated tool answer:"


def test_text_only_answer_is_schema_with_or_without_an_unknown_check_key(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-075 section 10.1 (N1): an answer the provider returns as text is schema; tool input gets the drop rule."""
    texts = {(n, arm): _with_evidence_refs_under_checks(n, arm) if n == "T4" else good(n, arm)
             for n in ("T3", "T4") for arm in ("no_kb", "kb")}
    # T3's text is a valid AlertCheck: only the way it came (text, not tool input) makes it schema.
    for arm in ("no_kb", "kb"):
        AlertCheck.model_validate_json(texts[("T3", arm)])
        with pytest.raises(ValidationError):
            AlertCheck.model_validate_json(texts[("T4", arm)])

    def reply(name: str, arm: str) -> list[Any]:
        if name == "T2":
            return [_tool_use_block(json.loads(_with_evidence_refs_under_checks("T2", arm)))]
        if name in ("T3", "T4"):
            return [_text_block(texts[(name, arm)])]
        return [_tool_use_block(json.loads(good(name, arm)))]

    client = _AnthropicFakeClient(reply)
    provider = AnthropicProvider(api_key=None, model="fake-anthropic-model", client=client)
    assert run(world, provider) == 0  # type: ignore[arg-type]
    assert len(client.calls) == 18
    recs = world.by_key()
    assert len(recs) == 12
    for arm in ("no_kb", "kb"):
        t2 = recs[("T2", arm, 1)]
        assert (t2["verdict"], t2["reason"]) == ("likely_false_alarm", None)
        assert recs[("T1", arm, 1)]["reason"] is None
        for key in (("T4", arm, 1), ("T3", arm, 1), ("T3", arm, 2)):
            rec = recs[key]
            assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "schema", [])
            assert (rec["input_tokens"], rec["output_tokens"]) == (900, 40)

    written = {
        (r["episode_id"], r["arm"], r["run"]): r["raw_text"]
        for r in map(json.loads, world.raw.read_text(encoding="utf-8").splitlines())
    }
    for arm in ("no_kb", "kb"):
        assert written[(eid("T4"), arm, 1)] == texts[("T4", arm)]

    out, err = capsys.readouterr()
    assert out == ""
    lines = err.splitlines()
    for arm in ("no_kb", "kb"):
        assert f"{NOT_VALIDATED} {eid('T4')} arm {arm} run 1; stored as schema" in lines
    flagged = [line for line in lines if line.startswith(NOT_VALIDATED)]
    assert len(flagged) == 6
    assert sum(eid("T4") in line for line in flagged) == 2
    assert sum(eid("T3") in line for line in flagged) == 4
    assert not any(eid("T2") in line or eid("T1") in line for line in flagged)

    assert _meta(world)["dropped_check_keys"] == {
        arm: {"records": 2, "evidence_refs": 2, "other": 0, "not_schema": 1} for arm in ("no_kb", "kb")
    }


class _OneAnswerProvider:
    name = "fake"

    def __init__(self: _OneAnswerProvider, raw_text: str) -> None:
        self.raw_text = raw_text

    async def complete(self: _OneAnswerProvider, req: LlmRequest) -> LlmResponse:
        return LlmResponse(parsed=None, raw_text=self.raw_text, provider="fake", model="fake-model-1",
                           input_tokens=10, output_tokens=5, latency_ms=1)


def test_only_the_gateways_validation_failure_gets_the_drop_rule(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-075 section 10.1: the origin is told by an exact match on the gateway's message; fails closed."""
    # (a) The real gateway's message for an answer that fails AlertCheck, on a request built like run_ab's.
    req = LlmRequest(
        task=run_ab.TASK,
        system=run_ab.system_prompt("kb", retrieved_of("T2")),
        evidence=pack("T2"),
        output_schema=AlertCheck,
        max_output_tokens=run_ab.MAX_OUTPUT_TOKENS,
        timeout_s=run_ab.TIMEOUT_SECONDS,
    )
    gw = LlmGateway(LlmSettings.from_env({"LLM_ENABLED": "1"}), provider=_OneAnswerProvider(
        _with_evidence_refs_under_checks("T2", "kb")))
    with pytest.raises(LlmSchemaError) as caught:
        asyncio.run(gw.complete(req, tenant_id=TENANT, greenhouse_id=GREENHOUSE))
    assert caught.value.raw_text == _with_evidence_refs_under_checks("T2", "kb")
    assert run_ab._rejected_by_validation(caught.value) is True

    # (b) The provider's message, an empty one and two near misses are read strictly.
    for message in (
        "provider returned no structured answer",
        "",
        "answer does not match Check",
        "answer does not match AlertCheck.",
    ):
        assert run_ab._rejected_by_validation(LlmSchemaError(message)) is False

    # (c) Another message with an unknown check key in raw_text: schema, the exception's tokens, no message.
    capsys.readouterr()
    secret = "some other message"
    bad = {arm: _with_evidence_refs_under_checks("T2", arm) for arm in ("no_kb", "kb")}

    def respond(n: str, arm: str, req: LlmRequest) -> str | BaseException:
        if n == "T2":
            return LlmSchemaError(secret, raw_text=bad[arm], model="fake-model-1", input_tokens=1234, output_tokens=56)
        return good(n, arm)

    assert run(world, FakeProvider(respond)) == 0
    recs = world.by_key()
    assert len(recs) == 12
    for arm in ("no_kb", "kb"):
        rec = recs[("T2", arm, 1)]
        assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "schema", [])
        assert (rec["input_tokens"], rec["output_tokens"]) == (1234, 56)
    lines = world.raw.read_text(encoding="utf-8").splitlines()
    for arm in ("no_kb", "kb"):
        # ADR-076 section 4.2: the answer is schema below the cap, so it was retried with the same exception.
        attempt_two = {
            "episode_id": eid("T2"), "arm": arm, "run": 1, "raw_text": bad[arm], "attempt": 2,
            "first_try_input_tokens": 1234, "first_try_output_tokens": 56,
        }
        assert lines.count(json.dumps(attempt_two)) == 1
    out, err = capsys.readouterr()
    for path in (world.verdicts, world.meta):
        text = path.read_text(encoding="utf-8")
        assert text and secret not in text
    assert err and secret not in err
    assert secret not in out
    for arm in ("no_kb", "kb"):
        assert f"{NOT_VALIDATED} {eid('T2')} arm {arm} run 1; stored as schema" in err.splitlines()


def _first_run_then_torn_line(world: World) -> str:
    """A run whose T4 answers lose evidence_refs and whose call (T2, kb) times out; then a raw line torn
    without a newline is appended to --raw-out. Returns the torn fragment."""

    def respond(n: str, arm: str, req: LlmRequest) -> str | BaseException:
        if (n, arm) == ("T2", "kb"):
            return LlmTimeout("slow")
        if n == "T4":
            return _with_evidence_refs_under_checks(n, arm)
        return good(n, arm)

    assert run(world, FakeProvider(respond)) == 1
    assert _meta(world)["dropped_check_keys"] == {
        arm: {"records": 1, "evidence_refs": 1, "other": 0, "not_schema": 1} for arm in ("no_kb", "kb")
    }
    torn = json.dumps({"episode_id": eid("T2"), "arm": "kb", "run": 1, "raw_text": good("T2", "kb")})[:25]
    before = world.raw.read_text(encoding="utf-8")
    assert before.endswith("\n")
    with open(world.raw, "a", encoding="utf-8") as f:
        f.write(torn)
    return torn


def _parses(line: str) -> bool:
    try:
        json.loads(line)
    except ValueError:
        return False
    return True


def test_torn_raw_line_is_skipped_and_the_resumed_run_keeps_its_meta_counts_and_sheet(
    world: World, live: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-075 section 10.2 (N2): a torn raw line is skipped and reported; the meta and the sheet are written."""
    capsys.readouterr()
    torn = _first_run_then_torn_line(world)
    first_err = capsys.readouterr().err.splitlines()
    assert not any(line.startswith("raw-out:") for line in first_err)

    citation = retrieved_of("T2").items[0].citation
    t2_kb = _doc(
        claims=[_claim([citation], ["ev1"], text="claim of T2 kb")],
        checks=[_check([citation], evidence_refs=["ev1"])],
    )
    second = FakeProvider(lambda n, arm, req: t2_kb if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, second, "--resume", "--m5-sheet", str(world.sheet)) == 0
    assert second.calls == [("T2", "kb")]
    meta = _meta(world)
    assert isinstance(meta["ended_utc"], str)
    assert meta["calls"]["kb"] == {"planned": 6, "recorded": 6, "failed": 0}
    assert meta["dropped_check_keys"]["kb"]["records"] == 2
    assert meta["dropped_check_keys"]["no_kb"]["records"] == 1
    err = capsys.readouterr().err
    assert err.splitlines().count("raw-out: skipped lines that are not JSON: 1") == 1
    assert "is not JSON" not in err

    lines = [line for line in world.raw.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert [line for line in lines if not _parses(line)] == [torn]
    last = json.loads(lines[-1])
    assert (last["episode_id"], last["arm"], last["run"]) == (eid("T2"), "kb", 1)
    assert last["raw_text"] == t2_kb

    sheet = world.sheet.read_text(encoding="utf-8")
    assert sheet.splitlines()[0].startswith("4 valid claims of arm kb, run 1 existed")
    assert "claim of T2 kb" in sheet

    # read_raw_records directly: whole lines kept, a torn line and a non-object counted, blanks ignored.
    raw = tmp_path / "direct.jsonl"
    one, two = {"episode_id": "E1", "arm": "kb", "run": 1, "raw_text": "a"}, {"episode_id": "E2", "arm": "kb", "run": 1, "raw_text": "b"}
    raw.write_text("\n".join([json.dumps(one), json.dumps(two)[:12], "", "[1]", json.dumps(two)]) + "\n", encoding="utf-8")
    assert run_ab.read_raw_records(raw) == ([one, two], 2)
    assert run_ab.read_raw_records(tmp_path / "missing.jsonl") == ([], 0)


def test_torn_raw_line_does_not_replace_the_real_refusal(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """ADR-075 section 10.2 (N2): with a torn raw line the operator still sees the real refusal."""
    _first_run_then_torn_line(world)
    capsys.readouterr()
    second = FakeProvider(lambda n, arm, req: EgressViolation("email") if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(world, second, "--resume") == run_ab.EXIT_REFUSED == 2
    err = capsys.readouterr().err
    assert "egress violation" in err
    assert "is not JSON" not in err
    assert isinstance(_meta(world)["ended_utc"], str)


# ---------------------------------------------------------------------------- KB-11u (ADR-076): one form retry

FIRST_TRY_MARKER = "FIRSTTRY77"


def _pilot3_shape(marker: str = FIRST_TRY_MARKER) -> str:
    """The third pilot's lost answer: ``claims`` is one string holding broken JSON, and ``checks`` is missing."""
    broken = '[{"text": "' + marker + ' the level stays flat", "chunk_ids": ["pb-reviewed@1"], "evidence_refs": ["ev1"'
    return json.dumps({"verdict": "likely_false_alarm", "claims": broken, "kb_gap": None})


def _by_attempt(answers: dict[tuple[str, str], Sequence[str | BaseException]]) -> Responder:
    """The n-th provider request of (episode name, arm) gets answers[key][n - 1]; every other request good(...)."""
    seen: dict[tuple[str, str], int] = {}

    def respond(name: str, arm: str, req: LlmRequest) -> str | BaseException:
        i = seen.get((name, arm), 0)
        seen[(name, arm)] = i + 1
        seq = answers.get((name, arm), ())
        return seq[i] if i < len(seq) else good(name, arm)

    return respond


def _input_tokens_of(fake: FakeProvider, name: str, arm: str, nth: int = 1) -> int:
    """FakeProvider's input_tokens for the nth request of (name, arm): 1000 + its position in fake.calls."""
    positions = [i for i, c in enumerate(fake.calls, start=1) if c == (name, arm)]
    assert len(positions) >= nth
    return 1000 + positions[nth - 1]


def _raw_lines(world: World) -> list[str]:
    return [line for line in world.raw.read_text(encoding="utf-8").splitlines() if line.strip()]


def _raw_of(world: World, name: str, arm: str, run_no: int = 1) -> list[str]:
    """The raw lines of one key, in file order, as written."""
    out = []
    for line in _raw_lines(world):
        doc = json.loads(line)
        if (doc["episode_id"], doc["arm"], doc["run"]) == (eid(name), arm, run_no):
            out.append(line)
    return out


def _ids(name: str, arm: str, run_no: int = 1) -> dict[str, Any]:
    return {"episode_id": eid(name), "arm": arm, "run": run_no}


def _form_line(arm: str, f: int, n: int, r: int, x: int, b: int, lost: int, i: int, o: int) -> str:
    return (
        f"form retry arm {arm}: first try lost {f} of {n}, retries {r} (failed {x}, not made for the budget {b}), "
        f"final lost {lost} of {n}; first-try tokens input {i}, output {o}"
    )


def _no_retry(records: int, lost: int = 0) -> dict[str, int]:
    return {
        "records": records, "retries": 0, "retry_failed": 0, "budget_skipped": 0, "final_lost": lost,
        "first_try_lost": lost, "first_try_input_tokens": 0, "first_try_output_tokens": 0,
    }


def test_schema_answer_is_retried_once_with_the_identical_request_in_both_arms(
    world: World, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    first = _pilot3_shape()
    with pytest.raises(ValidationError):
        AlertCheck.model_validate_json(first)
    assert list(inspect.signature(run_ab.wants_form_retry).parameters) == ["reason", "output_tokens"]

    fake = FakeProvider(_by_attempt({("T2", "no_kb"): [first], ("T2", "kb"): [first]}))
    assert run(world, fake) == 0

    # Each T2 call asked twice in a row, every other call once: 12 planned + 2 retries.
    expected_calls: list[tuple[str, str]] = []
    for n, a, _ in EXPECTED_PLAN:
        expected_calls += [(n, a)] * (2 if n == "T2" else 1)
    assert fake.calls == expected_calls and len(fake.calls) == 14
    for arm in ("no_kb", "kb"):
        i = fake.calls.index(("T2", arm))
        assert fake.calls[i + 1] == ("T2", arm)
        assert fake.requests[i] == fake.requests[i + 1]  # the identical request
    for req in fake.requests:
        assert FIRST_TRY_MARKER not in req.system
        assert req.payload_json is not None and FIRST_TRY_MARKER not in req.payload_json

    # The second answer is the record, with its own tokens.
    recs = world.by_key()
    assert len(recs) == 12
    for arm in ("no_kb", "kb"):
        rec = recs[("T2", arm, 1)]
        assert (rec["verdict"], rec["reason"]) == ("likely_false_alarm", None)
        assert (rec["input_tokens"], rec["output_tokens"]) == (_input_tokens_of(fake, "T2", arm, 2), 50)
    assert [c["citation"] for c in recs[("T2", "kb", 1)]["cited"]] == [retrieved_of("T2").items[0].citation]
    assert recs[("T2", "no_kb", 1)]["cited"] == []

    # Raw file: both answers of a retried call, keys in the order of ADR-076 section 4.2.
    lines = _raw_lines(world)
    assert len(lines) == 14
    for arm in ("no_kb", "kb"):
        assert _raw_of(world, "T2", arm) == [
            json.dumps({**_ids("T2", arm), "raw_text": first, "attempt": 1}),
            json.dumps({
                **_ids("T2", arm), "raw_text": good("T2", arm), "attempt": 2,
                "first_try_input_tokens": _input_tokens_of(fake, "T2", arm, 1), "first_try_output_tokens": 50,
            }),
        ]
        assert json.loads(_raw_of(world, "T2", arm)[0])["raw_text"] == first  # byte for byte
    for line in lines:
        doc = json.loads(line)
        if doc["episode_id"] != eid("T2"):
            assert list(doc) == ["episode_id", "arm", "run", "raw_text"]

    meta = _meta(world)
    assert meta["form_retry_rule"] == run_ab.FORM_RETRY_RULE
    assert meta["form_retry"] == {
        arm: {
            "records": 6, "retries": 1, "retry_failed": 0, "budget_skipped": 0, "final_lost": 0,
            "first_try_lost": 1, "first_try_input_tokens": _input_tokens_of(fake, "T2", arm, 1),
            "first_try_output_tokens": 50,
        }
        for arm in run_ab.ARMS
    }
    out, err = capsys.readouterr()
    assert out == ""
    for arm in ("no_kb", "kb"):
        assert _form_line(arm, 1, 6, 1, 0, 0, 0, _input_tokens_of(fake, "T2", arm, 1), 50) in err.splitlines()
    assert NOT_VALIDATED not in err


def test_m5_sheet_reads_the_stored_answer_of_a_retried_call(world: World, live: None) -> None:
    """ADR-076 section 12 (B1), review N1 of KB-11u: the M5 sheet takes the attempt-2 line, the stored answer."""
    retry_text = "claim of the T2 kb retry"
    fake = FakeProvider(_by_attempt({("T2", "kb"): [_pilot3_shape(), good("T2", "kb", text=retry_text)]}))
    assert run(world, fake, "--m5-sheet", str(world.sheet)) == 0
    assert world.by_key()[("T2", "kb", 1)]["reason"] is None

    # The key really has two raw lines, the first try first, so first-line-wins would read the lost answer.
    lines = [json.loads(line) for line in _raw_of(world, "T2", "kb")]
    assert [doc.get("attempt") for doc in lines] == [1, 2]
    assert FIRST_TRY_MARKER in lines[0]["raw_text"]
    assert retry_text in lines[1]["raw_text"]

    assert world.sheet.exists()
    sheet = world.sheet.read_text(encoding="utf-8")
    assert retry_text in sheet
    assert FIRST_TRY_MARKER not in sheet

    claims = run_ab.m5_claims(world.verdicts, world.raw)
    assert claims
    assert [c.text for e, _, c in claims if e == eid("T2")] == [retry_text]


def test_retry_is_made_at_most_once_and_its_answer_is_final(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "lost").mkdir()
    w = World(tmp_path / "lost")
    fake = FakeProvider(lambda n, arm, req: "not json" if (n, arm) == ("T3", "kb") else good(n, arm))
    assert run(w, fake) == 0
    assert fake.calls.count(("T3", "kb")) == 4  # runs 1 and 2, two requests each, never a third
    assert len(fake.calls) == 14
    positions = [i for i, c in enumerate(fake.calls) if c == ("T3", "kb")]
    assert positions[1] == positions[0] + 1 and positions[3] == positions[2] + 1
    recs = w.by_key()
    for run_no in (1, 2):
        rec = recs[("T3", "kb", run_no)]
        assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "schema", [])
        assert [json.loads(line)["attempt"] for line in _raw_of(w, "T3", "kb", run_no)] == [1, 2]
    kb = _meta(w)["form_retry"]["kb"]
    assert (kb["retries"], kb["first_try_lost"], kb["final_lost"]) == (2, 2, 2)
    assert _meta(w)["form_retry"]["no_kb"] == _no_retry(6)

    (tmp_path / "good").mkdir()
    w = World(tmp_path / "good")
    fake = FakeProvider()
    assert run(w, fake) == 0
    assert len(fake.calls) == 12
    assert _meta(w)["form_retry"] == {arm: _no_retry(6) for arm in run_ab.ARMS}
    err = capsys.readouterr().err
    for arm in ("no_kb", "kb"):
        assert _form_line(arm, 0, 6, 0, 0, 0, 0, 0, 0) in err.splitlines()


def test_no_retry_for_citation_reasons_failed_calls_or_an_answer_at_the_cap(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    # The pure rule: only schema below the cap, None and a non-integer count as below.
    want = run_ab.wants_form_retry
    for reason, tokens in (("schema", None), ("schema", 4095), ("schema", "4096")):
        assert want(reason, tokens) is True
    for reason, tokens in (("schema", 4096), ("schema", 5000), (None, 10)):
        assert want(reason, tokens) is False
    for reason in ("uncited_claim", "unknown_citation", "unknown_evidence_ref", "no_claim"):
        assert want(reason, 10) is False

    # Citation reasons, no_claim and an answer the drop rule keeps: one request each.
    answers = {
        ("T1", "kb"): answer("plausible_fault", claims=[("Flat for hours.", [], ["ev1"])]),
        ("T1", "no_kb"): answer("plausible_fault", claims=[("Flat line.", ["pb-reviewed@1"], ["ev1"])]),
        ("T2", "no_kb"): answer("likely_false_alarm", claims=[("Baseline is the same.", [], ["ev999"])]),
        ("T4", "no_kb"): answer("likely_false_alarm"),
        ("T2", "kb"): _with_evidence_refs_under_checks("T2", "kb"),
    }
    (tmp_path / "reasons").mkdir()
    w = World(tmp_path / "reasons")
    fake = FakeProvider(lambda n, arm, req: answers.get((n, arm)) or good(n, arm))
    assert run(w, fake) == 0
    assert fake.calls == [(n, a) for n, a, _ in EXPECTED_PLAN]
    recs = w.by_key()
    expected = {
        ("T1", "kb"): "uncited_claim", ("T1", "no_kb"): "unknown_citation",
        ("T2", "no_kb"): "unknown_evidence_ref", ("T4", "no_kb"): "no_claim", ("T2", "kb"): None,
    }
    for (n, a), reason in expected.items():
        assert recs[(n, a, 1)]["reason"] == reason
    assert recs[("T2", "kb", 1)]["verdict"] == "likely_false_alarm"
    # kb: T1 runs 1 and 2 uncited; no_kb: T1 runs 1 and 2 unknown_citation, T2 unknown_evidence_ref.
    assert _meta(w)["form_retry"] == {"kb": _no_retry(6, 2), "no_kb": _no_retry(6, 3)}
    assert all("attempt" not in json.loads(line) and "retry_skipped" not in json.loads(line) for line in _raw_lines(w))
    capsys.readouterr()

    # Schema at the cap: one request, counted at the cap by the pilot; one token below: two requests.
    for sub, tokens, requests in (("cap", 4096, 1), ("below", 4095, 2)):
        (tmp_path / sub).mkdir()
        w = World(tmp_path / sub)
        fake = FakeProvider(
            lambda n, arm, req: "not json" if (n, arm) == ("Dt2", "kb") else good(n, arm),
            output_tokens=lambda n, arm, t=tokens: t if (n, arm) == ("Dt2", "kb") else 50,
        )
        assert run(w, fake, "--pilot") == 0
        assert fake.calls.count(("Dt2", "kb")) == requests
        assert len(fake.calls) == 11 + requests
        rec = w.by_key()[("Dt2", "kb", 1)]
        assert (rec["reason"], rec["output_tokens"]) == ("schema", tokens)
        out = capsys.readouterr().out.splitlines()
        assert f"pilot arm kb: {1 if tokens == 4096 else 0} of 6 records at the output cap of 4096 tokens" in out
        assert _meta(w)["form_retry"]["kb"]["retries"] == requests - 1

    # A failed call: the gateway's own retries, no record and no form retry.
    (tmp_path / "timeout").mkdir()
    w = World(tmp_path / "timeout")
    fake = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else good(n, arm))
    assert run(w, fake) == 1
    assert fake.calls.count(("T2", "kb")) == run_ab.MAX_RETRIES + 1
    assert len(fake.calls) == 11 + run_ab.MAX_RETRIES + 1
    assert ("T2", "kb", 1) not in w.by_key()
    assert _meta(w)["form_retry"] == {"kb": _no_retry(5), "no_kb": _no_retry(6)}


def test_a_retry_that_fails_keeps_the_first_answer(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def files_text(w: World) -> str:
        return "".join(p.read_text(encoding="utf-8") for p in (w.verdicts, w.raw, w.meta) if p.exists())

    # World 1: HTTP 400 on the retry, not fatal: the first answer is stored and the run goes on.
    (tmp_path / "400").mkdir()
    w = World(tmp_path / "400")
    fake = FakeProvider(_by_attempt({("T2", "kb"): ["not json", LlmHttpError(400, "SECRET-TEXT")]}))
    assert run(w, fake) == 0
    assert fake.calls.count(("T2", "kb")) == 2
    rec = w.by_key()[("T2", "kb", 1)]
    assert (rec["verdict"], rec["reason"], rec["cited"]) == ("cannot_tell", "schema", [])
    assert (rec["input_tokens"], rec["output_tokens"]) == (_input_tokens_of(fake, "T2", "kb", 1), 50)
    assert _raw_of(w, "T2", "kb") == [
        json.dumps({**_ids("T2", "kb"), "raw_text": "not json", "attempt": 1, "retry_failed": "LlmHttpError HTTP 400"})
    ]
    out, err = capsys.readouterr()
    assert f"form retry failed: {eid('T2')} arm kb run 1: LlmHttpError HTTP 400; the first answer is stored" in err.splitlines()
    assert "call failed:" not in err and "stopped:" not in err
    meta = _meta(w)
    assert meta["calls"]["kb"]["failed"] == 0 and meta["calls"]["kb"]["recorded"] == 6
    kb = meta["form_retry"]["kb"]
    assert (kb["retries"], kb["retry_failed"], kb["first_try_lost"], kb["final_lost"]) == (1, 1, 1, 1)
    assert (kb["first_try_input_tokens"], kb["first_try_output_tokens"]) == (0, 0)
    for text in (out, err, files_text(w)):
        assert "SECRET-TEXT" not in text

    # World 2: HTTP 401 on the retry is fatal: the record first, then the stop; a resume does not ask again.
    (tmp_path / "401").mkdir()
    w = World(tmp_path / "401")
    fake = FakeProvider(_by_attempt({("T2", "kb"): ["not json", LlmHttpError(401, "SECRET-TEXT")]}))
    assert run(w, fake) == 3
    out, err = capsys.readouterr()
    stopped = [line for line in err.splitlines() if line.startswith("stopped:")]
    assert len(stopped) == 1 and stopped[0].startswith("stopped: HTTP 401")
    assert ("T2", "kb", 1) in w.by_key() and len(w.records()) == 4
    assert json.loads(_raw_of(w, "T2", "kb")[-1])["retry_failed"] == "LlmHttpError HTTP 401"
    for text in (out, err, files_text(w)):
        assert "SECRET-TEXT" not in text
    second = FakeProvider()
    assert run(w, second, "--resume") == 0
    assert ("T2", "kb") not in second.calls
    assert second.calls == [(n, a) for n, a, _ in EXPECTED_PLAN[4:]]
    assert w.by_key()[("T2", "kb", 1)]["reason"] == "schema"
    capsys.readouterr()

    # World 3 (ADR-076 A4): a retry that raises what is not an LlmError: record first, then a stop.
    (tmp_path / "runtime").mkdir()
    w = World(tmp_path / "runtime")
    fake = FakeProvider(_by_attempt({("T2", "kb"): ["not json", RuntimeError("SECRET-TEXT")]}))
    assert run(w, fake) == 3
    out, err = capsys.readouterr()
    assert any(line.startswith("stopped: unexpected RuntimeError") for line in err.splitlines())
    rec = w.by_key()[("T2", "kb", 1)]
    assert (rec["verdict"], rec["reason"]) == ("cannot_tell", "schema")
    assert _raw_of(w, "T2", "kb") == [
        json.dumps({**_ids("T2", "kb"), "raw_text": "not json", "attempt": 1, "retry_failed": "RuntimeError"})
    ]
    for text in (out, err, files_text(w)):
        assert "SECRET-TEXT" not in text

    # An egress violation on the retry (ADR-076 section 2.2): the record first, then today's refusal.
    (tmp_path / "egress").mkdir()
    w = World(tmp_path / "egress")
    fake = FakeProvider(_by_attempt({("T2", "kb"): ["not json", EgressViolation("email", "SECRET-TEXT")]}))
    assert run(w, fake) == 2
    out, err = capsys.readouterr()
    assert "egress violation, rule email" in err
    assert w.by_key()[("T2", "kb", 1)]["reason"] == "schema" and len(w.records()) == 4
    assert json.loads(_raw_of(w, "T2", "kb")[-1])["retry_failed"] == "EgressViolation"
    for text in (out, err, files_text(w)):
        assert "SECRET-TEXT" not in text

    # World 4 (ADR-076 A5): judge raises while reading the first answer: a clean stop, the meta written.
    (tmp_path / "judge").mkdir()
    w = World(tmp_path / "judge")
    real_judge = run_ab.judge

    def judge(arm: str, raw_text: str, p: EvidencePack, retrieved: RetrievalResult) -> Any:
        if arm == "kb" and NAME_OF[f"humidity|{p.episode.onset.isoformat()}"] == "T2":
            raise RuntimeError("SECRET-TEXT")
        return real_judge(arm, raw_text, p, retrieved)

    monkeypatch.setattr(run_ab, "judge", judge)
    fake = FakeProvider()
    assert run(w, fake) == 3
    out, err = capsys.readouterr()
    assert any(line.startswith("stopped: unexpected RuntimeError") for line in err.splitlines())
    assert _meta(w)["stopped"].startswith("unexpected RuntimeError")
    assert fake.calls.count(("T2", "kb")) == 1
    assert ("T2", "kb", 1) not in w.by_key() and len(w.records()) == 3
    assert _raw_of(w, "T2", "kb") == []
    for text in (out, err, files_text(w)):
        assert "SECRET-TEXT" not in text


def test_form_retry_counts_cover_every_segment_and_the_budget(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Two segments: the counts of the first stay in the meta and on stderr after a --resume.
    (tmp_path / "resume").mkdir()
    w = World(tmp_path / "resume")
    respond = _by_attempt({("T2", "no_kb"): ["not json"]})
    fake = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else respond(n, arm, req))
    assert run(w, fake) == 1
    first_input = _input_tokens_of(fake, "T2", "no_kb", 1)
    assert _meta(w)["form_retry"]["no_kb"]["retries"] == 1
    capsys.readouterr()
    second = FakeProvider()
    assert run(w, second, "--resume") == 0
    assert second.calls == [("T2", "kb")]
    no_kb = _meta(w)["form_retry"]["no_kb"]
    assert (no_kb["retries"], no_kb["first_try_lost"], no_kb["final_lost"]) == (1, 1, 0)
    assert no_kb["first_try_input_tokens"] == first_input
    err = capsys.readouterr().err
    assert _form_line("no_kb", 1, 6, 1, 0, 0, 0, first_input, 50) in err.splitlines()

    # The budget: one retry, then answers lost to schema are stored without one.
    monkeypatch.setattr(run_ab, "MAX_FORM_RETRIES", 1)
    budget_line = (
        "form retries: the budget of 1 is used up; a later answer lost to schema is stored without a retry"
    )
    (tmp_path / "budget").mkdir()
    w = World(tmp_path / "budget")
    fake = FakeProvider(_by_attempt({("T2", "no_kb"): ["not json"], ("T4", "kb"): ["not json"], ("T4", "no_kb"): ["not json"]}))
    assert run(w, fake) == 0
    assert fake.calls.count(("T2", "no_kb")) == 2
    assert fake.calls.count(("T4", "kb")) == 1 and fake.calls.count(("T4", "no_kb")) == 1
    for arm in ("kb", "no_kb"):
        assert _raw_of(w, "T4", arm) == [json.dumps({**_ids("T4", arm), "raw_text": "not json", "retry_skipped": "budget"})]
        assert w.by_key()[("T4", arm, 1)]["reason"] == "schema"
    err = capsys.readouterr().err
    assert err.splitlines().count(budget_line) == 1
    form = _meta(w)["form_retry"]
    assert (form["no_kb"]["retries"], form["no_kb"]["budget_skipped"], form["no_kb"]["first_try_lost"]) == (1, 1, 2)
    assert (form["kb"]["retries"], form["kb"]["budget_skipped"], form["kb"]["final_lost"]) == (0, 1, 1)

    # The budget is counted from the files: a resume does not get a fresh one.
    (tmp_path / "budget_resume").mkdir()
    w = World(tmp_path / "budget_resume")
    respond = _by_attempt({("T2", "no_kb"): ["not json"]})
    fake = FakeProvider(lambda n, arm, req: LlmTimeout("slow") if (n, arm) == ("T2", "kb") else respond(n, arm, req))
    assert run(w, fake) == 1
    assert fake.calls.count(("T2", "no_kb")) == 2
    capsys.readouterr()
    second = FakeProvider(lambda n, arm, req: "not json")
    assert run(w, second, "--resume") == 0
    assert second.calls == [("T2", "kb")]
    assert _raw_of(w, "T2", "kb") == [json.dumps({**_ids("T2", "kb"), "raw_text": "not json", "retry_skipped": "budget"})]
    assert budget_line in capsys.readouterr().err.splitlines()
    assert _meta(w)["form_retry"]["kb"]["budget_skipped"] == 1


def test_pilot_reads_the_final_answers_and_reports_the_first_try(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    lost = {("Dt2", "kb"), ("Df1", "kb")}

    # The shape of the third pilot: two kb first answers lost, their retries good.
    (tmp_path / "retried").mkdir()
    w = World(tmp_path / "retried")
    fake = FakeProvider(_by_attempt({k: [_pilot3_shape()] for k in lost}))
    assert run(w, fake, "--pilot") == 0
    assert len(fake.calls) == 14
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert "pilot arm kb: 0 of 6 records lost to form (0.0 %)" in lines
    assert "pilot form check: PASS" in lines
    assert sum(line.startswith("pilot") for line in lines) == 5
    tokens = sum(_input_tokens_of(fake, n, a, 1) for n, a in lost)
    assert _form_line("kb", 2, 6, 2, 0, 0, 0, tokens, 100) in err.splitlines()
    assert _form_line("no_kb", 0, 6, 0, 0, 0, 0, 0, 0) in err.splitlines()

    # The same pilot when the retries are lost again: the word reads the final records.
    (tmp_path / "again").mkdir()
    w = World(tmp_path / "again")
    fake = FakeProvider(_by_attempt({k: [_pilot3_shape(), _pilot3_shape()] for k in lost}))
    assert run(w, fake, "--pilot") == 0
    assert len(fake.calls) == 14
    out, err = capsys.readouterr()
    assert "pilot form check: FAIL (arm kb: 2 of 6 records lost to form)" in out.splitlines()
    assert any(line.startswith("form retry arm kb: first try lost 2 of 6, retries 2 ") and "final lost 2 of 6" in line
               for line in err.splitlines())


def test_caps_and_dry_run_count_the_retries(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert (run_ab.FORM_RETRY_RULE, run_ab.MAX_FORM_RETRIES, run_ab.MAX_EST_INPUT_TOKENS_WITH_RETRIES) == (
        "retry-once-on-schema.1", 95, 5800000
    )
    (tmp_path / "inputs").mkdir()
    w = World(tmp_path / "inputs")
    inputs, plan = run_ab.load_inputs(run_ab._parser().parse_args(w.argv()), pilot=False)
    assert len(plan) == 12
    singles = sorted((run_ab.estimate([c], inputs)["total"]["est_scaled_input_tokens"] for c in plan), reverse=True)
    assert all(x > 0 for x in singles) and len(set(singles)) > 1
    plan_scaled = run_ab.estimate(plan, inputs)["total"]["est_scaled_input_tokens"]
    s = plan_scaled + sum(singles[:12])
    expected = {"retries": 12, "est_scaled_input_tokens": s, "output_tokens": 24 * 4096}

    # ADR-076 A7 (review note F6): the packs are serialised a bounded number of times, result unchanged.
    real_to_json = EvidencePack.to_json
    serialised: list[int] = []

    def counting(self: EvidencePack) -> str:
        serialised.append(1)
        return real_to_json(self)

    monkeypatch.setattr(EvidencePack, "to_json", counting)
    assert run_ab.retry_bound(plan, inputs) == expected
    pairs = {(c.episode_id, c.arm) for c in plan}
    assert len(pairs) == 8
    assert 0 < len(serialised) <= len(inputs.packs) + len(pairs)
    monkeypatch.setattr(EvidencePack, "to_json", real_to_json)

    # A live run over the cap with retries is refused before any request; at the cap it runs.
    monkeypatch.setattr(run_ab, "MAX_EST_INPUT_TOKENS_WITH_RETRIES", s - 1)
    (tmp_path / "over").mkdir()
    fake = FakeProvider()
    assert run(World(tmp_path / "over"), fake) == 2
    assert fake.calls == []
    assert "MAX_EST_INPUT_TOKENS_WITH_RETRIES=" in capsys.readouterr().err
    monkeypatch.setattr(run_ab, "MAX_EST_INPUT_TOKENS_WITH_RETRIES", s)
    (tmp_path / "at").mkdir()
    fake = FakeProvider()
    assert run(World(tmp_path / "at"), fake) == 0
    assert len(fake.calls) == 12
    capsys.readouterr()

    # With no budget the dry run's bound is the plan's own estimate.
    for name in LIVE_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(run_ab, "MAX_FORM_RETRIES", 0)
    (tmp_path / "dry").mkdir()
    assert run(World(tmp_path / "dry"), FakeProvider(), "--dry-run") == 0
    out = capsys.readouterr().out.splitlines()
    assert out[-1] == (
        f"form retries: at most 0 of at most 0; with them, estimated input tokens at the measured factor "
        f"{plan_scaled} of at most {s}, output at most {12 * 4096} tokens"
    )
