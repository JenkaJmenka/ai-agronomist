"""Persist live rule episodes to ``anomaly_episodes`` (ADR-018 section 6).

``LiveEpisodeSink`` is a DI seam like :class:`EnrichmentRunner`. The scorer
calls ``opened`` / ``extended`` / ``closed``; each only updates in-memory
state and enqueues a row snapshot, so a tick never waits for the database.
One background task per sink drains the queue and upserts with its own
session. Every failure is logged and swallowed: persistence must never break
scoring.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncContextManager, Callable, Dict, Iterable, List, Optional, Set

from src.live.attribution import CHANNEL_ORDER
from src.live.enrichment import RuleDecision

logger = logging.getLogger(__name__)

_QUEUE_MAX = 1000
_DRAIN_TIMEOUT_SECONDS = 5.0
_CONFLICT_COLS = ["tenant_id", "greenhouse_id", "channel", "detector", "onset_ts"]
_STOP = object()


@dataclass
class _Episode:
    channel: str
    detector: str
    onset_ts: datetime
    end_ts: datetime
    fault_type: str
    channels: List[str] = field(default_factory=list)
    detectors: List[str] = field(default_factory=list)
    peak_score: Optional[float] = None
    is_ongoing: bool = True


def _merge(into: List[str], items: Iterable[str]) -> None:
    for item in items:
        if item not in into:
            into.append(item)


class LiveEpisodeSink:
    """Non-blocking, failure-isolated writer of live episodes for one scope."""

    def __init__(
        self,
        *,
        tenant_id: str,
        greenhouse_id: str,
        write_guard: Optional[Callable[[], AsyncContextManager[Any]]] = None,
    ) -> None:
        # ``write_guard`` serialises a write with the scope's other database
        # users. It is entered only on SQLite (see ``_write``).
        self._write_guard = write_guard
        self._tenant_id = tenant_id
        self._greenhouse_id = greenhouse_id
        self._episodes: Dict[str, _Episode] = {}
        self._queue: "asyncio.Queue[Any] | None" = None
        self._task: "asyncio.Task[None] | None" = None
        # Seqs already logged as not persisted (once per seq).
        self._unpersisted: Set[str] = set()
        # Seqs whose ``opened`` write has not persisted yet (explain enqueue).
        # A seq leaves the set once a write of it returned (True or False) or
        # its closed item was drained; a write that raised keeps it, so the
        # next write of that seq that returns True enqueues the explanation.
        self._awaiting_open_write: Set[str] = set()
        # Running explain-enqueue tasks. The event loop holds only a weak
        # reference to a task, so the sink keeps a strong one until it is
        # done (ADR-028 §4 N4); aclose() waits for them (bounded).
        self._explain_tasks: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------
    # Scorer-facing API (never awaits the database)
    # ------------------------------------------------------------------

    def opened(
        self, seq: str, timestamp: datetime, decision: RuleDecision,
        lstm_score: Optional[float],
    ) -> None:
        try:
            channel = next(
                (c for c in decision.affected_sensors if c in CHANNEL_ORDER),
                "unattributed",
            )
            detector = decision.detectors[0] if decision.detectors else "rules"
            ep = _Episode(
                channel=channel, detector=detector, onset_ts=timestamp,
                end_ts=timestamp, fault_type=decision.fault_type or "unknown",
            )
            self._episodes[seq] = ep
            self._absorb(ep, timestamp, decision, lstm_score)
            self._awaiting_open_write.add(seq)
            self._enqueue(seq, ep)
        except Exception:
            logger.warning("Live episode open failed for %s", seq, exc_info=True)

    def extended(
        self, seq: str, timestamp: datetime, decision: RuleDecision,
        lstm_score: Optional[float],
    ) -> None:
        try:
            ep = self._episodes.get(seq)
            if ep is None:
                return
            self._absorb(ep, timestamp, decision, lstm_score)
            self._enqueue(seq, ep)
        except Exception:
            logger.warning("Live episode extend failed for %s", seq, exc_info=True)

    def observed(
        self, seq: str, timestamp: datetime, decision: RuleDecision,
        lstm_score: Optional[float],
    ) -> None:
        """Absorb an anomalous tick between re-emits; enqueues no write.

        The next re-emit or close write carries the absorbed peak, channels,
        detectors and end_ts.
        """
        try:
            ep = self._episodes.get(seq)
            if ep is None:
                return
            self._absorb(ep, timestamp, decision, lstm_score)
        except Exception:
            logger.warning("Live episode observe failed for %s", seq, exc_info=True)

    def closed(self, seq: str, timestamp: datetime) -> None:
        """Close the episode; ``end_ts`` stays at the latest absorbed tick.

        ``timestamp`` is the closing tick (or the last window at scorer close),
        which comes RULE_EPISODE_QUIET_TICKS clean ticks after the last
        anomalous tick, so it no longer moves ``end_ts``.
        """
        try:
            ep = self._episodes.pop(seq, None)
            if ep is None:
                return
            ep.is_ongoing = False
            self._enqueue(seq, ep)
        except Exception:
            logger.warning("Live episode close failed for %s", seq, exc_info=True)

    @property
    def open_seqs(self) -> List[str]:
        return list(self._episodes)

    async def aclose(self) -> None:
        """Drain queued writes (bounded wait), then stop the writer task."""
        task, queue = self._task, self._queue
        if task is None or queue is None:
            return
        try:
            queue.put_nowait(_STOP)
            await asyncio.wait_for(asyncio.shield(task), _DRAIN_TIMEOUT_SECONDS)
        except Exception:
            task.cancel()
            # The writer's own cancellation and errors are swallowed; a
            # cancellation of the task awaiting aclose() still propagates.
            await asyncio.gather(task, return_exceptions=True)
            logger.warning(
                "Live episode sink for %s/%s closed with writes pending",
                self._tenant_id, self._greenhouse_id,
            )
        # The writer has ended; wait (bounded) for the explain enqueues it
        # started, so a caller of aclose() sees their publish done.
        explain_tasks = set(self._explain_tasks)
        if explain_tasks:
            _, pending = await asyncio.wait(
                explain_tasks, timeout=_DRAIN_TIMEOUT_SECONDS,
            )
            if pending:
                for explain_task in pending:
                    explain_task.cancel()
                # As above: their errors are swallowed, a cancellation of the
                # task awaiting aclose() still propagates.
                await asyncio.gather(*pending, return_exceptions=True)
                logger.warning(
                    "Live episode sink for %s/%s closed with %d explain "
                    "enqueue(s) cancelled", self._tenant_id,
                    self._greenhouse_id, len(pending),
                )
        self._task = None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _absorb(
        ep: _Episode, timestamp: datetime, decision: RuleDecision,
        lstm_score: Optional[float],
    ) -> None:
        if timestamp > ep.end_ts:
            ep.end_ts = timestamp
        _merge(ep.channels, (c for c in decision.affected_sensors if c in CHANNEL_ORDER))
        _merge(ep.detectors, decision.detectors)
        if lstm_score is not None and (ep.peak_score is None or lstm_score > ep.peak_score):
            ep.peak_score = float(lstm_score)

    def _values(self, seq: str, ep: _Episode) -> Dict[str, Any]:
        return {
            "id": seq,
            "tenant_id": self._tenant_id,
            "greenhouse_id": self._greenhouse_id,
            "path": "live",
            "channel": ep.channel,
            "detector": ep.detector,
            "channels": list(ep.channels),
            "detectors": list(ep.detectors),
            "fault_type": ep.fault_type,
            "onset_ts": ep.onset_ts,
            "detected_ts": ep.onset_ts,
            "end_ts": ep.end_ts,
            "release_ts": None,
            "duration_seconds": int((ep.end_ts - ep.onset_ts).total_seconds()),
            "severity": "unclassified",
            "peak_score": ep.peak_score,
            "is_ongoing": ep.is_ongoing,
        }

    def _enqueue(self, seq: str, ep: _Episode) -> None:
        if self._queue is None:
            self._queue = asyncio.Queue(maxsize=_QUEUE_MAX)
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._drain())
        try:
            self._queue.put_nowait(self._values(seq, ep))
        except asyncio.QueueFull:
            logger.warning("Live episode queue full; dropped a write for %s", seq)

    async def _drain(self) -> None:
        assert self._queue is not None
        while True:
            item = await self._queue.get()
            if item is _STOP:
                return
            try:
                seq = item["id"]
                closing = not item["is_ongoing"]
                opened_write = seq in self._awaiting_open_write
                try:
                    written = await self._write(item)
                finally:
                    # A closed item ends the seq: drop it even if the write
                    # raised, so the set cannot grow.
                    if closing:
                        self._awaiting_open_write.discard(seq)
                # The write returned: with True the explanation is enqueued
                # below, with False the row belongs to another path (ADR-024 §2).
                self._awaiting_open_write.discard(seq)
                if written is False:
                    if seq not in self._unpersisted:
                        self._unpersisted.add(seq)
                        logger.info(
                            "Live episode %s not persisted: its conflict key "
                            "belongs to a row of another path", seq,
                        )
                if not item["is_ongoing"]:
                    self._unpersisted.discard(seq)
                # Only an `opened` write that persisted a row owns an explanation.
                # It runs in its own task, so a hanging broker never holds up
                # the next queued write (ADR-031 §8).
                if opened_write and written is True:
                    explain_task = asyncio.get_running_loop().create_task(
                        self._enqueue_explanation(seq),
                        name=f"explain_enqueue_{seq}",
                    )
                    self._explain_tasks.add(explain_task)
                    explain_task.add_done_callback(self._explain_tasks.discard)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning(
                    "Live episode write failed for %s/%s", self._tenant_id,
                    self._greenhouse_id, exc_info=True,
                )

    async def _enqueue_explanation(self, seq: str) -> None:
        """Pending row + publish for a just-persisted live episode; never raises."""
        try:
            from src.api.services.llm.explain_enqueue import enqueue_explanations
            from src.db import session as db_session

            async with db_session.AsyncSessionLocal() as session:
                kwargs: Dict[str, Any] = dict(
                    tenant_id=self._tenant_id, greenhouse_id=self._greenhouse_id,
                    episode_ids=[seq], reason="live",
                )
                # On SQLite the scope's guard is held only around each DB
                # phase inside enqueue_explanations, never around the publish.
                if session.get_bind().dialect.name == "sqlite" and self._write_guard is not None:
                    kwargs["db_guard"] = self._write_guard
                await enqueue_explanations(session, **kwargs)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Live episode explain enqueue failed for %s", seq, exc_info=True)

    async def _write(self, values: Dict[str, Any]) -> bool:
        """Upsert one live row on the table's conflict columns, in its own session.

        Returns True when the statement inserted or updated the row, False
        when the conflict key belongs to a row of another path (not updated).
        """
        from src.db import session as db_session
        from src.db.models import AnomalyEpisodeRecord

        async with db_session.AsyncSessionLocal() as session:
            dialect = session.get_bind().dialect.name
            if dialect == "postgresql":
                from sqlalchemy.dialects.postgresql import insert as insert_fn
            else:
                from sqlalchemy.dialects.sqlite import insert as insert_fn
            stmt = insert_fn(AnomalyEpisodeRecord.__table__).values(**values)
            stmt = stmt.on_conflict_do_update(
                index_elements=_CONFLICT_COLS,
                where=(AnomalyEpisodeRecord.__table__.c.path == "live"),
                set_={
                    k: values[k]
                    for k in (
                        "channels", "detectors", "end_ts",
                        "duration_seconds", "peak_score", "is_ongoing", "release_ts",
                    )
                },
            )
            # SQLite has one writer per file and fails a competing session at
            # once ("database is locked"), so an upsert that overlaps the
            # scope's explain run or rule tick silently kills that run. Take
            # the scope's pipeline lock there. PostgreSQL needs no guard, and
            # skipping it keeps a stalled database from ever stalling a tick.
            if dialect == "sqlite" and self._write_guard is not None:
                async with self._write_guard():
                    result = await session.execute(stmt)
                    await session.commit()
                return result.rowcount == 1
            result = await session.execute(stmt)
            await session.commit()
            return result.rowcount == 1
