"""Worker-side handlers for portioned CSV uploads.

handle_upload_portion: score + persist one portion (idempotent on redelivery).
handle_upload_finalize: calibrate the file-level threshold across all portions
and attach scores/metadata to persisted rows — race-free via try_transition.
"""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.sensor_data import StatisticalAnomalyDetail, UploadHighAnomalyDetail
from src.api.services.anomaly_episode_writer import (
    persist_stuck_fault_episodes,
    persist_upload_episodes,
)
from src.api.services.calibration_screen import persist_calibration_screen
from src.api.services.drift_watch_service import run_drift_watch_shadow
from src.api.services.lstm_switch import lstm_enabled
from src.api.services.cold_run_upload import (
    build_anomaly_metadata_by_timestamp,
    build_trigger_data_by_timestamp,
    build_upload_score_dicts,
)
from src.api.services.csv_persist import (
    apply_anomaly_scores,
    normalize_persist_timestamp,
    persist_readings_chunk,
)
from src.api.services.upload_portions import (
    PortionScores,
    finalize_scores_with_screen,
    score_portion,
)
from src.models.scoring.stream_stages import (
    RollingZState,
    SpikeTailState,
    StuckStageState,
    UploadStreamState,
    clamp_records,
)
from src.db.jobs import (
    get_job,
    increment_progress,
    load_portions_in_order,
    prune_portion_results,
    record_portion_result,
    set_job_result,
    try_transition,
)
from src.db.models import JobPortion
from src.mq.publisher import publish_json
from src.mq.schemas import (
    UPLOAD_PORTION_SCHEMA_VERSION,
    UploadFinalizeMessage,
    UploadPortionMessage,
)
from src.mq.topology import UPLOAD_FINALIZE_QUEUE
from src.utils.profiling import atimed, profile_event

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema-version gating
# ---------------------------------------------------------------------------
# Versions of UploadPortionMessage that this consumer can process correctly.
# A message whose schema_version is NOT in this set is failed immediately with
# a retryable error (the message is nacked into the retry queue and eventually
# the DLQ + terminal-failure hook, which records the portion as failed).
# Never add a version here without verifying that the handler produces correct
# results for it — "crash-free-but-wrong" is a failure.
_SUPPORTED_PORTION_MESSAGE_SCHEMA_VERSIONS: frozenset[int] = frozenset(
    {UPLOAD_PORTION_SCHEMA_VERSION}
)

# Versions of the per-portion RESULT payload (stored by record_portion_result)
# that _finalize can assemble correctly.  A result payload whose schema_version
# is missing or not in this set causes _finalize to raise (triggering retries
# and eventually the DLQ + terminal-failure hook for the finalize message).
_SUPPORTED_PORTION_RESULT_SCHEMA_VERSIONS: frozenset[int] = frozenset(
    {UPLOAD_PORTION_SCHEMA_VERSION}
)


async def _portion_already_recorded(
    db: AsyncSession, job_id: str, portion_idx: int
) -> bool:
    result = await db.execute(
        select(func.count(JobPortion.id)).where(
            JobPortion.job_id == job_id,
            JobPortion.portion_idx == portion_idx,
        )
    )
    return bool(result.scalar())


def _merge_psychro_contexts(
    portions_in_order: list[tuple[int, dict[str, Any]]],
    job_id: str = "",
) -> dict[str, tuple[float, float, float]]:
    """Merge per-portion psychro_context dicts with lowest-portion-idx priority.

    Merge rule (approved 2026-09): union all per-portion dicts iterating
    portions in ascending ``portion_idx`` order.  On a duplicate timestamp
    the value from the LOWEST ``portion_idx`` wins (first-seen wins).  If
    the same timestamp appears in two portions with DIFFERING values a
    WARNING is logged — the same timestamp in two portions is expected only
    from overlap rows and should be identical; differing values indicate a
    data inconsistency.

    The result does NOT depend on the order in which portions COMPLETED —
    only on ``portion_idx``, which is fixed at publish time and immutable.

    This function is pure (no DB I/O, no shared state) and unit-testable.

    Args:
        portions_in_order: List of ``(portion_idx, raw_context)`` tuples
            where ``raw_context`` maps ISO timestamp to
            ``[T_air, RH, measured_hd]`` (as stored in the result payload —
            JSON lists, not tuples).  MUST be sorted by ``portion_idx``
            ascending before calling (``load_portions_in_order`` guarantees
            this for the DB-loaded path).
        job_id: Job identifier for log messages (empty string in unit tests).

    Returns:
        ``{timestamp: (T_air, RH, measured_hd)}`` with tuples restored.
    """
    merged: dict[str, tuple[float, float, float]] = {}
    seen_idx: dict[str, int] = {}  # timestamp -> winning portion_idx

    for portion_idx, raw_context in portions_in_order:
        for ts, values in raw_context.items():
            try:
                t_air = float(values[0])
                rh = float(values[1])
                hd = float(values[2])
            except (IndexError, TypeError, ValueError):
                logger.warning(
                    "psychro_context job=%s portion=%d ts=%s: "
                    "malformed value %r — skipped",
                    job_id,
                    portion_idx,
                    ts,
                    values,
                )
                continue
            new_val: tuple[float, float, float] = (t_air, rh, hd)
            if ts not in merged:
                merged[ts] = new_val
                seen_idx[ts] = portion_idx
            elif merged[ts] != new_val:
                logger.warning(
                    "psychro_context duplicate timestamp %s "
                    "in portions %d (value=%s) and %d (value=%s) "
                    "with DIFFERING values — job=%s, keeping portion %d value",
                    ts,
                    seen_idx[ts],
                    merged[ts],
                    portion_idx,
                    new_val,
                    job_id,
                    seen_idx[ts],
                )
            # else: identical values — keep existing (lowest portion_idx wins)

    return merged


def _portion_result_payload(
    portion: PortionScores,
    sensor_rows: int,
    raw_rows: int,
    state: UploadStreamState | None = None,
    *,
    raw_first_ts: str | None = None,
    raw_last_ts: str | None = None,
) -> dict[str, Any]:
    """Build the result payload stored by ``record_portion_result``.

    ``raw_first_ts`` / ``raw_last_ts`` (ISO-8601 or None) are the first and
    last raw timestamps of the portion (ADR-028 §1). Optional keys: results
    from an older worker lack them and ``_finalize`` falls back.

    Includes ``schema_version`` so ``_finalize`` can detect and refuse
    results produced by an incompatible code version.

    ``psychro_context`` is serialised as ``{timestamp: [T_air, RH, hd]}``
    (JSON-safe lists; only finite floats).  ``_finalize`` restores the
    values as tuples and merges contexts from all portions in ascending
    ``portion_idx`` order so pair suppression in ``finalize_scores`` works
    identically on the async path to the synchronous path.
    """
    # Serialise psychro_context: {ts: (t, rh, hd)} → {ts: [t, rh, hd]}.
    # Only include entries with all-finite floats (guard against NaN/Inf
    # that could survive from malformed rows or carry initialisation).
    psychro_payload: dict[str, list[float]] = {}
    if state is not None:
        for ts, (t_air, rh, hd) in state.rolling_z.psychro_context.items():
            if math.isfinite(t_air) and math.isfinite(rh) and math.isfinite(hd):
                psychro_payload[ts] = [t_air, rh, hd]

    payload: dict[str, Any] = {
        "schema_version": UPLOAD_PORTION_SCHEMA_VERSION,
        "scores": portion.scores,
        "sequence_timestamps": portion.sequence_timestamps,
        "stat_hits": [hit.model_dump() for hit in portion.stat_hits],
        "stuck_hits": [hit.model_dump() for hit in portion.stuck_hits],
        "mad_hits": [hit.model_dump() for hit in portion.mad_hits],
        "oob_hits": [hit.model_dump() for hit in portion.oob_hits],
        "noise_hits": [hit.model_dump() for hit in portion.noise_hits],
        "rows_processed": portion.rows_processed,
        "stat_columns": None,  # filled below when known
        "sensor_rows": sensor_rows,
        "raw_rows": raw_rows,
        "psychro_context": psychro_payload,
        "raw_first_ts": raw_first_ts,
        "raw_last_ts": raw_last_ts,
    }
    if state is not None and state.stuck is not None:
        payload["stuck_carry_state"] = state.stuck.to_dict()
    return payload


def _raw_ts_bounds(
    raw_rows: list[dict[str, Any]] | None,
) -> tuple[str | None, str | None]:
    """First and last non-null raw timestamp as ISO-8601 (ADR-028 §1)."""
    if not raw_rows:
        return None, None
    ts = pd.to_datetime(
        pd.Series([r.get("timestamp") for r in raw_rows]),
        utc=True,
        format="ISO8601",  # rows may mix with/without microseconds
        errors="coerce",
    ).dropna()
    if ts.empty:
        return None, None
    return (
        normalize_persist_timestamp(ts.min()).isoformat(),
        normalize_persist_timestamp(ts.max()).isoformat(),
    )


async def handle_upload_portion(
    msg: UploadPortionMessage,
    db: AsyncSession,
    *,
    attempt: int = 0,
) -> None:
    """Score one portion, persist its rows, record progress.

    Idempotent: a redelivered portion is acked without reprocessing, and row
    persistence is ON CONFLICT-upserted.
    """
    if await _portion_already_recorded(db, msg.job_id, msg.portion_idx):
        logger.info(
            "Portion %s/%s already recorded — redelivery ignored",
            msg.job_id,
            msg.portion_idx,
        )
        return

    # ------------------------------------------------------------------
    # Schema-version gate (Part B).
    # Raise immediately so the existing retry/DLQ machinery handles it:
    # up to MQ_MAX_RETRIES retries, then on_terminal_failure →
    # record_portion_failure → increment_progress(failed=True) → finalize
    # fires with a partially_failed job.  The error names the versions and
    # instructs operators to drain and redeploy.
    # ------------------------------------------------------------------
    if msg.schema_version not in _SUPPORTED_PORTION_MESSAGE_SCHEMA_VERSIONS:
        raise ValueError(
            f"UploadPortionMessage schema_version={msg.schema_version} is not "
            f"supported by this worker "
            f"(supported: {sorted(_SUPPORTED_PORTION_MESSAGE_SCHEMA_VERSIONS)}). "
            "Drain the upload-portions queue and redeploy before reprocessing. "
            f"job_id={msg.job_id} portion_idx={msg.portion_idx}"
        )

    await try_transition(db, msg.job_id, "pending", "running")

    # ADR-055 D-B2: with LSTM_VAE_ENABLED=false no checkpoint is resolved or
    # loaded; the portion scores its rules with detector=None.
    use_lstm = lstm_enabled()
    checkpoint_path: str | None = None
    if use_lstm:
        # Local import keeps torch out of module import time for non-ML consumers.
        from src.api.routes.inference import get_cached_detector
        from src.models.artifact_store import resolve_checkpoint

        try:
            checkpoint_path = await resolve_checkpoint(db, msg.checkpoint_path)
        except FileNotFoundError as exc:
            logger.warning(
                "Portion %s/%s: model deleted (%s). Failing immediately without retries.",
                msg.job_id, msg.portion_idx, exc
            )
            await record_portion_failure(
                db,
                job_id=msg.job_id,
                portion_idx=msg.portion_idx,
                error=f"Upload failed: {exc}",
                attempt=attempt,
            )
            return

    # Deserialise the wall-clock stuck-fault carry state embedded by the producer.
    # The producer ran the stuck stage sequentially for each portion before publishing,
    # so each message carries the exact carry state that precedes this portion —
    # safe to use even when portions arrive out of order or are retried.
    #
    # The rolling-z carry rows in the message are the producer's raw rows,
    # not clamped to OOB_LIMITS. The sync path carries clamped rows, so clamp
    # them here: an unclamped OOB reading in the carry inflates the rolling
    # baseline and hid in-bounds rolling-z hits that sync reports (A7 left
    # this as a known difference; fixed after ADR-014 B9).
    state_before = UploadStreamState(
        rolling_z=RollingZState.from_parts(
            rows=clamp_records(msg.stat_carry_rows),
            total_rows=msg.stat_carry_prior_rows,
        ),
        spike_tail=SpikeTailState.from_frame(
            pd.DataFrame(msg.overlap_rows) if msg.overlap_rows else pd.DataFrame(),
            msg.seq_len - 1,
        ),
        stuck=(
            StuckStageState.from_dict(msg.stuck_carry_state)
            if msg.stuck_carry_state
            else None
        ),
    )

    def _score() -> tuple[PortionScores, UploadStreamState]:
        # Torch model load + inference are CPU-bound for minutes on large
        # portions. Run OFF the event loop: a blocked loop cannot answer AMQP
        # heartbeats, and the broker then resets the connection mid-handling
        # (observed in production as 'Connection reset by peer' + requeue loop).
        detector = get_cached_detector(checkpoint_path) if use_lstm else None
        normalized_df = pd.DataFrame(msg.rows) if msg.rows else None
        overlap_df = pd.DataFrame(msg.overlap_rows) if msg.overlap_rows else pd.DataFrame()
        result, _, after = score_portion(
            normalized_df=normalized_df,
            prev_overlap_df=overlap_df,
            raw_rows=msg.raw_rows,
            state=state_before,
            adaptive_ranges=[tuple(r) for r in msg.adaptive_ranges],
            detector=detector,
            seq_len=msg.seq_len,
            include_embeddings=False,
        )
        return result, after

    async with atimed(
        logger,
        "upload.portion.score",
        job=msg.job_id,
        portion=msg.portion_idx,
        rows=len(msg.rows or []),
    ):
        portion, state_after = await asyncio.to_thread(_score)

    sensor_rows = raw_rows = 0
    if msg.persist_data:
        async with atimed(
            logger, "upload.portion.persist", job=msg.job_id, portion=msg.portion_idx
        ):
            persist_df = None
            if msg.rows:
                persist_df = pd.DataFrame(msg.rows)
                persist_df["timestamp"] = pd.to_datetime(persist_df["timestamp"])
            raw_persist_df = None
            if msg.raw_rows:
                raw_persist_df = pd.DataFrame(msg.raw_rows)
                raw_persist_df["timestamp"] = pd.to_datetime(raw_persist_df["timestamp"])
                if "source" not in raw_persist_df.columns:
                    raw_persist_df["source"] = None
            s_ins, s_upd, r_ins, r_upd = await persist_readings_chunk(
                db=db,
                tenant_id=msg.tenant_id,
                greenhouse_id=msg.greenhouse_id,
                df=persist_df,
                raw_df=raw_persist_df,
                # Worker re-sums the split into a total; skip the two
                # existing-key pre-SELECTs (2 fewer round-trips per portion).
                count_split=False,
            )
            await db.commit()
            sensor_rows = s_ins + s_upd
            raw_rows = r_ins + r_upd

    raw_first_ts, raw_last_ts = _raw_ts_bounds(msg.raw_rows)
    payload = _portion_result_payload(
        portion,
        sensor_rows,
        raw_rows,
        state_after,
        raw_first_ts=raw_first_ts,
        raw_last_ts=raw_last_ts,
    )
    columns = state_after.rolling_z.columns
    payload["stat_columns"] = None if columns is None else list(columns)
    recorded = await record_portion_result(
        db,
        job_id=msg.job_id,
        portion_idx=msg.portion_idx,
        status="completed",
        result=payload,
        attempt=attempt,
    )
    if not recorded:
        return  # concurrent duplicate delivery won the insert

    completed, failed, total = await increment_progress(db, msg.job_id)
    if total is not None and completed + failed >= total:
        profile_event(logger, "upload.portions.complete", job=msg.job_id, portions=total)
        await publish_json(UPLOAD_FINALIZE_QUEUE, UploadFinalizeMessage(job_id=msg.job_id))


async def record_portion_failure(
    db: AsyncSession,
    *,
    job_id: str,
    portion_idx: int,
    error: str,
    attempt: int,
) -> None:
    """Terminal failure path (after MQ_MAX_RETRIES): count it and maybe finalize."""
    recorded = await record_portion_result(
        db,
        job_id=job_id,
        portion_idx=portion_idx,
        status="failed",
        result={"error": error},
        attempt=attempt,
    )
    if not recorded:
        return
    completed, failed, total = await increment_progress(db, job_id, failed=True)
    if total is not None and completed + failed >= total:
        await publish_json(UPLOAD_FINALIZE_QUEUE, UploadFinalizeMessage(job_id=job_id))


async def handle_upload_finalize(msg: UploadFinalizeMessage, db: AsyncSession) -> None:
    """Assemble portions in order, calibrate the threshold, persist scores."""
    async with atimed(logger, "upload.finalize", job=msg.job_id):
        await _finalize(msg, db)


async def _finalize(msg: UploadFinalizeMessage, db: AsyncSession) -> None:
    claimed = await try_transition(db, msg.job_id, "running", "finalizing")
    if not claimed:
        # Producer may finalize before any portion transitioned the status.
        claimed = await try_transition(db, msg.job_id, "pending", "finalizing")
    if not claimed:
        # Still 'finalizing' means the claiming attempt died before writing a
        # result — set_job_result always moves the status to a terminal one.
        # Without this re-claim the retry short-circuits here and acks, so the
        # DLQ hook never fires and the job hangs in 'finalizing' forever with
        # no error surfaced (observed in production when a missing column made
        # apply_anomaly_scores raise).
        claimed = await try_transition(db, msg.job_id, "finalizing", "finalizing")
    if not claimed:
        logger.info("Finalize for %s already terminal — skipping", msg.job_id)
        return

    job = await get_job(db, msg.job_id)
    if job is None:
        logger.error("Finalize for unknown job %s", msg.job_id)
        return

    portion_rows = await load_portions_in_order(db, msg.job_id)
    if job.completed_portions and not any(row.result for row in portion_rows):
        # prune_portion_results ran, so a prior attempt finalized successfully.
        # Only a concurrent duplicate delivery reaches this. Recomputing would
        # overwrite a good result with an empty one.
        logger.info(
            "Finalize for %s: portion results already pruned — skipping", msg.job_id
        )
        return
    portions: list[PortionScores] = []
    total_rows = 0
    stat_columns: list[str] | None = None
    sensor_rows_total = 0
    raw_rows_total = 0
    seen_hits: set[tuple[str, str]] = set()
    last_stuck_carry_state: dict[str, Any] | None = None
    # (portion_idx, psychro_context_dict) pairs for post-loop merge.
    # load_portions_in_order guarantees ascending portion_idx order.
    psychro_portions: list[tuple[int, dict[str, Any]]] = []
    # ADR-028 §1: raw first/last timestamps per portion (absent on results
    # written by an older worker).
    raw_first_list: list[datetime] = []
    raw_last_list: list[datetime] = []

    for row in portion_rows:
        if row.status != "completed" or not row.result:
            continue
        stored = row.result

        # ------------------------------------------------------------------
        # Result schema-version gate (2a).
        # Missing or unsupported schema_version → raise immediately so the
        # existing MQ retry/DLQ machinery handles it (same mechanism as the
        # message-level gate in handle_upload_portion).
        # ------------------------------------------------------------------
        version = stored.get("schema_version")
        if version not in _SUPPORTED_PORTION_RESULT_SCHEMA_VERSIONS:
            raise ValueError(
                f"Portion result schema_version={version!r} is not supported "
                f"by this worker "
                f"(supported: {sorted(_SUPPORTED_PORTION_RESULT_SCHEMA_VERSIONS)}). "
                "Drain the upload-portions queue and redeploy before "
                "reprocessing. "
                f"job_id={msg.job_id} portion_idx={row.portion_idx}"
            )

        psychro_portions.append(
            (row.portion_idx, stored.get("psychro_context", {}))
        )
        hits: list[StatisticalAnomalyDetail] = []
        for hit_data in stored.get("stat_hits", []):
            hit = StatisticalAnomalyDetail(**hit_data)
            key = (hit.timestamp, hit.column)
            if key in seen_hits:
                continue
            seen_hits.add(key)
            hits.append(hit)

        # Collect per-portion stuck_fault alerts (detected during portion scoring).
        stuck_hits: list[UploadHighAnomalyDetail] = [
            UploadHighAnomalyDetail(**h) for h in stored.get("stuck_hits", [])
        ]
        # MAD spikes scored on this portion. Absent on results written before
        # the upload MAD gate — those portions contribute no spike hits.
        mad_hits: list[UploadHighAnomalyDetail] = [
            UploadHighAnomalyDetail(**h) for h in stored.get("mad_hits", [])
        ]
        # OOB hits scored on this portion. Absent on results written before
        # the OOB gate was added — those portions contribute no OOB hits.
        oob_hits: list[UploadHighAnomalyDetail] = [
            UploadHighAnomalyDetail(**h) for h in stored.get("oob_hits", [])
        ]

        # B7 noise window-rule hits. Absent on results written before upload
        # noise alerts -- those portions contribute no noise hits (the same
        # rolling-deploy rule as mad_hits / oob_hits above).
        noise_hits: list[UploadHighAnomalyDetail] = [
            UploadHighAnomalyDetail(**h) for h in stored.get("noise_hits", [])
        ]

        portions.append(
            PortionScores(
                scores=stored.get("scores", []),
                sequence_timestamps=stored.get("sequence_timestamps", []),
                stat_hits=hits,
                stuck_hits=stuck_hits,
                mad_hits=mad_hits,
                oob_hits=oob_hits,
                noise_hits=noise_hits,
                rows_processed=stored.get("rows_processed", 0),
            )
        )
        total_rows += stored.get("rows_processed", 0)
        if stat_columns is None and stored.get("stat_columns"):
            stat_columns = stored["stat_columns"]
        sensor_rows_total += stored.get("sensor_rows", 0)
        raw_rows_total += stored.get("raw_rows", 0)

        # Track the last stored stuck_carry_state (portions are loaded in order
        # by portion_idx, so the last completed portion's state is the right one
        # for the flush call in finalize_scores).
        if stored.get("stuck_carry_state"):
            last_stuck_carry_state = stored["stuck_carry_state"]

        _rf = stored.get("raw_first_ts")
        _rl = stored.get("raw_last_ts")
        if _rf:
            raw_first_list.append(normalize_persist_timestamp(datetime.fromisoformat(_rf)))
        if _rl:
            raw_last_list.append(normalize_persist_timestamp(datetime.fromisoformat(_rl)))

    # Reconstruct the final stuck_carry for flush (still-open freezes at EOF).
    # Falls back to a fresh carry (with imputed_channels set) when no portion
    # stored a carry state — e.g. older job rows or all portions failed.
    payload = job.payload or {}
    if last_stuck_carry_state is not None:
        finalize_stuck: StuckStageState | None = StuckStageState.from_dict(
            last_stuck_carry_state
        )
    elif payload.get("imputed_channels"):
        # No portions stored a carry state (legacy job or all portions failed),
        # but we still need to pass imputed_channels to avoid false stuck alerts.
        finalize_stuck = StuckStageState.initial(payload["imputed_channels"])
    else:
        finalize_stuck = None

    # Restore and merge per-portion psychrometric contexts (2b).
    # psychro_portions is already in ascending portion_idx order (guaranteed
    # by load_portions_in_order ORDER BY portion_idx).  Lowest portion_idx
    # wins on duplicate timestamps — matches the sync path's first-seen rule.
    merged_psychro = _merge_psychro_contexts(psychro_portions, job_id=msg.job_id)

    # Only the fields finalize_scores reads are meaningful here: the rolling-z
    # carry rows and the spike tail were consumed by the portion workers.
    finalize_state = UploadStreamState(
        rolling_z=RollingZState.from_parts(
            total_rows=total_rows,
            columns=stat_columns,
            psychro_context=merged_psychro,
        ),
        spike_tail=SpikeTailState(tail_rows=0),
        stuck=finalize_stuck,
    )

    response, _, flushed_state, screen_spans = finalize_scores_with_screen(
        portions,
        tenant_id=job.tenant_id,
        greenhouse_id=job.greenhouse_id or "default",
        imputed_channels=payload.get("imputed_channels", []),
        state=finalize_state,
        include_embeddings=False,
    )

    if payload.get("persist_data"):
        # Task 3/4: persist detection-time stuck-fault episodes. Gated on
        # persist_data the same way apply_anomaly_scores below is -- rides
        # on this function's own commit via set_job_result, no commit here.
        await persist_stuck_fault_episodes(
            db,
            tenant_id=job.tenant_id,
            greenhouse_id=job.greenhouse_id or "default",
            stuck_carry=(
                flushed_state.stuck.to_carry() if flushed_state.stuck is not None else None
            ),
            high_anomalies=response.high_anomalies,
        )
        upload_episode_ids = await persist_upload_episodes(
            db,
            tenant_id=job.tenant_id,
            greenhouse_id=job.greenhouse_id or "default",
            episodes=response.episodes,
        )
        # ADR-101 section 11.7.9: the rolling-z weeks as a calibration screen
        # of their own, written before run_site_detectors reads the clean weeks.
        await persist_calibration_screen(
            db,
            tenant_id=job.tenant_id,
            greenhouse_id=job.greenhouse_id or "default",
            spans=screen_spans,
        )
        # ADR-005: canonical scores + producer-native scores keyed by timestamp.
        _canonical_by_ts, _raw_by_ts = build_upload_score_dicts(
            response.high_anomalies,
        )
        await apply_anomaly_scores(
            db=db,
            tenant_id=job.tenant_id,
            greenhouse_id=job.greenhouse_id or "default",
            anomaly_scores_by_timestamp=_canonical_by_ts,
            anomaly_metadata_by_timestamp=build_anomaly_metadata_by_timestamp(
                response.high_anomalies
            ),
            anomaly_score_raw_by_timestamp=_raw_by_ts,
            score_scale="upload",
            trigger_data_by_timestamp=build_trigger_data_by_timestamp(
                response.high_anomalies
            ),
        )
        # Shadow drift-watch: calibrate/score after main persistence succeeds.
        _dw_ts = [ts for p in portions for ts in p.sequence_timestamps]
        # ADR-056 D2: ids of the anomaly_episodes rows the site detectors insert.
        site_alert_ids: list[str] = []
        # ADR-056 D8: ids of the linked site alerts whose episodes overlap
        # the upload span, so an alert not inserted by this run is re-offered.
        site_linked_ids: list[str] = []
        if _dw_ts:
            _dw_start = pd.Timestamp(min(_dw_ts)).to_pydatetime()
            _dw_end = pd.Timestamp(max(_dw_ts)).to_pydatetime()
            await run_drift_watch_shadow(
                db,
                job.tenant_id,
                job.greenhouse_id or "default",
                _dw_start,
                _dw_end,
            )
            from src.api.services.site_inventory import refresh_site_inventory

            # ADR-028 §1: the inventory span is the raw first/last timestamp of
            # the upload, not the LSTM-sequence span. Fall back to the sequence
            # span when no portion result carries the raw keys (older worker).
            if raw_first_list and raw_last_list:
                _inv_start = min(raw_first_list)
                _inv_end = max(raw_last_list)
            else:
                _inv_start, _inv_end = _dw_start, _dw_end
            await refresh_site_inventory(
                db,
                tenant_id=job.tenant_id,
                greenhouse_id=job.greenhouse_id or "default",
                span_start=_inv_start,
                span_end=_inv_end,
                trigger="upload",
                imputed_channels=payload.get("imputed_channels", []),
                header_columns=payload.get("header_columns", []),
            )
            # ADR-030 §3.1: the site detectors run on the stored rows of this
            # upload, after the inventory refresh so they see its channels,
            # over the same span. Never fails the upload: run_site_detectors
            # swallows its own errors; the guard covers anything else.
            from src.api.services.site_detection_settings import SiteDetectionSettings

            if SiteDetectionSettings.from_env().enabled:
                from src.api.services.site_detection_runner import run_site_detectors

                try:
                    await run_site_detectors(
                        db,
                        tenant_id=job.tenant_id,
                        greenhouse_id=job.greenhouse_id or "default",
                        span_start=_inv_start,
                        span_end=_inv_end,
                        trigger="upload",
                        alert_episode_ids=site_alert_ids,
                    )
                except Exception:
                    logger.warning(
                        "Site detectors failed after upload for tenant=%s greenhouse=%s",
                        job.tenant_id,
                        job.greenhouse_id or "default",
                        exc_info=True,
                    )
                from src.api.services.site_detection_alerts import linked_alert_episode_ids

                site_linked_ids = await linked_alert_episode_ids(
                    db,
                    tenant_id=job.tenant_id,
                    greenhouse_id=job.greenhouse_id or "default",
                    span_start=_inv_start,
                    span_end=_inv_end,
                )
        # ADR-031 §1: the episode rows and the inventory refresh are committed
        # here, before the optional enqueue, which works in a savepoint and
        # never rolls this session back (ADR-018 §7.3).
        from src.api.services.llm.explain_enqueue import enqueue_explanations

        await db.commit()
        # ADR-056 D2/D8: the upload's own episodes first, then the site alerts
        # this run inserted, then the linked site alerts in the upload span;
        # each id once.
        await enqueue_explanations(
            db,
            tenant_id=job.tenant_id,
            greenhouse_id=job.greenhouse_id or "default",
            episode_ids=list(
                dict.fromkeys([*upload_episode_ids, *site_alert_ids, *site_linked_ids])
            ),
            reason="upload",
        )
        response = response.model_copy(
            update={
                "data_persisted": True,
                "rows_uploaded": sensor_rows_total or raw_rows_total,
                "sensor_rows_uploaded": sensor_rows_total,
                "raw_rows_uploaded": raw_rows_total,
            }
        )

    final_status = "partially_failed" if job.failed_portions else "completed"
    result_payload = response.model_dump(mode="json", exclude={"embeddings", "uncertainties"})
    result_payload["model_trained"] = payload.get("model_trained", False)
    result_payload["model_id"] = payload.get("model_id")
    result_payload["training_skipped_reason"] = payload.get("training_skipped_reason")

    finalize_error = None
    if (
        payload.get("persist_data")
        and total_rows > 0
        and sensor_rows_total == 0
        and raw_rows_total == 0
    ):
        final_status = "partially_failed"
        finalize_error = (
            "Persistence was requested but 0 rows were written to "
            f"sensor_readings/raw_readings (processed {total_rows} data rows). "
            "Check the worker service logs."
        )
        logger.error(
            "Job %s: persist_data requested but 0 rows persisted (processed %s rows)",
            msg.job_id,
            total_rows,
        )

    await set_job_result(
        db,
        msg.job_id,
        status=final_status,
        result=result_payload,
        error=finalize_error,
    )
    await prune_portion_results(db, msg.job_id)
