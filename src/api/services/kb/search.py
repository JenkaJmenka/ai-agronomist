"""Knowledge-base search command for the agronomist agent (ADR-066 section 8).

Command line::

    python -m src.api.services.kb.search --tenant-id T [--greenhouse-id G] --detector D \\
        [--sensor-type Q] [--fault-label L] [--crop C] [--stage S] \\
        [--period day|night] [--season winter|summer] --embedder NAME \\
        [--include-unreviewed] [--include-unchecked-licence] [-k N]

Prints the RetrievalResult as one JSON object to stdout and nothing else; errors
go to stderr with exit status 2. It only reads: the session is rolled back and
never committed.

Tenant isolation is enforced against the tenant the caller names: the command
cannot check that name, since whoever runs it already holds database
credentials. The caller (the agronomist agent's tool) takes --tenant-id and
--greenhouse-id from the alert, never from model output (ADR-066 section 17
item 8, ADR-067 D7).
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from contextlib import AbstractAsyncContextManager
from typing import Callable, Optional, Sequence

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.services.kb.embedder import KbConfigError, get_embedder
from src.api.services.kb.retrieve import DEFAULT_K, KbQuery, RetrievalResult, retrieve

# Returns an async context manager that yields an AsyncSession (AsyncSessionLocal fits).
SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]

EXIT_USAGE = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.api.services.kb.search",
        description="Retrieve knowledge-base chunks for one alert and print them as JSON (ADR-066).",
    )
    parser.add_argument("--tenant-id", metavar="T", required=True)
    parser.add_argument("--greenhouse-id", metavar="G")
    parser.add_argument("--detector", metavar="D", required=True)
    parser.add_argument("--sensor-type", metavar="Q")
    parser.add_argument("--fault-label", metavar="L")
    parser.add_argument("--crop", metavar="C")
    parser.add_argument("--stage", metavar="S")
    parser.add_argument("--period", choices=("day", "night"))
    parser.add_argument("--season", choices=("winter", "summer"))
    parser.add_argument("--embedder", metavar="NAME", required=True)
    parser.add_argument("--include-unreviewed", action="store_true")
    parser.add_argument("--include-unchecked-licence", action="store_true")
    parser.add_argument("-k", type=int, default=DEFAULT_K, metavar="N")
    return parser


async def _search(
    args: argparse.Namespace, query: KbQuery, session_factory: SessionFactory
) -> RetrievalResult:
    embedder = get_embedder(args.embedder)
    async with session_factory() as session:
        try:
            return await retrieve(
                session,
                tenant_id=args.tenant_id,
                greenhouse_id=args.greenhouse_id,
                query=query,
                embedder=embedder,
                include_unreviewed=args.include_unreviewed,
                include_unchecked_licence=args.include_unchecked_licence,
                k=args.k,
            )
        finally:
            await session.rollback()


def _default_session_factory() -> SessionFactory:
    from src.db.session import AsyncSessionLocal

    return AsyncSessionLocal


def main(
    argv: Optional[Sequence[str]] = None, *, session_factory: Optional[SessionFactory] = None
) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if not args.tenant_id:
        parser.error("--tenant-id must not be empty")
    if args.k < 1:
        parser.error("-k must be at least 1")
    try:
        query = KbQuery(
            detector=args.detector,
            sensor_type=args.sensor_type,
            fault_label=args.fault_label,
            crop=args.crop,
            stage=args.stage,
            period=args.period,
            season=args.season,
        )
    except ValidationError as exc:
        print(f"error: invalid query: {exc}", file=sys.stderr)
        return EXIT_USAGE
    factory = session_factory if session_factory is not None else _default_session_factory()
    try:
        result = asyncio.run(_search(args, query, factory))
    except (KbConfigError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    sys.stdout.write(result.model_dump_json() + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
