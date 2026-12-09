"""Per-target inputs (ADR-029 §2.2).

A *channel frame* is indexed by UTC timestamp (sorted, unique) and has one float
column per channel key. ``channel_frame`` builds it from a raw harness frame
(``tests/research/injection/corpus.py``).

The inputs of a target are its predictors and covariates at the same time and at
lags of 5, 15, 30 and 60 minutes, plus the sine and cosine of the hour of day
(UTC). The target's own past is **not** an input: a model that sees it follows a
stuck or offset sensor and the residual vanishes. ``include_target_lags=True``
adds it, for the ablation of ADR-029 §2.2 only.

Lags are taken in time (``t - lag`` looked up in the index), so a gap in the data
gives a missing input, not a shifted one.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from tests.research.injection.corpus import channel_columns, timestamps

DEFAULT_LAGS_MINUTES: tuple[int, ...] = (5, 15, 30, 60)
HOURS_PER_DAY = 24.0
HOUR_SIN = "hour_sin"
HOUR_COS = "hour_cos"
LAG_SEPARATOR = "@lag"


def channel_frame(raw_frame: pd.DataFrame) -> pd.DataFrame:
    """Raw harness frame -> channel frame (UTC index, one column per channel key)."""
    mapping = channel_columns(raw_frame)
    ts = pd.DatetimeIndex(timestamps(raw_frame))
    out = pd.DataFrame(
        {key: raw_frame[col].to_numpy(dtype="float64") for key, col in mapping.items()}, index=ts
    )
    out = out[~out.index.duplicated(keep="first")].sort_index()
    out.index.name = None
    return out


def lag_name(channel: str, minutes: int) -> str:
    return f"{channel}{LAG_SEPARATOR}{int(minutes)}"


def hour_of_day(index: pd.DatetimeIndex) -> np.ndarray:
    """Fractional hour of day in UTC."""
    idx = index.tz_convert("UTC") if index.tz is not None else index
    return (idx.hour + idx.minute / 60.0 + idx.second / 3600.0).to_numpy(dtype="float64")


def lagged(series: pd.Series, minutes: int) -> np.ndarray:
    """Value of ``series`` at ``t - minutes`` for every ``t`` of its index (NaN when absent)."""
    if minutes == 0:
        return series.to_numpy(dtype="float64")
    shifted_index = series.index - pd.Timedelta(minutes=minutes)
    return series.reindex(shifted_index).to_numpy(dtype="float64")


def build_features(
    frame: pd.DataFrame,
    target: str,
    inputs: Sequence[str],
    *,
    lags_minutes: Sequence[int] = DEFAULT_LAGS_MINUTES,
    include_target_lags: bool = False,
) -> pd.DataFrame:
    """Feature matrix of ``target`` on ``frame``'s index; NaN where an input is missing."""
    if target in inputs:
        raise ValueError(f"target {target!r} listed among its own inputs")
    cols: dict[str, np.ndarray] = {}
    for ch in inputs:
        s = frame[ch]
        for m in (0, *lags_minutes):
            cols[lag_name(ch, m)] = lagged(s, m)
    if include_target_lags:
        s = frame[target]
        for m in lags_minutes:
            if m <= 0:
                raise ValueError("a target lag must be positive")
            cols[lag_name(target, m)] = lagged(s, m)
    angle = 2.0 * np.pi * hour_of_day(frame.index) / HOURS_PER_DAY
    cols[HOUR_SIN] = np.sin(angle)
    cols[HOUR_COS] = np.cos(angle)
    return pd.DataFrame(cols, index=frame.index)
