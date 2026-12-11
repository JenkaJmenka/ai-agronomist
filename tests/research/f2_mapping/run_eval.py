"""F2 accuracy eval CLI (ADR-041 §7). Live calls only behind ``F2_EVAL_LIVE=1``.

    scripts/agents/venv-python.sh -m tests.research.f2_mapping.run_eval [--csv PATH ...]

Default CSV: ``tests/fixtures/native_july_clearsky.csv``, plus ``F2_EVAL_CSV`` when set.
Without ``F2_EVAL_LIVE=1`` the CLI refuses before any inventory or provider work and
exits 2. Live mode also needs ``ANTHROPIC_API_KEY`` and the site's real ids,
``F2_EVAL_TENANT_ID`` and ``F2_EVAL_GREENHOUSE_ID`` (exit 2 when one is missing):
every pack is checked by ``check_egress`` against those ids before the first provider
call, and one violation refuses the whole run (exit 2). The scratch ids of the
inventory DB could never match a vendor header, so they would prove nothing.

It then calls ``LlmGateway.complete`` (task ``f2_map``, real ids) once per hold-out
pack, with ``LLM_ENABLED`` forced on in this process only (the settings object;
``os.environ`` is not touched), prints the score and writes
``tests/research/results/f2_mapping_eval.json``. A failed call is recorded as
``call_error:<type>`` and the run goes on, so paid answers are never lost. Raw rows
are never written.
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
from src.api.services.llm.guard import check_egress
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmRequest, MappingEvidencePack
from tests.research.f2_mapping.harness import (
    DEFAULT_CSV,
    REPO_ROOT,
    VARIANTS,
    EvalResult,
    HoldoutPack,
    build_inventory,
    holdout_packs,
    score,
)

RESULT_PATH = REPO_ROOT / "tests" / "research" / "results" / "f2_mapping_eval.json"
EXIT_REFUSED = 2
ID_ENV = ("F2_EVAL_TENANT_ID", "F2_EVAL_GREENHOUSE_ID")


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


def egress_violations(
    packs: Sequence[HoldoutPack], *, tenant_id: str, greenhouse_id: str, max_series_len: int
) -> list[tuple[str, str]]:
    """``(variant, rule)`` of every pack ``check_egress`` refuses for the real site ids."""
    out: list[tuple[str, str]] = []
    for h in packs:
        try:
            check_egress(
                h.pack.to_json(), tenant_id=tenant_id, greenhouse_id=greenhouse_id,
                max_series_len=max_series_len, pack_type=MappingEvidencePack,
            )
        except EgressViolation as exc:
            out.append((h.variant, exc.rule))
    return out


async def _ask(
    gateway: LlmGateway, settings: LlmSettings, h: HoldoutPack, *, tenant_id: str, greenhouse_id: str
) -> EvalResult:
    req = LlmRequest(
        task="f2_map",
        system=F2_SYSTEM_PROMPT,
        evidence=h.pack,
        output_schema=F2Answer,
        max_output_tokens=settings.max_output_tokens,
        timeout_s=settings.timeout_seconds,
    )
    try:
        resp = await gateway.complete(req, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    except LlmSchemaError as exc:
        return EvalResult(h, exc.raw_text or "", exc.input_tokens or 0, exc.output_tokens or 0, model=exc.model)
    except EgressViolation as exc:
        return EvalResult(h, None, error=f"EgressViolation:{exc.rule}")
    except LlmError as exc:
        return EvalResult(h, None, error=type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 -- code review N2: an unwrapped SDK/httpx error must not lose the run
        return EvalResult(h, None, error=type(exc).__name__)
    return EvalResult(h, resp.raw_text, resp.input_tokens, resp.output_tokens, model=resp.model)


async def _run_live(
    packs: list[HoldoutPack], settings: LlmSettings, *, tenant_id: str, greenhouse_id: str
) -> list[EvalResult]:
    gateway = LlmGateway(settings)
    return [
        await _ask(gateway, settings, h, tenant_id=tenant_id, greenhouse_id=greenhouse_id) for h in packs
    ]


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
    missing = [name for name in ID_ENV if not os.environ.get(name, "").strip()]
    if missing:
        print(
            f"run_eval: F2_EVAL_LIVE=1 needs the site's real ids for the egress check: set {', '.join(missing)}.",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    tenant_id = os.environ["F2_EVAL_TENANT_ID"].strip()
    greenhouse_id = os.environ["F2_EVAL_GREENHOUSE_ID"].strip()

    csvs = args.csv or default_csvs()
    settings = dataclasses.replace(LlmSettings.from_env(), enabled=True)  # in-process only
    rows = build_inventory(csvs)
    packs = [h for v in VARIANTS for h in holdout_packs(rows, v, settings.max_series_len)]
    violations = egress_violations(
        packs, tenant_id=tenant_id, greenhouse_id=greenhouse_id, max_series_len=settings.max_series_len
    )
    if violations:
        detail = ", ".join(f"{v}:{rule}" for v, rule in violations)
        print(
            f"run_eval: refusing the whole run: {len(violations)} of {len(packs)} packs fail check_egress "
            f"for the real site ids ({detail}). No provider was called.",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    results = asyncio.run(_run_live(packs, settings, tenant_id=tenant_id, greenhouse_id=greenhouse_id))
    scores, per_target = score(results)

    report: dict[str, Any] = {
        "date": dt.datetime.now(dt.timezone.utc).date().isoformat(),
        "git_commit": _git_commit(),
        "prompt_version": PROMPT_VERSION,
        "model": settings.anthropic_model,  # requested
        "models_observed": sorted({r.model for r in results if r.model}),  # reported by the provider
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
