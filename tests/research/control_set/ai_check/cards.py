"""One product F1 pack per episode of the AI-check episode file, on the control set's own upload (ADR-113 D3, D4; PC-3).

    python -m tests.research.control_set.ai_check.cards --episodes FILE --out FILE --facts-out FILE

The tenant file is read from ``PASS1_TENANT_CSV``; its SHA-256 must equal the episode file's
``source.tenant_sha256``. ``main(argv, source=...)`` takes a file from a test (then the sha check is skipped).

What a run does (ADR-113 D3):

1. one scratch directory outside the repository (``control_set.episodes._make_scratch``), an empty SQLite
   database with the ORM schema, a byte copy of the tenant file and ONE upload exactly as
   ``control_set.episodes._run`` makes it: ``control_set.episodes._upload`` under ``FORCED_ENV`` with logging
   quiet, the same scratch ids. No ``OperationalConfig`` row is stored. The scratch directory is removed in a
   ``finally`` block, also on error;
2. the three tables are read with ``control_set.episodes.read_episodes_counted``; every entry of the episode
   file must be among those episodes (same table, sources, channels, start and end), else blocked;
3. the row of each entry: ``anomaly_episodes`` -> the upload's own row (kind ``upload``);
   ``site_detector_episodes`` -> its linked row (kind ``linked``) or, without one, a new row with the column
   values ``write_alert_rows`` sets for trigger ``upload``, then linked (kind ``inserted``);
   ``drift_watch_episodes`` -> no pack exists, the entry is skipped and counted. Two rows fitting one entry:
   the lowest id is taken and the entry counted in ``shared_rows``;
4. every pack of kind ``upload`` and ``linked`` is built with ``build_f1_evidence`` BEFORE the first row of
   kind ``inserted`` is added (an inserted row would otherwise count as a repeat of a rule episode,
   ``episode_repeats.py``); then the inserted rows are added, linked and committed, and their packs built;
5. a pack whose ``repeats`` is None blocks (the runner needs it);
6. a card has readings when a ``channel_windows`` item of one of the entry's own channels has
   ``episode.count >= 1`` or ``baseline.count >= 1`` (ADR-113 D4); a card without readings blocks.

``--out`` (outside the repository) is ``{'meta', 'cards': {episode_id: pack}}``, the form of
``ai_review_eval/cards.py``. ``--facts-out`` (outside the repository) holds per episode the row kind and the
repeat counts only: no level, width or reading value. stderr holds counts only: no timestamp, episode id or
reading.

Exit 3 with a ``blocked:`` line and nothing written for the preconditions above, an output inside the
repository, the tenant file unset or naming no file or with another sha256, ``SITE_DETECTOR_ALERTING_FORCE_OFF``
set or any ``LLM_*`` variable set. Any other exception: exit 1 and one line ``error: <ExceptionClass>; ...``
(ADR-095 N5). Nothing under ``src/`` imports this module; it calls no service.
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
from src.api.services.site_detection_alerts import _channel_of, _span, fault_type_for
from src.db.models import AnomalyEpisodeRecord, Base, SiteDetectorEpisode
from tests.research.ai_review_eval.cards import ERROR_TEXT, EXIT_BLOCKED, EXIT_ERROR, TENANT_ENV, Blocked
from tests.research.control_set import episodes as ep_mod
from tests.research.kb_eval.gitinfo import run_state
from tests.research.product.run_real_data_check import file_sha256
from tests.research.product.run_real_data_recheck import inside_repository

REPO_ROOT = ep_mod.REPO_ROOT
FORCE_OFF_ENV = "SITE_DETECTOR_ALERTING_FORCE_OFF"
LLM_PREFIX = "LLM_"
BUILDER = "build_f1_evidence"
KIND_UPLOAD = "upload"
KIND_LINKED = "linked"
KIND_INSERTED = "inserted"
KINDS = (KIND_UPLOAD, KIND_LINKED, KIND_INSERTED)
TABLES = (ep_mod.TABLE_ANOMALY, ep_mod.TABLE_SITE, ep_mod.TABLE_DRIFT)
# The values write_alert_rows sets for the upload trigger (site_detection_alerts.py).
INSERT_PATH = "upload"
INSERT_SEVERITY = "unclassified"
NO_SOURCE = "none"
ENTRY_KEYS = ("episode_id", "table", "sources", "channels", "onset", "end")

__all__ = ["Blocked", "Built", "has_readings", "main", "run", "shadow_alert_row"]


# ---------------------------------------------------------------------------- the episode file


def _utc(value: Any) -> dt.datetime | None:
    return ep_mod._utc(value)


def load_entries(path: Path) -> tuple[list[dict[str, Any]], str | None, str]:
    """``(entries, source.tenant_sha256, sha256 of the file bytes)``; blocked on a file that is not an episode file."""
    try:
        data = Path(path).read_bytes()
        doc = json.loads(data)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        raise Blocked(f"--episodes {path} is not a readable JSON file") from None
    raw = doc.get("episodes") if isinstance(doc, dict) else None
    if not isinstance(raw, list) or not raw:
        raise Blocked(f"--episodes {path} has no list 'episodes' with an entry")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, e in enumerate(raw):
        if not isinstance(e, dict) or any(k not in e for k in ENTRY_KEYS):
            raise Blocked(f"entry {i} of --episodes lacks one of the keys {list(ENTRY_KEYS)}")
        if not isinstance(e["sources"], list) or not isinstance(e["channels"], list):
            raise Blocked(f"entry {i} of --episodes has sources or channels that are not lists")
        eid = str(e["episode_id"])
        if eid in seen:
            raise Blocked(f"entry {i} of --episodes repeats an episode id")
        seen.add(eid)
        cases = e.get("cases") or []
        entries.append({
            "episode_id": eid,
            "table": str(e["table"]),
            "sources": [str(s) for s in e["sources"]],
            "channels": [str(c) for c in e["channels"]],
            "onset": _utc(e["onset"]),
            "end": _utc(e["end"]),
            "case_ids": [str(c["case_id"]) for c in cases if isinstance(c, dict) and "case_id" in c],
        })
    source = doc.get("source") if isinstance(doc.get("source"), dict) else {}
    return entries, source.get("tenant_sha256"), hashlib.sha256(data).hexdigest()


def _key(table: str, sources: Sequence[str], channels: Sequence[str], start: Any, end: Any) -> tuple[Any, ...]:
    return (table, tuple(sources), tuple(channels), _utc(start), _utc(end))


def check_entries_present(entries: Sequence[Mapping[str, Any]], episodes: Sequence[Mapping[str, Any]]) -> None:
    """Blocked unless every entry is among the normalised episodes of the upload (the count per table)."""
    known = {_key(e["table"], e["sources"], e["channels"], e["start"], e["end"]) for e in episodes}
    missing = Counter(
        str(e["table"]) for e in entries
        if _key(e["table"], e["sources"], e["channels"], e["onset"], e["end"]) not in known
    )
    if missing:
        per_table = ", ".join(f"{t} {missing.get(t, 0)}" for t in (*TABLES, *sorted(set(missing) - set(TABLES))))
        raise Blocked(
            f"{sum(missing.values())} of {len(entries)} entries are not among the uploaded episodes "
            f"(not found per table: {per_table}); the episode file is not of this upload"
        )


# ---------------------------------------------------------------------------- rows and packs


def shadow_alert_row(site: SiteDetectorEpisode) -> AnomalyEpisodeRecord:
    """The ``anomaly_episodes`` row ``write_alert_rows`` writes for ``site`` with trigger ``upload``."""
    channel = _channel_of(site)
    onset, end, detected, duration = _span(site)
    return AnomalyEpisodeRecord(
        tenant_id=site.tenant_id,
        greenhouse_id=site.greenhouse_id,
        channel=channel,
        detector=site.detector_id,
        channels=[str(c) for c in (site.channels or [channel])],
        detectors=[site.detector_id],
        fault_type=fault_type_for(site.detector_id),
        onset_ts=onset,
        end_ts=end,
        detected_ts=detected,
        release_ts=None,
        duration_seconds=duration,
        severity=INSERT_SEVERITY,
        peak_score=None,
        is_ongoing=bool(site.is_ongoing),
        path=INSERT_PATH,
        source=None,
    )


def has_readings(pack: EvidencePack, channels: Sequence[str]) -> bool:
    """A window of one of the episode's own channels holds at least one reading (ADR-113 D4)."""
    own = set(channels)
    for w in pack.channel_windows:
        if w.channel not in own:
            continue
        if (w.episode is not None and w.episode.count >= 1) or (w.baseline is not None and w.baseline.count >= 1):
            return True
    return False


@dataclass
class Built:
    packs: dict[str, EvidencePack] = field(default_factory=dict)
    kinds: dict[str, str] = field(default_factory=dict)
    shared_rows: int = 0
    skipped: Counter[str] = field(default_factory=Counter)
    max_series_len: int = 0


def _lowest(rows: Sequence[Any], built: Built) -> Any:
    if len(rows) > 1:
        built.shared_rows += 1
    return min(rows, key=lambda r: str(r.id))


async def _build(sessions: async_sessionmaker[AsyncSession], entries: Sequence[Mapping[str, Any]]) -> Built:
    tenant, gh = ep_mod.TENANT_ID, ep_mod.GREENHOUSE_ID
    async with sessions() as db:
        _start, file_end, _n = await ep_mod._read_file_span(db)
        episodes, _counts = await ep_mod.read_episodes_counted(db, tenant_id=tenant, greenhouse_id=gh, file_end=file_end)
    check_entries_present(entries, episodes)

    built = Built()
    async with sessions() as db:
        anomaly = (await db.execute(select(AnomalyEpisodeRecord).where(
            AnomalyEpisodeRecord.tenant_id == tenant, AnomalyEpisodeRecord.greenhouse_id == gh))).scalars().all()
        site = (await db.execute(select(SiteDetectorEpisode).where(
            SiteDetectorEpisode.tenant_id == tenant, SiteDetectorEpisode.greenhouse_id == gh))).scalars().all()

        ready: list[tuple[str, str]] = []                       # (episode id, row id) of kind upload / linked
        to_insert: list[tuple[str, SiteDetectorEpisode]] = []
        no_row: Counter[str] = Counter()
        for e in entries:
            eid, table, onset, channels = e["episode_id"], e["table"], e["onset"], list(e["channels"])
            if table == ep_mod.TABLE_ANOMALY:
                fits = [r for r in anomaly if _utc(r.onset_ts) == onset
                        and ep_mod._channels(r.channels, r.channel) == channels
                        and ep_mod.split_detector_label(r.detector) == list(e["sources"])]
                if not fits:
                    no_row[table] += 1
                    continue
                ready.append((eid, str(_lowest(fits, built).id)))
                built.kinds[eid] = KIND_UPLOAD
            elif table == ep_mod.TABLE_SITE:
                fits = [r for r in site if len(e["sources"]) == 1 and r.detector_id == e["sources"][0]
                        and _utc(r.onset_ts) == onset and ep_mod._channels(r.channels, r.channel) == channels]
                if not fits:
                    no_row[table] += 1
                    continue
                row = _lowest(fits, built)
                if row.anomaly_episode_id is not None:
                    ready.append((eid, str(row.anomaly_episode_id)))
                    built.kinds[eid] = KIND_LINKED
                else:
                    to_insert.append((eid, row))
                    built.kinds[eid] = KIND_INSERTED
            elif table == ep_mod.TABLE_DRIFT:
                for source in e["sources"] or [ep_mod.DRIFT_SOURCE]:
                    built.skipped[source] += 1
            else:
                no_row[table] += 1
        if no_row:
            per_table = ", ".join(f"{t} {n}" for t, n in sorted(no_row.items()))
            raise Blocked(f"{sum(no_row.values())} entries have no row to build a pack from ({per_table})")

        # ORDER (ADR-113 D3): every pack of an upload or linked row before the first inserted row.
        for eid, row_id in ready:
            built.packs[eid] = await build_f1_evidence(db, episode_id=row_id, tenant_id=tenant, greenhouse_id=gh)

        inserted: list[tuple[str, str]] = []
        by_key: dict[tuple[str, str, dt.datetime], str] = {}
        for eid, row in to_insert:
            new = shadow_alert_row(row)
            key = (str(new.channel), str(new.detector), _utc(new.onset_ts))
            if key not in by_key:
                # write_alert_rows: two bindings of one kind with the same channel and onset share one row.
                db.add(new)
                await db.flush()
                by_key[key] = str(new.id)
            row.anomaly_episode_id = by_key[key]
            inserted.append((eid, by_key[key]))
        await db.commit()
        for eid, row_id in inserted:
            built.packs[eid] = await build_f1_evidence(db, episode_id=row_id, tenant_id=tenant, greenhouse_id=gh)
    return built


def run(source: Path, entries: Sequence[Mapping[str, Any]]) -> Built:
    """Scratch, one upload as the control set makes it, the rows and one pack per entry with a row."""
    scratch = ep_mod._make_scratch()
    loop = asyncio.new_event_loop()
    engine = None
    try:
        upload_path = scratch / ep_mod.UPLOAD_NAME
        shutil.copyfile(source, upload_path)
        engine = create_async_engine(f"sqlite+aiosqlite:///{scratch / ep_mod.DB_NAME}")
        sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

        async def create() -> None:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)

        loop.run_until_complete(create())
        with ep_mod._quiet(), ep_mod._env(ep_mod.FORCED_ENV):
            loop.run_until_complete(ep_mod._upload(sessions, upload_path))
        with ep_mod._quiet():
            max_series_len = LlmSettings.from_env().max_series_len
            built = loop.run_until_complete(_build(sessions, entries))
        built.max_series_len = max_series_len
        return built
    finally:
        try:
            if engine is not None:
                loop.run_until_complete(engine.dispose())
        finally:
            loop.close()
            shutil.rmtree(scratch, ignore_errors=True)


# ---------------------------------------------------------------------------- outputs


def facts_of(entry: Mapping[str, Any], kind: str, pack: EvidencePack, readings: bool) -> dict[str, Any]:
    """Row kind and repeat counts of one card: no level, width or reading value."""
    r = pack.repeats
    return {
        "episode_id": entry["episode_id"],
        "case_ids": list(entry["case_ids"]),
        "row": kind,
        "repeats_source": None if r is None else r.source,
        "same_detector_count": None if r is None else r.same_detector.count,
        "same_level_count": None if r is None or r.same_level is None else r.same_level.count,
        "no_level_reason": None if r is None else r.no_level_reason,
        "has_readings": readings,
    }


def _counts_text(counter: Mapping[str, int]) -> str:
    return ", ".join(f"{k} {counter[k]}" for k in sorted(counter)) or NO_SOURCE


def _env_blocks() -> None:
    if os.environ.get(FORCE_OFF_ENV) is not None:
        raise Blocked(f"{FORCE_OFF_ENV} is set; the control set's upload ran without it")
    llm = sorted(k for k in os.environ if k.startswith(LLM_PREFIX))
    if llm:
        raise Blocked(f"variables starting with {LLM_PREFIX} are set ({', '.join(llm)}); LlmSettings.from_env reads them")


def main(argv: list[str] | None = None, *, source: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--episodes", required=True, type=Path, help="the AI-check episode file (ADR-113 4.1)")
    parser.add_argument("--out", required=True, type=Path, help="the card file; outside the repository")
    parser.add_argument("--facts-out", required=True, type=Path, help="row kind and repeat counts per episode; outside the repository")
    args = parser.parse_args(argv)

    try:
        for flag, path in (("--out", args.out), ("--facts-out", args.facts_out)):
            if inside_repository(path):
                raise Blocked(f"{flag} {path} lies inside the repository; the files hold episode times or channel levels")
        _env_blocks()
        check_sha = source is None
        if source is None:
            value = os.environ.get(TENANT_ENV, "")
            source = Path(value) if value else None
            if source is None or not source.is_file():
                raise Blocked(f"{TENANT_ENV} is unset or names no file")
        source = Path(source)
        entries, episode_tenant_sha, episodes_sha = load_entries(args.episodes)
        sha = file_sha256(source)
        if check_sha and sha != episode_tenant_sha:
            raise Blocked(f"the tenant file's sha256 {sha} differs from the episode file's {episode_tenant_sha}")
        commit, tracked_changes = run_state()
        built = run(source, entries)

        carded = [e for e in entries if e["episode_id"] in built.packs]
        no_repeats = [e for e in carded if built.packs[e["episode_id"]].repeats is None]
        if no_repeats:
            raise Blocked(f"{len(no_repeats)} packs have no 'repeats' (a failed query); the runner needs it on every card")
        readings = {e["episode_id"]: has_readings(built.packs[e["episode_id"]], e["channels"]) for e in carded}
        without = [e for e in carded if not readings[e["episode_id"]]]
        if without:
            per_case = Counter(c for e in without for c in (e["case_ids"] or [NO_SOURCE]))
            raise Blocked(
                f"{len(without)} cards have no reading of their own channel (per case: {_counts_text(per_case)})"
            )

        by_row = Counter(built.kinds[e["episode_id"]] for e in carded)
        meta = {
            "commit": commit,
            "tracked_changes_at_run": tracked_changes,
            "tenant_sha256": sha,
            "builder": BUILDER,
            "max_series_len": built.max_series_len,
            "episodes": len(entries),
            "cards": len(carded),
            "by_row": {k: by_row.get(k, 0) for k in KINDS},
            "shared_rows": built.shared_rows,
            "skipped_no_card": sum(built.skipped.values()),
            "episodes_sha256": episodes_sha,
        }
        cards = {e["episode_id"]: built.packs[e["episode_id"]].model_dump(mode="json") for e in carded}
        facts = [facts_of(e, built.kinds[e["episode_id"]], built.packs[e["episode_id"]], readings[e["episode_id"]])
                 for e in carded]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"meta": meta, "cards": cards}, indent=1) + "\n", encoding="utf-8")
        args.facts_out.parent.mkdir(parents=True, exist_ok=True)
        args.facts_out.write_text(json.dumps({"meta": meta, "episodes": facts}, indent=1) + "\n", encoding="utf-8")
    except Blocked as exc:
        print(f"blocked: {exc}", file=sys.stderr)
        return EXIT_BLOCKED
    except Exception as exc:  # noqa: BLE001 - ADR-095 N5: the class only, never the text, cause or traceback
        print(f"error: {type(exc).__name__}; {ERROR_TEXT}", file=sys.stderr)
        return EXIT_ERROR

    lengths = sorted(len(built.packs[e["episode_id"]].to_json()) for e in carded)
    if lengths:
        print(
            f"cards: {len(lengths)}; pack.to_json() characters: smallest {lengths[0]}, "
            f"median {statistics.median(lengths)}, largest {lengths[-1]}",
            file=sys.stderr,
        )
    else:
        print("cards: 0", file=sys.stderr)
    print(
        f"rows: upload {meta['by_row'][KIND_UPLOAD]}, linked {meta['by_row'][KIND_LINKED]}, "
        f"inserted {meta['by_row'][KIND_INSERTED]}, shared {meta['shared_rows']}, skipped {meta['skipped_no_card']}",
        file=sys.stderr,
    )
    if built.skipped:
        print(f"skipped without a card: {_counts_text(built.skipped)}", file=sys.stderr)
    print(f"repeats source: {_counts_text(Counter(f['repeats_source'] or NO_SOURCE for f in facts))}", file=sys.stderr)
    for case_id in sorted({c for e in entries for c in e["case_ids"]}):
        mine = [e for e in entries if case_id in e["case_ids"]]
        with_card = [e for e in mine if e["episode_id"] in built.packs]
        print(
            f"{case_id}: episodes {len(mine)}, cards {len(with_card)}, "
            f"with readings {sum(1 for e in with_card if readings[e['episode_id']])}",
            file=sys.stderr,
        )
    print(f"wrote {args.out} and {args.facts_out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
