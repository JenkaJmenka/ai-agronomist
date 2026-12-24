"""Wipe a development database (DROP SCHEMA public CASCADE), migrate, seed.

DESTRUCTIVE. Refuses to run unless every guard passes:

* ``--yes-i-know`` is given;
* ``--confirm-host`` equals the host in ``DATABASE_URL`` (typed by hand, so a
  production URL left in the shell is not wiped by accident);
* ``ENVIRONMENT`` is set and is not ``production`` (unset counts as
  production, the same default as ``src/config.py``);
* ``RAILWAY_ENVIRONMENT_NAME`` is not ``production`` (``railway run`` sets it).

Usage::

    ENVIRONMENT=development DATABASE_URL=postgresql://u:p@db.local:5432/dev \\
        python scripts/reset_remote_db.py --yes-i-know --confirm-host db.local
"""

from __future__ import annotations

import argparse
import asyncio
import os
import subprocess
import sys
from collections.abc import Mapping, Sequence
from urllib.parse import urlsplit


class ResetRefused(SystemExit):
    """Raised when a guard fails; exits non-zero with the reason."""


def _normalise_url(url: str) -> str:
    if url.startswith("postgres://"):
        return "postgresql+asyncpg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + url[len("postgresql://") :]
    return url


def check_reset_allowed(argv: Sequence[str], env: Mapping[str, str]) -> str:
    """Return the normalised DATABASE_URL, or raise ResetRefused.

    Pure: reads only ``argv`` and ``env``, touches no database.
    """
    parser = argparse.ArgumentParser(
        description="Wipe, migrate and seed a NON-production database."
    )
    parser.add_argument(
        "--yes-i-know",
        action="store_true",
        help="Confirm that every table in the target schema will be dropped.",
    )
    parser.add_argument(
        "--confirm-host",
        default="",
        help="Type the database host from DATABASE_URL; must match exactly.",
    )
    args = parser.parse_args(list(argv))

    environment = (env.get("ENVIRONMENT") or "").strip().lower()
    if environment in ("", "production"):
        raise ResetRefused(
            "Refused: ENVIRONMENT is "
            + (repr(environment) if environment else "unset (counts as production)")
            + ". Set ENVIRONMENT=development to reset a non-production database."
        )
    if (env.get("RAILWAY_ENVIRONMENT_NAME") or "").strip().lower() == "production":
        raise ResetRefused("Refused: RAILWAY_ENVIRONMENT_NAME is 'production'.")

    url = (env.get("DATABASE_URL") or "").strip()
    if not url:
        raise ResetRefused("Refused: DATABASE_URL is not set.")
    host = urlsplit(url).hostname or ""
    if not host:
        raise ResetRefused("Refused: DATABASE_URL has no host.")

    if not args.yes_i_know:
        raise ResetRefused("Refused: pass --yes-i-know to confirm the schema drop.")
    if args.confirm_host.strip().lower() != host.lower():
        raise ResetRefused(
            f"Refused: --confirm-host {args.confirm_host!r} does not match the "
            "DATABASE_URL host."
        )
    return _normalise_url(url)


async def reset_db(url: str) -> None:
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    print(f"Connecting to {urlsplit(url).hostname} ...")
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            print("Dropping all tables (DROP SCHEMA public CASCADE)...")
            await conn.execute(text("DROP SCHEMA public CASCADE;"))
            await conn.execute(text("CREATE SCHEMA public;"))
            await conn.execute(text("GRANT ALL ON SCHEMA public TO public;"))
            await conn.execute(text("GRANT ALL ON SCHEMA public TO postgres;"))
    except Exception as exc:
        print(f"ERROR: failed to drop schema: {exc}")
        sys.exit(1)
    finally:
        await engine.dispose()

    print("Database wiped. Running Alembic migrations...")
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=True)
    except subprocess.CalledProcessError:
        print("ERROR: migrations failed.")
        sys.exit(1)

    print("Migrations applied. Running database seeds...")
    try:
        subprocess.run([sys.executable, "run_seeds.py"], check=True)
    except subprocess.CalledProcessError:
        print("ERROR: seeding failed.")
        sys.exit(1)

    print("Done: the database is fresh.")


if __name__ == "__main__":
    asyncio.run(reset_db(check_reset_allowed(sys.argv[1:], os.environ)))
