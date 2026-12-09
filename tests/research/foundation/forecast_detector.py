"""ForecastResidualDetector: forecast residual of a pretrained model on the harness (ADR-029 §4).

The detector is a ``Detector`` of the injection harness
(``tests/research/injection/detector_api.py``). It is built on a *forecaster
interface*, so the unit tests run with a fake forecaster and the pretrained
package is never imported here:

    forecast(context, horizon, covariates) -> values

* ``context``: 1-D float array, the target's last ``context_length`` samples
  before the origin (regular grid, interior gaps interpolated).
* ``horizon``: number of samples to forecast.
* ``covariates``: ``None`` or a mapping channel -> 1-D array. With covariate
  support ``"past"`` each array covers the context only; with
  ``"past_and_future"`` it covers the context and the horizon (the other
  channels are measured at the same time as the target, so over the horizon they
  are known). ``"none"``: the forecaster is univariate and gets ``None``; it then
  tests the channel against its own past, not a relation.

Targets and covariates come from RR-3's channel table and plan
(``tests/research/relation/channels.py``): every target of the plan is
forecast; its plan inputs (predictors and covariates) are the forecaster's
covariates when the forecaster takes them.

Rolling origin (ADR-029 §4): origins lie on a fixed time grid, every
``horizon_hours`` from the Unix epoch (UTC), so they depend on nothing but the
clock. They never use an event's onset: no argument of this class takes an
event. Each origin forecasts the next ``horizon_hours``; the context ends at the
sample before the origin. A fault that the forecaster follows once it is in the
context is therefore visible for at most one horizon.

Residuals go through RR-3's rule (``tests/research/relation/rule.py``): the
per-hour robust scale and ``calibrate_k`` on the clean calibration weeks, under
the same budget, and the same persistent-residual window. Nothing is fitted on
data: the model is used zero-shot, so the calibration residuals need no folds.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from typing import Protocol, runtime_checkable

import numpy as np
import pandas as pd

from tests.research.injection.metrics import Alert
from tests.research.injection.weeks import WEEK, week_start
from tests.research.relation import rule
from tests.research.relation.channels import ChannelTable, ModelPlan, build_plan
from tests.research.relation.models import as_channel_frame

COVARIATE_SUPPORT: tuple[str, ...] = ("none", "past", "past_and_future")
HORIZON_HOURS_CHOICES: tuple[int, ...] = (6, 24)
ORIGIN_EPOCH = pd.Timestamp("1970-01-01T00:00:00Z")
MIN_CONTEXT_SHARE = 0.5  # an origin needs at least this share of finite context samples
MINUTES_PER_HOUR = 60


@runtime_checkable
class Forecaster(Protocol):
    """A point forecaster. ``covariate_support`` is one of ``COVARIATE_SUPPORT``."""

    name: str
    covariate_support: str

    def forecast(
        self, context: np.ndarray, horizon: int, covariates: Mapping[str, np.ndarray] | None
    ) -> np.ndarray:
        ...


def origins(index: pd.DatetimeIndex, horizon_hours: float) -> pd.DatetimeIndex:
    """Forecast origins covering ``index``: every ``horizon_hours`` from the Unix epoch (UTC).

    A function of the time span only: the same index always gives the same
    origins, whatever the values in the frame.
    """
    if len(index) == 0:
        return pd.DatetimeIndex([], tz="UTC")
    step = pd.Timedelta(hours=horizon_hours)
    idx = index.tz_convert("UTC") if index.tz is not None else index.tz_localize("UTC")
    first = ORIGIN_EPOCH + ((idx.min() - ORIGIN_EPOCH) // step) * step
    return pd.date_range(first, idx.max(), freq=step)


def _fill(values: np.ndarray) -> np.ndarray | None:
    """Interpolate gaps of a 1-D window; ``None`` if too few finite samples."""
    ok = np.isfinite(values)
    if ok.sum() < max(1, int(np.ceil(MIN_CONTEXT_SHARE * len(values)))):
        return None
    if ok.all():
        return values.astype("float64")
    pos = np.arange(len(values))
    return np.interp(pos, pos[ok], values[ok]).astype("float64")


class ForecastResidualDetector:
    def __init__(
        self,
        forecaster: Forecaster,
        table: ChannelTable,
        *,
        horizon_hours: float,
        context_length: int,
        window_minutes: float = rule.DEFAULT_WINDOW_MINUTES,
        share: float = rule.DEFAULT_WINDOW_SHARE,
        k: float | None = None,
        score_weeks: Sequence[int] | None = None,
        name: str | None = None,
    ) -> None:
        if forecaster.covariate_support not in COVARIATE_SUPPORT:
            raise ValueError(
                f"covariate_support {forecaster.covariate_support!r}; known: {COVARIATE_SUPPORT}"
            )
        if horizon_hours <= 0 or context_length < 1:
            raise ValueError("horizon_hours must be > 0 and context_length >= 1")
        self.forecaster = forecaster
        self.table = table
        self.horizon_hours = float(horizon_hours)
        self.context_length = int(context_length)
        self.window_minutes = float(window_minutes)
        self.share = float(share)
        self.k = k
        self.score_weeks = None if score_weeks is None else tuple(int(w) for w in score_weeks)
        self.name = name or f"forecast_residual_{forecaster.name}_h{int(self.horizon_hours)}"
        self.plan: ModelPlan | None = None
        self.scale_: rule.HourScale | None = None
        self.k_: float | None = None
        self.forecast_calls = 0
        self.forecast_seconds = 0.0

    @property
    def uses_covariates(self) -> bool:
        return self.forecaster.covariate_support != "none"

    # -- forecasting ------------------------------------------------------

    def _plan_for(self, frame: pd.DataFrame) -> ModelPlan:
        plan = build_plan(self.table, list(frame.columns))
        if not plan.has_model:
            raise ValueError(f"the channel table gives no target: {plan.reason}")
        return plan

    def _covariates(self, grid: pd.DataFrame, inputs: Sequence[str], lo: int, pos: int, hi: int):
        if not self.uses_covariates:
            return None
        end = hi if self.forecaster.covariate_support == "past_and_future" else pos
        out: dict[str, np.ndarray] = {}
        for ch in inputs:
            filled = _fill(grid[ch].to_numpy(dtype="float64")[lo:end])
            if filled is not None:
                out[ch] = filled
        return out

    def predict(self, frame: pd.DataFrame, weeks: Sequence[int] | None = None) -> pd.DataFrame:
        """Rolling-origin forecasts per target on ``frame``'s index (NaN where none is made).

        ``weeks`` limits the origins to those whose horizon overlaps the given
        harness weeks; the context may still reach back before them.
        """
        frame = as_channel_frame(frame)
        plan = self.plan or self._plan_for(frame)
        period = rule.sample_minutes(frame.index)
        step = pd.Timedelta(minutes=period)
        horizon = pd.Timedelta(hours=self.horizon_hours)
        steps = int(round(self.horizon_hours * MINUTES_PER_HOUR / period))
        start = ORIGIN_EPOCH + ((frame.index.min() - ORIGIN_EPOCH) // step) * step
        grid_index = pd.date_range(start, frame.index.max(), freq=step)
        grid = frame.reindex(grid_index)
        spans = None
        if weeks is not None:
            spans = [(week_start(w), week_start(w) + WEEK) for w in weeks]

        pred = {tp.target: np.full(len(grid_index), np.nan) for tp in plan.targets}
        for origin in origins(frame.index, self.horizon_hours):
            if spans is not None and not any(origin < b and origin + horizon > a for a, b in spans):
                continue
            pos = int(grid_index.searchsorted(origin))
            if pos == 0 or pos >= len(grid_index):
                continue
            lo = max(0, pos - self.context_length)
            hi = min(len(grid_index), pos + steps)
            for tp in plan.targets:
                context = _fill(grid[tp.target].to_numpy(dtype="float64")[lo:pos])
                if context is None:
                    continue
                cov = self._covariates(grid, tp.inputs, lo, pos, pos + steps)
                if cov is not None and self.forecaster.covariate_support == "past_and_future":
                    cov = {ch: a for ch, a in cov.items() if len(a) == pos + steps - lo}
                t0 = time.perf_counter()
                values = np.asarray(self.forecaster.forecast(context, steps, cov), dtype="float64")
                self.forecast_seconds += time.perf_counter() - t0
                self.forecast_calls += 1
                if values.shape != (steps,):
                    raise ValueError(f"forecaster returned shape {values.shape}, expected ({steps},)")
                pred[tp.target][pos:hi] = values[: hi - pos]
        out = pd.DataFrame(pred, index=grid_index)
        return out.reindex(frame.index)

    def residuals(self, frame: pd.DataFrame, weeks: Sequence[int] | None = None) -> pd.DataFrame:
        """``observed - forecast`` per target on ``frame``'s index."""
        frame = as_channel_frame(frame)
        pred = self.predict(frame, weeks)
        return frame[list(pred.columns)] - pred

    # -- calibration (RR-3 rule) ------------------------------------------

    def fit(self, clean_frame: pd.DataFrame, calibration_weeks: Sequence[int]) -> ForecastResidualDetector:
        """Scale and ``k`` from the clean residuals of ``calibration_weeks`` (rule.calibrate_k)."""
        frame = as_channel_frame(clean_frame)
        self.plan = self._plan_for(frame)
        res = self.residuals(frame, calibration_weeks)
        by_week = []
        for w in calibration_weeks:
            a = week_start(w)
            part = res.loc[(res.index >= a) & (res.index < a + WEEK)]
            if len(part) >= 2 and np.isfinite(part.to_numpy()).any():
                by_week.append(part)
        if len(by_week) < 2:
            raise ValueError("fewer than two calibration weeks with clean residuals")
        self.scale_ = rule.fit_scale(by_week)
        self.k_ = self.k if self.k is not None else rule.calibrate_k(by_week, self.window_minutes, self.share)
        if self.k_ is None:
            raise ValueError("no k of the grid meets the budget on the calibration weeks")
        return self

    # -- Detector ---------------------------------------------------------

    def score(self, raw_frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        """``(z, alert mask)`` per target."""
        if self.scale_ is None or self.k_ is None:
            raise RuntimeError("score before fit")
        res = self.residuals(raw_frame, self.score_weeks)
        z = self.scale_.z(res)
        return z, rule.alert_mask(z, self.k_, self.window_minutes, self.share)

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        _, mask = self.score(raw_frame)
        return sorted(rule.mask_alerts(mask, self.name), key=lambda a: (a.timestamp, a.channel))

    def settings(self) -> dict:
        """The detector's settings for a report (no reading value)."""
        return {
            "forecaster": self.forecaster.name,
            "covariate_support": self.forecaster.covariate_support,
            "covariates_used": self.uses_covariates,
            "horizon_hours": self.horizon_hours,
            "context_length": self.context_length,
            "window_minutes": self.window_minutes,
            "share": self.share,
            "k": self.k_,
            "targets": list(self.plan.target_keys) if self.plan else [],
            "forecast_calls": self.forecast_calls,
            "seconds_per_forecast": (self.forecast_seconds / self.forecast_calls) if self.forecast_calls else None,
        }
