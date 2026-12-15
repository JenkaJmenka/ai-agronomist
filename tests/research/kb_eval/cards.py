"""The alert card of every labelled episode: the product's F1 evidence pack (ADR-072 section 4.2; task KB-10).

    python -m tests.research.kb_eval.cards --episodes FILE --out FILE

The labelled humidity episodes are shadow episodes of ``stuck_tolerant``: no ``anomaly_episodes`` row
exists for them, so the product never built their F1 pack. This tool builds it from the real readings:

1. a scratch directory outside the repository (``run_real_data_check._make_scratch``), a copy of the
   tenant file in it and a SQLite file database there with the ORM schema;
2. ONE upload through the product path (``run_real_data_check._upload``) with
   ``SITE_INVENTORY_ENABLED`` and ``SITE_DETECTORS_ENABLED`` true and logging quiet, as REAL-1 does.
   No operational config is stored;
3. for every episode of the episode file, one ``anomaly_episodes`` row with the column values
   ``write_alert_rows`` (``src/api/services/site_detection_alerts.py``) builds for an unlinked
   ``stuck_tolerant`` episode of the upload path, then one call of the real ``build_f1_evidence`` per
   row. The card is that pack's ``model_dump(mode='json')``, unchanged.

The scratch directory is removed in every case. The output holds channel levels (``WindowStats``), so it
must lie outside the repository (ADR-047 D5); it holds no label and nothing is read from the recheck
file. It calls no service.

Exit 3 with a ``blocked:`` line and nothing written when: ``PASS1_TENANT_CSV`` is unset or names no
file, or the file's SHA-256 differs from the episode file's ``source.tenant_sha256`` (both only without
a ``source`` a test passes); ``--out`` lies inside the repository; an episode has a null ``end``; an
episode ends before its onset (an end equal to the onset is allowed); the scratch site has no measured
``humidity`` channel after the upload.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import json
import os
import shutil
import statistics
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.settings import LlmSettings
from src.api.services.site_detection_alerts import fault_type_for
from src.api.services.site_inventory import list_site_channels
from src.db.models import AnomalyEpisodeRecord, Base
from tests.research.kb_eval.gitinfo import run_state
from tests.research.product import run_real_data_check as real1
from tests.research.product.run_real_data_recheck import inside_repository
from tests.research.product.site_run_detector import _env, _quiet

REPO_ROOT = real1.REPO_ROOT
TENANT_ENV = real1.TENANT_ENV
TENANT_ID = real1.TENANT_ID
GREENHOUSE_ID = real1.GREENHOUSE_ID
EXIT_BLOCKED = 3
BUILDER = "build_f1_evidence"
CHANNEL = "humidity"

# The values write_alert_rows sets for a stuck_tolerant episode of the upload trigger
# (site_detection_alerts.py: _PATH_BY_TRIGGER['upload'], _SEVERITY, fault_type_for).
DETECTOR = "stuck_tolerant"
PATH = "upload"
SEVERITY = "unclassified"


class Blocked(Exception):
    """A precondition of the run failed; the message follows ``blocked:``."""


def _utc(value: Any) -> dt.datetime:
    if not isinstance(value, str):
        raise Blocked(f"expected an ISO timestamp string, got {value!r}")
    ts = dt.datetime.fromisoformat(value)
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


def load_episodes(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    """``(episodes, source.tenant_sha256)``. Only ``episode_id``, ``channel``, ``onset`` and ``end`` are read."""
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    sha = (doc.get("source") or {}).get("tenant_sha256")
    out: list[dict[str, Any]] = []
    for ep in doc.get("episodes") or []:
        episode_id = ep["episode_id"]
        if ep.get("end") is None:
            raise Blocked(f"episode {episode_id} has a null end")
        onset, end = _utc(ep["onset"]), _utc(ep["end"])
        if end < onset:
            raise Blocked(f"episode {episode_id} ends before its onset")
        out.append({"episode_id": episode_id, "channel": ep["channel"], "onset": onset, "end": end})
    return out, sha


def alert_row(episode: Mapping[str, Any]) -> AnomalyEpisodeRecord:
    """The row write_alert_rows builds for an unlinked, ended stuck_tolerant upload episode.

    ``channel`` and ``channels``: the episode's one channel (``_channel_of``; ``ep.channels or [channel]``).
    ``end_ts``: the episode file's end; ``duration_seconds`` as ``_span`` computes it from onset and end.
    ``detected_ts``: the episode file holds no detection time; ``_span`` reads a missing one as the onset.
    ``source``: None (a real detection; the brief fixes it).
    """
    onset, end = episode["onset"], episode["end"]
    channel = str(episode["channel"])
    return AnomalyEpisodeRecord(
        tenant_id=TENANT_ID,
        greenhouse_id=GREENHOUSE_ID,
        channel=channel,
        detector=DETECTOR,
        channels=[channel],
        detectors=[DETECTOR],
        fault_type=fault_type_for(DETECTOR),
        onset_ts=onset,
        end_ts=end,
        detected_ts=onset,
        release_ts=None,
        duration_seconds=int(round((end - onset).total_seconds())),
        severity=SEVERITY,
        peak_score=None,
        is_ongoing=False,
        path=PATH,
        source=None,
    )


async def _has_measured(sessions: async_sessionmaker[AsyncSession], channel: str) -> tuple[bool, list[tuple[str, str]]]:
    async with sessions() as db:
        rows = await list_site_channels(db, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID)
    seen = [(str(c.channel_key), str(c.status)) for c in rows]
    return any(k == channel and s == "measured" for k, s in seen), seen


async def _build_cards(
    sessions: async_sessionmaker[AsyncSession], episodes: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    ids: list[tuple[str, str]] = []
    async with sessions() as db:
        for ep in episodes:
            row = alert_row(ep)
            db.add(row)
            await db.flush()
            ids.append((ep["episode_id"], row.id))
        await db.commit()
    packs: dict[str, Any] = {}
    async with sessions() as db:
        for episode_id, row_id in ids:
            packs[episode_id] = await build_f1_evidence(
                db, episode_id=row_id, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID
            )
    return packs


def run(source: Path, episodes: Sequence[Mapping[str, Any]]) -> tuple[dict[str, Any], int]:
    """Scratch, one upload, one row and one pack per episode; ``(packs, max_series_len)``."""
    scratch = real1._make_scratch()
    loop = asyncio.new_event_loop()
    engine = None
    try:
        copy = scratch / real1.UPLOAD_NAME
        shutil.copyfile(source, copy)
        engine = create_async_engine(f"sqlite+aiosqlite:///{scratch / real1.DB_NAME}")
        sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async def create() -> None:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        loop.run_until_complete(create())
        with _quiet(), _env(SITE_INVENTORY_ENABLED="true", SITE_DETECTORS_ENABLED="true"):
            loop.run_until_complete(real1._upload(sessions, copy))
        with _quiet():
            measured, seen = loop.run_until_complete(_has_measured(sessions, CHANNEL))
            if not measured:
                raise Blocked(f"the scratch site has no measured {CHANNEL!r} channel; inventory: {seen}")
            max_series_len = LlmSettings.from_env().max_series_len
            packs = loop.run_until_complete(_build_cards(sessions, episodes))
        return packs, max_series_len
    finally:
        try:
            if engine is not None:
                loop.run_until_complete(engine.dispose())
        finally:
            loop.close()
            shutil.rmtree(scratch, ignore_errors=True)


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--episodes", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)

    try:
        if inside_repository(args.out):
            raise Blocked(f"--out {args.out} lies inside the repository; the cards hold channel levels")
        check_sha = source is None
        if source is None:
            value = os.environ.get(TENANT_ENV, "")
            source = Path(value) if value else None
            if source is None or not source.is_file():
                raise Blocked(f"{TENANT_ENV} is unset or names no file")
        source = Path(source)
        episodes, episode_sha = load_episodes(args.episodes)
        sha = real1.file_sha256(source)
        if check_sha and sha != episode_sha:
            raise Blocked(f"the tenant file's sha256 {sha} differs from the episode file's {episode_sha}")
        commit, tracked_changes = run_state()
        meta = {
            "commit": commit,
            "tracked_changes_at_run": tracked_changes,
            "tenant_sha256": sha,
            "builder": BUILDER,
        }
        packs, max_series_len = run(source, episodes)
    except Blocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return EXIT_BLOCKED

    meta["max_series_len"] = max_series_len
    meta["episodes"] = len(packs)
    cards = {episode_id: pack.model_dump(mode="json") for episode_id, pack in packs.items()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"meta": meta, "cards": cards}, indent=1) + "\n", encoding="utf-8")

    lengths = sorted(len(pack.to_json()) for pack in packs.values())
    if lengths:
        print(
            f"cards: {len(lengths)}; pack.to_json() characters: smallest {lengths[0]}, "
            f"median {statistics.median(lengths)}, largest {lengths[-1]}",
            file=sys.stderr,
        )
    else:
        print("cards: 0", file=sys.stderr)
    print(f"wrote {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
