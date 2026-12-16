"""AI review verdict: flag, fixed prompt, output schema, validator, reviewable (ADR-085 §5.1, §5.2, D7).

No provider is reached here: nothing in this file calls a gateway.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from src.api.services.llm.ai_review import (
    AI_REVIEW_SYSTEM_PROMPT,
    PROMPT_VERSION,
    AiReviewVerdict,
    reviewable,
    validate_ai_review,
)
from src.api.services.llm.settings import LlmSettings
from src.config import SYNTHETIC_SOURCE_PREFIX
from tests.api.llm.conftest import make_pack

ROOT = Path(__file__).resolve().parents[3]
ADR = ROOT / "docs/architecture/ADR-085-repeat-facts-on-the-alert-card-and-an-ai-review-verdict-behind-a-flag.md"

VALID = {"verdict": "plausible_fault", "reason": "The reading stayed flat.", "confidence": "low",
         "evidence_refs": ["ev1"]}


def test_flag_is_off_by_default():
    assert LlmSettings().ai_review_enabled is False
    assert LlmSettings.from_env({}).ai_review_enabled is False
    assert LlmSettings.from_env({"LLM_AI_REVIEW_ENABLED": "true"}).ai_review_enabled is True
    assert LlmSettings.from_env({"LLM_AI_REVIEW_ENABLED": "false"}).ai_review_enabled is False
    # The review flag does not switch the gateway on (D7: effective only with LLM_ENABLED).
    assert LlmSettings.from_env({"LLM_AI_REVIEW_ENABLED": "true"}).enabled is False


def test_prompt_is_the_adr_text():
    p = AI_REVIEW_SYSTEM_PROMPT
    assert PROMPT_VERSION == "ai-review-2026-12-16.1"
    assert "You are an AI, not a human agronomist." in p
    assert "- cannot_tell: the evidence does not decide. Choose it whenever you are not sure." in p
    assert PROMPT_VERSION in p
    assert "chunk" not in p.lower()
    assert "knowledge" not in p.lower()
    assert "{PROMPT_VERSION}" not in p
    # The JSON example's braces are single in the rendered prompt.
    assert '{"verdict": "plausible_fault"|"likely_false_alarm"|"cannot_tell", "reason": string,' in p
    # Word for word: the fenced block of ADR-085 §5.1 with the version filled in.
    text = ADR.read_text(encoding="utf-8")
    section = text[text.index("**Prompt, fixed here**"):]
    block = re.search(r"```\n(.*?)```", section, re.S).group(1)
    assert p == block.replace("{PROMPT_VERSION}", PROMPT_VERSION)


@pytest.mark.parametrize(
    "change",
    [
        {"reason": "x" * 601},
        {"reason": ""},
        {"evidence_refs": []},
        {"evidence_refs": [f"ev{i}" for i in range(1, 10)]},
        {"verdict": "fault"},
        {"confidence": "0.9"},
        {"extra_key": 1},
    ],
)
def test_verdict_schema_limits(change):
    AiReviewVerdict.model_validate(VALID)  # the base is valid
    AiReviewVerdict.model_validate({**VALID, "reason": "x" * 600})  # 600 is the limit, inclusive
    with pytest.raises(ValidationError):
        AiReviewVerdict.model_validate({**VALID, **change})


def test_unknown_ref_is_unknown():
    pack = make_pack()
    assert pack.refs() == ["ev1"]

    ok = validate_ai_review(AiReviewVerdict.model_validate(VALID), pack)
    assert (ok.status, ok.unknown_reason) == ("reviewed", None)
    assert ok.verdict is not None and ok.verdict.verdict == "plausible_fault"

    bad = validate_ai_review(AiReviewVerdict.model_validate({**VALID, "evidence_refs": ["ev1", "ev7"]}), pack)
    assert (bad.status, bad.unknown_reason) == ("unknown", "ungrounded_output:unknown_evidence_ref")

    # Raw text and dict inputs follow the same rules; a schema failure is unknown/schema.
    assert validate_ai_review(json.dumps({**VALID, "evidence_refs": ["ev2"]}), pack).unknown_reason == (
        "ungrounded_output:unknown_evidence_ref")
    assert validate_ai_review(dict(VALID), pack).status == "reviewed"
    schema = validate_ai_review('{"verdict": "probably the heater"}', pack)
    assert (schema.status, schema.unknown_reason, schema.verdict) == ("unknown", "ungrounded_output:schema", None)


def test_reviewable_only_upload_and_live_non_synthetic():
    def rec(path, source=None):
        return SimpleNamespace(path=path, source=source)

    assert reviewable(rec("upload")) is True
    assert reviewable(rec("live")) is True
    assert reviewable(rec("live", "csv")) is True
    assert reviewable(rec("drift_watch")) is False
    assert reviewable(rec(None)) is False
    assert reviewable(rec("upload", f"{SYNTHETIC_SOURCE_PREFIX}stuck_fault")) is False
    assert reviewable(rec("live", f"{SYNTHETIC_SOURCE_PREFIX}x")) is False


def test_kb_is_not_used():
    code = (
        "import sys\n"
        "import src.api.services.ai_review_service\n"
        "import src.api.services.llm.ai_review\n"
        "assert 'src.api.services.ai_review_service' in sys.modules\n"
        "print(sorted(m for m in sys.modules if m == 'src.api.services.kb' or m.startswith('src.api.services.kb.')))\n"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "[]"
