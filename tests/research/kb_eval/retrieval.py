"""The retrieved set per labelled episode of the KB keep-gate (ADR-072 sections 3, 4.1 and 4.5; task KB-9).

One scratch store per run: an in-memory SQLite database, tables from ``Base.metadata``, filled by the
product's ``ingest_directory`` from ``kb/`` in the shared scope and read by the product's ``retrieve``,
once per distinct query, with both switches on (unreviewed chunks and unchecked licences, ADR-066
section 16) and the limits of ADR-072 D2.

The query of an episode holds codes only (ADR-066 section 7): the detector, quantity and fault label
of set 1, ``period`` from the onset's UTC hour and the recheck file's ``meta.document.day_window``,
``season`` from its ``meta.document.season_map``. So there are at most 4 distinct queries.

    python -m tests.research.kb_eval.retrieval --episodes FILE --out FILE \\
        [--kb-dir DIR] [--recheck FILE] [--embedder hash-test|voyage]

``--embedder voyage`` is a paid call and needs ``KB_EVAL_LIVE=1``; without it the tool exits 2 before
any embedder is built (no key is read, no request is made). When a query's playbook items reach
``MAX_PLAYBOOK`` the limit may have cut, so the tool prints ``blocked: ...``, writes nothing and
exits 3. Nothing under ``src/`` imports this module.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from src.api.services.kb.chunk_format import KbFormatError
from src.api.services.kb.embedder import (
    HASH_TEST_MODEL_ID,
    VOYAGE_EMBEDDER_NAME,
    Embedder,
    KbConfigError,
    get_embedder,
)
from src.api.services.kb.ingest import ingest_directory
from src.api.services.kb.retrieve import (
    PLAYBOOK_COLLECTION,
    KbQuery,
    render_query_text,
    retrieve,
)
from src.db.models import Base

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_KB_DIR = REPO_ROOT / "kb"

DETECTOR = "stuck_tolerant"
# The quantity of the channel key ``humidity`` (src/vendors/channel_roles.py, INTERIM_ROLE_MAP).
SENSOR_TYPE = "relative_humidity"
FAULT_LABEL = "stuck_fault"
MAX_PLAYBOOK = 16
K = 6
LIVE_ENV = "KB_EVAL_LIVE"
SCRATCH_TENANT = "scratch"
SCRATCH_GREENHOUSE = "sandbox"

EMBEDDERS = (HASH_TEST_MODEL_ID, VOYAGE_EMBEDDER_NAME)
EXIT_USAGE = 2
EXIT_BLOCKED = 3


class RetrievalBlocked(Exception):
    """A query's playbook items reached the limit, so the limit may have cut chunks."""


def _onset_utc(episode: Any) -> datetime:
    value = episode["onset"] if isinstance(episode, Mapping) else episode.onset
    ts = datetime.fromisoformat(value) if isinstance(value, str) else value
    if not isinstance(ts, datetime):
        raise ValueError(f"episode onset {value!r} is not a timestamp")
    return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)


def query_for(episode: Any, document: Mapping[str, Any]) -> KbQuery:
    """The KbQuery of one episode: fixed codes, period and season from the onset in UTC.

    ``episode`` is an entry of the episode file (``onset`` an ISO string) or an object with an
    ``onset`` datetime; ``document`` is ``meta.document`` of the recheck file. A field the document
    cannot give (no ``day_window``, no entry for the month) is None, rendered as unknown.
    """
    onset = _onset_utc(episode)
    period = None
    window = document.get("day_window")
    if window is not None:
        period = "day" if window["start_hour"] <= onset.hour < window["end_hour"] else "night"
    season = (document.get("season_map") or {}).get(str(onset.month))
    return KbQuery(
        detector=DETECTOR,
        sensor_type=SENSOR_TYPE,
        fault_label=FAULT_LABEL,
        crop=None,
        stage=None,
        period=period,
        season=season,
    )


def _git(*args: str) -> str | None:
    try:
        done = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=30
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip()


def _run_meta() -> tuple[str | None, bool | None]:
    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=no")
    return commit, (None if status is None else bool(status))


async def build_retrieval(
    episodes_doc: Mapping[str, Any],
    document: Mapping[str, Any],
    *,
    kb_dir: Path | str,
    embedder: Embedder,
    live: bool,
) -> dict[str, Any]:
    """Ingest ``kb_dir`` into a scratch store and retrieve once per distinct query.

    Raises RetrievalBlocked when a query's playbook items equal MAX_PLAYBOOK; KbConfigError and
    KbFormatError from ingest pass through.
    """
    max_playbook = MAX_PLAYBOOK
    k = K
    episode_queries: dict[str, KbQuery] = {}
    for entry in episodes_doc["episodes"]:
        episode_queries[entry["episode_id"]] = query_for(entry, document)
    by_text: dict[str, KbQuery] = {render_query_text(q): q for q in episode_queries.values()}
    texts = sorted(by_text)

    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
        async with factory() as session:
            report = await ingest_directory(session, kb_dir, embedder=embedder)
        queries: list[dict[str, Any]] = []
        async with factory() as session:
            for text in texts:
                query = by_text[text]
                result = await retrieve(
                    session,
                    tenant_id=SCRATCH_TENANT,
                    greenhouse_id=SCRATCH_GREENHOUSE,
                    query=query,
                    embedder=embedder,
                    include_unreviewed=True,
                    include_unchecked_licence=True,
                    k=k,
                    max_playbook=max_playbook,
                )
                playbooks = sum(1 for item in result.items if item.collection == PLAYBOOK_COLLECTION)
                if playbooks == max_playbook:
                    raise RetrievalBlocked(
                        f"query {text!r} returned {playbooks} {PLAYBOOK_COLLECTION} items, equal to "
                        f"max_playbook={max_playbook}; the limit may have cut chunks"
                    )
                queries.append(
                    {
                        "query": query.model_dump(),
                        "query_text": text,
                        "result": result.model_dump(mode="json"),
                    }
                )
    finally:
        await engine.dispose()

    index = {text: i for i, text in enumerate(texts)}
    commit, tracked_changes = _run_meta()
    return {
        "meta": {
            "commit": commit,
            "tracked_changes_at_run": tracked_changes,
            "embedder_model_id": embedder.model_id,
            "live": live,
            "limits": {"max_playbook": max_playbook, "k": k},
            "include_unreviewed": True,
            "include_unchecked_licence": True,
            "kb": {"files": report.files, "chunks": report.chunks},
            "ingest_report": asdict(report),
        },
        "queries": queries,
        "episodes": {
            episode_id: index[render_query_text(query)] for episode_id, query in episode_queries.items()
        },
    }


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m tests.research.kb_eval.retrieval",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    ap.add_argument("--episodes", required=True, type=Path, help="episode file of episodes.py")
    ap.add_argument("--out", required=True, type=Path, help="retrieval file to write")
    ap.add_argument("--kb-dir", type=Path, default=DEFAULT_KB_DIR, help="knowledge-base directory")
    ap.add_argument("--recheck", type=Path, help="recheck file (default: the episode file's source.path)")
    ap.add_argument("--embedder", choices=EMBEDDERS, default=HASH_TEST_MODEL_ID)
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    live = args.embedder == VOYAGE_EMBEDDER_NAME
    if live and os.environ.get(LIVE_ENV) != "1":
        print(
            f"error: --embedder {VOYAGE_EMBEDDER_NAME} is a paid call and needs {LIVE_ENV}=1; nothing was sent",
            file=sys.stderr,
        )
        return EXIT_USAGE

    episodes_doc = json.loads(args.episodes.read_text(encoding="utf-8"))
    recheck_path = args.recheck if args.recheck is not None else REPO_ROOT / episodes_doc["source"]["path"]
    recheck = json.loads(Path(recheck_path).read_text(encoding="utf-8"))
    document = (recheck.get("meta") or {}).get("document") or {}

    try:
        embedder = get_embedder(args.embedder)
        data = asyncio.run(
            build_retrieval(episodes_doc, document, kb_dir=args.kb_dir, embedder=embedder, live=live)
        )
    except RetrievalBlocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return EXIT_BLOCKED
    except KbFormatError as exc:
        print(f"invalid: path={exc.path} rule={exc.rule} detail={exc.detail}", file=sys.stderr)
        return EXIT_USAGE
    except KbConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    counts = ", ".join(
        f"{q['query_text']!r}: "
        f"playbook={sum(1 for i in q['result']['items'] if i['collection'] == PLAYBOOK_COLLECTION)} "
        f"vector={sum(1 for i in q['result']['items'] if i['distance'] is not None)}"
        for q in data["queries"]
    )
    print(
        f"wrote {len(data['episodes'])} episodes, {len(data['queries'])} queries to {args.out} "
        f"(embedder {data['meta']['embedder_model_id']}); {counts}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
