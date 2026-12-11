"""F2 accuracy eval CLI (ADR-041 §7). Live calls only behind ``F2_EVAL_LIVE=1``.

    scripts/agents/venv-python.sh -m tests.research.f2_mapping.run_eval [--csv PATH ...]

Default CSV: ``tests/fixtures/native_july_clearsky.csv``, plus ``F2_EVAL_CSV`` when set.
Without ``F2_EVAL_LIVE=1`` the CLI refuses before any inventory or provider work and
exits 2. With it and ``ANTHROPIC_API_KEY``, it calls ``LlmGateway.complete``
(task ``f2_map``) once per hold-out pack, with ``LLM_ENABLED`` forced on in this
process only (the settings object; ``os.environ`` is not touched), prints the score
and writes ``tests/research/results/f2_mapping_eval.json``. Raw rows are never written.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime as dt
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.api.services.llm.errors import EgressViolation, LlmError, LlmSchemaError
from src.api.services.llm.f2 import F2_SYSTEM_PROMPT, PROMPT_VERSION, F2Answer
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest
from tests.research.f2_mapping.harness import (
    DEFAULT_CSV,
    REPO_ROOT,
    SCRATCH_GREENHOUSE,
    SCRATCH_TENANT,
    VARIANTS,
    EvalResult,
    HoldoutPack,
    build_inventory,
    holdout_packs,
    score,
)

RESULT_PATH = REPO_ROOT / "tests" / "research" / "results" / "f2_mapping_eval.json"
EXIT_REFUSED = 2


def default_csvs(env: dict[str, str] | None = None) -> list[Path]:
    e = os.environ if env is None else env
    out = [DEFAULT_CSV]
    extra = e.get("F2_EVAL_CSV")
    if extra:
        out.append(Path(extra))
    return out


def _git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


async def _ask(gateway: LlmGateway, settings: LlmSettings, h: HoldoutPack) -> EvalResult:
    req = LlmRequest(
        task="f2_map",
        system=F2_SYSTEM_PROMPT,
        evidence=h.pack,
        output_schema=F2Answer,
        max_output_tokens=settings.max_output_tokens,
        timeout_s=settings.timeout_seconds,
    )
    try:
        resp = await gateway.complete(req, tenant_id=SCRATCH_TENANT, greenhouse_id=SCRATCH_GREENHOUSE)
    except LlmSchemaError as exc:
        return EvalResult(h, exc.raw_text or "", exc.input_tokens or 0, exc.output_tokens or 0)
    except EgressViolation as exc:
        return EvalResult(h, None, error=f"EgressViolation:{exc.rule}")
    except LlmError as exc:
        return EvalResult(h, None, error=type(exc).__name__)
    return EvalResult(h, resp.raw_text, resp.input_tokens, resp.output_tokens)


async def _run_live(packs: list[HoldoutPack], settings: LlmSettings) -> list[EvalResult]:
    gateway = LlmGateway(settings)
    return [await _ask(gateway, settings, h) for h in packs]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_eval", description=__doc__.splitlines()[0])
    parser.add_argument("--csv", action="append", type=Path, help="CSV to evaluate (repeatable)")
    args = parser.parse_args(argv)

    if os.environ.get("F2_EVAL_LIVE") != "1":
        print(
            "run_eval: refusing to call an LLM provider: set F2_EVAL_LIVE=1 (and ANTHROPIC_API_KEY) "
            "to run the live F2 eval.",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("run_eval: F2_EVAL_LIVE=1 but ANTHROPIC_API_KEY is not set.", file=sys.stderr)
        return EXIT_REFUSED

    csvs = args.csv or default_csvs()
    settings = dataclasses.replace(LlmSettings.from_env(), enabled=True)  # in-process only
    rows = build_inventory(csvs)
    packs = [h for v in VARIANTS for h in holdout_packs(rows, v, settings.max_series_len)]
    results = asyncio.run(_run_live(packs, settings))
    scores, per_target = score(results)

    report: dict[str, Any] = {
        "date": dt.datetime.now(dt.timezone.utc).date().isoformat(),
        "git_commit": _git_commit(),
        "prompt_version": PROMPT_VERSION,
        "model": settings.anthropic_model,
        "csv_names": [Path(p).name for p in csvs],
        "per_variant": {v: dataclasses.asdict(s) for v, s in scores.items()},
        "per_target": [dataclasses.asdict(r) for r in per_target],
    }
    print(json.dumps(report["per_variant"], indent=2, sort_keys=True))
    RESULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {RESULT_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
