"""The alert cards of all labelled KB-13 episodes with the repeat facts linked (ADR-094 s. 3, ADR-096 s. 3; AG3-4).

    python -m tests.research.ai_review_eval.cards --episodes FILE --out FILE --facts-out FILE \\
        [--recheck FILE] [--compare-with FILE]

The card is the product's F1 pack (``build_f1_evidence``), as ``kb_eval/cards.py`` builds it, with two
steps added so that ``compute_repeat_facts`` finds the site episodes the labels were made on:

1. the operational config document of arm ``full`` of the recheck (``meta.document`` of ``--recheck``) is
   stored as one ``OperationalConfig`` row and committed BEFORE the one upload; the config store is reset
   before the upload and again in the ``finally`` (as ``run_real_data_recheck.run_arm`` does);
2. THE LINK: after the upload and the alert rows, every ``site_detector_episodes`` row of the scratch
   tenant and greenhouse with detector ``stuck_tolerant``, the episode's channel and an onset equal to the
   episode's onset (both normalised to UTC in Python) gets ``anomaly_episode_id`` = the inserted alert
   row's id. A row the upload had already linked to another alert row is overwritten and counted.

Every episode of the episode file is read, split ``dev`` and split ``test`` (ADR-096 section 3). Everything happens in one scratch directory outside the
repository (``run_real_data_check._make_scratch``), removed in a ``finally``, also on error.

``--out`` (outside the repository) holds ``{'meta', 'cards': {episode_id: pack.model_dump(mode='json')}}``.
``--facts-out`` (the committed file of ADR-094 section 4.5) holds counts only: per episode the ``repeats``
ref, source, the counts of ``same_detector`` and ``same_level`` (null when ``same_level`` is null),
``no_level_reason``, ``others_without_level`` and the episode's ``split``; no level, width, reading or onset
of another episode. Its meta adds ``episodes_by_split`` (``{'dev': n, 'test': n}``). ``--compare-with``
(KB-13's card file, same format) compares each new card with KB-13's card as dicts without the key
``repeats``; ``kb13_compare.compared`` is the number of episodes looked at (equal + differ + missing); an
episode absent from KB-13's file (KB-13 built no dev card) counts as missing.

Exit 3 with a ``blocked:`` line and nothing written when: ``--out`` lies inside the repository; the tenant
file is unset, names no file or its SHA-256 differs from the episode file's (as ``kb_eval/cards.py``); the
episode file has no episode, or an episode's split is neither ``dev`` nor ``test``; the recheck file's
``meta.document`` is missing, not an object or has a key ``setpoints``; its
``meta.rule_limits.S3_same_level_episodes`` is not a positive integer; the ``--compare-with`` file is not a
card file; an episode of either split has no matching site row (the message gives the unmatched count per
split); the scratch site has no measured channel of an episode. Any other exception (ADR-095 N5) gives exit 1 and one line
``error: <ExceptionClass>; ...`` without its text, cause or traceback, because the text can quote channel
levels. Nothing under ``src/`` imports this module; it calls no service.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import hashlib
import json
import os
import shutil
import statistics
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from src.api.services.llm.evidence import build_f1_evidence
from src.api.services.llm.settings import LlmSettings
from src.api.services.llm.types import EvidencePack
from src.db.models import Base, OperationalConfig, SiteDetectorEpisode
from src.models.operational_config_store import get_operational_config_store
from tests.research.kb_eval.cards import Blocked, _has_measured, alert_row, load_episodes
from tests.research.kb_eval.gitinfo import run_state
from tests.research.product import run_real_data_check as real1
from tests.research.product.run_real_data_recheck import inside_repository
from tests.research.product.site_run_detector import _env, _quiet

REPO_ROOT = real1.REPO_ROOT
TENANT_ENV = real1.TENANT_ENV
TENANT_ID = real1.TENANT_ID
GREENHOUSE_ID = real1.GREENHOUSE_ID
DEFAULT_RECHECK = REPO_ROOT / "tests" / "research" / "results" / "real_data_recheck_deficit_min_duration.json"
EXIT_BLOCKED = 3
# ADR-095 N5: any other exception from the first input read to the last file write; its class only.
EXIT_ERROR = 1
ERROR_TEXT = "nothing more is printed because the text can quote channel levels"
BUILDER = "build_f1_evidence"
LINK_DETECTOR = "stuck_tolerant"
# ADR-096 section 3: both parts of the episode file are read.
SPLITS = ("dev", "test")
NO_SOURCE = "none"
LEVEL_SET = "none"

__all__ = ["Blocked", "LinkResult", "link_site_episodes", "main"]


@dataclass
class LinkResult:
    made: int = 0
    overwritten: int = 0
    unmatched: list[str] = field(default_factory=list)


def _utc(ts: dt.datetime) -> dt.datetime:
    return ts.replace(tzinfo=dt.timezone.utc) if ts.tzinfo is None else ts.astimezone(dt.timezone.utc)


# ---------------------------------------------------------------------------- inputs


def load_labelled_episodes(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Every episode of the episode file (``kb_eval/cards.load_episodes``) with its ``split``, and the sha.

    Blocked when the file has no episode or an episode's split is neither ``dev`` nor ``test``.
    """
    with open(path, encoding="utf-8") as fh:
        doc = json.load(fh)
    split_of = {e.get("episode_id"): e.get("split") for e in (doc.get("episodes") or [])}
    episodes, sha = load_episodes(path)
    if not episodes:
        raise Blocked(f"the episode file {path} has no episode")
    for ep in episodes:
        split = split_of.get(ep["episode_id"])
        if split not in SPLITS:
            raise Blocked(f"episode {ep['episode_id']} has split {split!r}, not one of {list(SPLITS)}")
        ep["split"] = split
    return episodes, sha


def split_counts(episodes: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    """``{'dev': n, 'test': n}`` of the episodes."""
    counts = Counter(str(ep["split"]) for ep in episodes)
    return {split: counts.get(split, 0) for split in SPLITS}


def load_document(path: Path) -> tuple[dict[str, Any], int]:
    """``(meta.document, meta.rule_limits.S3_same_level_episodes)`` of the recheck file."""
    try:
        with open(path, encoding="utf-8") as fh:
            recheck = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise Blocked(f"the recheck file {path} is not readable as JSON") from None
    meta = recheck.get("meta") if isinstance(recheck, dict) else None
    document = meta.get("document") if isinstance(meta, dict) else None
    if document is None:
        raise Blocked(f"the recheck file {path} has no meta.document")
    if not isinstance(document, dict):
        raise Blocked(f"meta.document of {path} is not a JSON object")
    if "setpoints" in document:
        raise Blocked(f"meta.document of {path} has a key 'setpoints'; the cards of ADR-094 carry no setpoint")
    limits = meta.get("rule_limits")
    limit = limits.get("S3_same_level_episodes") if isinstance(limits, dict) else None
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise Blocked(f"meta.rule_limits.S3_same_level_episodes of {path} is not a positive integer")
    return document, limit


def document_sha256(document: Mapping[str, Any]) -> str:
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode("utf-8")).hexdigest()


def load_card_file(path: Path, what: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise Blocked(f"{what} {path} is not readable as JSON") from None
    cards = doc.get("cards") if isinstance(doc, dict) else None
    if not isinstance(cards, dict):
        raise Blocked(f"{what} {path} is not a card file (no object 'cards')")
    return cards


# ---------------------------------------------------------------------------- the link


async def link_site_episodes(db: AsyncSession, rows: Sequence[tuple[Mapping[str, Any], str]]) -> LinkResult:
    """Link every matching ``stuck_tolerant`` site row to the alert row of its episode; no commit.

    ``rows``: ``(episode, alert row id)``; an episode needs ``episode_id``, ``channel`` and ``onset``.
    """
    site = (
        await db.execute(
            select(SiteDetectorEpisode).where(
                SiteDetectorEpisode.tenant_id == TENANT_ID,
                SiteDetectorEpisode.greenhouse_id == GREENHOUSE_ID,
                SiteDetectorEpisode.detector_id == LINK_DETECTOR,
            )
        )
    ).scalars().all()
    by_key: dict[tuple[str | None, dt.datetime], list[SiteDetectorEpisode]] = {}
    for row in site:
        by_key.setdefault((row.channel, _utc(row.onset_ts)), []).append(row)
    result = LinkResult()
    for episode, alert_id in rows:
        matches = by_key.get((str(episode["channel"]), _utc(episode["onset"])), [])
        if not matches:
            result.unmatched.append(str(episode["episode_id"]))
            continue
        for row in matches:
            if row.anomaly_episode_id is not None and row.anomaly_episode_id != alert_id:
                result.overwritten += 1
            row.anomaly_episode_id = alert_id
            result.made += 1
    await db.flush()
    return result


# ---------------------------------------------------------------------------- the run


async def _store_document(sessions: async_sessionmaker[AsyncSession], document: Mapping[str, Any]) -> None:
    async with sessions() as db:
        db.add(OperationalConfig(tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID, config_json=dict(document)))
        await db.commit()


async def _upload_with_document(
    sessions: async_sessionmaker[AsyncSession], copy: Path, document: Mapping[str, Any]
) -> Any:
    """The OperationalConfig row committed, then REAL-1's one upload (looked up at call time)."""
    await _store_document(sessions, document)
    return await real1._upload(sessions, copy)


async def _build_cards(
    sessions: async_sessionmaker[AsyncSession], episodes: Sequence[Mapping[str, Any]]
) -> tuple[dict[str, EvidencePack], LinkResult]:
    rows: list[tuple[Mapping[str, Any], str]] = []
    async with sessions() as db:
        for ep in episodes:
            row = alert_row(ep)
            db.add(row)
            await db.flush()
            rows.append((ep, row.id))
        links = await link_site_episodes(db, rows)
        if links.unmatched:
            unmatched = set(links.unmatched)
            total = split_counts(episodes)
            missed = split_counts([ep for ep in episodes if str(ep["episode_id"]) in unmatched])
            per_split = ", ".join(f"{split} {missed[split]} of {total[split]}" for split in SPLITS)
            raise Blocked(
                f"{len(links.unmatched)} of {len(episodes)} episodes have no {LINK_DETECTOR} site episode with "
                f"their channel and onset (unmatched per split: {per_split}); the cards would carry no same_level"
            )
        await db.commit()
    packs: dict[str, EvidencePack] = {}
    async with sessions() as db:
        for episode, row_id in rows:
            packs[str(episode["episode_id"])] = await build_f1_evidence(
                db, episode_id=row_id, tenant_id=TENANT_ID, greenhouse_id=GREENHOUSE_ID
            )
    return packs, links


def run(
    source: Path, episodes: Sequence[Mapping[str, Any]], document: Mapping[str, Any]
) -> tuple[dict[str, EvidencePack], int, LinkResult]:
    """Scratch, the document, one upload, the rows, the link and one pack per episode."""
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
        get_operational_config_store().reset()
        with _quiet(), _env(SITE_INVENTORY_ENABLED="true", SITE_DETECTORS_ENABLED="true"):
            loop.run_until_complete(_upload_with_document(sessions, copy, document))
        with _quiet():
            for channel in sorted({str(ep["channel"]) for ep in episodes}):
                measured, seen = loop.run_until_complete(_has_measured(sessions, channel))
                if not measured:
                    raise Blocked(f"the scratch site has no measured {channel!r} channel; inventory: {seen}")
            max_series_len = LlmSettings.from_env().max_series_len
            packs, links = loop.run_until_complete(_build_cards(sessions, episodes))
        return packs, max_series_len, links
    finally:
        try:
            get_operational_config_store().reset()
        finally:
            try:
                if engine is not None:
                    loop.run_until_complete(engine.dispose())
            finally:
                loop.close()
                shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------------------- outputs


def facts_of(episode_id: str, pack: EvidencePack, split: str) -> dict[str, Any]:
    """The committed counts of one card's ``repeats`` and the episode's split: no level, width, reading or other onset."""
    r = pack.repeats
    if r is None:
        return {
            "episode_id": episode_id, "repeats_ref": None, "source": None,
            "same_detector_count": None, "same_detector_earlier_count": None,
            "same_level_count": None, "same_level_earlier_count": None,
            "no_level_reason": None, "others_without_level": None, "split": split,
        }
    return {
        "episode_id": episode_id,
        "repeats_ref": r.ref,
        "source": r.source,
        "same_detector_count": r.same_detector.count,
        "same_detector_earlier_count": r.same_detector.earlier_count,
        "same_level_count": None if r.same_level is None else r.same_level.count,
        "same_level_earlier_count": None if r.same_level is None else r.same_level.earlier_count,
        "no_level_reason": r.no_level_reason,
        "others_without_level": r.others_without_level,
        "split": split,
    }


def _without_repeats(card: Any) -> Any:
    return {k: v for k, v in card.items() if k != "repeats"} if isinstance(card, dict) else card


def compare_cards(cards: Mapping[str, Any], kb13: Mapping[str, Any], episode_ids: Sequence[str]) -> dict[str, int]:
    """Counts only: per episode, the new card against KB-13's, both without ``repeats``; absent from KB-13: missing."""
    equal = differ = missing = 0
    for eid in episode_ids:
        if eid not in kb13:
            missing += 1
        elif _without_repeats(cards[eid]) == _without_repeats(kb13[eid]):
            equal += 1
        else:
            differ += 1
    return {"compared": len(episode_ids), "equal": equal, "differ": differ, "missing": missing}


def _counts_text(counter: Counter[str], first: str | None = None) -> str:
    keys = ([first] if first is not None else []) + sorted(k for k in counter if k != first)
    return ", ".join(f"{k} {counter.get(k, 0)}" for k in keys)


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--episodes", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="the card file; outside the repository")
    parser.add_argument("--facts-out", required=True, type=Path, help="the committed repeat counts per episode")
    parser.add_argument("--recheck", type=Path, default=DEFAULT_RECHECK, help="the recheck file of meta.document")
    parser.add_argument("--compare-with", type=Path, default=None, help="KB-13's card file; counts only")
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
        episodes, episode_sha = load_labelled_episodes(args.episodes)
        sha = real1.file_sha256(source)
        if check_sha and sha != episode_sha:
            raise Blocked(f"the tenant file's sha256 {sha} differs from the episode file's {episode_sha}")
        document, s3_limit = load_document(args.recheck)
        kb13 = load_card_file(args.compare_with, "--compare-with") if args.compare_with is not None else None
        commit, tracked_changes = run_state()
        packs, max_series_len, links = run(source, episodes, document)

        doc_sha = document_sha256(document)
        ids = [str(ep["episode_id"]) for ep in episodes]
        split_of = {str(ep["episode_id"]): str(ep["split"]) for ep in episodes}
        by_split = split_counts(episodes)
        cards = {eid: packs[eid].model_dump(mode="json") for eid in ids}
        compare = compare_cards(cards, kb13, ids) if kb13 is not None else None
        card_meta = {
            "commit": commit,
            "tracked_changes_at_run": tracked_changes,
            "tenant_sha256": sha,
            "document_sha256": doc_sha,
            "builder": BUILDER,
            "max_series_len": max_series_len,
            "episodes": len(cards),
            "links_made": links.made,
            "links_overwritten": links.overwritten,
        }
        facts = {
            "meta": {
                "commit": commit,
                "tracked_changes_at_run": tracked_changes,
                "tenant_sha256": sha,
                "document_sha256": doc_sha,
                "s3_same_level_limit": s3_limit,
                "links_made": links.made,
                "links_overwritten": links.overwritten,
                "kb13_compare": compare,
                "episodes_by_split": by_split,
            },
            "episodes": [facts_of(eid, packs[eid], split_of[eid]) for eid in ids],
        }
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"meta": card_meta, "cards": cards}, indent=1) + "\n", encoding="utf-8")
        args.facts_out.parent.mkdir(parents=True, exist_ok=True)
        args.facts_out.write_text(json.dumps(facts, indent=1) + "\n", encoding="utf-8")
    except Blocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return EXIT_BLOCKED
    except Exception as exc:  # noqa: BLE001 - ADR-095 N5: the class only, never the text, cause or traceback
        print(f"error: {type(exc).__name__}; {ERROR_TEXT}", file=sys.stderr)
        return EXIT_ERROR

    lengths = sorted(len(packs[eid].to_json()) for eid in ids)
    print(
        f"cards: {len(lengths)}; pack.to_json() characters: smallest {lengths[0]}, "
        f"median {statistics.median(lengths)}, largest {lengths[-1]}",
        file=sys.stderr,
    )
    print(f"episodes: dev {by_split['dev']}, test {by_split['test']}", file=sys.stderr)
    print(f"links: made {links.made}, overwritten {links.overwritten}", file=sys.stderr)
    sources = Counter(f["source"] or NO_SOURCE for f in facts["episodes"])
    print(f"repeats source: {_counts_text(sources)}", file=sys.stderr)
    reasons = Counter(
        LEVEL_SET if f["same_level_count"] is not None else str(f["no_level_reason"]) for f in facts["episodes"]
    )
    print(f"no_level_reason: {_counts_text(reasons, LEVEL_SET)}", file=sys.stderr)
    if compare is not None:
        print(
            f"kb13 compare: equal {compare['equal']}, differ {compare['differ']}, missing {compare['missing']} "
            f"of {compare['compared']}",
            file=sys.stderr,
        )
    print(f"wrote {args.out} and {args.facts_out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
