"""Write one greenhouse's hypothesis file from one source (ADR-064 §4.1, §7, §8, §18.1).

    scripts/agents/venv-python.sh -m tests.research.relation_graph.run_hypotheses \\
        --source catalogue|control|llm [--variant named|opaque] [--repeat N] [--csv PATH] --out FILE

The CSV is ``--csv``, else the file named by ``PASS1_TENANT_CSV``; neither: exit 3, and the message names
the source that failed. The inventory comes from the production upload path on a scratch database
(``inventory.site_rows``).

``--source control`` excludes the catalogue's pairs. ``--source llm`` refuses (exit 2), before any
inventory or provider work, unless ``RELATION_EVAL_LIVE=1``, ``ANTHROPIC_API_KEY``,
``RELATION_EVAL_TENANT_ID`` and ``RELATION_EVAL_GREENHOUSE_ID`` are all set. It then builds the pack
with the channel cap of the run's settings. ``--variant opaque`` keeps the SAME channels as the named
variant (the cap is applied on the real keys first) and only then gives them ``col_<n>`` keys and no
vendor field, so a named-vs-opaque comparison is never confounded by the selection. It checks the pack with ``check_egress`` for the REAL ids and refuses the run (exit 2, no call) on
a violation, and calls ``propose_relations`` ``--repeat`` times with both LLM switches on in this process
only (``dataclasses.replace``; ``os.environ`` is not touched). A failed call is recorded as
``call_error:<type>`` (an ``LlmHttpError`` as ``call_error:LlmHttpError:<status>``, never its body) and
the run goes on. No answer is re-asked or salvaged: an answer at the output cap is rejected whole by RG-4
and is reported as such, never as "no edge proposed". The gateway's transport retries still apply
(``LLM_MAX_RETRIES``, each attempt up to ``relations_timeout_seconds``), and a timed-out attempt may be
billed by the provider.

Exit codes: 0 written; 2 refused; 3 blocked (no CSV); 4 an llm run in which no answer was read (every
call failed or every answer was rejected whole): the file is still written, so the tokens spent are on
record, but the run does not pass as a good one.

Never written or printed: the API key, the real ids, vendor fields, stats, rationales, ``raw_text``.
"""

from __future__ import annotations

import argparse
import asyncio
import dataclasses
import datetime as dt
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.api.services.llm.errors import EgressViolation, LlmHttpError
from src.api.services.llm.gateway import LlmGateway
from src.api.services.llm.guard import check_egress
from src.api.services.llm.relations import (
    PROMPT_VERSION,
    RelationResult,
    build_relation_pack,
    propose_relations,
)
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import LlmProvider, RelationEvidencePack
from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import CATALOGUE_VERSION, Hypothesis
from tests.research.f2_mapping.harness import REPO_ROOT
from tests.research.relation_graph import hypotheses as hyp
from tests.research.relation_graph import inventory

EXIT_REFUSED = 2
EXIT_BLOCKED = 3
EXIT_NO_ANSWER = 4
CSV_ENV = "PASS1_TENANT_CSV"
LIVE_ENV = "RELATION_EVAL_LIVE"
KEY_ENV = "ANTHROPIC_API_KEY"
TENANT_ENV = "RELATION_EVAL_TENANT_ID"
GREENHOUSE_ENV = "RELATION_EVAL_GREENHOUSE_ID"
SOURCES = ("catalogue", "control", "llm")
VARIANTS = ("named", "opaque")


def _git_commit() -> str | None:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def _refuse(reason: str) -> int:
    print(f"run_hypotheses: refused: {reason}", file=sys.stderr)
    return EXIT_REFUSED


def live_refusal(env: Mapping[str, str]) -> str | None:
    """The one-line reason the llm source may not run, or None when every switch and id is set."""
    if env.get(LIVE_ENV) != "1":
        return f"set {LIVE_ENV}=1 to call an LLM provider"
    if not env.get(KEY_ENV):
        return f"{LIVE_ENV}=1 but {KEY_ENV} is not set"
    missing = [n for n in (TENANT_ENV, GREENHOUSE_ENV) if not env.get(n, "").strip()]
    if missing:
        return f"the egress check needs the site's real ids: set {', '.join(missing)}"
    return None


def resolve_csv(arg: Path | None, env: Mapping[str, str]) -> Path | None:
    if arg is not None:
        return arg if arg.is_file() else None
    named = env.get(CSV_ENV, "").strip()
    if named and Path(named).is_file():
        return Path(named)
    return None


def blocked_message(arg: Path | None) -> str:
    """The blocked line, naming the source that failed: ``--csv`` when given, else the env variable."""
    if arg is not None:
        return f"blocked: --csv {arg} names no file"
    return f"blocked: {CSV_ENV} is unset or names no file"


def _base_meta(source: str, variant: str | None, csv: Path, repeat: int) -> dict[str, Any]:
    return {
        "date": dt.datetime.now(dt.timezone.utc).date().isoformat(),
        "git_commit": _git_commit(),
        "source": source,
        "variant": variant,
        "catalogue_version": CATALOGUE_VERSION,
        "csv_sha256": hyp.file_sha256(csv),
        "repeat": repeat,
    }


def _static_file(
    source: str, csv: Path, node_list: Sequence[ChannelBinding], edges: Sequence[Hypothesis]) -> hyp.HypothesisFile:
    return hyp.HypothesisFile(
        meta=hyp.Meta(**_base_meta(source, None, csv, 1)),
        nodes=[hyp.node_from_binding(n) for n in node_list],
        answers=[hyp.Answer(edges=[hyp.edge_from_hypothesis(h) for h in edges], rejections_by_rule={}, error=None)],
    )


def _real(h: Hypothesis, back: dict[str, str]) -> Hypothesis:
    return dataclasses.replace(h, driver=back.get(h.driver, h.driver), response=back.get(h.response, h.response))


def _answer(result: RelationResult | None, error: str | None, back: dict[str, str]) -> hyp.Answer:
    if result is None:
        return hyp.Answer(
            edges=[], rejections_by_rule={}, error=error,
            rule=None, input_tokens=None, output_tokens=None, max_output_tokens=None, output_at_cap=None,
        )
    # An answer at the cap is a rejected 'schema' result in RG-4: no edge of it is read. Nothing is salvaged.
    edges = [
        hyp.edge_from_hypothesis(_real(e.hypothesis, back), e.confidence, llm=True)
        for e in result.edges
    ]
    return hyp.Answer(
        edges=edges,
        rejections_by_rule=dict(result.rejections_by_rule),
        error=None,
        rule=result.rule,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        max_output_tokens=result.max_output_tokens,
        output_at_cap=result.output_at_cap,  # RG-4's flag; the runner computes none of its own
    )


def call_error(exc: BaseException) -> str:
    """``call_error:<type>``; an HTTP error adds its status (never its body) so a 401 and a 400 differ."""
    text = f"call_error:{type(exc).__name__}"
    if isinstance(exc, LlmHttpError):
        text += f":{exc.status_code}"
    return text


def select_pack_rows(rows: Sequence[Any], variant: str, max_channels: int) -> tuple[list[Any], dict[str, str], int]:
    """The rows the pack is built from, the map back to the real keys, and how many the cap left out.

    The cap is applied on the REAL keys for both variants, so the opaque variant sends the same channels
    as the named one; only then are the kept rows made opaque.
    """
    named = build_relation_pack(rows, max_channels)
    if variant != "opaque":
        return list(rows), {}, named.left_out
    kept = {c.channel_key for c in named.pack.channels}
    pack_rows, back = hyp.opaque([r for r in rows if r.channel_key in kept])
    return pack_rows, back, named.left_out


async def _ask_all(
    gateway: LlmGateway, settings: LlmSettings, pack: RelationEvidencePack, repeat: int,
    *, tenant_id: str, greenhouse_id: str,
) -> list[tuple[RelationResult | None, str | None]]:
    out: list[tuple[RelationResult | None, str | None]] = []
    for _ in range(repeat):
        try:
            res = await propose_relations(gateway, settings, pack, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
        except Exception as exc:  # noqa: BLE001 -- a failed call must not lose the paid answers of the run
            out.append((None, call_error(exc)))
        else:
            out.append((res, None))
    return out


def _answer_line(n: int, a: hyp.Answer, cap: int) -> str:
    if a.error is not None:
        return f"answer {n}: {a.error}, no answer"
    shown_cap = a.max_output_tokens if a.max_output_tokens is not None else cap
    line = f"answer {n}: output_tokens {a.output_tokens} of {shown_cap}"
    if a.output_at_cap:
        line += " AT CAP: the answer was cut off, no edge of it is read"
    return line


def run_llm(
    csv: Path, out: Path, variant: str, repeat: int, *, provider: LlmProvider | None = None
) -> int:
    tenant_id = os.environ[TENANT_ENV].strip()
    greenhouse_id = os.environ[GREENHOUSE_ENV].strip()
    # Both switches on in this process only: the settings object, never os.environ.
    settings = dataclasses.replace(LlmSettings.from_env(), enabled=True, relations_enabled=True)

    rows = inventory.site_rows([csv])
    node_list = inventory.nodes(rows)
    pack_rows, back, left_out = select_pack_rows(rows, variant, settings.relations_max_channels)
    built = build_relation_pack(pack_rows, settings.relations_max_channels)
    try:
        check_egress(
            built.pack.to_json(), tenant_id=tenant_id, greenhouse_id=greenhouse_id,
            max_series_len=settings.max_series_len, pack_type=RelationEvidencePack,
        )
    except EgressViolation as exc:
        return _refuse(f"the pack fails check_egress for the real site ids (rule {exc.rule}); no provider was called")

    gateway = LlmGateway(settings, provider=provider)
    results = asyncio.run(
        _ask_all(gateway, settings, built.pack, repeat, tenant_id=tenant_id, greenhouse_id=greenhouse_id)
    )
    answers = [_answer(res, err, back) for res, err in results]
    cap = settings.relations_max_output_tokens
    for n, a in enumerate(answers, start=1):
        print(_answer_line(n, a, cap))

    read = [(n, a) for n, a in enumerate(answers, start=1) if a.rule is None and a.error is None]
    meta = hyp.Meta(
        **_base_meta("llm", variant, csv, repeat),
        prompt_version=PROMPT_VERSION,
        model_requested=settings.anthropic_model,
        models_observed=sorted({r.model for r, _ in results if r is not None and r.model}),
        input_tokens=sum(r.input_tokens or 0 for r, _ in results if r is not None),
        output_tokens=sum(r.output_tokens or 0 for r, _ in results if r is not None),
        pack=hyp.PackInfo(channels=len(built.pack.channels), left_out=left_out),
        max_output_tokens=cap,
        answers_at_cap=sum(1 for a in answers if a.output_at_cap),
        answers_read=len(read),
    )
    fields: dict[str, Any] = {"meta": meta, "nodes": [hyp.node_from_binding(n) for n in node_list], "answers": answers}
    if repeat > 1:
        fields["agreement"] = hyp.agreement([a.edges for _, a in read], labels=[n for n, _ in read])
    doc = hyp.HypothesisFile(**fields)
    hyp.to_file(out, doc)
    print(
        f"wrote {out}: {len(answers)} answer(s), {len(read)} read, {meta.answers_at_cap} at cap, "
        f"{len(answers[0].edges)} edge(s) in the first answer"
    )
    if not read:
        print(f"no answer was read: all {len(answers)} answer(s) failed or were rejected whole; exit {EXIT_NO_ANSWER}")
        return EXIT_NO_ANSWER
    return 0


def main(argv: Sequence[str] | None = None, *, provider: LlmProvider | None = None) -> int:
    """CLI entry. ``provider`` is the test seam: it is passed to ``LlmGateway(provider=...)``."""
    parser = argparse.ArgumentParser(prog="run_hypotheses", description=__doc__.splitlines()[0])
    parser.add_argument("--source", required=True, choices=SOURCES)
    parser.add_argument("--variant", choices=VARIANTS, default=None, help="llm only (default named)")
    parser.add_argument("--repeat", type=int, default=None, help="llm only (default 1)")
    parser.add_argument("--csv", type=Path, default=None)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.source != "llm" and (args.variant is not None or args.repeat is not None):
        parser.error("--variant and --repeat apply to --source llm only")
    repeat = 1 if args.repeat is None else args.repeat
    if repeat < 1:
        parser.error("--repeat must be at least 1")

    if args.source == "llm":
        # Before any inventory or provider work (ADR-064 §8).
        reason = live_refusal(os.environ)
        if reason is not None:
            return _refuse(reason)

    csv = resolve_csv(args.csv, os.environ)
    if csv is None:
        print(blocked_message(args.csv))
        return EXIT_BLOCKED

    if args.source == "llm":
        return run_llm(csv, args.out, args.variant or "named", repeat, provider=provider)

    node_list = inventory.nodes(inventory.site_rows([csv]))
    catalogue = hyp.from_catalogue(node_list)
    edges = catalogue if args.source == "catalogue" else hyp.control(node_list, exclude=catalogue)
    hyp.to_file(args.out, _static_file(args.source, csv, node_list, edges))
    print(f"wrote {args.out}: source {args.source}, {len(node_list)} nodes, {len(edges)} hypotheses")
    return 0


if __name__ == "__main__":
    sys.exit(main())
