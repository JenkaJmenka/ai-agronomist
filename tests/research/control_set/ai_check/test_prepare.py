"""Tests of the free step of the AI check (ADR-113 D5, D6, D7, section 4.3; task PC-5).

Step (1) is the real ``ai_check.episodes`` on a synthetic control-set directory in ``tmp_path``; step (2) is
replaced by a function that writes a card file of synthetic packs (built as ``ai_review_eval/test_run.py``
builds them) and a facts file. No tenant file is read (``PASS1_TENANT_CSV`` names an empty stand-in), no
upload, no provider, no paid call.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from src.api.services.llm import gateway as gateway_mod
from src.api.services.llm.ai_review import AI_REVIEW_SYSTEM_PROMPT, AiReviewVerdict
from src.api.services.llm.providers import anthropic as anthropic_provider_mod
from src.api.services.llm.types import (
    ChannelWindow,
    EpisodeEvidence,
    EvidencePack,
    RepeatCount,
    RepeatEvidence,
    WindowStats,
)
from tests.research.control_set import schema
from tests.research.control_set.ai_check import prepare
from tests.research.kb_eval.run_ab import CHARS_PER_TOKEN, INPUT_TOKEN_FACTOR_PERCENT, TOOL_OVERHEAD_TOKENS

REPO_ROOT = Path(__file__).resolve().parents[4]
COMMITTED_META = REPO_ROOT / "tests" / "research" / "results" / "ai_review_run1_run_meta.json"
ARMS = ("with_repeats", "no_repeats")
MILLION = 1_000_000
TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}|T\d{2}:\d{2}")

TYPES = {
    "types": {"stuck": {"name": "stuck", "target": "stuck"}},
    "sources": {"stuck_tolerant": "stuck"},
}

# ADR-113 section 4.3, typed here from the ADR (not read from prepare.py).
SUMMARY_KEYS = {
    "episodes_sha256", "cards_sha256", "commit", "tracked_changes_at_run", "control_set", "price", "ceiling_usd",
    "arms", "cases", "episodes", "plan", "bound_usd", "expected_usd", "dry_run",
}
CONTROL_SET_KEYS = {"commit", "set_version", "cases_sha256"}
PRICE_KEYS = {"input", "output", "source"}
CASE_KEYS = {"case_id", "expected_verdict", "label_status", "episodes", "cards", "cards_with_readings"}
EPISODES_KEYS = {"distinct", "pairs", "in_several_cases", "conflict", "skipped_no_card", "by_source", "by_row"}
BY_ROW_KEYS = {"upload", "linked", "inserted"}
PLAN_KEYS = {"calls", "by_arm"}
ARM_KEYS = {"calls", "input_tokens", "output_tokens", "bound_usd"}


# ---------------------------------------------------------------------------- the synthetic control-set dir


def _t(day: int, hour: int = 0) -> str:
    return f"2026-10-{day:02d}T{hour:02d}:00:00+00:00"


def _case(cid: str, channel: str, episodes: str, day: int) -> dict[str, Any]:
    period = {"start": _t(day, 0), "end": _t(day, 12)}
    return {
        "id": cid, "kind": "real", "type": "stuck", "title": "Synthetic case", "channels": [channel],
        "period": dict(period),
        "expected": {
            "episodes": episodes, "channels": [channel], "silent_channels": [], "count_types": ["*"],
            "period": dict(period), "tolerance_start_hours": 0, "tolerance_end_hours": 0,
        },
        "label_status": "proposed", "confirmed_by": None, "confirmed_at": None, "source_ref": "F", "note": "",
        "chart_panels": [[channel]], "generated": None,
    }


def _ep(channel: str, day: int, start: int, end: int) -> dict[str, Any]:
    return {"channels": [channel], "start": _t(day, start), "end": _t(day, end), "sources": ["stuck_tolerant"],
            "table": "site_detector_episodes", "mode": "shadow", "ongoing": False}


CASES = [_case("R01", "humidity", "1", 2), _case("R02", "temperature", "0", 5), _case("R03", "co2", "1", 8)]
REAL = [_ep("humidity", 2, 1, 2), _ep("humidity", 2, 3, 5), _ep("humidity", 2, 6, 7), _ep("temperature", 5, 1, 4)]
MATCHED = {"R01": 3, "R02": 1, "R03": 0}


def _eid(e: dict[str, Any]) -> str:
    return f"{e['table']}|{'+'.join(e['sources'])}|{'+'.join(e['channels'])}|{e['start']}"


EPISODE_IDS = [_eid(e) for e in REAL]
REAL_MAKE_EPISODES = prepare.make_episodes
REAL_MAKE_CARDS = prepare.make_cards


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.cs_dir = tmp_path / "control_set"
        self.cs_dir.mkdir()
        set_dir = tmp_path / "set"
        set_dir.mkdir()
        self.cases = set_dir / "cases.json"
        (set_dir / "types.json").write_text(json.dumps(TYPES), encoding="utf-8")
        self.cases.write_text(json.dumps({"set_version": 2, "timezone": "UTC", "generated_seed": 7,
                                          "sources": {"F": "synthetic"}, "cases": CASES}), encoding="utf-8")
        schema.load_cases(self.cases)
        (self.cs_dir / "episodes_today.json").write_text(json.dumps({"real": REAL, "generated": []}), encoding="utf-8")
        (self.cs_dir / "control_set_score.json").write_text(json.dumps({
            "set_version": 2, "cases_sha256": schema.file_sha256(self.cases),
            "cases": [{"id": k, "matched": v} for k, v in MATCHED.items()],
            "meta": {"commit": "c0ffee1", "tenant": {"sha256": "tenant-sha"}},
        }), encoding="utf-8")
        self.out = tmp_path / "ai_check"
        self.tenant = tmp_path / "tenant_stand_in.csv"
        self.tenant.write_text("not a tenant file\n", encoding="utf-8")
        self.card_calls: list[dict[str, Any]] = []

    def argv(self, ceiling: str = "12", *extra: str, out: Path | None = None) -> list[str]:
        return ["--control-set-dir", str(self.cs_dir), "--out-dir", str(out or self.out), "--ceiling-usd", ceiling,
                "--cases", str(self.cases), *extra]

    def check_argv(self, ceiling: str = "12", *extra: str) -> list[str]:
        return ["--check-summary", "--out-dir", str(self.out), "--ceiling-usd", ceiling, *extra]

    def summary(self) -> dict[str, Any]:
        return json.loads((self.out / "prepare_summary.json").read_text(encoding="utf-8"))

    def cards(self) -> dict[str, Any]:
        return json.loads((self.out / "cards.json").read_text(encoding="utf-8"))["cards"]


def _pack(onset: datetime, channel: str, size: int) -> EvidencePack:
    rep = RepeatEvidence(
        ref="ev3", detector_id="stuck_tolerant", channel=channel,
        window_start=onset - timedelta(days=180), window_end=onset + timedelta(days=180),
        source="site_detector_episodes", includes_shadow=True,
        same_detector=RepeatCount(count=4, earlier_count=2), same_level=None,
        level_rule="frozen_level_within_dwell_width", no_level_reason="detector_gives_no_level",
        others_without_level=1,
    )
    windows = [
        ChannelWindow(ref=f"ev{2 + i if i == 0 else 3 + i}", channel=channel,
                      episode=WindowStats(min=80.0 + i, max=80.1 + i, mean=80.05 + i, count=36 + i))
        for i in range(size)
    ]
    return EvidencePack(
        episode=EpisodeEvidence(
            ref="ev1", path="upload", detector_ids=["stuck_tolerant"], channels=[channel], onset=onset,
            end=onset + timedelta(hours=3), duration_minutes=180.0, ongoing=False,
        ),
        channel_windows=windows,
        repeats=rep,
    )


def fake_cards(env: Env):
    """Step (2) replaced: one synthetic pack per entry of the episode file, plus the facts file."""

    def make(argv: list[str]) -> int:
        import os

        env.card_calls.append({"argv": list(argv), "environ": dict(os.environ)})
        flags = dict(zip(argv[::2], argv[1::2]))
        doc = json.loads(Path(flags["--episodes"]).read_text(encoding="utf-8"))
        cards, facts = {}, []
        for i, e in enumerate(doc["episodes"]):
            pack = _pack(datetime.fromisoformat(e["onset"]), e["channel"], 1 + i)
            cards[e["episode_id"]] = pack.model_dump(mode="json")
            facts.append({"episode_id": e["episode_id"], "case_ids": [c["case_id"] for c in e["cases"]],
                          "row": "inserted", "repeats_source": "site_detector_episodes", "same_detector_count": 4,
                          "same_level_count": None, "no_level_reason": "detector_gives_no_level",
                          "has_readings": True})
        Path(flags["--out"]).write_text(json.dumps({"meta": {}, "cards": cards}), encoding="utf-8")
        Path(flags["--facts-out"]).write_text(json.dumps({"meta": {}, "episodes": facts}), encoding="utf-8")
        return 0

    return make


@pytest.fixture
def env(tmp_path, monkeypatch) -> Env:
    e = Env(tmp_path)
    for name in ("AI_REVIEW_EVAL_LIVE", "SITE_DETECTOR_ALERTING_FORCE_OFF", "ANTHROPIC_API_KEY", "VOYAGE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    import os

    for name in [k for k in os.environ if k.startswith("LLM_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("PASS1_TENANT_CSV", str(e.tenant))
    monkeypatch.setattr(prepare, "make_cards", fake_cards(e))
    return e


def run(argv: list[str], capsys) -> tuple[int, list[str]]:
    code = prepare.main(argv)
    return code, capsys.readouterr().out.splitlines()


# ---------------------------------------------------------------------------- the test's own arithmetic


def _ceil_div(a: int, b: int) -> int:
    return -(-a // b)


def _tokens(pack: EvidencePack) -> int:
    schema_tokens = _ceil_div(len(json.dumps(AiReviewVerdict.model_json_schema())), CHARS_PER_TOKEN)
    billed = _ceil_div(len(AI_REVIEW_SYSTEM_PROMPT) + len(pack.to_json()), CHARS_PER_TOKEN) + schema_tokens
    billed += TOOL_OVERHEAD_TOKENS
    return _ceil_div(billed * INPUT_TOKEN_FACTOR_PERCENT, 100)


def own_figures(cards: dict[str, Any], meta_path: Path) -> dict[str, Any]:
    """Per arm: calls, input tokens, bound; and the expectation, from the packs and the meta alone."""
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    pin, pout = Fraction(str(meta["price_input"])), Fraction(str(meta["price_output"]))
    cap = int(meta["max_output_tokens"])
    m = Fraction(meta["tokens"]["output"], meta["calls"]["recorded"])
    out: dict[str, Any] = {"pin": pin, "pout": pout, "m": m}
    for arm in ARMS:
        toks = []
        for card in cards.values():
            body = card if arm == "with_repeats" else {k: v for k, v in card.items() if k != "repeats"}
            toks.append(_tokens(EvidencePack.model_validate(body)))
        bound = sum(((t * pin + cap * pout) / MILLION for t in toks), Fraction(0))
        expected = (sum(toks) * pin + len(toks) * m * pout) / MILLION
        out[arm] = {"calls": len(toks), "input_tokens": sum(toks), "bound": bound, "expected": expected}
    return out


# ---------------------------------------------------------------------------- tests


def test_free_step_prints_counts_plan_bound_and_pass(env, capsys):
    code, lines = run(env.argv(), capsys)
    assert code == 0
    assert lines[-1] == "dry run: PASS"
    assert lines[:3] == [
        "R01: expected true (proposed), episodes 3, cards 3, with readings 3",
        "R02: expected false (proposed), episodes 1, cards 1, with readings 1",
        "R03: expected true (proposed), episodes 0, cards 0, with readings 0",
    ]
    assert lines[3] == "episodes: distinct 4, pairs 4, in several cases 0, conflict 0, skipped 0"
    assert lines[4] == "plan: 8 calls; arm with_repeats 4; arm no_repeats 4"
    estimates = [ln for ln in lines if ln.startswith("estimate: ")]
    assert len(estimates) == 2
    for arm, ln in zip(ARMS, estimates):
        assert re.fullmatch(rf"estimate: arm {arm} input \d+ tokens at the factor 1\.62, output at most 4096 tokens", ln)
    bound = [ln for ln in lines if ln.startswith("cost bound: ")]
    assert len(bound) == 1
    assert re.fullmatch(
        r"cost bound: arm with_repeats USD \d+\.\d\d, arm no_repeats USD \d+\.\d\d, selection USD \d+\.\d\d at "
        r"4 / 20 per million tokens \(price of run 1's meta\); ceiling USD 12", bound[0])
    expected = [ln for ln in lines if ln.startswith("expected: ")]
    assert len(expected) == 1
    assert re.fullmatch(r"expected: about USD \d+\.\d\d at run 1's measured output of 707\.2 tokens per call; "
                        r"an expectation, not a bound", expected[0])
    assert "labels: every expected verdict is a proposal until Eugene confirms the case" in lines
    for name in ("episodes.json", "cards.json", "card_facts.json", "prepare_summary.json"):
        assert (env.out / name).is_file()
    assert env.summary()["dry_run"] == "PASS"
    # step (2) got the paths of the spec
    argv = env.card_calls[0]["argv"]
    assert argv == ["--episodes", str(env.out / "episodes.json"), "--out", str(env.out / "cards.json"),
                    "--facts-out", str(env.out / "card_facts.json")]


def test_bound_and_expected_are_computed_from_the_run_1_meta(env, capsys, tmp_path, monkeypatch):
    # (a) the committed run-1 meta
    code, lines = run(env.argv("20"), capsys)
    assert code == 0
    own = own_figures(env.cards(), COMMITTED_META)
    assert own["pin"] > 0 and own["pout"] > 0 and own["m"] > 0
    s = env.summary()
    assert s["price"] == {"input": 4, "output": 20, "source": "tests/research/results/ai_review_run1_run_meta.json"}
    for arm in ARMS:
        got = s["plan"]["by_arm"][arm]
        assert got["calls"] == own[arm]["calls"] == 4
        assert got["input_tokens"] == own[arm]["input_tokens"]
        assert got["output_tokens"] == 4 * 1024
        assert got["bound_usd"] == pytest.approx(float(own[arm]["bound"]), rel=1e-12)
    want_bound = own["with_repeats"]["bound"] + own["no_repeats"]["bound"]
    want_expected = own["with_repeats"]["expected"] + own["no_repeats"]["expected"]
    assert s["bound_usd"] == pytest.approx(float(want_bound), rel=1e-12)
    assert s["expected_usd"] == pytest.approx(float(want_expected), rel=1e-12)
    assert s["expected_usd"] < s["bound_usd"]
    assert f"selection USD {float(want_bound):.2f} at 4 / 20 per million tokens" in "\n".join(lines)
    assert f"expected: about USD {float(want_expected):.2f} at run 1's measured output of " \
           f"{float(own['m']):.1f} tokens per call" in "\n".join(lines)

    # (b) a meta of other prices and another output per call: the figures follow the meta, not typed numbers
    other = json.loads(COMMITTED_META.read_text(encoding="utf-8"))
    other.update(price_input=3.0, price_output=15.0)
    other["tokens"]["output"], other["calls"]["recorded"] = 5000, 10
    meta_path = tmp_path / "other_meta.json"
    meta_path.write_text(json.dumps(other), encoding="utf-8")
    monkeypatch.setattr(prepare, "RUN1_META", meta_path)
    code, lines = run(env.argv("20"), capsys)
    assert code == 0
    own = own_figures(env.cards(), meta_path)
    s = env.summary()
    assert s["price"]["input"] == 3 and s["price"]["output"] == 15
    want_bound = own["with_repeats"]["bound"] + own["no_repeats"]["bound"]
    want_expected = own["with_repeats"]["expected"] + own["no_repeats"]["expected"]
    assert s["bound_usd"] == pytest.approx(float(want_bound), rel=1e-12)
    assert s["expected_usd"] == pytest.approx(float(want_expected), rel=1e-12)
    text = "\n".join(lines)
    assert "at 3 / 15 per million tokens" in text
    assert "measured output of 500.0 tokens per call" in text

    # (c) a meta that lacks a key, or has a price of 0: refused, no summary written
    del other["tokens"]["output"]
    meta_path.write_text(json.dumps(other), encoding="utf-8")
    code, lines = run(env.argv("20"), capsys)
    assert code == 2 and lines[-1].startswith("refused: run 1's meta") and "tokens.output" in lines[-1]
    assert not (env.out / "prepare_summary.json").exists()
    other["tokens"]["output"], other["price_input"] = 5000, 0
    meta_path.write_text(json.dumps(other), encoding="utf-8")
    code, lines = run(env.argv("20"), capsys)
    assert code == 2 and lines[-1].startswith("refused: run 1's meta") and "not above 0" in lines[-1]
    assert not (env.out / "prepare_summary.json").exists()


def test_refuses_when_the_selection_bound_is_above_the_ceiling(env, capsys):
    code, _ = run(env.argv("20"), capsys)
    assert code == 0
    own = own_figures(env.cards(), COMMITTED_META)
    total = own["with_repeats"]["bound"] + own["no_repeats"]["bound"]
    ceiling = total * Fraction(9, 10)  # below the selection's bound
    assert ceiling > max(own["with_repeats"]["bound"], own["no_repeats"]["bound"])
    code, lines = run(env.argv(str(float(ceiling))), capsys)
    assert code == 2
    assert lines[-1].startswith("refused: ")
    assert f"USD {float(total):.2f}" in lines[-1] and f"ceiling USD {float(ceiling)!r}" in lines[-1]
    assert "dry run: PASS" not in lines
    s = env.summary()
    assert s["dry_run"] == "REFUSED"
    assert s["bound_usd"] == pytest.approx(float(total), rel=1e-12)


def test_one_arm_selection_halves_the_plan_and_checks_only_that_arm(env, capsys):
    code, _ = run(env.argv("20"), capsys)
    assert code == 0
    own = own_figures(env.cards(), COMMITTED_META)
    one, both = own["with_repeats"]["bound"], own["with_repeats"]["bound"] + own["no_repeats"]["bound"]
    ceiling = str(float((one + both) / 2))  # above the one arm, below both arms together
    assert one < Fraction(ceiling) < both

    code, lines = run(env.argv(ceiling, "--arm", "with_repeats"), capsys)
    assert code == 0 and lines[-1] == "dry run: PASS"
    assert "plan: 4 calls; arm with_repeats 4" in lines
    assert [ln for ln in lines if ln.startswith("estimate: ")] == [
        ln for ln in lines if ln.startswith("estimate: arm with_repeats ")]
    s = env.summary()
    assert s["arms"] == ["with_repeats"] and list(s["plan"]["by_arm"]) == ["with_repeats"]
    assert s["plan"]["calls"] == 4
    assert s["bound_usd"] == pytest.approx(float(one), rel=1e-12)
    assert s["expected_usd"] == pytest.approx(float(own["with_repeats"]["expected"]), rel=1e-12)

    code, lines = run(env.argv(ceiling), capsys)
    assert code == 2 and lines[-1].startswith("refused: ")
    assert "plan: 8 calls; arm with_repeats 4; arm no_repeats 4" in lines
    assert env.summary()["dry_run"] == "REFUSED"


@pytest.mark.parametrize("bad", ["0", "-1", "nan", "inf", "20.01", "21", "1/0", "twelve"])
def test_ceiling_is_required_and_at_most_the_constant(env, capsys, bad):
    from tests.research.ai_review_eval import run as runner

    assert runner.CEILING_USD == 20
    with pytest.raises(SystemExit) as missing:
        prepare.main(["--control-set-dir", str(env.cs_dir), "--out-dir", str(env.out), "--cases", str(env.cases)])
    assert missing.value.code == 2
    with pytest.raises(SystemExit) as missing_check:
        prepare.main(["--check-summary", "--out-dir", str(env.out)])
    assert missing_check.value.code == 2
    with pytest.raises(SystemExit) as no_dir:
        prepare.main(["--out-dir", str(env.out), "--ceiling-usd", "12"])
    assert no_dir.value.code == 2
    with pytest.raises(SystemExit) as wrong:
        prepare.main(env.argv(bad))
    assert wrong.value.code == 2
    assert "--ceiling-usd" in capsys.readouterr().err
    assert not env.out.exists() and env.card_calls == []
    # the constant itself is allowed
    code, lines = run(env.argv("20"), capsys)
    assert code == 0 and lines[-1] == "dry run: PASS"
    assert env.summary()["ceiling_usd"] == 20


def test_api_keys_are_removed_and_no_provider_is_built(env, capsys, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-a-real-key-0000")
    monkeypatch.setenv("VOYAGE_API_KEY", "voyage-test-not-a-real-key")

    def refuse(*_a, **_k):
        raise AssertionError("a provider or gateway was constructed")

    monkeypatch.setattr(gateway_mod.LlmGateway, "__init__", refuse)
    monkeypatch.setattr(anthropic_provider_mod.AnthropicProvider, "__init__", refuse)
    code, lines = run(env.argv(), capsys)
    assert code == 0 and lines[-1] == "dry run: PASS"
    assert len(env.card_calls) == 1
    seen = env.card_calls[0]["environ"]
    assert "PASS1_TENANT_CSV" in seen  # the snapshot is the real environment of the step
    assert "ANTHROPIC_API_KEY" not in seen
    assert "VOYAGE_API_KEY" not in seen
    import os

    assert "ANTHROPIC_API_KEY" not in os.environ


def test_blocked_lists_every_problem_at_once(env, capsys, monkeypatch):
    called: list[str] = []
    monkeypatch.setattr(prepare, "make_episodes", lambda argv: called.append("episodes") or 0)
    monkeypatch.setenv("AI_REVIEW_EVAL_LIVE", "1")
    monkeypatch.setenv("LLM_AI_REVIEW_ENABLED", "true")
    monkeypatch.setenv("SITE_DETECTOR_ALERTING_FORCE_OFF", "1")
    monkeypatch.delenv("PASS1_TENANT_CSV")
    empty = env.cs_dir.parent / "empty_control_set"
    empty.mkdir()
    inside = REPO_ROOT / "tests" / "pc5_out_never_created"
    code, lines = run(["--control-set-dir", str(empty), "--out-dir", str(inside), "--ceiling-usd", "12",
                       "--cases", str(empty / "no_cases.json")], capsys)
    assert code == 3
    assert all(ln.startswith("blocked: ") for ln in lines)
    text = "\n".join(lines)
    for needle in ("AI_REVIEW_EVAL_LIVE", "LLM_AI_REVIEW_ENABLED", "SITE_DETECTOR_ALERTING_FORCE_OFF",
                   "PASS1_TENANT_CSV", "episodes_today.json", "control_set_score.json", "inside the repository",
                   "--cases"):
        assert needle in text, needle
    assert len(lines) == 8
    assert called == [] and env.card_calls == []
    assert not inside.exists()


@pytest.mark.parametrize("name,value", [("AI_REVIEW_EVAL_LIVE", "1"), ("LLM_ANTHROPIC_MODEL", "x")])
def test_blocked_when_live_switch_or_llm_variable_is_set(env, capsys, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    code, lines = run(env.argv(), capsys)
    assert code == 3
    assert len(lines) == 1 and lines[0].startswith("blocked: ") and name in lines[0]
    assert not env.out.exists() and env.card_calls == []


def test_out_dir_inside_the_repository_is_blocked(env, capsys):
    inside = REPO_ROOT / "tests" / "research" / "pc5_out_never_created"
    code, lines = run(env.argv(out=inside), capsys)
    assert code == 3
    assert len(lines) == 1 and lines[0].startswith("blocked: --out-dir") and "inside the repository" in lines[0]
    assert not inside.exists() and env.card_calls == []


def test_summary_has_exactly_the_contract_keys_and_no_timestamp(env, capsys):
    code, _ = run(env.argv(), capsys)
    assert code == 0
    s = env.summary()
    assert set(s) == SUMMARY_KEYS
    assert set(s["control_set"]) == CONTROL_SET_KEYS
    assert set(s["price"]) == PRICE_KEYS
    assert [c["case_id"] for c in s["cases"]] == ["R01", "R02", "R03"]
    assert all(set(c) == CASE_KEYS for c in s["cases"])
    assert set(s["episodes"]) == EPISODES_KEYS and set(s["episodes"]["by_row"]) == BY_ROW_KEYS
    assert s["episodes"]["by_row"] == {"upload": 0, "linked": 0, "inserted": 4}
    assert s["episodes"]["by_source"] == {"stuck_tolerant": 4}
    assert set(s["plan"]) == PLAN_KEYS and list(s["plan"]["by_arm"]) == list(ARMS)
    assert all(set(v) == ARM_KEYS for v in s["plan"]["by_arm"].values())
    assert s["arms"] == list(ARMS) and s["ceiling_usd"] == 12
    assert s["control_set"] == {"commit": "c0ffee1", "set_version": 2, "cases_sha256": schema.file_sha256(env.cases)}
    assert s["episodes_sha256"] == hashlib.sha256((env.out / "episodes.json").read_bytes()).hexdigest()
    assert s["cards_sha256"] == hashlib.sha256((env.out / "cards.json").read_bytes()).hexdigest()
    raw = (env.out / "prepare_summary.json").read_text(encoding="utf-8")
    assert not TIMESTAMP.search(raw)
    for eid in EPISODE_IDS:
        assert eid not in raw


def test_stdout_holds_no_timestamp_and_no_episode_id(env, capsys):
    code, lines = run(env.argv(), capsys)
    assert code == 0 and len(lines) > 8
    text = "\n".join(lines)
    assert not TIMESTAMP.search(text)
    for e, eid in zip(REAL, EPISODE_IDS):
        assert eid not in text and e["start"] not in text


def test_check_summary_passes_on_untouched_files(env, capsys):
    code, free = run(env.argv(), capsys)
    assert code == 0
    code, lines = run(env.check_argv(), capsys)
    assert code == 0
    assert lines[-1] == "check summary: PASS"
    again = [ln for ln in free if ln.startswith(("plan: ", "estimate: ", "cost bound: ", "expected: "))]
    assert len(again) == 5
    assert lines[:-1] == again
    # one arm: the same with --arm
    code, _ = run(env.argv("12", "--arm", "no_repeats"), capsys)
    assert code == 0
    code, lines = run(env.check_argv("12", "--arm", "no_repeats"), capsys)
    assert code == 0 and "plan: 4 calls; arm no_repeats 4" in lines


def test_check_summary_refuses_changed_cards_another_ceiling_or_another_arm(env, capsys):
    code, _ = run(env.argv(), capsys)
    assert code == 0
    cards = env.out / "cards.json"
    original = cards.read_bytes()

    cards.write_bytes(original + b" ")
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and len(lines) == 1 and lines[0].startswith("refused: ")
    assert "cards_sha256" in lines[0] and "episodes_sha256" not in lines[0]
    cards.write_bytes(original)

    episodes = env.out / "episodes.json"
    ep_bytes = episodes.read_bytes()
    episodes.write_bytes(ep_bytes + b"\n")
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and "episodes_sha256" in lines[0]
    episodes.write_bytes(ep_bytes)

    code, lines = run(env.check_argv("11"), capsys)
    assert code == 2 and "ceiling_usd" in lines[0] and "sha256" not in lines[0]

    code, lines = run(env.check_argv("12", "--arm", "with_repeats"), capsys)
    assert code == 2 and "arms" in lines[0] and "ceiling_usd" not in lines[0]

    # untouched again: passes, so each refusal above came from its own change
    code, lines = run(env.check_argv(), capsys)
    assert code == 0 and lines[-1] == "check summary: PASS"

    # a refused free step leaves a summary that the check refuses
    summary = env.summary()
    summary["dry_run"] = "REFUSED"
    (env.out / "prepare_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and "dry_run" in lines[0]

    # a PASS summary without its plan: refused, not a crash
    summary["dry_run"] = "PASS"
    del summary["plan"]
    (env.out / "prepare_summary.json").write_text(json.dumps(summary), encoding="utf-8")
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and lines[0].startswith("refused: ") and "plan" in lines[0]

    # a card file that is gone: its hash cannot match
    cards.unlink()
    (env.out / "prepare_summary.json").write_text("not json", encoding="utf-8")
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and "missing or not JSON" in lines[0]

    (env.out / "prepare_summary.json").unlink()
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and lines[0].startswith("refused: ") and "missing" in lines[0]


def test_check_summary_refuses_a_missing_card_file(env, capsys):
    code, _ = run(env.argv(), capsys)
    assert code == 0
    (env.out / "cards.json").unlink()
    code, lines = run(env.check_argv(), capsys)
    assert code == 2 and "cards_sha256" in lines[0] and "episodes_sha256" not in lines[0]


def test_a_blocked_step_stops_the_command_with_its_code(env, capsys, monkeypatch):
    # step (1) blocked: step (2) and the dry run do not run
    def blocked_episodes(argv: list[str]) -> int:
        print("blocked: the episode step says no")
        return 3

    monkeypatch.setattr(prepare, "make_episodes", blocked_episodes)
    code, lines = run(env.argv(), capsys)
    assert code == 3
    assert lines == ["blocked: the episode step says no"]
    assert env.card_calls == [] and not (env.out / "prepare_summary.json").exists()

    # step (1) real and refused (score of another list): its code and line
    monkeypatch.setattr(prepare, "make_episodes", REAL_MAKE_EPISODES)
    score = env.cs_dir / "control_set_score.json"
    doc = json.loads(score.read_text(encoding="utf-8"))
    doc["cases"][0]["matched"] = 2
    score.write_text(json.dumps(doc), encoding="utf-8")
    code, lines = run(env.argv(), capsys)
    assert code == 2
    assert len(lines) == 1 and lines[0].startswith("refused: ") and "R01" in lines[0]
    assert env.card_calls == [] and not (env.out / "prepare_summary.json").exists()
    doc["cases"][0]["matched"] = 3
    score.write_text(json.dumps(doc), encoding="utf-8")

    # step (1) raises: exit 1, the class only, never the text
    def raising_episodes(argv: list[str]) -> int:
        raise ValueError("2026-10-02T01:00:00+00:00 must never be printed")

    monkeypatch.setattr(prepare, "make_episodes", raising_episodes)
    code, lines = run(env.argv(), capsys)
    assert code == 1 and lines == ["error: ValueError; in the episode step"]
    assert env.card_calls == []
    monkeypatch.setattr(prepare, "make_episodes", REAL_MAKE_EPISODES)

    # step (2) real: the stand-in tenant file has another sha256 than the episode file names -> its blocked line
    monkeypatch.setattr(prepare, "make_cards", REAL_MAKE_CARDS)
    code, lines = run(env.argv(), capsys)
    assert code == 3
    assert len(lines) == 1 and lines[0].startswith("blocked: the tenant file's sha256")
    assert not (env.out / "cards.json").exists() and not (env.out / "prepare_summary.json").exists()

    # step (2) leaves an episode without a card: the dry run refuses (load_inputs), no summary
    def short_cards(argv: list[str]) -> int:
        fake_cards(env)(argv)
        flags = dict(zip(argv[::2], argv[1::2]))
        doc = json.loads(Path(flags["--out"]).read_text(encoding="utf-8"))
        doc["cards"].pop(EPISODE_IDS[0])
        Path(flags["--out"]).write_text(json.dumps(doc), encoding="utf-8")
        return 0

    monkeypatch.setattr(prepare, "make_cards", short_cards)
    code, lines = run(env.argv(), capsys)
    assert code == 2 and len(lines) == 1 and lines[0].startswith("refused: ") and "has no card" in lines[0]
    assert EPISODE_IDS[0] not in lines[0] and not TIMESTAMP.search(lines[0])
    assert not (env.out / "prepare_summary.json").exists()

    # step (2) ends with an error: exit 1, the class-only line, no summary
    import sys

    def failing_cards(argv: list[str]) -> int:
        print("error: RuntimeError; nothing more is printed", file=sys.stderr)
        return 1

    monkeypatch.setattr(prepare, "make_cards", failing_cards)
    code, lines = run(env.argv(), capsys)
    assert code == 1
    assert lines == ["error: RuntimeError; nothing more is printed"]
    assert not (env.out / "prepare_summary.json").exists()

    # step (2) blocked: exit 3 and its line
    def blocked_cards(argv: list[str]) -> int:
        print("blocked: 2 cards have no reading of their own channel", file=sys.stderr)
        return 3

    monkeypatch.setattr(prepare, "make_cards", blocked_cards)
    code, lines = run(env.argv(), capsys)
    assert code == 3 and lines == ["blocked: 2 cards have no reading of their own channel"]
    assert not (env.out / "prepare_summary.json").exists()

