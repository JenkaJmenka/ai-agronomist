"""Cold-run CSV upload: LSTM scoring + statistical detection."""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

import numpy as np
import pandas as pd

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.schemas.sensor_data import (
    UploadHighAnomalyDetail,
    UploadInferenceResponse,
)
from src.api.services.score_transform import canonical as _canonical_score
from src.config import ADAPTIVE_RANGE_SAMPLE_ROWS
from src.models.data_utils import SENSOR_RANGES, AdaptiveRangeAccumulator
from src.models.inference import AnomalyDetector
from src.vendors.csv_adapter import CSVAdapter, detect_optional_sensor_presence, parse_raw_rows
from src.api.services.csv_persist import (
    apply_anomaly_scores,
    normalize_persist_timestamp,
    normalize_timestamp_key,
    persist_readings_chunk,
)
from src.api.services.anomaly_episode_writer import (
    persist_stuck_fault_episodes,
    persist_upload_episodes,
)
from src.api.services.calibration_screen import persist_calibration_screen
from src.api.services.drift_watch_service import run_drift_watch_shadow
from src.api.services.anomaly_ranking import anomaly_rank_key
from src.api.services.upload_portions import (
    SENSOR_COLS,
    PortionScores,
    finalize_scores_with_screen,
    score_portion,
)
from src.models.scoring.stream_stages import UploadStreamState

logger = logging.getLogger(__name__)


class EmptyCsvError(ValueError):
    """Raised when the uploaded CSV contains no data rows at all (HTTP 400)."""


def build_anomaly_scores_by_timestamp(
    high_anomalies: list[UploadHighAnomalyDetail],
) -> dict[str, float]:
    """Map flagged cold-run hits to ISO timestamps for persistence.

    Only anomalies above the file-calibrated threshold are stored. Normal
    sequence scores stay unset so dashboard filtering stays sparse and accurate.

    .. deprecated::
        Prefer ``build_upload_score_dicts`` which also computes canonical scores
        and raw scores for ADR-005 provenance columns.
    """
    scores: dict[str, float] = {}
    for hit in high_anomalies:
        key = normalize_timestamp_key(hit.timestamp)
        if key is None:
            continue
        scores[key] = max(scores.get(key, 0.0), float(hit.score))
    return scores


def build_upload_score_dicts(
    high_anomalies: list[UploadHighAnomalyDetail],
) -> tuple[dict[str, float], dict[str, float | None]]:
    """Build (canonical_by_ts, raw_by_ts) dicts for the upload write path.

    ``hit.score`` is already canonical — each producer canonicalises against its
    own decision point in ``finalize_scores`` (the LSTM against the per-file
    ``threshold_used``, the statistical detector against ``COLD_RUN_STAT_Z_MIN``).
    Transforming again here applied the LSTM's threshold to scores that were
    already canonical: a second, wrong mapping that inflated statistical hits to
    ~0.82-0.89 while LSTM hits sat at ~0.50-0.53, and that would have pushed
    every hit below the 0.5 display threshold had ``threshold_used`` been high.

    The highest canonical score per timestamp wins, and that hit's native score
    travels with it for the provenance column.

    Returns
    -------
    canonical_by_ts:
        ADR-005 canonical scores for ``SensorReading.anomaly_score``.
    raw_by_ts:
        Producer-native scores for ``SensorReading.anomaly_score_raw``.  Carries a
        key for every key in ``canonical_by_ts``, with None where the producer has
        no native scalar (stuck_fault), so the two never disagree on keys.
    """
    best_by_ts: dict[str, UploadHighAnomalyDetail] = {}
    for hit in high_anomalies:
        key = normalize_timestamp_key(hit.timestamp)
        if key is None or not math.isfinite(hit.score):
            continue
        current = best_by_ts.get(key)
        if current is None or hit.score > current.score:
            best_by_ts[key] = hit

    canonical_by_ts: dict[str, float] = {}
    raw_by_ts: dict[str, float | None] = {}
    for key, hit in best_by_ts.items():
        canonical_by_ts[key] = float(hit.score)
        raw = hit.score_raw
        raw_by_ts[key] = float(raw) if raw is not None and math.isfinite(raw) else None

    return canonical_by_ts, raw_by_ts


def build_anomaly_metadata_by_timestamp(
    high_anomalies: list[UploadHighAnomalyDetail],
) -> dict[str, dict[str, list[str]]]:
    """Per-timestamp anomaly columns and detectors for dashboard attribution."""
    metadata: dict[str, dict[str, list[str]]] = {}
    for hit in high_anomalies:
        key = normalize_timestamp_key(hit.timestamp)
        if key is None:
            continue
        entry = metadata.setdefault(key, {"columns": [], "detectors": []})
        detector = hit.detector or "lstm"
        if detector not in entry["detectors"]:
            entry["detectors"].append(detector)
        if hit.column and hit.column not in entry["columns"]:
            entry["columns"].append(hit.column)
    return metadata


def build_trigger_data_by_timestamp(
    high_anomalies: list[UploadHighAnomalyDetail],
) -> dict[str, dict[str, object]]:
    """Per-timestamp primary trigger: most-severe hit's detector/severity/value.

    For rows where multiple columns fire at the same timestamp, the winner
    is chosen by ``anomaly_rank_key`` (severity, then detector tier, then
    |z_score| — see that function for why this ranks an urgent stuck-fault
    freeze above a statistical warning, unlike the old |z|-only tiebreak,
    which never even saw stuck hits since they carry no z_score).
    LSTM-only hits (column=None, z_score=None) are included so
    trigger_detector is always populated; trigger_channel stays None for them.
    """
    # {ts_key: {"channel", "detector", "severity", "value", "_rank"}}
    best: dict[str, dict[str, object]] = {}
    for hit in high_anomalies:
        key = normalize_timestamp_key(hit.timestamp)
        if key is None:
            continue
        rank = anomaly_rank_key(hit)
        existing = best.get(key)
        if existing is None or rank > existing["_rank"]:
            best[key] = {
                "channel": hit.column,
                "detector": hit.detector or "lstm",
                "severity": hit.severity,
                "value": hit.value,
                "_rank": rank,
            }
    # Strip the internal sort key before returning.
    return {
        k: {
            "channel": v["channel"],
            "detector": v["detector"],
            "severity": v["severity"],
            "value": v["value"],
        }
        for k, v in best.items()
    }


def _read_chunks(tmp_path: str, chunk_size: int, csv_props: dict[str, Any]):
    from src.vendors.csv_adapter import pandas_csv_reader_kwargs

    return pd.read_csv(
        tmp_path,
        chunksize=chunk_size,
        **pandas_csv_reader_kwargs(csv_props),
    )


def read_header_columns(tmp_path: str, csv_props: dict[str, Any]) -> list[str]:
    """Column names of the file as ``_read_chunks`` sees them (ADR-062 §4).

    Same reader kwargs, no data row read. Returns [] on any error, so it can
    never fail an upload; a failure is logged at WARNING (review N2), so it
    is not mistaken for an untagged file. The strings are column names, never
    readings.
    """
    try:
        from src.vendors.csv_adapter import pandas_csv_reader_kwargs

        frame = pd.read_csv(tmp_path, nrows=0, **pandas_csv_reader_kwargs(csv_props))
        return [str(c) for c in frame.columns]
    except Exception:
        logger.warning(
            "read_header_columns failed for %s; vendor_field is not updated by this upload",
            tmp_path,
            exc_info=True,
        )
        return []


def _strip_raw_records(raw_df: pd.DataFrame) -> list[dict[str, Any]]:
    """Record-oriented NaN stripping with ISO timestamps (statistical detector input)."""
    ts_iso = raw_df["timestamp"].map(
        lambda x: x.isoformat() if hasattr(x, "isoformat") else str(x)
    )
    dropped_df = raw_df.drop(columns=["timestamp", "source"], errors="ignore")
    records: list[dict[str, Any]] = []
    for ts, row in zip(ts_iso, dropped_df.to_dict(orient="records")):
        records.append(
            {
                "timestamp": ts,
                **{
                    col: val
                    for col, val in row.items()
                    if val is not None
                    and not (isinstance(val, float) and pd.isna(val))
                },
            }
        )
    return records


def _calibrate_ranges_from_head(
    tmp_path: str,
    chunk_size: int,
    csv_props: dict[str, Any],
    adapter: CSVAdapter,
) -> tuple[list[tuple[float, float]], list[str]]:
    """Head-sample pass: adaptive ranges + imputed-channel detection.

    Reads until ADAPTIVE_RANGE_SAMPLE_ROWS valid rows are seen (whole file for
    smaller uploads), so scoring never has to hold the full file in memory.
    """
    header_cols: list[str] | None = None
    imputed_channels: list[str] = []
    range_acc = AdaptiveRangeAccumulator(len(SENSOR_COLS))
    valid_rows = 0
    total_rows = 0

    try:
        chunks = _read_chunks(tmp_path, chunk_size, csv_props)
        for raw_chunk in chunks:
            if raw_chunk.empty:
                continue
            total_rows += len(raw_chunk)
            if header_cols is None:
                header_cols = list(raw_chunk.columns)
                _, imputed = detect_optional_sensor_presence(header_cols)
                imputed_channels = sorted(imputed)
            try:
                normalized_chunk = adapter.normalize(raw_chunk)
                adapter.validate(normalized_chunk, allow_oob=True)
                # Use clamped values for the adaptive range so one hardware-fault
                # reading does not inflate the LSTM normalisation bounds.
                from src.vendors.base import DataSourceAdapter as _DSA
                clamped_chunk = _DSA.clamp_to_oob_limits(normalized_chunk)
                range_acc.update(clamped_chunk[SENSOR_COLS].to_numpy(dtype=np.float32))
                valid_rows += len(normalized_chunk)
            except Exception:
                pass
            if valid_rows >= ADAPTIVE_RANGE_SAMPLE_ROWS:
                break
    except pd.errors.EmptyDataError as exc:
        raise EmptyCsvError("Uploaded CSV contains no valid data.") from exc

    if valid_rows == 0:
        if total_rows == 0:
            raise EmptyCsvError("Uploaded CSV contains no valid data.")
        raise ValueError("Uploaded CSV contains no valid data.")

    return range_acc.ranges(SENSOR_RANGES), imputed_channels


async def run_cold_run_upload(
    *,
    tmp_path: str,
    adapter: CSVAdapter,
    detector: AnomalyDetector | None,
    tenant_id: str,
    greenhouse_id: str,
    seq_len: int = 20,
    chunk_size: int = 5000,
    include_embeddings: bool = False,
    persist_db: AsyncSession | None = None,
) -> tuple[UploadInferenceResponse, list[str]]:
    """Score an uploaded CSV with file-calibrated LSTM + statistical detectors.

    ``detector`` None (LSTM disabled, ADR-055) skips the LSTM and keeps the
    window timestamps, so drift watch, the inventory refresh and the site
    detectors still run.

    Single scoring pass with bounded memory: adaptive ranges come from a head
    sample, statistical detection streams with a rolling carry, and rows are
    persisted chunk-by-chunk when `persist_db` is provided (scores for
    above-threshold hits are attached in a sparse post-pass once the
    file-level threshold is calibrated).
    """
    csv_props = adapter._csv_props

    adaptive_ranges, imputed_channels = _calibrate_ranges_from_head(
        tmp_path, chunk_size, csv_props, adapter
    )

    portions: list[PortionScores] = []
    state = UploadStreamState.initial(seq_len, imputed_channels)
    prev_overlap_df = pd.DataFrame()
    sensor_rows_persisted = 0
    raw_rows_persisted = 0
    # ADR-028 §1: span of this upload's raw rows, for the inventory refresh.
    raw_ts_min: pd.Timestamp | None = None
    raw_ts_max: pd.Timestamp | None = None

    for raw_chunk in _read_chunks(tmp_path, chunk_size, csv_props):
        if raw_chunk.empty:
            continue

        normalized_chunk: pd.DataFrame | None
        try:
            normalized_chunk = adapter.normalize(raw_chunk)
            adapter.validate(normalized_chunk, allow_oob=True)
        except Exception:
            normalized_chunk = None

        raw_df, _ = parse_raw_rows(raw_chunk)
        raw_rows = _strip_raw_records(raw_df) if not raw_df.empty else []
        if not raw_df.empty:
            _chunk_ts = raw_df["timestamp"].dropna()
            if not _chunk_ts.empty:
                _cmin, _cmax = _chunk_ts.min(), _chunk_ts.max()
                raw_ts_min = _cmin if raw_ts_min is None else min(raw_ts_min, _cmin)
                raw_ts_max = _cmax if raw_ts_max is None else max(raw_ts_max, _cmax)

        portion, prev_overlap_df, state = score_portion(
            normalized_df=normalized_chunk,
            prev_overlap_df=prev_overlap_df,
            raw_rows=raw_rows,
            state=state,
            adaptive_ranges=adaptive_ranges,
            detector=detector,
            seq_len=seq_len,
            include_embeddings=include_embeddings,
        )
        portions.append(portion)

        if persist_db is not None:
            s_ins, s_upd, r_ins, r_upd = await persist_readings_chunk(
                db=persist_db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                df=normalized_chunk,
                raw_df=raw_df if not raw_df.empty else None,
            )
            await persist_db.commit()
            sensor_rows_persisted += s_ins + s_upd
            raw_rows_persisted += r_ins + r_upd

    response, sequence_timestamps, state, screen_spans = finalize_scores_with_screen(
        portions,
        tenant_id=tenant_id,
        greenhouse_id=greenhouse_id,
        imputed_channels=imputed_channels,
        state=state,
        include_embeddings=include_embeddings,
    )

    if persist_db is not None:
        if sensor_rows_persisted + raw_rows_persisted == 0:
            raise HTTPException(
                status_code=422,
                detail="No data could be extracted from the uploaded CSV. "
                "Check column names and data format.",
            )
        # Task 3/4: persist detection-time stuck-fault episodes. Only when
        # persistence was actually requested (persist_db is not None) --
        # mirrors apply_anomaly_scores below, which is gated the same way.
        await persist_stuck_fault_episodes(
            persist_db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            stuck_carry=state.stuck.to_carry() if state.stuck is not None else None,
            high_anomalies=response.high_anomalies,
        )
        upload_episode_ids = await persist_upload_episodes(
            persist_db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            episodes=response.episodes,
        )
        # ADR-101 section 11.7.9: the rolling-z weeks as a calibration screen
        # of their own, written before run_site_detectors reads the clean weeks.
        await persist_calibration_screen(
            persist_db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            spans=screen_spans,
        )
        # ADR-005: canonical + native score dicts keyed by timestamp. The
        # per-file P99.9 calibration (response.threshold_used) is applied where
        # the LSTM hits are built, in finalize_scores — not here, or statistical
        # hits would be canonicalised a second time against the wrong p.
        _canonical_by_ts, _raw_by_ts = build_upload_score_dicts(
            response.high_anomalies,
        )
        await apply_anomaly_scores(
            db=persist_db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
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
        # apply_anomaly_scores committed above; raw readings are now visible.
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
                persist_db, tenant_id, greenhouse_id, _dw_start, _dw_end
            )
            from src.api.services.site_inventory import refresh_site_inventory

            # ADR-028 §1: the inventory span is the raw first/last timestamp of
            # this upload, not the LSTM-sequence span (which starts at row
            # seq_len - 1). Fall back to the sequence span if no raw ts was seen.
            if raw_ts_min is not None and raw_ts_max is not None:
                _inv_start = normalize_persist_timestamp(raw_ts_min)
                _inv_end = normalize_persist_timestamp(raw_ts_max)
            else:
                _inv_start, _inv_end = _dw_start, _dw_end
            from src.api.services.site_inventory_settings import SiteInventorySettings

            # ADR-062 §4 (review N6): the header is read off the event loop, and
            # only when the inventory that keeps it is enabled.
            _header_columns: list[str] = (
                await asyncio.to_thread(read_header_columns, tmp_path, csv_props)
                if SiteInventorySettings.from_env().enabled
                else []
            )
            await refresh_site_inventory(
                persist_db,
                tenant_id=tenant_id,
                greenhouse_id=greenhouse_id,
                span_start=_inv_start,
                span_end=_inv_end,
                trigger="upload",
                imputed_channels=imputed_channels,
                header_columns=_header_columns,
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
                        persist_db,
                        tenant_id=tenant_id,
                        greenhouse_id=greenhouse_id,
                        span_start=_inv_start,
                        span_end=_inv_end,
                        trigger="upload",
                        alert_episode_ids=site_alert_ids,
                    )
                except Exception:
                    logger.warning(
                        "Site detectors failed after upload for tenant=%s greenhouse=%s",
                        tenant_id,
                        greenhouse_id,
                        exc_info=True,
                    )
                from src.api.services.site_detection_alerts import linked_alert_episode_ids

                site_linked_ids = await linked_alert_episode_ids(
                    persist_db,
                    tenant_id=tenant_id,
                    greenhouse_id=greenhouse_id,
                    span_start=_inv_start,
                    span_end=_inv_end,
                )
        # ADR-031 §1: the episode rows and the inventory refresh are committed
        # here, before the optional enqueue, which works in a savepoint and
        # never rolls this session back (ADR-018 §7.3; no LLM call runs in the
        # API process).
        from src.api.services.llm.explain_enqueue import enqueue_explanations

        await persist_db.commit()
        # ADR-056 D2/D8: the upload's own episodes first, then the site alerts
        # this run inserted, then the linked site alerts in the upload span;
        # each id once.
        await enqueue_explanations(
            persist_db,
            tenant_id=tenant_id,
            greenhouse_id=greenhouse_id,
            episode_ids=list(
                dict.fromkeys([*upload_episode_ids, *site_alert_ids, *site_linked_ids])
            ),
            reason="upload",
        )
        response = response.model_copy(
            update={
                "data_persisted": True,
                "rows_uploaded": sensor_rows_persisted or raw_rows_persisted,
                "sensor_rows_uploaded": sensor_rows_persisted,
                "raw_rows_uploaded": raw_rows_persisted,
            }
        )

    return response, sequence_timestamps


def _merge_timestamp_key(timestamp: str) -> str:
    """Canonical key so LSTM and statistical hits align on the same instant."""
    normalized = normalize_timestamp_key(timestamp)
    return normalized if normalized is not None else timestamp


def _merge_by_timestamp(
    lstm_hits: list[UploadHighAnomalyDetail],
    stat_hits: list[UploadHighAnomalyDetail],
) -> list[UploadHighAnomalyDetail]:
    """Merge LSTM and statistical hits into one row per timestamp.

    When both detectors flag the same timestamp:
    - score = max(lstm_score, stat_score) for highest severity
    - detector = "lstm+statistical"
    - agreement = True
    - statistical fields (column, z_score, severity, method, value) are carried in

    Statistical-only hits and LSTM-only hits are kept as-is with agreement=False.
    Result is sorted by timestamp ascending.
    """
    lstm_by_ts: dict[str, UploadHighAnomalyDetail] = {}
    for hit in lstm_hits:
        key = _merge_timestamp_key(hit.timestamp)
        existing = lstm_by_ts.get(key)
        if existing is None or hit.score > existing.score:
            lstm_by_ts[key] = hit

    merged: list[UploadHighAnomalyDetail] = []
    stat_matched: set[str] = set()

    for stat in stat_hits:
        key = _merge_timestamp_key(stat.timestamp)
        if key in lstm_by_ts:
            lstm = lstm_by_ts[key]
            # Both sides are canonical (ADR-005), so max() compares like with
            # like and score_raw follows whichever score won — mixing a winning
            # score with the loser's native value would misreport provenance.
            winner = lstm if lstm.score >= stat.score else stat
            merged.append(
                UploadHighAnomalyDetail(
                    score=winner.score,
                    score_raw=winner.score_raw,
                    timestamp=stat.timestamp,
                    detector="lstm+statistical",
                    sequence_index=lstm.sequence_index,
                    column=stat.column,
                    z_score=stat.z_score,
                    severity=stat.severity,
                    method=stat.method,
                    value=stat.value,
                    agreement=True,
                )
            )
            stat_matched.add(key)
        else:
            merged.append(stat)

    for key, hit in lstm_by_ts.items():
        if key not in stat_matched:
            merged.append(hit)

    merged.sort(key=lambda h: h.timestamp)
    return merged


