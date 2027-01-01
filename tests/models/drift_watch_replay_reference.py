"""Frozen reference of the drift-watch replay and upload path (task DP-3, ADR-118 D9).

What this is: verbatim copies of five functions of ``src/models/drift_watch.py``
as they stood at base commit ``735871da64b5a8cf588e9ed34945bfb9c4f0c062``
(``git merge-base origin/main agent/DP-3``; the file is unchanged up to
``10432541``): ``replay_series``, ``_score_hours``, ``_maybe_rolling_refit``,
``_rolling_refit`` and the body of ``DriftWatch.update`` (here a module-level
function ``update``, without the ``@staticmethod`` decorator). Each body is the
same statement for statement, docstrings included; acceptance check 2 of DP-3
compares their syntax trees with the base. (The docstring of ``update`` keeps
the method's deeper indentation on purpose: the indentation is part of the
string's value.)

Everything else they use is IMPORTED from ``src.models.drift_watch`` and
``src.config``, never copied: the numeric functions (ridge fit and prediction,
residuals, robust offset, model reconstruction) are the ones in force, so a
difference between this module and ``src`` can only come from the order of
work in the five functions above. Inside this module the five functions call
each other (``update`` -> ``_maybe_rolling_refit`` -> ``_rolling_refit``,
``_score_hours``), never their ``src`` counterparts.

``tests/models/test_drift_watch_replay_golden.py`` compares ``src`` with this
module bit for bit, in the same process. DO NOT EDIT this module to make a test
pass: a red golden test means ``src`` changed a number. The file name does not
start with ``test_``, so pytest does not collect it.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import pandas as pd

from src.config import (
    DRIFT_WATCH_BASELINE_WEEKS,
    DRIFT_WATCH_ELEVATED_Z_CEIL,
    DRIFT_WATCH_QUIET_HOURS,
    DRIFT_WATCH_REFIT_INTERVAL_WEEKS,
)
from src.models.drift_watch import (
    REPLAY_COLUMNS,
    CalibrationResult,
    DriftEpisode,
    DriftInputSpec,
    DriftInputState,
    DriftWatch,
    InputKind,
    InputStatus,
    _add_hour_features,
    _bound_ts,
    _fit_ridge,
    _HourTrace,
    _reconstruct_model,
    _recompute_residual,
    _residual_with_reference,
    _robust_offset,
)

__all__ = ["replay_series", "update"]


def _rolling_refit(
    state: DriftInputState,
    hourly_df: pd.DataFrame,
    spec: DriftInputSpec,
) -> None:
    """Refit the Ridge model and residual scale on the trailing baseline.

    Modifies *state.calibration* in place with updated model coefficients,
    intercept, fill values, mu, sigma, and fit window. The CUSUM parameters
    k and h are preserved from the initial calibration.

    The refit excludes hours where the residual z-score (on the current
    model) exceeds ``DRIFT_WATCH_ELEVATED_Z_CEIL``, preventing fault
    contamination of the baseline.
    """
    cal = CalibrationResult.from_dict(state.calibration)  # type: ignore[arg-type]
    gap_wk = cal.gap_weeks

    # Determine baseline window: trailing BASELINE_WEEKS ending gap_wk
    # before the scoring start (last_processed_ts).
    scoring_start = pd.Timestamp(state.last_processed_ts)
    bl_end = scoring_start - pd.Timedelta(weeks=gap_wk)
    bl_start = bl_end - pd.Timedelta(weeks=DRIFT_WATCH_BASELINE_WEEKS)

    baseline = hourly_df[(hourly_df.index >= bl_start) & (hourly_df.index < bl_end)].copy()
    if "hour" not in baseline.columns:
        baseline["hour"] = baseline.index.hour

    if len(baseline) < 200:
        return  # Not enough baseline data; keep current model

    # Pass 1: compute residuals with current model to identify outliers
    model_cur, feat_cur, fill_cur = _reconstruct_model(cal)
    residual_cur = _recompute_residual(baseline, spec, model_cur, feat_cur, fill_cur)
    r_vals = residual_cur.dropna()
    if len(r_vals) < 100:
        return

    mu_pre = float(r_vals.mean())
    sigma_pre = float(r_vals.std())
    if sigma_pre < 1e-9:
        return

    z_pre = (r_vals - mu_pre) / sigma_pre
    clean_mask = z_pre.abs() <= DRIFT_WATCH_ELEVATED_Z_CEIL
    clean_idx = r_vals[clean_mask].index

    # Need enough clean hours to fit a stable model
    if len(clean_idx) < 100:
        return

    clean_baseline = baseline.loc[clean_idx]

    # Pass 2: refit model on clean baseline
    if spec.kind == InputKind.PAIRED_PROBES:
        second_col = spec.channels[0]
        covariates = spec.channels[1:]
        bl_aug = clean_baseline.copy()
        bl_aug["__delta"] = bl_aug[spec.target_channel] - bl_aug[second_col]
        new_model, new_feat = _fit_ridge(bl_aug, covariates, "__delta")
    elif spec.kind == InputKind.VIRTUAL_SENSOR:
        new_model, new_feat = _fit_ridge(
            clean_baseline, spec.channels, spec.target_channel,
        )
    else:
        return  # Physics: no model to refit

    # Compute fill values from clean training data
    feat_input = [f for f in new_feat if f not in ("hour_sin", "hour_cos")]
    hcols = feat_input + ["hour"] if "hour" not in feat_input else feat_input
    X_fit = _add_hour_features(clean_baseline[hcols])
    new_fill = X_fit[new_feat].mean()

    # Compute new residuals and scale on clean baseline
    new_fill_series = pd.Series(new_fill.values, index=new_feat)
    new_residual = _recompute_residual(
        clean_baseline, spec, new_model, new_feat, new_fill_series,
    )
    r_clean = new_residual.dropna()
    if len(r_clean) < 50:
        return

    new_mu = float(r_clean.mean())
    new_sigma = float(r_clean.std())
    if new_sigma < 1e-9:
        return

    # Update calibration in state (preserve k, h from initial calibration).
    # calibration_window_end is carried over untouched from the existing
    # payload: it marks where out-of-sample data starts (ADR-013 §3) and
    # must survive every refit. Only the fit window moves.
    cal_dict = dict(state.calibration)  # type: ignore[arg-type]
    cal_dict["scale_mu"] = new_mu
    cal_dict["scale_sigma"] = new_sigma
    cal_dict["model_coefficients"] = new_model.coef_.tolist()
    cal_dict["model_intercept"] = float(new_model.intercept_)
    cal_dict["model_feature_names"] = new_feat
    cal_dict["model_fill_values"] = new_fill.tolist()
    cal_dict["fit_window_start"] = str(clean_baseline.index[0])
    cal_dict["fit_window_end"] = str(clean_baseline.index[-1])
    cal_dict["calibration_window_end"] = cal.calibration_window_end
    state.calibration = cal_dict
    state.last_refit_ts = str(scoring_start)


def _maybe_rolling_refit(
    state: DriftInputState,
    hourly_df: pd.DataFrame,
    spec: DriftInputSpec,
    cal: CalibrationResult,
) -> CalibrationResult:
    """Run :func:`_rolling_refit` if one is due; return the calibration in force.

    The schedule shared by :meth:`DriftWatch.update` and :func:`replay_series`:
    model-based inputs only, never before the first scored hour, and then
    whenever ``DRIFT_WATCH_REFIT_INTERVAL_WEEKS`` have elapsed between
    ``state.last_refit_ts`` and ``state.last_processed_ts`` (or no refit has
    succeeded yet).

    Args:
        state: Mutable state; ``calibration`` and ``last_refit_ts`` change
            when a refit runs.
        hourly_df: Frame with history for the trailing baseline window.
        spec: The input specification.
        cal: The calibration currently decoded from ``state.calibration``.

    Returns:
        *cal* unchanged if no refit was due, otherwise the calibration
        decoded from the (possibly refitted) state.
    """
    if (cal.kind == InputKind.PHYSICS.value
            or state.last_processed_ts is None):
        return cal
    needs_refit = False
    if state.last_refit_ts is None:
        needs_refit = True
    else:
        last_refit = pd.Timestamp(state.last_refit_ts)
        weeks_since = (
            pd.Timestamp(state.last_processed_ts) - last_refit
        ).total_seconds() / (7 * 24 * 3600)
        if weeks_since >= DRIFT_WATCH_REFIT_INTERVAL_WEEKS:
            needs_refit = True
    if not needs_refit:
        return cal
    _rolling_refit(state, hourly_df, spec)
    return CalibrationResult.from_dict(state.calibration)  # type: ignore[arg-type]


def _score_hours(
    state: DriftInputState,
    residual: pd.Series,
    spec: DriftInputSpec,
    cal: CalibrationResult,
    trace: Optional[List[_HourTrace]] = None,
) -> List[DriftEpisode]:
    """Run the episode CUSUM over *residual*, updating *state* in place.

    The single per-hour scoring body behind :meth:`DriftWatch.update` and
    :func:`replay_series`.

    Args:
        state: Mutable CUSUM/episode state.
        residual: Non-empty, NaN-free residuals in time order.
        spec: The input specification.
        cal: Calibration supplying ``scale_mu``, ``scale_sigma``, ``k``, ``h``.
        trace: If given, one :class:`_HourTrace` per hour is appended.

    Returns:
        Episode events emitted in this run (may be empty).
    """
    mu = cal.scale_mu
    sigma = cal.scale_sigma
    k = cal.k
    h = cal.h
    quiet_hours = DRIFT_WATCH_QUIET_HOURS

    episodes: List[DriftEpisode] = []

    for ts, val in residual.items():
        z = (val - mu) / sigma
        dev = float(val - mu)  # native units, signed (ADR-013 §5)

        # Robust-offset buffers: an open episode absorbs every scored
        # hour while it can still continue (last alarm within
        # quiet_hours); once it cannot, its buffer is released.
        for last_alarm, buf in (
            (state.pos_last_alarm_ts, state.pos_episode_devs),
            (state.neg_last_alarm_ts, state.neg_episode_devs),
        ):
            if last_alarm is None:
                buf.clear()
                continue
            since = (ts - pd.Timestamp(last_alarm)).total_seconds() / 3600
            if since <= quiet_hours:
                buf.append(dev)
            else:
                buf.clear()

        # Update accumulators
        state.s_pos = max(0.0, state.s_pos + z - k)
        state.s_neg = max(0.0, state.s_neg - z - k)
        s_pos_pre_reset = state.s_pos
        s_neg_pre_reset = state.s_neg
        alarm_dir: Optional[str] = None

        # Track last-zero timestamps. The pending buffer restarts at the
        # zero hour, which is the onset estimate a later alarm reports.
        if state.s_pos <= 0.0:
            state.last_zero_pos_ts = str(ts)
            state.pos_pending_devs = [dev]
        else:
            state.pos_pending_devs.append(dev)
        if state.s_neg <= 0.0:
            state.last_zero_neg_ts = str(ts)
            state.neg_pending_devs = [dev]
        else:
            state.neg_pending_devs.append(dev)

        # ── Positive direction episode logic ─────────────────────────
        if state.s_pos > h:
            is_new_episode = True
            if state.pos_last_alarm_ts is not None:
                hours_since = (
                    ts - pd.Timestamp(state.pos_last_alarm_ts)
                ).total_seconds() / 3600
                if hours_since <= quiet_hours:
                    is_new_episode = False

            if is_new_episode:
                state.next_episode_seq += 1
                ep_id = f"{spec.input_id}_{state.next_episode_seq}"
                state.pos_episode_id = ep_id
                state.pos_episode_start = str(ts)
                state.pos_episode_devs = list(state.pos_pending_devs)
            else:
                ep_id = state.pos_episode_id  # type: ignore[assignment]

            onset = (pd.Timestamp(state.last_zero_pos_ts)
                     if state.last_zero_pos_ts else ts)
            episodes.append(DriftEpisode(
                input_id=spec.input_id,
                target_channel=spec.target_channel,
                direction="+",
                episode_id=ep_id,
                first_detected_ts=(
                    pd.Timestamp(state.pos_episode_start)
                    if state.pos_episode_start else ts
                ),
                last_confirmed_ts=ts,
                onset_estimate=onset,
                current_offset_native=z * sigma,
                peak_statistic=state.s_pos,
                is_new=is_new_episode,
                offset_robust=_robust_offset(state.pos_episode_devs, dev),
            ))

            alarm_dir = "+"
            state.pos_last_alarm_ts = str(ts)
            state.s_pos = 0.0
            state.last_zero_pos_ts = str(ts)
            state.pos_pending_devs = [dev]

        # ── Negative direction episode logic ─────────────────────────
        if state.s_neg > h:
            is_new_episode = True
            if state.neg_last_alarm_ts is not None:
                hours_since = (
                    ts - pd.Timestamp(state.neg_last_alarm_ts)
                ).total_seconds() / 3600
                if hours_since <= quiet_hours:
                    is_new_episode = False

            if is_new_episode:
                state.next_episode_seq += 1
                ep_id = f"{spec.input_id}_{state.next_episode_seq}"
                state.neg_episode_id = ep_id
                state.neg_episode_start = str(ts)
                state.neg_episode_devs = list(state.neg_pending_devs)
            else:
                ep_id = state.neg_episode_id  # type: ignore[assignment]

            onset = (pd.Timestamp(state.last_zero_neg_ts)
                     if state.last_zero_neg_ts else ts)
            episodes.append(DriftEpisode(
                input_id=spec.input_id,
                target_channel=spec.target_channel,
                direction="-",
                episode_id=ep_id,
                first_detected_ts=(
                    pd.Timestamp(state.neg_episode_start)
                    if state.neg_episode_start else ts
                ),
                last_confirmed_ts=ts,
                onset_estimate=onset,
                current_offset_native=-z * sigma,
                peak_statistic=state.s_neg,
                is_new=is_new_episode,
                offset_robust=_robust_offset(state.neg_episode_devs, dev),
            ))

            # Both directions cannot cross in one hour while k > 0 (an
            # hour that raises s_pos lowers s_neg); "-" wins if they did.
            alarm_dir = "-"
            state.neg_last_alarm_ts = str(ts)
            state.s_neg = 0.0
            state.last_zero_neg_ts = str(ts)
            state.neg_pending_devs = [dev]

        if trace is not None:
            trace.append(_HourTrace(
                ts=ts, dev=dev, s_pos=s_pos_pre_reset,
                s_neg=s_neg_pre_reset, alarm_dir=alarm_dir,
            ))

    state.last_processed_ts = str(residual.index[-1])
    return episodes


def update(
    state: DriftInputState,
    hourly_df: pd.DataFrame,
    spec: DriftInputSpec,
) -> List[DriftEpisode]:
    """Score new hourly data and return any episode events.

        For model-based inputs (paired_probes, virtual_sensor), the method
        automatically performs a rolling refit of the Ridge model and
        residual scale when ``DRIFT_WATCH_REFIT_INTERVAL_WEEKS`` have
        elapsed since the last refit. The caller should provide enough
        historical data in *hourly_df* for the refit (at least
        ``DRIFT_WATCH_BASELINE_WEEKS`` weeks before the new data).

        Rows at or before ``state.last_processed_ts`` are used only for
        rolling refit context; they are not re-scored.

        Args:
            state: Mutable state object (updated in place).
            hourly_df: Hourly-mean data (same schema as calibrate). Should
                include enough historical context for rolling refit.
            spec: The input specification.

        Returns:
            List of ``DriftEpisode`` objects (may be empty). New episodes
            have ``is_new=True``; continuations have ``is_new=False``.
        """
    cal = CalibrationResult.from_dict(state.calibration)  # type: ignore[arg-type]
    if cal.status == InputStatus.DERIVED.value:
        return []

    hourly_df = hourly_df.copy()
    if "hour" not in hourly_df.columns:
        hourly_df["hour"] = hourly_df.index.hour

    # Identify new rows to score (rows after last_processed_ts)
    if state.last_processed_ts is not None:
        cutoff = pd.Timestamp(state.last_processed_ts)
        new_df = hourly_df[hourly_df.index > cutoff]
    else:
        new_df = hourly_df

    if len(new_df) == 0:
        return []

    # Rolling refit for model-based inputs
    cal = _maybe_rolling_refit(state, hourly_df, spec, cal)

    # Reconstruct model
    model, feat_names, fill_vals = _reconstruct_model(cal)

    # Compute residual on new rows only
    residual = _recompute_residual(new_df, spec, model, feat_names, fill_vals)
    residual = residual.dropna()
    if len(residual) == 0:
        return []

    return _score_hours(state, residual, spec, cal)


def replay_series(
    hourly_df: pd.DataFrame,
    spec: DriftInputSpec,
    calibration: CalibrationResult,
    *,
    start: Any = None,
    end: Any = None,
) -> pd.DataFrame:
    """Replay the per-hour drift statistics from a calibration, read-only.

    A cold replay for charting: it starts from
    ``DriftWatch.init_state(calibration)`` and scores every row of
    *hourly_df* in time order through the same helpers as
    :meth:`DriftWatch.update` (:func:`_maybe_rolling_refit`,
    :func:`_residual_with_reference` and :func:`_score_hours`), as if
    ``update`` were called once per hour with the frame up to that hour.
    The refit schedule therefore follows ``DRIFT_WATCH_REFIT_INTERVAL_WEEKS``
    at hourly resolution.

    The result is exactly what hour-by-hour ``update`` calls would produce.
    A stored state built by larger ``update`` batches (one per upload) can
    differ slightly, because ``update`` checks for a refit only at the start
    of each call; a first batch after calibration also never refits. Episode
    bands for a chart should therefore come from stored episodes, not from
    ``alarm_dir``.

    Pure: no I/O, no wall clock; neither *hourly_df* nor *calibration* is
    modified.

    Args:
        hourly_df: Hourly frame indexed by timestamp (same schema as
            :meth:`DriftWatch.calibrate`). Rows before *start* are scored
            too, and serve as rolling-refit history.
        spec: The input specification.
        calibration: The calibration to replay from (normally the immutable
            one stored at calibration time, not the refitted state copy).
        start: Optional inclusive lower bound on the returned ``ts``.
        end: Optional inclusive upper bound on the returned ``ts``.

    Returns:
        One row per scored hour (residual not NaN) in ``[start, end]``, with
        columns :data:`REPLAY_COLUMNS`:

        - ``target``: the monitored channel's value.
        - ``reference``: what the model subtracts from it -- *physics*: the
          Tetens HD; *paired_probes*: second probe plus ridge prediction;
          *virtual_sensor*: the ridge prediction. ``target - reference``
          equals ``residual``.
        - ``dev``: ``residual - mu`` with the ``mu`` in force that hour.
        - ``s_pos``/``s_neg``: accumulators after the update, before any
          alarm reset.
        - ``alarm_dir``: ``"+"``, ``"-"`` or ``None``.

        For a ``DERIVED`` input (which ``update`` never scores) the CUSUM
        columns are NaN/``None`` and ``dev`` uses the calibration ``mu``.
    """
    state = DriftWatch.init_state(calibration)  # to_dict() deep-copies
    cal = CalibrationResult.from_dict(state.calibration)  # type: ignore[arg-type]

    df = hourly_df.copy()
    if "hour" not in df.columns:
        df["hour"] = df.index.hour

    rows: List[Dict[str, Any]] = []
    n = len(df)
    derived = cal.status == InputStatus.DERIVED.value

    seg_offset = 0
    seg_residual: Optional[pd.Series] = None
    seg_reference: Optional[pd.Series] = None
    trace: List[_HourTrace] = []
    for i in range(n):
        if not derived:
            refitted = _maybe_rolling_refit(state, df, spec, cal)
            if refitted is not cal:
                cal = refitted
                seg_residual = None
        if seg_residual is None:
            # Residuals are row-wise, so one vectorised pass per model
            # segment equals scoring each hour separately.
            model, feat_names, fill_vals = _reconstruct_model(cal)
            seg_residual, seg_reference = _residual_with_reference(
                df.iloc[i:], spec, model, feat_names, fill_vals,
            )
            seg_offset = i
        val = seg_residual.iloc[i - seg_offset]
        if pd.isna(val):
            continue
        ts = df.index[i]
        ref = float(seg_reference.iloc[i - seg_offset])  # type: ignore[union-attr]
        if derived:
            hour = _HourTrace(ts, float(val - cal.scale_mu),
                              float("nan"), float("nan"), None)
        else:
            trace.clear()
            _score_hours(state, pd.Series([val], index=[ts]), spec, cal, trace)
            hour = trace[0]
        rows.append({
            "ts": ts,
            "target": float(df[spec.target_channel].iloc[i]),
            "reference": ref,
            "residual": float(val),
            "dev": hour.dev,
            "s_pos": hour.s_pos,
            "s_neg": hour.s_neg,
            "alarm_dir": hour.alarm_dir,
        })

    out = pd.DataFrame(rows, columns=list(REPLAY_COLUMNS))
    if len(out) and start is not None:
        out = out[out["ts"] >= _bound_ts(start, df.index)]
    if len(out) and end is not None:
        out = out[out["ts"] <= _bound_ts(end, df.index)]
    return out.reset_index(drop=True)
