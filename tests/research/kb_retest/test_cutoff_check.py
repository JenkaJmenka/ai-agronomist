"""The cut-off check runner (ADR-120 section 6, tasks CUT-2; the two probes of ADR-122 D3 to D7, task CUT-5).

Offline only: no key, no paid call, no tenant file. Every input is built by hand in tmp_path. The transport is a
fake client given to a real AnthropicProvider (as ``tests/api/llm/test_anthropic_provider.py``'s ``_FakeClient``),
handed to the runner through its test seam ``main(argv, provider_factory=..., sleep=...)``. Expected values
(selection, token estimates, bounds) are computed here from the inputs, not by the runner's helpers.
"""

from __future__ import annotations

import hashlib
import json
import math
import types
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import anthropic
import httpx
import pytest

from src.api.services.llm import gateway as gateway_mod
from src.api.services.llm.ai_review import AiReviewVerdict
from src.api.services.llm.errors import EgressViolation
from src.api.services.llm.providers import anthropic as anthropic_mod
from src.api.services.llm.providers.anthropic import AnthropicProvider
from src.api.services.llm.types import ChannelWindow, EpisodeEvidence, EvidencePack, RepeatCount, RepeatEvidence, WindowStats
from tests.research.kb_eval.gitinfo import REPO_ROOT
from tests.research.kb_eval.run_ab import AGENT_FILE, read_model
from tests.research.kb_retest import cutoff_check as cc
from tests.research.kb_retest.prompts import KB2_VERSION, NEUTRAL2_VERSION, kb2_prompt, neutral2_prompt

TENANT = "tenant-real-7f3a9"
GREENHOUSE = "greenhouse-real-2c81d"
KEY = "sk-test-not-a-real-key-0000"
GO = "GO-yes-4417"
PROBE = "claude-probe-test-9"
REASON_MARK = "REASON-MARK-77"
RAW_MARK = "RAW-PREAMBLE-MARK-31"
URL = "https://api.anthropic.com/v1/messages"
T0 = datetime(2025, 3, 1, 4, 0, tzinfo=UTC)
NEUTRAL, NEUTRAL_KB = "neutral", "neutral_kb"
NOTES_TEXT = "[N1] Note one title\nNote one body.\nBasis: AGRO-KB1 §1.\n\n[N2] Note two title\nNote two body.\nBasis: AGRO-KB1 §2."
FORBIDDEN_KEYS = {"verdict", "confidence", "reason", "raw_text", "episode_id"}
HEX = set("0123456789abcdef")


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


def _kb_doc(text: str = NOTES_TEXT) -> dict[str, Any]:
    return {
        "meta": {"kb_version": KB2_VERSION},
        "notes": [
            {"note_id": "N1", "chunk_id": "alert_playbooks/x#one", "version": 1},
            {"note_id": "N2", "chunk_id": "alert_playbooks/x#two", "version": 1},
        ],
        "text": text,
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rec(eid: str, arm: str, run: int = 1, *, status: str = "reviewed", reason: str | None = None,
         out: Any = 300) -> dict[str, Any]:
    return {
        "episode_id": eid, "arm": arm, "run": run, "status": status,
        "verdict": "likely_false_alarm" if status == "reviewed" else None,
        "confidence": "medium" if status == "reviewed" else None, "unknown_reason": reason,
        "evidence_refs": ["ev1"] if status == "reviewed" else None, "input_tokens": 4000, "output_tokens": out,
    }


def _lost(eid: str, arm: str, out: int = 1024) -> dict[str, Any]:
    return _rec(eid, arm, status="unknown", reason="ungrounded_output:schema", out=out)


def _setup(tmp: Path, lost: list[tuple[int, str]], *, n: int = 4, extra: list[dict[str, Any]] | None = None,
           at_cap: dict[str, int] | None = None, raw: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """``n`` test episodes; ``lost`` (episode index, arm) are run-1 schema unknowns at the cap, in that file order."""
    episodes = [
        {"episode_id": f"humidity|{(T0 + timedelta(days=i)).isoformat()}", "channel": "humidity",
         "onset": (T0 + timedelta(days=i)).isoformat(), "end": (T0 + timedelta(days=i, hours=3)).isoformat(),
         "label": "false", "split": "test", "repeat": False}
        for i in range(n)
    ]
    ids = [e["episode_id"] for e in episodes]
    cards = {e["episode_id"]: _card(datetime.fromisoformat(e["onset"])) for e in episodes}
    lost_keys = [(ids[i], arm) for i, arm in lost]
    records = [_lost(eid, arm) for eid, arm in lost_keys]
    records += [_rec(eid, arm) for eid in ids for arm in (NEUTRAL, NEUTRAL_KB) if (eid, arm) not in lost_keys]
    records += extra or []
    ins, outside = tmp / "repo_like", tmp / "mac"
    ins.mkdir()
    outside.mkdir()
    paths = {
        "verdicts": ins / "kb_retest2_verdicts.jsonl", "diagnosis": ins / "kb_retest2_diagnosis.json",
        "meta": ins / "kb_retest2_run_meta.json", "kb": ins / "kb_retest2_kb_text.json",
        "ep": outside / "episodes.json", "card": outside / "cards.json", "raw2": outside / "round2_raw.jsonl",
        "out": tmp / "cutoff_check.json", "raw_out": tmp / "check" / "raw.jsonl",
    }
    paths["verdicts"].write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    counts = at_cap if at_cap is not None else {a: sum(1 for _, x in lost if x == a) for a in (NEUTRAL, NEUTRAL_KB)}
    paths["diagnosis"].write_text(json.dumps({"unknown_classes": {
        a: {"1": {"at_cap": counts[a]}, "2": {"at_cap": 0}} for a in (NEUTRAL, NEUTRAL_KB)
    }}), encoding="utf-8")
    paths["kb"].write_text(json.dumps(_kb_doc()), encoding="utf-8")
    paths["ep"].write_text(json.dumps({"seed": 1, "episodes": episodes}), encoding="utf-8")
    paths["card"].write_text(json.dumps({"meta": {}, "cards": cards}), encoding="utf-8")
    raw_lines = raw if raw is not None else [
        {"episode_id": eid, "arm": arm, "run": 1, "raw_text": f"{RAW_MARK} thinking...", "reason": None}
        for eid, arm in lost_keys
    ]
    paths["raw2"].write_text("".join(json.dumps(r) + "\n" for r in raw_lines), encoding="utf-8")
    paths["meta"].write_text(json.dumps({
        "model": "claude-opus-5-5", "round": 2,
        "prompt_versions": {NEUTRAL: NEUTRAL2_VERSION, NEUTRAL_KB: KB2_VERSION},
        "episodes_sha256": _sha(paths["ep"]), "cards_sha256": _sha(paths["card"]),
        "kb_text_sha256": _kb_doc()["text_sha256"],
    }), encoding="utf-8")
    return {"ids": ids, "cards": cards, "lost": lost_keys, "tmp": tmp, **paths}


def _argv(s: dict[str, Any], *extra: str, raw: bool = True, go: str | None = GO) -> list[str]:
    argv = [
        "--round2-verdicts", str(s["verdicts"]), "--round2-diagnosis", str(s["diagnosis"]),
        "--round2-meta", str(s["meta"]), "--kb-text", str(s["kb"]), "--episodes", str(s["ep"]),
        "--cards", str(s["card"]), "--out-json", str(s["out"]), "--raw-out", str(s["raw_out"]),
        "--probe-model", PROBE,
    ]
    if raw:
        argv += ["--round2-raw", str(s["raw2"])]
    if go is not None:
        argv += ["--go", go]
    return argv + list(extra)


def _out(s: dict[str, Any]) -> dict[str, Any]:
    return json.loads(Path(s["out"]).read_text(encoding="utf-8"))


def _systems() -> dict[str, str]:
    return {NEUTRAL: neutral2_prompt(), NEUTRAL_KB: kb2_prompt(NOTES_TEXT)}


def _expected_tokens(system: str, card: dict[str, Any]) -> int:
    pack = EvidencePack.model_validate(card)
    schema = math.ceil(len(json.dumps(AiReviewVerdict.model_json_schema())) / 4)
    billed = math.ceil((len(system) + len(pack.to_json())) / 4) + schema + 600
    return math.ceil(billed * 162 / 100)


# ---------------------------------------------------------------------------- fake transport


def _message(content: list[Any], *, out: int, inp: int = 1500, model: str = "m") -> Any:
    ns = types.SimpleNamespace
    return ns(content=content, usage=ns(input_tokens=inp, output_tokens=out), model=model, stop_reason="tool_use")


def answer(out: int = 200, *, inp: int = 1500) -> Any:
    block = types.SimpleNamespace(type="tool_use", id="t1", name="answer", input={
        "verdict": "likely_false_alarm", "reason": f"{REASON_MARK} the level repeats.", "confidence": "medium",
        "evidence_refs": ["ev1"],
    })
    return _message([block], out=out, inp=inp)


def text_only(out: int = 1024) -> Any:
    """No tool block: the provider raises LlmSchemaError (the round-2 loss)."""
    return _message([types.SimpleNamespace(type="text", text=f"{RAW_MARK} I will weigh...")], out=out)


def cut_tool(out: int = 1024) -> Any:
    """A tool input cut at the cap: the gateway's schema parse fails."""
    block = types.SimpleNamespace(type="tool_use", id="t1", name="answer", input={"verdict": "likely_false_alarm"})
    return _message([block], out=out)


def http(status: int, etype: str | None = None, message: str | None = None) -> Exception:
    """An SDK status error; with ``etype`` or ``message`` its body is the API's JSON error object (ADR-122 D2)."""
    body = None
    if etype is not None or message is not None:
        body = {"type": "error", "error": {"type": etype, "message": message}}
    return anthropic.APIStatusError("x", response=httpx.Response(status, request=httpx.Request("POST", URL)), body=body)


def connection_error() -> Exception:
    return anthropic.APIConnectionError(request=httpx.Request("POST", URL))


class FakeClient:
    """Records every messages.create kwargs; ``behave(n, kwargs)`` gives the message or the exception to raise."""

    def __init__(self, behave: Callable[[int, dict[str, Any]], Any] | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.behave = behave or (lambda n, kw: answer())
        self.messages = types.SimpleNamespace(create=self._create)

    async def _create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        out = self.behave(len(self.calls), kwargs)
        if isinstance(out, BaseException):
            raise out
        return out

    @property
    def main_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["model"] != PROBE]

    @property
    def probe_calls(self) -> list[dict[str, Any]]:
        return [c for c in self.calls if c["model"] == PROBE]


def _probe_aware(
    main: Callable[[int], Any], probe: Callable[[], Any] = answer, *,
    forced: Callable[[], Any] | None = None, auto: Callable[[], Any] | None = None,
) -> Callable[[int, dict[str, Any]], Any]:
    """``main(i)`` for the i-th main call (from 1); for a call with the probe model ``forced()`` when its
    tool_choice is the forced tool, ``auto()`` when it is auto (each defaulting to ``probe()``)."""
    count = {"main": 0}

    def behave(_n: int, kw: dict[str, Any]) -> Any:
        if kw["model"] == PROBE:
            which = forced if kw["tool_choice"]["type"] == "tool" else auto
            return (which or probe)()
        count["main"] += 1
        return main(count["main"])

    return behave


def _expected_probe_tokens() -> int:
    """ADR-122 D6: run.call_input_tokens' rule on the two probe lines (computed here, not by the runner)."""
    schema = math.ceil(len(json.dumps(AiReviewVerdict.model_json_schema())) / 4)
    billed = math.ceil((len(cc.PROBE_SYSTEM) + len(cc.PROBE_USER)) / 4) + schema + 600
    return math.ceil(billed * 162 / 100)


def _probe_first(client: FakeClient) -> None:
    """The two probes are the first two calls, forced then auto; no call with the probe model comes later."""
    assert [c["model"] for c in client.calls[:2]] == [PROBE, PROBE]
    assert [c["tool_choice"]["type"] for c in client.calls[:2]] == ["tool", "auto"]
    assert all(c["model"] != PROBE for c in client.calls[2:])


async def _no_sleep(_s: float) -> None:
    return None


def _go(s: dict[str, Any], client: FakeClient, *extra: str, raw: bool = True, go: str | None = GO) -> int:
    def factory(model: str) -> AnthropicProvider:
        return AnthropicProvider(api_key=None, model=model, client=client)

    return cc.main(_argv(s, *extra, raw=raw, go=go), provider_factory=factory, sleep=_no_sleep)


@pytest.fixture(autouse=True)
def forced_ai_review(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin the provider's FORCED_TOOL_TASKS to {"ai_review"} for every test here (ADR-124 D4).

    The runner tests pin the request shape of ADR-122 themselves and never read the provider's
    production value, which ADR-124 D1 sets to frozenset(). A test that sets its own value with
    monkeypatch.setattr runs after this fixture and wins.
    """
    monkeypatch.setattr(anthropic_mod, "FORCED_TOOL_TASKS", frozenset({"ai_review"}))


@pytest.fixture
def live(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LLM_PROVIDER", "LLM_ENABLED", "LLM_MAX_SERIES_LEN", "LLM_ANTHROPIC_MODEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("KB_RETEST_LIVE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setenv("KB_EVAL_TENANT_ID", TENANT)
    monkeypatch.setenv("KB_EVAL_GREENHOUSE_ID", GREENHOUSE)


# ---------------------------------------------------------------------------- selection and identity


def test_lost_pairs_are_run_1_schema_unknowns_at_the_cap() -> None:
    records = [
        _lost("e1", NEUTRAL_KB, out=1024),
        _lost("e2", NEUTRAL, out=1100),
        _lost("e3", NEUTRAL, out=1023),                                           # below the cap
        {**_lost("e4", NEUTRAL), "output_tokens": None},                          # no count
        {**_lost("e5", NEUTRAL), "output_tokens": "1024"},                        # not an int
        {**_lost("e6", NEUTRAL), "output_tokens": True},                          # a bool is not a count
        {**_lost("e7", NEUTRAL), "run": 2},                                       # a repeat
        _rec("e8", NEUTRAL, status="unknown", reason="ungrounded_output:unknown_evidence_ref", out=1024),
        _rec("e9", NEUTRAL, status="reviewed", out=1024),
        _lost("e10", NEUTRAL_KB, out=2000),
    ]
    assert cc.lost_pairs(records) == [("e1", NEUTRAL_KB), ("e2", NEUTRAL), ("e10", NEUTRAL_KB)]

    with pytest.raises(cc.Refused, match="twice"):
        cc.lost_pairs([_lost("e1", NEUTRAL), _lost("e1", NEUTRAL)])
    with pytest.raises(cc.Refused, match="arm"):
        cc.lost_pairs([_lost("e1", "with_repeats")])
    with pytest.raises(cc.Refused, match="nothing is selected"):
        cc.lost_pairs(records[2:9])


def test_selection_must_match_the_diagnosis_at_cap_counts(tmp_path: Path, live: None) -> None:
    lost = [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB)]
    pairs = [("a", NEUTRAL), ("b", NEUTRAL_KB), ("c", NEUTRAL_KB)]
    cc.check_diagnosis(pairs, {"unknown_classes": {NEUTRAL: {"1": {"at_cap": 1}}, NEUTRAL_KB: {"1": {"at_cap": 2}}}})
    with pytest.raises(cc.Refused, match="diagnosis counts 3"):
        cc.check_diagnosis(pairs, {"unknown_classes": {NEUTRAL: {"1": {"at_cap": 1}}, NEUTRAL_KB: {"1": {"at_cap": 3}}}})
    with pytest.raises(cc.Refused, match="no integer"):
        cc.check_diagnosis(pairs, {"unknown_classes": {NEUTRAL: {"1": {"at_cap": 1}}}})

    # Through the CLI: a differing count is refused before any call.
    s = _setup(tmp_path, lost, at_cap={NEUTRAL: 1, NEUTRAL_KB: 3})
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == [] and not Path(s["out"]).exists()


@pytest.mark.parametrize("change", ["episodes", "cards", "kb_text", "round"])
def test_inputs_must_have_the_round_2_hashes(tmp_path: Path, live: None, change: str) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_OK  # the untouched inputs pass
    assert len(client.calls) == 2 + 2  # two probes, two main calls

    (tmp_path / "b").mkdir()
    s = _setup(tmp_path / "b", [(0, NEUTRAL), (1, NEUTRAL_KB)])
    if change == "episodes":
        doc = json.loads(s["ep"].read_text(encoding="utf-8"))
        s["ep"].write_text(json.dumps(doc, indent=1), encoding="utf-8")
    elif change == "cards":
        doc = json.loads(s["card"].read_text(encoding="utf-8"))
        s["card"].write_text(json.dumps(doc, indent=1), encoding="utf-8")
    elif change == "kb_text":
        s["kb"].write_text(json.dumps(_kb_doc(NOTES_TEXT + "\nExtra.")), encoding="utf-8")
    else:
        meta = json.loads(s["meta"].read_text(encoding="utf-8"))
        s["meta"].write_text(json.dumps({**meta, "round": 1}), encoding="utf-8")
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == [] and not Path(s["out"]).exists()


# ---------------------------------------------------------------------------- the request


def test_every_main_call_sends_the_forced_answer_tool_with_the_arms_round_2_prompt_and_cap(tmp_path: Path, live: None) -> None:
    s = _setup(tmp_path, [(2, NEUTRAL_KB), (0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_OK
    model = read_model(AGENT_FILE)
    assert model
    systems = _systems()
    assert len(client.main_calls) == 3 and len(client.probe_calls) == 2
    for kw, (eid, arm) in zip(client.main_calls, s["lost"], strict=True):
        assert kw["tool_choice"] == {"type": "tool", "name": "answer"}
        assert kw["max_tokens"] == 1024
        assert kw["model"] == model
        assert kw["system"].startswith(systems[arm])
        assert "thinking" not in kw
        assert kw["messages"] == [{"role": "user", "content": EvidencePack.model_validate(s["cards"][eid]).to_json()}]
        assert [t["name"] for t in kw["tools"]] == ["answer"]
    # The arms' prompts differ, so the startswith check above tells the arms apart.
    assert not systems[NEUTRAL_KB].startswith(systems[NEUTRAL])
    # The probes (ADR-122 D3) come first and send neither an arm's prompt nor the main cap.
    _probe_first(client)
    for probe in client.probe_calls:
        assert probe["max_tokens"] == 64
        assert not any(probe["system"].startswith(p) for p in systems.values())


def test_two_probes_come_first_on_the_probe_model_forced_then_auto(tmp_path: Path, live: None) -> None:
    s = _setup(tmp_path, [(2, NEUTRAL_KB), (0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_OK
    assert len(client.calls) == 5
    forced, auto = client.calls[0], client.calls[1]
    assert forced["model"] == PROBE and auto["model"] == PROBE
    assert forced["tool_choice"] == {"type": "tool", "name": "answer"}
    assert auto["tool_choice"] == {"type": "auto"}
    for kw in (forced, auto):
        assert kw["max_tokens"] == 64
        assert kw["system"].startswith(cc.PROBE_SYSTEM)
        assert kw["messages"] == [{"role": "user", "content": cc.PROBE_USER}]
        assert "thinking" not in kw
        assert [t["name"] for t in kw["tools"]] == ["answer"]
        assert kw["tools"][0]["input_schema"] == AiReviewVerdict.model_json_schema()
        dumped = json.dumps(kw, default=str)
        for eid, card in s["cards"].items():
            assert EvidencePack.model_validate(card).to_json() not in dumped
            assert eid not in dumped
        assert TENANT not in dumped and GREENHOUSE not in dumped
    # The two requests differ only in tool_choice.
    assert {k: v for k, v in forced.items() if k != "tool_choice"} == {k: v for k, v in auto.items() if k != "tool_choice"}
    # Every later call is a main call; no probe after a main call.
    rest = client.calls[2:]
    assert len(rest) == 3 and all(c["model"] == read_model(AGENT_FILE) != PROBE for c in rest)
    assert all(c["max_tokens"] == 1024 for c in rest)
    # The fixed probe texts: one line each, under 200 characters.
    for text in (cc.PROBE_SYSTEM, cc.PROBE_USER):
        assert 0 < len(text) < 200 and "\n" not in text and "\r" not in text
    probes = _out(s)["probes"]
    assert (probes["model"], probes["max_tokens"]) == (PROBE, 64)
    assert (probes["forced"]["tool_choice"], probes["auto"]["tool_choice"]) == ("tool", "auto")
    assert (probes["forced"]["result"], probes["auto"]["result"]) == ("accepted", "accepted")


def test_refused_when_the_auto_probe_task_is_forced(tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    assert cc.PROBE_AUTO_TASK == "f1_explain"
    monkeypatch.setattr(anthropic_mod, "FORCED_TOOL_TASKS", frozenset({"ai_review", cc.PROBE_AUTO_TASK}))
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == [] and not Path(s["out"]).exists()
    assert cc.main(_argv(s, "--dry-run", go=None)) == cc.EXIT_REFUSED  # refused in a dry run too


def test_refused_when_the_provider_does_not_force_ai_review(tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    monkeypatch.setattr(anthropic_mod, "FORCED_TOOL_TASKS", frozenset())
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == [] and not Path(s["out"]).exists()
    assert cc.main(_argv(s, "--dry-run")) == cc.EXIT_REFUSED

    monkeypatch.setattr(anthropic_mod, "FORCED_TOOL_TASKS", frozenset({"ai_review"}))
    monkeypatch.setattr(cc.run, "TASK", "f1_explain")
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == []


# ---------------------------------------------------------------------------- the reading


def test_reading_words(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    lost = [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB)]
    cases = [
        # (name, main behaviour, exit, reading, lost)
        ("zero", lambda i: answer(), cc.EXIT_OK, "CUTOFF GONE", 0),
        ("one", lambda i: text_only() if i == 2 else answer(), cc.EXIT_OK, "CUTOFF GONE", 1),
        ("two", lambda i: cut_tool() if i == 1 else text_only(out=300) if i == 3 else answer(), cc.EXIT_OK, "CUTOFF NOT GONE", 2),
        ("missing", lambda i: http(401) if i == 2 else answer(), cc.EXIT_INCOMPLETE, "NO READING", 0),
        ("stop", lambda i: http(400) if i == 3 else answer(), cc.EXIT_STOPPED, "NO READING", 0),
    ]
    for name, main_behave, code, word, n_lost in cases:
        (tmp_path / name).mkdir()
        s = _setup(tmp_path / name, lost)
        # The probes answer a schema error every time: accepted (HTTP 200), and never counted in the reading.
        client = FakeClient(_probe_aware(main_behave, probe=text_only))
        capsys.readouterr()
        assert _go(s, client) == code, name
        out = _out(s)
        assert (out["reading"], out["lost"]) == (word, n_lost), name
        assert (out["probes"]["forced"]["result"], out["probes"]["auto"]["result"]) == ("accepted", "accepted"), name
        lines = capsys.readouterr().out.splitlines()
        assert lines[0] == f"cutoff check: reading={word} lost={n_lost} of {out['calls']['recorded']} mechanism={out['mechanism']}"
        assert lines[1] == f"probes: model={PROBE} forced=accepted auto=accepted"

    # The probes' table (ADR-122 D4): the main-call reading only when both were accepted.
    assert cc.probe_reading("accepted", "accepted") is None
    assert cc.probe_reading("http_400", "accepted") == "FORCED REJECTED"
    assert cc.probe_reading("http_400", "http_400") == "BOTH REJECTED"
    for pair in (("accepted", "http_400"), ("not_run", "not_run"), ("accepted", "not_run"),
                 ("failed:LlmHttpError", "accepted"), ("http_400", "failed:LlmTimeout")):
        assert cc.probe_reading(*pair) == "NO READING", pair
    assert (cc.FORCED_REJECTED, cc.BOTH_REJECTED) == ("FORCED REJECTED", "BOTH REJECTED")

    # The rule itself, from the main calls only.
    rec = {"status": "unknown", "unknown_reason": "ungrounded_output:schema"}
    ok = {"status": "reviewed", "unknown_reason": None}
    assert cc.reading_word(3, [ok, ok, ok], None) == "CUTOFF GONE"
    assert cc.reading_word(3, [rec, ok, ok], None) == "CUTOFF GONE"
    assert cc.reading_word(3, [rec, rec, ok], None) == "CUTOFF NOT GONE"
    assert cc.reading_word(3, [ok, ok], None) == "NO READING"
    assert cc.reading_word(3, [ok, ok, ok], "stopped: ceiling") == "NO READING"
    # A schema unknown counts at any token count; another unknown reason does not.
    assert cc.lost_count([rec, {"status": "unknown", "unknown_reason": "ungrounded_output:unknown_evidence_ref"}]) == 1


def test_mechanism_is_reported_and_does_not_change_the_reading(tmp_path: Path, live: None) -> None:
    lost = [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB)]
    for name, out_tokens, mech in (("long", 900, "not shown"), ("short", 200, "shown"), ("edge", 400, "shown")):
        (tmp_path / name).mkdir()
        s = _setup(tmp_path / name, lost)
        client = FakeClient(_probe_aware(lambda i, o=out_tokens: answer(out=o)))
        assert _go(s, client) == cc.EXIT_OK
        out = _out(s)
        assert (out["reading"], out["mechanism"], out["lost"]) == ("CUTOFF GONE", mech, 0), name

    # Lost answers with a long mean stay NOT GONE, not shown.
    (tmp_path / "lost").mkdir()
    s = _setup(tmp_path / "lost", lost)
    assert _go(s, FakeClient(_probe_aware(lambda i: text_only()))) == cc.EXIT_OK
    assert (_out(s)["reading"], _out(s)["mechanism"]) == ("CUTOFF NOT GONE", "not shown")

    # Per arm: one arm above the mean is enough for "not shown"; an arm without a call is not judged.
    arm = {"recorded": 2, "output_tokens_sum": 800}
    assert cc.mechanism_word({NEUTRAL: arm, NEUTRAL_KB: {"recorded": 1, "output_tokens_sum": 401}}) == "not shown"
    assert cc.mechanism_word({NEUTRAL: arm, NEUTRAL_KB: {"recorded": 0, "output_tokens_sum": 0}}) == "shown"
    assert cc.mechanism_word({NEUTRAL: {"recorded": 0, "output_tokens_sum": 0}}) == "not shown"


# ---------------------------------------------------------------------------- the probes and the stops

FORCED_TEXT = "tool_choice: type 'tool' and 'any' are not supported\r\nfor this model"
FORCED_TEXT_ONE_LINE = "tool_choice: type 'tool' and 'any' are not supported  for this model"
LIMIT_TEXT = "You have reached your specified API usage limits."


def test_forced_rejected_when_only_the_forced_probe_gets_400(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(
        lambda i: answer(), forced=lambda: http(400, "invalid_request_error", FORCED_TEXT),
        auto=lambda: answer(out=40, inp=800),
    ))
    capsys.readouterr()
    assert _go(s, client) == cc.EXIT_STOPPED
    captured = capsys.readouterr()
    assert client.main_calls == [] and len(client.probe_calls) == 2
    _probe_first(client)
    out = _out(s)
    assert out["reading"] == "FORCED REJECTED"
    assert out["probes"]["forced"] == {
        "tool_choice": "tool", "result": "http_400", "status": 400, "error_type": "invalid_request_error",
        "error_message": FORCED_TEXT_ONE_LINE, "input_tokens": None, "output_tokens": None,
    }
    assert out["probes"]["auto"] == {
        "tool_choice": "auto", "result": "accepted", "status": None, "error_type": None, "error_message": None,
        "input_tokens": 800, "output_tokens": 40,
    }
    assert out["stop"] == "stopped: probes forced=http_400 auto=accepted"
    assert out["stop_error"] is None
    assert out["calls"] == {"planned": 3, "recorded": 0, "failed": 0}
    assert out["spend_usd"] == pytest.approx((800 * 4 + 40 * 20) / 1e6)  # the rejected probe adds nothing
    assert f"probe forced: HTTP 400: invalid_request_error: {FORCED_TEXT_ONE_LINE}" in captured.err.splitlines()
    assert "stopped: probes forced=http_400 auto=accepted" in captured.err.splitlines()
    assert "probe auto:" not in captured.err
    assert captured.out.splitlines() == [
        "cutoff check: reading=FORCED REJECTED lost=0 of 0 mechanism=not shown",
        f"probes: model={PROBE} forced=http_400 auto=accepted",
    ]
    raw_lines = [json.loads(line) for line in Path(s["raw_out"]).read_text(encoding="utf-8").splitlines()]
    assert [(r["arm"], r["run"]) for r in raw_lines] == [(None, "probe_auto")]


def test_both_rejected_when_both_probes_get_400(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(
        lambda i: answer(), forced=lambda: http(400, "invalid_request_error", LIMIT_TEXT + " forced"),
        auto=lambda: http(400, "invalid_request_error", LIMIT_TEXT + " auto"),
    ))
    capsys.readouterr()
    assert _go(s, client) == cc.EXIT_STOPPED
    err = capsys.readouterr().err.splitlines()
    assert client.main_calls == [] and len(client.probe_calls) == 2
    out = _out(s)
    assert out["reading"] == "BOTH REJECTED"
    for name in ("forced", "auto"):
        p = out["probes"][name]
        assert (p["result"], p["status"], p["error_type"], p["error_message"]) == (
            "http_400", 400, "invalid_request_error", f"{LIMIT_TEXT} {name}")
        assert f"probe {name}: HTTP 400: invalid_request_error: {LIMIT_TEXT} {name}" in err
    assert out["stop"] == "stopped: probes forced=http_400 auto=http_400"
    assert out["spend_usd"] == 0 and out["calls"]["recorded"] == 0


@pytest.mark.parametrize(
    ("forced", "auto", "words"),
    [
        (answer, lambda: http(400, "invalid_request_error", "auto refused"), ("accepted", "http_400")),
        (text_only, lambda: http(400), ("accepted", "http_400")),
        (connection_error, answer, ("failed:LlmConnectionError", "accepted")),
        (lambda: http(401, "authentication_error", "invalid x-api-key"), answer, ("failed:LlmHttpError", "accepted")),
        (lambda: RuntimeError("boom"), answer, ("failed:RuntimeError", "accepted")),
        (lambda: http(400), connection_error, ("http_400", "failed:LlmConnectionError")),
        (lambda: http(400), lambda: http(529), ("http_400", "failed:LlmHttpError")),
    ],
)
def test_other_probe_pairs_give_no_reading_and_no_main_call(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str],
    forced: Callable[[], Any], auto: Callable[[], Any], words: tuple[str, str],
) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(lambda i: answer(), forced=forced, auto=auto))
    capsys.readouterr()
    assert _go(s, client) == cc.EXIT_STOPPED
    captured = capsys.readouterr()
    # One request per probe (no retry, not even of a transient error), and no main call.
    assert client.main_calls == [] and len(client.probe_calls) == 2
    _probe_first(client)
    out = _out(s)
    assert out["reading"] == "NO READING"
    assert (out["probes"]["forced"]["result"], out["probes"]["auto"]["result"]) == words
    assert out["stop"] == f"stopped: probes forced={words[0]} auto={words[1]}"
    assert captured.out.splitlines()[1] == f"probes: model={PROBE} forced={words[0]} auto={words[1]}"
    if words[0] == "failed:LlmHttpError":
        p = out["probes"]["forced"]
        assert (p["status"], p["error_type"], p["error_message"]) == (401, "authentication_error", "invalid x-api-key")
        assert "probe forced: HTTP 401: authentication_error: invalid x-api-key" in captured.err.splitlines()


def test_http_400_stop_line_and_json_carry_the_api_error_text(
    tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]
) -> None:
    long_message = "tool_choice rejected: " + "m" * 978
    assert len(long_message) == 1000
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB), (3, NEUTRAL)])
    client = FakeClient(_probe_aware(lambda i: http(400, "invalid_request_error", long_message) if i == 2 else answer()))
    capsys.readouterr()
    assert _go(s, client) == cc.EXIT_STOPPED
    err = capsys.readouterr().err.splitlines()
    assert len(client.main_calls) == 2  # the 400 is not retried and no main call follows it
    _probe_first(client)
    assert client.calls[-1]["model"] != PROBE  # no probe after the main calls
    out = _out(s)
    cut = long_message[:300]
    where = "main call 2 of 4 (arm neutral_kb)"
    assert out["stop"] == f"stopped: http 400 on {where}: invalid_request_error: {cut}"
    assert out["stop"].endswith(f": invalid_request_error: {cut}") and long_message not in out["stop"]
    assert out["stop_error"] == {"status": 400, "error_type": "invalid_request_error", "error_message": cut}
    assert out["calls"] == {"planned": 4, "recorded": 1, "failed": 1}
    assert out["reading"] == "NO READING"
    assert (out["probes"]["forced"]["result"], out["probes"]["auto"]["result"]) == ("accepted", "accepted")
    assert out["stop"] in err
    assert f"call failed: {where}: LlmHttpError HTTP 400: invalid_request_error: {cut}" in err

    # Without an error body the stop line and the call-failed line are as before.
    (tmp_path / "bare").mkdir()
    s = _setup(tmp_path / "bare", [(0, NEUTRAL), (1, NEUTRAL_KB)])
    capsys.readouterr()
    assert _go(s, FakeClient(_probe_aware(lambda i: http(400)))) == cc.EXIT_STOPPED
    err = capsys.readouterr().err.splitlines()
    out = _out(s)
    assert out["stop"] == "stopped: http 400 on main call 1 of 2 (arm neutral)"
    assert out["stop_error"] == {"status": 400, "error_type": None, "error_message": None}
    assert "call failed: main call 1 of 2 (arm neutral): LlmHttpError HTTP 400" in err


def test_probes_count_in_the_ceiling_and_the_spend(tmp_path: Path, live: None) -> None:
    # The probes' measured tokens (a schema error's too) are spent; a probe with an error adds nothing.
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(lambda i: answer(out=200, inp=1500),
                                     forced=lambda: answer(out=30, inp=700), auto=lambda: text_only(out=50)))
    assert _go(s, client) == cc.EXIT_OK
    out = _out(s)
    assert (out["probes"]["forced"]["input_tokens"], out["probes"]["forced"]["output_tokens"]) == (700, 30)
    assert (out["probes"]["auto"]["input_tokens"], out["probes"]["auto"]["output_tokens"]) == (1500, 50)
    assert out["spend_usd"] == pytest.approx((1500 * 2 * 4 + 700 * 4 + 1500 * 4 + (200 * 2 + 30 + 50) * 20) / 1e6)
    assert out["constants"]["PROBE_MAX_TOKENS"] == 64

    # A ceiling that refuses the probes: both not_run, zero calls. One probe's bound: its estimate + 64 * 50000.
    bound = (_expected_probe_tokens() * 4 + 64 * 50000) / 1e6
    assert bound > 3
    (tmp_path / "none").mkdir()
    s = _setup(tmp_path / "none", [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient()
    assert _go(s, client, "--price-output", "50000") == cc.EXIT_STOPPED
    out = _out(s)
    assert client.calls == []
    assert (out["probes"]["forced"]["result"], out["probes"]["auto"]["result"]) == ("not_run", "not_run")
    assert out["stop"].startswith("stopped: ceiling") and "the forced probe" in out["stop"]
    assert (out["reading"], out["spend_usd"]) == ("NO READING", 0)

    # The forced probe fits, its measured spend leaves no room for the auto probe's bound.
    bound = (_expected_probe_tokens() * 4 + 64 * 40000) / 1e6
    spent = (10 * 4 + 64 * 40000) / 1e6
    assert bound <= 3 < spent + bound
    (tmp_path / "one").mkdir()
    s = _setup(tmp_path / "one", [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(lambda i: answer(), probe=lambda: answer(out=64, inp=10)))
    assert _go(s, client, "--price-output", "40000") == cc.EXIT_STOPPED
    out = _out(s)
    assert len(client.calls) == 1 and client.calls[0]["tool_choice"]["type"] == "tool"
    assert (out["probes"]["forced"]["result"], out["probes"]["auto"]["result"]) == ("accepted", "not_run")
    assert out["stop"].startswith("stopped: ceiling") and "the auto probe" in out["stop"]
    assert (out["reading"], out["spend_usd"]) == ("NO READING", pytest.approx(spent))


def test_ceiling_is_checked_before_every_call_including_the_probe(tmp_path: Path, live: None) -> None:
    # Each main answer spends (13 * 1 + 1000 * 1000) / 1e6 = 1.000013 USD, each probe (13 + 10 * 1000) / 1e6 =
    # 0.010013; a main bound is its input estimate + 1024 * 1000 / 1e6, a probe bound its estimate + 64 * 1000 / 1e6.
    systems = _systems()
    prices = ("--price-input", "1", "--price-output", "1000")
    probe_spend = 2 * 0.010013

    # The probes fit, two main calls fit; the third main call is refused before it is sent.
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL)])
    bound = {p: (_expected_tokens(systems[p[1]], s["cards"][p[0]]) + 1024 * 1000) / 1e6 for p in s["lost"]}
    probe_bound = (_expected_probe_tokens() + 64 * 1000) / 1e6
    assert 0.010013 + probe_bound <= 3
    assert probe_spend + 1.000013 + bound[s["lost"][1]] <= 3 < probe_spend + 2.000026 + bound[s["lost"][2]]
    client = FakeClient(_probe_aware(lambda i: answer(out=1000, inp=13), probe=lambda: answer(out=10, inp=13)))
    assert _go(s, client, *prices) == cc.EXIT_STOPPED
    out = _out(s)
    assert len(client.probe_calls) == 2 and len(client.main_calls) == 2 and len(client.calls) == 4
    assert out["stop"].startswith("stopped: ceiling") and "main call 3 of 3" in out["stop"]
    assert (out["reading"], out["calls"]["recorded"]) == ("NO READING", 2)
    assert out["spend_usd"] == pytest.approx(probe_spend + 2.000026)

    # Without the probes' spend the third call would fit: the main-call ceiling includes the probes.
    (tmp_path / "edge").mkdir()
    s = _setup(tmp_path / "edge", [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL)])
    # Pick the main answers so that two of them plus the third bound sit just under 3 without the probes.
    third = (_expected_tokens(systems[NEUTRAL], s["cards"][s["ids"][2]]) + 1024 * 1000) / 1e6
    main_out = math.floor(((3 - third) / 2 * 1e6 - 13) / 1000)
    main_spend = (13 + main_out * 1000) / 1e6
    assert 2 * main_spend + third <= 3 < 2 * main_spend + third + probe_spend
    client = FakeClient(_probe_aware(lambda i, o=main_out: answer(out=o, inp=13), probe=lambda: answer(out=10, inp=13)))
    assert _go(s, client, *prices) == cc.EXIT_STOPPED
    assert len(client.main_calls) == 2 and _out(s)["stop"].startswith("stopped: ceiling")

    # The first main call itself: a bound above the ceiling stops before it is sent (the probes fit).
    (tmp_path / "first").mkdir()
    s = _setup(tmp_path / "first", [(0, NEUTRAL)])
    client = FakeClient()
    assert _go(s, client, "--price-output", "4000") == cc.EXIT_STOPPED
    assert client.main_calls == [] and len(client.probe_calls) == 2
    assert _out(s)["stop"].startswith("stopped: ceiling") and "main call 1 of 1" in _out(s)["stop"]


def test_three_failed_calls_in_a_row_stop_the_main_calls(tmp_path: Path, live: None) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB), (3, NEUTRAL)])
    client = FakeClient(_probe_aware(lambda i: connection_error()))
    assert _go(s, client) == cc.EXIT_STOPPED
    out = _out(s)
    # Each failed call is the gateway's 1 + MAX_RETRIES attempts; the runner adds none.
    assert len(client.main_calls) == 3 * 3
    assert out["stop"].startswith("stopped: 3 calls failed in a row")
    assert out["calls"] == {"planned": 4, "recorded": 0, "failed": 3}
    assert out["reading"] == "NO READING" and out["stop_error"] is None
    _probe_first(client)
    assert len(client.probe_calls) == 2

    (tmp_path / "http").mkdir()
    s = _setup(tmp_path / "http", [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB), (3, NEUTRAL)])
    client = FakeClient(_probe_aware(lambda i: http(401, "authentication_error", "invalid\nkey")))
    assert _go(s, client) == cc.EXIT_STOPPED
    out = _out(s)
    assert len(client.main_calls) == 3 and out["calls"]["failed"] == 3
    # The last LlmHttpError of the run of failures is the stop error.
    assert out["stop_error"] == {"status": 401, "error_type": "authentication_error", "error_message": "invalid key"}
    assert out["stop"] == "stopped: 3 calls failed in a row (last: LlmHttpError HTTP 401)"


def test_schema_error_is_never_asked_again(tmp_path: Path, live: None) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(lambda i: text_only()))
    assert _go(s, client) == cc.EXIT_OK
    assert len(client.main_calls) == 2
    assert _out(s)["by_arm"][NEUTRAL]["at_cap"] == 1


def test_egress_violation_and_unexpected_errors_stop_everything(tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient(_probe_aware(lambda i: RuntimeError("boom") if i == 2 else answer()))
    assert _go(s, client) == cc.EXIT_STOPPED
    out = _out(s)
    assert out["stop"].startswith("stopped: unexpected RuntimeError")
    # The probes ran first (both accepted); nothing runs after the stop.
    _probe_first(client)
    assert len(client.main_calls) == 2 and len(client.probe_calls) == 2
    assert (out["probes"]["forced"]["result"], out["probes"]["auto"]["result"]) == ("accepted", "accepted")

    def egress(*_a: Any, **_k: Any) -> None:
        raise EgressViolation("tenant_id")

    (tmp_path / "egress").mkdir()
    s = _setup(tmp_path / "egress", [(0, NEUTRAL), (1, NEUTRAL_KB)])
    monkeypatch.setattr(gateway_mod, "check_egress", egress)  # the per-call guard; the pre-flight one passes
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_STOPPED
    out = _out(s)
    # The probes do not pass the gateway (ADR-122 D3); the first main call is stopped by its egress guard.
    assert client.main_calls == [] and len(client.probe_calls) == 2
    assert out["stop"].startswith("stopped: egress violation, rule tenant_id")
    assert out["reading"] == "NO READING"


def test_a_card_holding_the_tenant_id_is_refused_before_any_call(tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL)])
    monkeypatch.setenv("KB_EVAL_TENANT_ID", "humidity")  # every card holds this word
    client = FakeClient()
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == []


# ---------------------------------------------------------------------------- pre-check and output


def test_precheck_counts_text_json_object_and_missing(tmp_path: Path, live: None, capsys: pytest.CaptureFixture[str]) -> None:
    lost = [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB), (3, NEUTRAL_KB)]
    s0 = _setup(tmp_path, lost, raw=[])  # for the ids only
    ids = s0["ids"]
    raw = [
        {"episode_id": ids[0], "arm": NEUTRAL, "run": 1, "raw_text": f"{RAW_MARK} text to the cap"},
        {"episode_id": ids[1], "arm": NEUTRAL_KB, "run": 1, "raw_text": '{"verdict": "likely_false_alarm"}'},
        {"episode_id": ids[2], "arm": NEUTRAL_KB, "run": 1, "raw_text": "[1, 2]"},   # JSON, not an object
        {"episode_id": ids[3], "arm": NEUTRAL_KB, "run": 2, "raw_text": "{}"},        # run 2: not this pair's
        {"episode_id": ids[3], "arm": NEUTRAL, "run": 1, "raw_text": "{}"},           # not selected
        {"episode_id": ids[0], "arm": NEUTRAL, "run": 2, "raw_text": "{}"},
    ]
    expected = {NEUTRAL: {"text": 1, "json_object": 0, "missing": 0},
                NEUTRAL_KB: {"text": 1, "json_object": 1, "missing": 1}}
    (tmp_path / "dry").mkdir()
    s = _setup(tmp_path / "dry", lost, raw=raw)
    capsys.readouterr()
    assert cc.main(_argv(s, "--dry-run", go=None)) == cc.EXIT_OK
    assert ("precheck: arm neutral text 1, json_object 0, missing 0; arm neutral_kb text 1, json_object 1, missing 1"
            in capsys.readouterr().out.splitlines())
    assert _go(s, FakeClient()) == cc.EXIT_OK
    assert _out(s)["precheck"] == expected

    assert cc.precheck([("a", NEUTRAL)], [{"episode_id": "a", "arm": NEUTRAL, "run": 1, "raw_text": None}]) == {
        NEUTRAL: {"text": 1, "json_object": 0, "missing": 0}, NEUTRAL_KB: {"text": 0, "json_object": 0, "missing": 0}}

    # A selected key twice is refused.
    (tmp_path / "dup").mkdir()
    s = _setup(tmp_path / "dup", lost, raw=raw + [raw[0]])
    assert cc.main(_argv(s, "--dry-run", go=None)) == cc.EXIT_REFUSED
    # A raw line that is not JSON is refused.
    (tmp_path / "torn").mkdir()
    s = _setup(tmp_path / "torn", lost, raw=raw)
    with open(s["raw2"], "a", encoding="utf-8") as f:
        f.write('{"episode_id": "x", "arm"\n')
    assert cc.main(_argv(s, "--dry-run", go=None)) == cc.EXIT_REFUSED


def _walk(value: Any, keys: set[str], leaves: list[Any]) -> None:
    """Collect every key of every object and every leaf value."""
    if isinstance(value, dict):
        for k, v in value.items():
            keys.add(k)
            _walk(v, keys, leaves)
    elif isinstance(value, list):
        for v in value:
            _walk(v, keys, leaves)
    else:
        leaves.append(value)


def test_output_holds_counts_only(tmp_path: Path, live: None) -> None:
    lost = [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB), (3, NEUTRAL_KB)]
    s = _setup(tmp_path, lost)
    outs = {1: answer(out=250), 2: text_only(out=1024), 3: cut_tool(out=1100), 4: answer(out=150)}
    client = FakeClient(_probe_aware(lambda i: outs[i]))
    assert _go(s, client) == cc.EXIT_OK
    text = Path(s["out"]).read_text(encoding="utf-8")
    assert text.endswith("}\n") and text == json.dumps(json.loads(text), indent=1) + "\n"
    out = json.loads(text)

    # What it holds: the counts of the calls made.
    assert out["selected"] == {NEUTRAL: 1, NEUTRAL_KB: 3}
    assert out["calls"] == {"planned": 4, "recorded": 4, "failed": 0}
    assert out["by_arm"][NEUTRAL] == {
        "recorded": 1, "lost": 0, "at_cap": 0, "unknown_evidence_ref": 0, "reviewed": 1,
        "input_tokens_sum": 1500, "output_tokens_sum": 250, "output_tokens_max": 250,
    }
    assert out["by_arm"][NEUTRAL_KB] == {
        "recorded": 3, "lost": 2, "at_cap": 2, "unknown_evidence_ref": 0, "reviewed": 1,
        "input_tokens_sum": 4500, "output_tokens_sum": 2274, "output_tokens_max": 1100,
    }
    assert (out["lost"], out["reading"], out["mechanism"]) == (2, "CUTOFF NOT GONE", "not shown")
    assert out["forced_tool_tasks"] == ["ai_review"] and out["max_output_tokens"] == 1024
    assert out["prompt_versions"] == {NEUTRAL: NEUTRAL2_VERSION, NEUTRAL_KB: KB2_VERSION}
    assert out["constants"] == {"CEILING_USD": 3, "LOST_MAX": 1, "MECHANISM_MEAN_MAX": 400, "PROBE_MAX_TOKENS": 64}
    assert out["rule"] == "A number of this check changes no prompt, cap, schema, constant or flag (ADR-120 section 6)."
    assert out["go"] == GO and out["ceiling_usd"] == 3 and out["stop"] is None and out["stop_error"] is None
    assert out["probes"] == {
        "model": PROBE, "max_tokens": 64,
        "forced": {"tool_choice": "tool", "result": "accepted", "status": None, "error_type": None,
                   "error_message": None, "input_tokens": 1500, "output_tokens": 200},
        "auto": {"tool_choice": "auto", "result": "accepted", "status": None, "error_type": None,
                 "error_message": None, "input_tokens": 1500, "output_tokens": 200},
    }
    assert "probe" not in out
    assert {k: v["name"] for k, v in out["source"].items()} == {
        "verdicts": "kb_retest2_verdicts.jsonl", "diagnosis": "kb_retest2_diagnosis.json",
        "meta": "kb_retest2_run_meta.json", "kb_text": "kb_retest2_kb_text.json"}
    assert out["source"]["verdicts"]["sha256"] == _sha(s["verdicts"])
    # Four main calls and the two probes (1500 in, 200 out each), at the default prices 4 / 20.
    assert out["spend_usd"] == pytest.approx((1500 * 6 * 4 + (250 + 1024 + 1100 + 150 + 200 + 200) * 20) / 1e6)

    # What it never holds.
    keys: set[str] = set()
    leaves: list[Any] = []
    _walk(out, keys, leaves)
    assert {"by_arm", "recorded", "probes", "precheck"} <= keys and not keys & FORBIDDEN_KEYS
    long_strings = [v for v in leaves if isinstance(v, str) and len(v) > 80]
    assert out["rule"] in long_strings
    error_messages = {out["probes"][p]["error_message"] for p in ("forced", "auto")}
    if out["stop_error"] is not None:
        error_messages.add(out["stop_error"]["error_message"])
    for leaf in long_strings:
        assert leaf == out["rule"] or leaf == out["stop"] or leaf in error_messages or set(leaf) <= HEX, leaf[:40]
    for secret in (REASON_MARK, RAW_MARK, TENANT, GREENHOUSE, KEY, "likely_false_alarm", "medium", *s["ids"]):
        assert secret not in text

    # The raw answers go to --raw-out only: arm, probe_forced / probe_auto / main, raw_text; no episode id.
    raw_lines = [json.loads(line) for line in Path(s["raw_out"]).read_text(encoding="utf-8").splitlines()]
    assert [(r["arm"], r["run"]) for r in raw_lines] == [
        (None, "probe_forced"), (None, "probe_auto"),
        (NEUTRAL, "main"), (NEUTRAL_KB, "main"), (NEUTRAL_KB, "main"), (NEUTRAL_KB, "main")]
    assert all(set(r) == {"arm", "run", "raw_text"} for r in raw_lines)
    assert RAW_MARK in raw_lines[3]["raw_text"] and REASON_MARK in raw_lines[2]["raw_text"]


def test_output_is_written_after_a_stop(tmp_path: Path, live: None) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    assert _go(s, FakeClient(_probe_aware(lambda i: http(400)))) == cc.EXIT_STOPPED
    out = _out(s)
    assert out["stop"].startswith("stopped: http 400") and out["calls"]["recorded"] == 0
    assert out["by_arm"][NEUTRAL]["output_tokens_max"] is None
    assert Path(s["out"]).read_text(encoding="utf-8").endswith("\n")


# ---------------------------------------------------------------------------- dry run and live guard


def test_dry_run_calls_nothing_and_needs_no_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    for name in ("KB_RETEST_LIVE", "ANTHROPIC_API_KEY", "KB_EVAL_TENANT_ID", "KB_EVAL_GREENHOUSE_ID"):
        monkeypatch.delenv(name, raising=False)
    lost = [(0, NEUTRAL), (1, NEUTRAL_KB), (2, NEUTRAL_KB)]
    s = _setup(tmp_path, lost)

    def factory(_model: str) -> Any:
        raise AssertionError("a dry run builds no provider")

    capsys.readouterr()
    assert cc.main(_argv(s, "--dry-run", raw=False, go=None), provider_factory=factory) == cc.EXIT_OK
    lines = capsys.readouterr().out.splitlines()
    systems = _systems()
    tok = {(eid, arm): _expected_tokens(systems[arm], s["cards"][eid]) for eid, arm in s["lost"]}
    arm_bound = {arm: sum((t * 4 + 1024 * 20) / 1e6 for (e, a), t in tok.items() if a == arm) for arm in (NEUTRAL, NEUTRAL_KB)}
    probes_bound = 2 * (_expected_probe_tokens() * 4 + 64 * 20) / 1e6  # both probes (ADR-122 D6)
    total = arm_bound[NEUTRAL] + arm_bound[NEUTRAL_KB] + probes_bound
    assert probes_bound > 0
    assert lines == [
        "selected: arm neutral 1, arm neutral_kb 2; total 3",
        f"cost bound: arm neutral USD {arm_bound[NEUTRAL]:.2f}, arm neutral_kb USD {arm_bound[NEUTRAL_KB]:.2f}, "
        f"probes USD {probes_bound:.2f}, total USD {total:.2f} at 4 / 20 per million tokens; ceiling USD 3",
        "dry run: PASS",
    ]
    assert not Path(s["out"]).exists() and not Path(s["raw_out"]).exists()

    # With the raw file the pre-check counts are printed too.
    assert cc.main(_argv(s, "--dry-run", go=None), provider_factory=factory) == cc.EXIT_OK
    assert "precheck: arm neutral text 1, json_object 0, missing 0; arm neutral_kb text 2, json_object 0, missing 0" in capsys.readouterr().out

    # A bound above the ceiling is refused.
    assert cc.main(_argv(s, "--dry-run", "--price-output", "2000", go=None), provider_factory=factory) == cc.EXIT_REFUSED
    # Inputs that do not exist are refused.
    missing = tmp_path / "nope"
    argv = _argv(s, "--dry-run", go=None)
    argv[argv.index("--round2-verdicts") + 1] = str(missing)
    assert cc.main(argv, provider_factory=factory) == cc.EXIT_REFUSED


def test_live_run_needs_the_env_the_go_and_a_raw_out_outside_the_repository(
    tmp_path: Path, live: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = _setup(tmp_path, [(0, NEUTRAL), (1, NEUTRAL_KB)])
    client = FakeClient()

    monkeypatch.delenv("KB_RETEST_LIVE")
    assert _go(s, client) == cc.EXIT_REFUSED
    monkeypatch.setenv("KB_RETEST_LIVE", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    assert _go(s, client) == cc.EXIT_REFUSED
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.delenv("KB_EVAL_TENANT_ID")
    assert _go(s, client) == cc.EXIT_REFUSED
    monkeypatch.setenv("KB_EVAL_TENANT_ID", TENANT)
    assert _go(s, client, go=None) == cc.EXIT_REFUSED
    assert _go(s, client, go="   ") == cc.EXIT_REFUSED
    assert _go(s, client, raw=False) == cc.EXIT_REFUSED  # a live run needs the pre-check input

    inside = REPO_ROOT / "cutoff_check_raw_never_written.jsonl"
    argv = _argv(s)
    argv[argv.index("--raw-out") + 1] = str(inside)
    assert cc.main(argv, provider_factory=lambda m: AnthropicProvider(api_key=None, model=m, client=client)) == cc.EXIT_REFUSED
    assert not inside.exists()
    argv = _argv(s)
    argv[argv.index("--round2-raw") + 1] = str(REPO_ROOT / "round2_raw_inside.jsonl")
    assert cc.main(argv) == cc.EXIT_REFUSED
    argv = _argv(s)
    argv[argv.index("--out-json") + 1] = str(s["verdicts"])
    assert cc.main(argv) == cc.EXIT_REFUSED
    argv = _argv(s)
    argv[argv.index("--out-json") + 1] = str(s["raw_out"])
    assert cc.main(argv) == cc.EXIT_REFUSED

    Path(s["raw_out"]).parent.mkdir(parents=True, exist_ok=True)
    Path(s["raw_out"]).write_text("earlier\n", encoding="utf-8")
    assert _go(s, client) == cc.EXIT_REFUSED
    assert client.calls == [] and not Path(s["out"]).exists()

    Path(s["raw_out"]).unlink()
    assert _go(s, client) == cc.EXIT_OK
    assert len(client.calls) == 2 + 2  # two probes, two main calls
    out = _out(s)
    assert out["go"] == GO and out["go_recorded_utc"] == out["started_utc"]
