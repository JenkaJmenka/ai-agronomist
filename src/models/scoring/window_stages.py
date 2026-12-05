"""ADR-014 step B7 (ml half): the five window rules as vectorised upload stages.

Live and the inference API run noise, BOCPD change point, diurnal, band and
setpoint rules once per 20-row window (``votes``, ``window_rules``). Upload
never ran them (§1 rows 6, 7, 8, 12, 13). This module scores them on EVERY
row of a file portion with numpy over all stride-1 windows at once, never
by calling the per-window pipeline or the per-window vote in a loop.

Each stage is behind its own profile flag (``legacy_<rule>_rule_enabled``,
``src/config.py`` B7 block). ``BATCH_PROFILE`` has all five off, so upload
output does not change until a flag is switched on after its measurement.

Upload semantics, per rule (row 9's look-ahead is a spike-confirmation
allowance only; none of these rules uses look-ahead):

* **Noise** (row 8): at row ``t`` the vote equals ``votes.noise_vote`` on the
  window ``t - seq_len + 1 .. t``. Baseline: ``votes.noise_detector_for``,
  so the fixed ``NOISE_BASELINE_VARIANCE`` unless the profile is
  ``RING_CALIBRATED`` and the context's history has clean windows. Causal.
* **Change point** (row 13): equals ``votes.change_point_vote`` on the window
  ending at ``t`` (BOCPD flag anywhere in it on ``BOCPD_MIN_SENSORS``+
  non-light sensors). Causal. A shift therefore votes on every row whose
  window still holds the confirmed reset, up to ``seq_len`` rows.
* **Diurnal** (row 12): row ``t``'s value against an hourly profile for
  ``t``'s UTC date. The profile is built from the file's OWN previous
  complete days (``DIURNAL_PROFILE_HISTORY_DAYS`` back, at least
  ``DIURNAL_VOTE_MIN_DAYS`` distinct days and ``DIURNAL_PROFILE_MIN_ROWS``
  rows), carried across portions in ``DiurnalState``. The live/API vote
  reads a database profile instead; this stage reads no history. Causal at
  day granularity: a day never sees its own rows.
* **Band** (row 7): equals ``window_rules.band_findings`` on the window ending
  at ``t`` (mean of the last ``BAND_BREACH_DEBOUNCE_K`` rows vs the effective
  operational config's day/night band, by the row's UTC hour). Findings
  only: promotion to an anomaly is ``precedence.band_promotion``.
* **Setpoint** (row 6): equals ``window_rules.setpoint_votes`` on the window
  ending at ``t`` with ``climate`` = row ``t``'s raw record (heating and
  ventilation setpoint, plant, outdoor, solar, measured HD columns by their
  aliases). Under-heating reads the heating setpoint, over-heating the
  ventilation setpoint only. Upload passes the
  climate extras, which is what row 6 marks accidental to have lost.

A row votes only when its full window exists (the file's first
``seq_len - 1`` rows never vote, as for the LSTM) and it has a timestamp.

Carries: noise, change point, band and setpoint read only the previous
``seq_len - 1`` clamped sensor rows, which ``SpikeTailState`` already carries
(on the async path it is built from the message's ``overlap_rows``). Diurnal
carries ``DiurnalState``. So sync == async == any chunk size, given those
carries. Pure: no I/O, no clock, the input state is never mutated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import filtfilt

from src.config import (
    BAND_BREACH_DEBOUNCE_K,
    BOCPD_MIN_SENSORS,
    DEHUMID_HD_CRIT_G_M3,
    DIURNAL_PROFILE_HISTORY_DAYS,
    DIURNAL_PROFILE_MIN_ROWS,
    DIURNAL_STD_FLOOR,
    DIURNAL_VOTE_MIN_DAYS,
    DIURNAL_Z_THRESHOLD,
    FLATLINE_IDENTICAL_STEPS,
    FLATLINE_VARIANCE_EPS,
    FLATLINE_VARIANCE_WINDOW,
    NOISE_ALPHA,
    NOISE_DAYLIGHT_BASELINE_FACTOR,
    NOISE_DAYLIGHT_LIGHT_WM2,
    OOB_LIMITS,
    OUTDOOR_TEMP_COLUMN_ALIASES,
    OVERHEAT_OUTDOOR_TEMP_C,
    OVERHEAT_SOLAR_WM2,
    PLANT_TEMP_COLUMN_ALIASES,
    RH_CRIT_PERCENT,
    SENSOR_NAMES,
    SENSOR_NOISE_TARGETS,
    SETPOINT_COLUMN_ALIASES,
    SETPOINT_TEMP_DELTA_C,
    SOLAR_COLUMN_ALIASES,
    THERMAL_DIVERGENCE_CRIT_C,
    UPLOAD_DIURNAL_MIN_SAMPLES_PER_HOUR,
    UPLOAD_DIURNAL_STD_EPS,
    UPLOAD_WINDOW_RULE_BLOCK_ROWS,
    VENTILATION_SETPOINT_COLUMN_ALIASES,
)
from src.models import bocpd_detector as _bocpd
from src.models.band_breach_detector import (
    BAND_TYPE_TO_VOTE,
    CO2_BAND_HIGH,
    CO2_BAND_LOW,
    HUMIDITY_BAND_HIGH,
    HUMIDITY_BAND_LOW,
    TEMP_BAND_HIGH,
    TEMP_BAND_LOW,
    VPD_BAND_HIGH,
    VPD_BAND_LOW,
    _compute_vpd,
    _pick_band,
)
from src.models.noise_detector import _HIGHPASS_ORDER, _MIN_HIGHPASS_SAMPLES, _butter_highpass
from src.models.noise_detector import _D2_WHITE_NOISE_GAIN, _MIN_D2_SAMPLES
from src.models.psychrometric_validator import calculate_humidity_deficit
from src.models.scoring.context import ScoringContext
from src.models.scoring.profile import ScoringProfile
from src.models.scoring.votes import (
    CHANGE_POINT_VOTE,
    DIURNAL_VOTE,
    LIGHT_SENSOR,
    NOISE_VOTE,
    noise_detector_for,
    season_for_timestamp,
    window_state,
)
from src.models.scoring.window_rules import SETPOINT_TYPE_TO_VOTE
from src.models.setpoint_scada_detector import (
    DEHUMIDIFICATION_FAILURE,
    HUMIDITY_SATURATION_RISK,
    OVER_HEATING,
    SENSOR_FLATLINE,
    THERMAL_DIVERGENCE,
    UNDER_HEATING,
)

# Stage names, in the order hits of one row are reported.
NOISE_RULE: str = "noise"
CHANGE_POINT_RULE: str = "change_point"
DIURNAL_RULE: str = "diurnal"
BAND_RULE: str = "band"
SETPOINT_RULE: str = "setpoint"
RULE_ORDER: Tuple[str, ...] = (NOISE_RULE, CHANGE_POINT_RULE, DIURNAL_RULE, BAND_RULE, SETPOINT_RULE)
_RANK: Mapping[str, int] = MappingProxyType({name: i for i, name in enumerate(RULE_ORDER)})

TIMESTAMP_COLUMN: str = "timestamp"
_HOURS_PER_DAY: int = 24
# band_breach_detector._is_day defaults.
_DAY_START_DEFAULT: int = 6
_DAY_END_DEFAULT: int = 22
_PLANT_SENSOR: str = "plant_temp"


# --- Hits ---------------------------------------------------------------------


@dataclass(frozen=True)
class WindowRuleHit:
    """One window-rule vote (or band finding) on one row.

    Attributes:
        rule: Stage name (``RULE_ORDER``).
        vote_key: The pipeline's ``rule_votes`` key (band: ``BAND_TYPE_TO_VOTE``).
        timestamp: Row label, spelled like the other upload hits
            (``stream_stages.timestamp_label``).
        sensors: Affected sensors, in the window vote's order.
    """

    rule: str
    vote_key: str
    timestamp: str
    sensors: Tuple[str, ...]


_Ranked = Tuple[int, int, WindowRuleHit]  # (row position, rule rank, hit)


def _rule_enabled(profile: ScoringProfile, rule: str) -> bool:
    """The stage's own B7 flag."""
    return bool(getattr(profile, f"legacy_{rule}_rule_enabled"))


def any_window_rule_enabled(profile: ScoringProfile) -> bool:
    """Whether at least one B7 upload window-rule stage is on."""
    return any(_rule_enabled(profile, rule) for rule in RULE_ORDER)


# --- Stride-1 windows over tail + portion --------------------------------------


@dataclass(frozen=True)
class RowWindows:
    """The windows that end at each new row of one portion.

    Attributes:
        labels: Label of every new row.
        utc: UTC timestamp of every new row (``NaT`` when unparseable).
        rows: Positions (in the portion) of the rows that vote: a full
            window exists and the timestamp parsed.
        windows: Sensor -> ``(len(rows), seq_len)`` clamped physical windows.
        values: Sensor -> every new row's clamped value (diurnal history).
        seq_len: Window length.
    """

    labels: Tuple[str, ...]
    utc: pd.DatetimeIndex
    rows: np.ndarray
    windows: Mapping[str, np.ndarray]
    values: Mapping[str, np.ndarray]
    seq_len: int

    @property
    def empty(self) -> bool:
        """No row of this portion votes."""
        return self.rows.size == 0


def _label(value: Any) -> str:
    # Same spelling as stream_stages.timestamp_label (imported lazily there
    # would be circular: stream_stages imports this module).
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "unknown"
    if hasattr(value, "isoformat"):
        return str(value.isoformat())
    return str(value)


def build_row_windows(
    frame: Optional[pd.DataFrame],
    tail_labels: Sequence[str],
    tail_values: Mapping[str, Sequence[float]],
    tail_rows: int,
) -> RowWindows:
    """Stride-1 windows ending at each new row, the carried tail in front.

    Args:
        frame: The portion's clamped scoring frame (``oob_clamp_stage``).
        tail_labels: The carried tail's labels (``SpikeTailState.labels``).
        tail_values: Sensor -> carried tail readings (``SpikeTailState.values``).
        tail_rows: Tail capacity, ``seq_len - 1``.

    Returns:
        The windows. A frame with no rows or no ``timestamp`` column has
        none (as the look-ahead spike stage gives no hits there).
    """
    seq_len = int(tail_rows) + 1
    if frame is None or frame.empty or TIMESTAMP_COLUMN not in frame.columns:
        n = 0 if frame is None else len(frame)
        return RowWindows(
            labels=tuple("unknown" for _ in range(n)), utc=pd.DatetimeIndex([], tz="UTC"),
            rows=np.zeros(0, dtype=int), windows=MappingProxyType({}),
            values=MappingProxyType({}), seq_len=seq_len,
        )
    stamps = frame[TIMESTAMP_COLUMN].tolist()
    labels = tuple(_label(t) for t in stamps)
    utc = pd.DatetimeIndex(pd.to_datetime(pd.Series(stamps, dtype=object), utc=True, errors="coerce"))
    n_tail = len(tail_labels)
    n_new = len(frame)
    total = n_tail + n_new
    ends = n_tail + np.arange(n_new)
    rows = np.flatnonzero((ends >= seq_len - 1) & ~np.asarray(utc.isna()))
    windows: Dict[str, np.ndarray] = {}
    values: Dict[str, np.ndarray] = {}
    for sensor in SENSOR_NAMES:
        old = np.asarray(tail_values.get(sensor, (math.nan,) * n_tail), dtype=float)
        new = frame[sensor].to_numpy(dtype=float) if sensor in frame.columns \
            else np.full(n_new, math.nan)
        lo, hi = OOB_LIMITS.get(sensor, (-math.inf, math.inf))
        full = np.concatenate([np.clip(old, lo, hi), new])
        values[sensor] = new
        if total >= seq_len and rows.size:
            view = sliding_window_view(full, seq_len)
            windows[sensor] = np.ascontiguousarray(view[n_tail + rows - seq_len + 1])
        else:
            windows[sensor] = np.zeros((0, seq_len))
    return RowWindows(
        labels=labels, utc=utc, rows=rows, windows=MappingProxyType(windows),
        values=MappingProxyType(values), seq_len=seq_len,
    )


def _hits_per_row(
    rw: RowWindows, rule: str, key: str, fired: Mapping[str, np.ndarray],
    order: Sequence[str],
) -> List[_Ranked]:
    """One hit per voting row with any fired sensor, sensors in ``order``."""
    out: List[_Ranked] = []
    if not fired:
        return out
    stack = np.column_stack([fired[s] for s in order if s in fired])
    names = [s for s in order if s in fired]
    for i in np.flatnonzero(stack.any(axis=1)):
        pos = int(rw.rows[i])
        sensors = tuple(n for n, f in zip(names, stack[i]) if f)
        out.append((pos, _RANK[rule], WindowRuleHit(rule, key, rw.labels[pos], sensors)))
    return out


def _sensors(rw: RowWindows) -> List[str]:
    return [s for s in SENSOR_NAMES if s in rw.windows]


# --- Noise, §1 row 8 ------------------------------------------------------------


def _daylight_ratio_scale(rw: RowWindows, profile: ScoringProfile) -> np.ndarray | float:
    """Per-window multiplier of the noise ratio threshold.

    ``1.0`` (today's behaviour) unless ``legacy_noise_daylight_fixed_baseline``
    is False. Then a window whose mean light is above
    ``NOISE_DAYLIGHT_LIGHT_WM2`` gets ``NOISE_DAYLIGHT_BASELINE_FACTOR``: open
    vents mix outside air in and raise the second-difference variance of
    temperature and humidity with no sensor fault. A window with no light
    channel or a non-finite mean keeps ``1.0``.

    Args:
        rw: The portion's row windows.
        profile: The scoring profile.

    Returns:
        ``1.0``, or an array with one multiplier per voting row.
    """
    if profile.legacy_noise_daylight_fixed_baseline:
        return 1.0
    light = rw.windows.get(LIGHT_SENSOR)
    if light is None:
        return 1.0
    with np.errstate(invalid="ignore"):
        mean_light = np.mean(light, axis=1)
    return np.where(mean_light > NOISE_DAYLIGHT_LIGHT_WM2, NOISE_DAYLIGHT_BASELINE_FACTOR, 1.0)


def noise_stage(rw: RowWindows, context: ScoringContext, profile: ScoringProfile) -> List[_Ranked]:
    """``votes.noise_vote`` on every window, light excluded.

    The high-pass filter runs over all windows at once (``filtfilt`` along
    the window axis is the same per-row filter the vote applies). With
    ``legacy_noise_daylight_fixed_baseline`` False, the variance-ratio
    threshold is scaled per window by ``_daylight_ratio_scale``.
    """
    if not profile.legacy_noise_rule_enabled or rw.empty or rw.seq_len < _MIN_HIGHPASS_SAMPLES:
        return []
    st = window_state(context)
    detector = noise_detector_for(st, profile)
    seasons = None
    fired: Dict[str, np.ndarray] = {}
    ratio_scale = _daylight_ratio_scale(rw, profile)
    for sensor in _sensors(rw):
        if sensor == LIGHT_SENSOR:
            continue
        win = rw.windows[sensor]
        with np.errstate(invalid="ignore", over="ignore"):
            if detector._use_highpass:
                b, a = _butter_highpass(float(detector._hp_cutoff), _HIGHPASS_ORDER)
                signal = filtfilt(b, a, win, axis=1)
            else:
                signal = win
            bv = detector._baseline_var.get(sensor)
            if bv is not None and bv > 0:
                if signal.shape[1] < _MIN_D2_SAMPLES:
                    continue
                stat = np.var(np.diff(signal, n=2, axis=1), axis=1) / _D2_WHITE_NOISE_GAIN
                fired[sensor] = stat / bv > detector._ratio_for(sensor) * ratio_scale
                continue
            base_target = SENSOR_NOISE_TARGETS.get(sensor)
            if base_target is None:
                continue
            if seasons is None:
                season_map = st.operational_config.get("season_map") or {}
                seasons = [season_for_timestamp(rw.utc[p].to_pydatetime(), season_map)
                           for p in rw.rows]
            target = np.array([base_target * st.scaler.factor(s, sensor) for s in seasons])
            fired[sensor] = np.std(signal, axis=1) > target * NOISE_ALPHA
    return _hits_per_row(rw, NOISE_RULE, NOISE_VOTE, fired, SENSOR_NAMES)


# --- Change point (BOCPD), §1 row 13 ---------------------------------------------


def _bocpd_map_runs(x: np.ndarray, hazard: float) -> Tuple[np.ndarray, np.ndarray]:
    """MAP run lengths of ``BOCPDDetector._map_run_lengths`` for many series.

    Same operations as the scalar recursion, element by element, over a
    ``(rows, n)`` block. Returns ``(map_runs, restarted)``: rows whose
    recursion underflowed (the scalar code restarts there) are flagged so
    the caller scores them with the scalar detector instead.
    """
    m, n = x.shape
    median = np.median(x, axis=1, keepdims=True)
    mad = np.median(np.abs(x - median), axis=1, keepdims=True)
    z = (x - median) / np.maximum(mad, _bocpd._MAD_FLOOR)
    mu0, kappa0, alpha0, beta0 = 0.0, 1.0, 1.0, 1.0
    run_probs = np.ones((m, 1))
    mu = np.full((m, 1), mu0)
    kappa = np.array([kappa0])
    alpha = np.array([alpha0])
    beta = np.full((m, 1), beta0)
    map_runs = np.zeros((m, n), dtype=int)
    restarted = np.zeros(m, dtype=bool)
    with np.errstate(all="ignore"):
        for t in range(n):
            df = 2.0 * alpha
            scale = np.sqrt(beta * (kappa + 1.0) / (alpha * kappa))
            pred = _bocpd._student_t_pdf(z[:, t:t + 1], df=df, loc=mu, scale=scale)
            growth = run_probs * pred * (1.0 - hazard)
            change = np.sum(run_probs * pred * hazard, axis=1, keepdims=True)
            run_probs = np.concatenate((change, growth), axis=1)
            total = np.sum(run_probs, axis=1, keepdims=True)
            restarted |= ~((total[:, 0] > 0) & np.isfinite(total[:, 0]))
            run_probs = run_probs / total
            kappa_new = kappa + 1.0
            mu_new = (kappa * mu + z[:, t:t + 1]) / kappa_new
            alpha_new = alpha + 0.5
            beta_new = beta + 0.5 * kappa * (z[:, t:t + 1] - mu) ** 2 / kappa_new
            mu = np.concatenate((np.full((m, 1), mu0), mu_new), axis=1)
            kappa = np.concatenate(([kappa0], kappa_new))
            alpha = np.concatenate(([alpha0], alpha_new))
            beta = np.concatenate((np.full((m, 1), beta0), beta_new), axis=1)
            map_runs[:, t] = np.argmax(run_probs, axis=1)
    return map_runs, restarted


def bocpd_any_in_windows(windows: np.ndarray, detector: Optional[_bocpd.BOCPDDetector] = None) -> np.ndarray:
    """``BOCPDDetector.any_in_window`` for every row of ``windows``.

    Args:
        windows: ``(rows, n)`` series.
        detector: The detector whose constants apply (default config).

    Returns:
        Boolean per row.
    """
    det = detector or _bocpd.BOCPDDetector()
    m, n = windows.shape
    out = np.zeros(m, dtype=bool)
    if m == 0 or n < det._min_run + 1:
        return out
    finite = np.isfinite(windows).all(axis=1)
    reset, confirm = _bocpd._RESET_RUN_LENGTH, _bocpd._CONFIRM_STEPS
    block = max(1, int(UPLOAD_WINDOW_RULE_BLOCK_ROWS))
    idx_all = np.flatnonzero(finite)
    for start in range(0, idx_all.size, block):
        idx = idx_all[start:start + block]
        runs, restarted = _bocpd_map_runs(np.ascontiguousarray(windows[idx]), det._hazard)
        flags = np.zeros_like(runs, dtype=bool)
        flags[:, 1:] = (runs[:, :-1] >= det._min_run) & (runs[:, 1:] <= reset)
        for offset in range(1, confirm + 1):
            # A later step beyond the series end accepts (end-of-window shift).
            ok = np.ones_like(flags)
            ok[:, : n - offset] = runs[:, offset:] <= reset + offset
            flags &= ok
        hit = flags.any(axis=1)
        for j in np.flatnonzero(restarted):
            hit[j] = det.any_in_window(windows[idx[j]])
        out[idx] = hit
    return out


def change_point_stage(rw: RowWindows, context: ScoringContext, profile: ScoringProfile) -> List[_Ranked]:
    """``votes.change_point_vote`` on every window (light excluded)."""
    del context
    if not profile.legacy_change_point_rule_enabled or rw.empty:
        return []
    detector = _bocpd.BOCPDDetector()
    fired = {s: bocpd_any_in_windows(rw.windows[s], detector)
             for s in _sensors(rw) if s != LIGHT_SENSOR}
    if not fired:
        return []
    count = np.sum(np.column_stack(list(fired.values())), axis=1)
    keep = count >= BOCPD_MIN_SENSORS
    gated = {s: f & keep for s, f in fired.items()}
    return _hits_per_row(rw, CHANGE_POINT_RULE, CHANGE_POINT_VOTE, gated, SENSOR_NAMES)


# --- Diurnal, §1 row 12 -----------------------------------------------------------

# Per day: (iso date, row count, {sensor: ((n, sum, sumsq) per hour) * 24}).
_DayAgg = Tuple[str, int, Mapping[str, Tuple[Tuple[int, float, float], ...]]]


def _diurnal_sensors() -> Tuple[str, ...]:
    return tuple(s for s in SENSOR_NAMES if s != LIGHT_SENSOR)


@dataclass(frozen=True)
class DiurnalState:
    """Diurnal profile carry: completed-day hourly sums plus the open day.

    Attributes:
        days: Completed days still inside the trailing window, oldest first.
        open_date: ISO date of the day being filled, or ``None``.
        open_hours: The open day's row hours (UTC).
        open_values: Sensor -> the open day's readings, one per row
            (NaN kept so the hour index stays aligned).

    A day's sums are computed once, from all its rows, when the first row
    of a later day arrives, so how the day was split into portions cannot
    change them.
    """

    days: Tuple[_DayAgg, ...] = ()
    open_date: Optional[str] = None
    open_hours: Tuple[int, ...] = ()
    open_values: Mapping[str, Tuple[float, ...]] = field(default_factory=lambda: MappingProxyType({}))

    def to_dict(self) -> Dict[str, Any]:
        """Plain JSON-safe values (NaN allowed in ``open_values``)."""
        return {
            "days": [[d, n, {s: [list(h) for h in hours] for s, hours in agg.items()}]
                     for d, n, agg in self.days],
            "open_date": self.open_date,
            "open_hours": list(self.open_hours),
            "open_values": {s: list(v) for s, v in self.open_values.items()},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "DiurnalState":
        """Inverse of ``to_dict``."""
        days: List[_DayAgg] = []
        for d, n, agg in data.get("days", ()):
            days.append((str(d), int(n), MappingProxyType({
                str(s): tuple((int(h[0]), float(h[1]), float(h[2])) for h in hours)
                for s, hours in agg.items()
            })))
        return cls(
            days=tuple(days),
            open_date=data.get("open_date"),
            open_hours=tuple(int(h) for h in data.get("open_hours", ())),
            open_values=MappingProxyType({str(s): tuple(float(x) for x in v)
                                          for s, v in data.get("open_values", {}).items()}),
        )


def _aggregate_day(day: str, hours: np.ndarray, values: Mapping[str, np.ndarray]) -> _DayAgg:
    """Hourly (n, sum, sumsq) of one complete day, per sensor."""
    agg: Dict[str, Tuple[Tuple[int, float, float], ...]] = {}
    for sensor, vals in values.items():
        per_hour: List[Tuple[int, float, float]] = []
        for hour in range(_HOURS_PER_DAY):
            v = vals[(hours == hour) & np.isfinite(vals)]
            per_hour.append((int(v.size), float(np.sum(v)), float(np.sum(v * v))))
        agg[sensor] = tuple(per_hour)
    return day, int(hours.size), MappingProxyType(agg)


def diurnal_profile_from_days(
    days: Sequence[_DayAgg], anchor: date,
) -> Dict[str, Tuple[np.ndarray, np.ndarray]]:
    """Hourly (mean, std) arrays for ``anchor`` from the completed days before it.

    Uses days in ``[anchor - DIURNAL_PROFILE_HISTORY_DAYS, anchor)``. Empty
    when fewer than ``DIURNAL_VOTE_MIN_DAYS`` days or
    ``DIURNAL_PROFILE_MIN_ROWS`` rows are there (the pipeline's maturity gate
    and the builder's row gate). An hour with fewer than
    ``UPLOAD_DIURNAL_MIN_SAMPLES_PER_HOUR`` samples is NaN (no vote); std is
    population std floored at ``UPLOAD_DIURNAL_STD_EPS``, as the builder does.
    """
    lo = (anchor - timedelta(days=DIURNAL_PROFILE_HISTORY_DAYS)).isoformat()
    hi = anchor.isoformat()
    window = [d for d in days if lo <= d[0] < hi]
    if len(window) < DIURNAL_VOTE_MIN_DAYS or sum(d[1] for d in window) < DIURNAL_PROFILE_MIN_ROWS:
        return {}
    profiles: Dict[str, Tuple[np.ndarray, np.ndarray]] = {}
    for sensor in _diurnal_sensors():
        n = np.zeros(_HOURS_PER_DAY)
        s1 = np.zeros(_HOURS_PER_DAY)
        s2 = np.zeros(_HOURS_PER_DAY)
        for _d, _rows, agg in window:
            hours = agg.get(sensor)
            if hours is None:
                continue
            arr = np.asarray(hours, dtype=float)
            n += arr[:, 0]
            s1 += arr[:, 1]
            s2 += arr[:, 2]
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = s1 / n
            std = np.sqrt(np.maximum(s2 / n - mean * mean, 0.0))
        std = np.maximum(std, UPLOAD_DIURNAL_STD_EPS)
        enough = n >= UPLOAD_DIURNAL_MIN_SAMPLES_PER_HOUR
        if enough.any():
            profiles[sensor] = (np.where(enough, mean, np.nan), np.where(enough, std, np.nan))
    return profiles


def diurnal_fires(value: np.ndarray, hour: np.ndarray, mean: np.ndarray, std: np.ndarray,
                  sensor: str) -> np.ndarray:
    """``DiurnalProfileDetector.detect`` per row; NaN hour stats do not vote."""
    m = mean[hour]
    s = std[hour]
    eff = np.maximum(s, DIURNAL_STD_FLOOR.get(sensor, 0.0))
    with np.errstate(invalid="ignore", divide="ignore"):
        z = np.abs((value - m) / eff) > DIURNAL_Z_THRESHOLD
    flat = (eff <= 0) & (value != m)
    return np.isfinite(m) & np.where(eff > 0, z, flat)


def diurnal_stage(
    rw: RowWindows, state: Optional[DiurnalState], context: ScoringContext, profile: ScoringProfile,
) -> Tuple[List[_Ranked], Optional[DiurnalState]]:
    """Diurnal z-score of every voting row against the file's own profile.

    Rows must arrive in time order (the upload adapter's order). A row
    dated before the open day votes against the profile for its date but is
    not added to the history.

    Returns:
        ``(hits, state_after)``; disabled returns ``([], state)``.
    """
    del context
    if not profile.legacy_diurnal_rule_enabled:
        return [], state
    st = state if state is not None else DiurnalState()
    sensors = _diurnal_sensors()
    days: List[_DayAgg] = list(st.days)
    open_date = st.open_date
    open_hours: List[int] = list(st.open_hours)
    open_vals: Dict[str, List[float]] = {s: list(st.open_values.get(s, ())) for s in sensors}
    n_new = len(rw.labels)
    if n_new == 0 or len(rw.utc) == 0:
        return [], st
    valid_ts = ~np.asarray(rw.utc.isna())
    dates = np.asarray(pd.Series(rw.utc.strftime("%Y-%m-%d")).fillna("").to_numpy(), dtype=object)
    hours = np.nan_to_num(np.asarray(rw.utc.hour, dtype=float), nan=0.0).astype(int)
    voting = np.zeros(n_new, dtype=bool)
    voting[rw.rows] = True
    fired: Dict[str, np.ndarray] = {s: np.zeros(n_new, dtype=bool) for s in sensors}
    profile_cache: Dict[str, Dict[str, Tuple[np.ndarray, np.ndarray]]] = {}

    # Runs of consecutive rows with the same date.
    order = np.flatnonzero(valid_ts)
    if order.size:
        breaks = np.flatnonzero(dates[order][1:] != dates[order][:-1]) + 1
        runs = np.split(order, breaks)
    else:
        runs = []
    for run in runs:
        day = str(dates[run[0]])
        if open_date is None:
            open_date = day
        elif day > open_date:
            days.append(_aggregate_day(
                open_date, np.asarray(open_hours, dtype=int),
                {s: np.asarray(open_vals[s], dtype=float) for s in sensors},
            ))
            oldest = (date.fromisoformat(day) - timedelta(days=DIURNAL_PROFILE_HISTORY_DAYS)).isoformat()
            days = [d for d in days if d[0] >= oldest]
            open_date, open_hours = day, []
            open_vals = {s: [] for s in sensors}
        if day not in profile_cache:
            profile_cache[day] = diurnal_profile_from_days(days, date.fromisoformat(day))
        prof = profile_cache[day]
        vote_rows = run[voting[run]]
        for sensor in sensors:
            if sensor in prof and vote_rows.size:
                mean, std = prof[sensor]
                fired[sensor][vote_rows] = diurnal_fires(
                    rw.values[sensor][vote_rows], hours[vote_rows], mean, std, sensor)
        if day == open_date:
            open_hours.extend(int(h) for h in hours[run])
            for sensor in sensors:
                open_vals[sensor].extend(float(v) for v in rw.values[sensor][run])
    hits: List[_Ranked] = []
    stack = np.column_stack([fired[s] for s in sensors])
    for pos in np.flatnonzero(stack.any(axis=1)):
        names = tuple(s for s, f in zip(sensors, stack[pos]) if f)
        hits.append((int(pos), _RANK[DIURNAL_RULE],
                     WindowRuleHit(DIURNAL_RULE, DIURNAL_VOTE, rw.labels[pos], names)))
    after = DiurnalState(
        days=tuple(days), open_date=open_date, open_hours=tuple(open_hours),
        open_values=MappingProxyType({s: tuple(v) for s, v in open_vals.items()}),
    )
    return hits, after


# --- Band breach, §1 row 7 --------------------------------------------------------


def _is_day(hours: np.ndarray, day_window: Mapping[str, Any]) -> np.ndarray:
    """``band_breach_detector._is_day`` per row."""
    start = int(day_window.get("start_hour", _DAY_START_DEFAULT))
    end = int(day_window.get("end_hour", _DAY_END_DEFAULT))
    if start == end:
        return np.ones_like(hours, dtype=bool)
    if start < end:
        return (hours >= start) & (hours < end)
    return (hours >= start) | (hours < end)


def _debounce_means(win: np.ndarray, k: int) -> np.ndarray:
    """Mean of the finite values of each window's last ``k`` rows (NaN if none)."""
    tail = win[:, -k:]
    finite = np.isfinite(tail)
    count = finite.sum(axis=1)
    total = np.where(finite, tail, 0.0).sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(count > 0, total / count, np.nan)


def band_stage(rw: RowWindows, context: ScoringContext, profile: ScoringProfile) -> List[_Ranked]:
    """``window_rules.band_findings`` on every window, one hit per finding.

    The band config is the context's effective operational config
    (``window_state``); day / night is each row's UTC hour.
    """
    if not profile.legacy_band_rule_enabled or rw.empty:
        return []
    config = window_state(context).operational_config
    setpoints = config.get("setpoints") or {}
    co2_enrichment = bool(config.get("co2_enrichment", False))
    k = max(1, int(BAND_BREACH_DEBOUNCE_K))
    hours = rw.utc[rw.rows].hour.to_numpy()
    is_day = _is_day(hours, config.get("day_window") or {})
    means = {s: _debounce_means(rw.windows[s], k) for s in _sensors(rw)}
    m = rw.rows.size
    # Per row, findings in detector order: (vote key, sensors).
    per_row: List[List[Tuple[str, Tuple[str, ...]]]] = [[] for _ in range(m)]

    def _bands(channel: str) -> Tuple[np.ndarray, np.ndarray]:
        day = _pick_band(setpoints, channel, is_day=True)
        night = _pick_band(setpoints, channel, is_day=False)
        lo = np.where(is_day, day[0] if day else np.nan, night[0] if night else np.nan)
        hi = np.where(is_day, day[1] if day else np.nan, night[1] if night else np.nan)
        return lo, hi

    for channel, high, low in (
        ("temperature", TEMP_BAND_HIGH, TEMP_BAND_LOW),
        ("humidity", HUMIDITY_BAND_HIGH, HUMIDITY_BAND_LOW),
        ("co2", CO2_BAND_HIGH, CO2_BAND_LOW),
    ):
        if channel not in means:
            continue
        lo, hi = _bands(channel)
        value = means[channel]
        with np.errstate(invalid="ignore"):
            above = value > hi
            below = ~above & (value < lo)
        for i in np.flatnonzero(above | below):
            kind = high if above[i] else low
            if kind == CO2_BAND_LOW and not co2_enrichment:
                continue
            per_row[i].append((BAND_TYPE_TO_VOTE[kind], (channel,)))
    if "temperature" in means and "humidity" in means:
        lo, hi = _bands("vpd")
        t_mean, h_mean = means["temperature"], means["humidity"]
        for i in np.flatnonzero(np.isfinite(lo) & np.isfinite(t_mean) & np.isfinite(h_mean)):
            vpd = _compute_vpd(float(t_mean[i]), float(h_mean[i]))
            kind = VPD_BAND_HIGH if vpd > hi[i] else VPD_BAND_LOW if vpd < lo[i] else None
            if kind is not None:
                per_row[i].append((BAND_TYPE_TO_VOTE[kind], ("temperature", "humidity")))
    out: List[_Ranked] = []
    for i, findings in enumerate(per_row):
        pos = int(rw.rows[i])
        out.extend((pos, _RANK[BAND_RULE], WindowRuleHit(BAND_RULE, key, rw.labels[pos], sensors))
                   for key, sensors in findings)
    return out


# --- Setpoint / climate / flatline, §1 row 6 ---------------------------------------


def _climate_columns(
    labels: Sequence[str], raw_rows: Sequence[Mapping[str, Any]],
) -> Dict[str, np.ndarray]:
    """Per new row, the climate extras ``climate_context_from_mapping`` reads.

    Each row's raw record is found by its timestamp label (first record
    wins); a value is the first alias whose key exists with a finite float.
    """
    n = len(labels)
    out = {name: np.full(n, np.nan)
           for name in ("t_setpoint", "t_vent_setpoint", "t_plant", "t_outdoor", "i_solar")}
    if not raw_rows or n == 0:
        return out
    raw = pd.DataFrame.from_records(list(raw_rows))
    if TIMESTAMP_COLUMN not in raw.columns:
        return out
    raw.columns = [str(c).lower() for c in raw.columns]
    raw = raw.loc[:, ~pd.Index(raw.columns).duplicated(keep="last")]
    raw = raw.drop_duplicates(subset=TIMESTAMP_COLUMN, keep="first").set_index(TIMESTAMP_COLUMN)
    aligned = raw.reindex(pd.Index([str(x) for x in labels]))
    for name, aliases in (
        ("t_setpoint", SETPOINT_COLUMN_ALIASES),
        ("t_vent_setpoint", VENTILATION_SETPOINT_COLUMN_ALIASES),
        ("t_plant", PLANT_TEMP_COLUMN_ALIASES),
        ("t_outdoor", OUTDOOR_TEMP_COLUMN_ALIASES),
        ("i_solar", SOLAR_COLUMN_ALIASES),
    ):
        value = np.full(n, np.nan)
        for alias in aliases:
            key = alias.lower()
            if key not in aligned.columns:
                continue
            cand = pd.to_numeric(aligned[key], errors="coerce").to_numpy(dtype=float)
            take = ~np.isfinite(value) & np.isfinite(cand)
            value[take] = cand[take]
        out[name] = value
    return out


def _flatline(win: np.ndarray) -> np.ndarray:
    """``setpoint_scada_detector._is_flatline`` per window."""
    n = win.shape[1]
    if n < FLATLINE_VARIANCE_WINDOW:
        return np.zeros(win.shape[0], dtype=bool)
    required = FLATLINE_IDENTICAL_STEPS if n >= FLATLINE_IDENTICAL_STEPS else n
    finite = np.isfinite(win).all(axis=1)
    with np.errstate(invalid="ignore"):
        flat = np.ptp(win[:, -required:], axis=1) <= FLATLINE_VARIANCE_EPS
        quiet = np.var(win[:, -FLATLINE_VARIANCE_WINDOW:], axis=1) <= FLATLINE_VARIANCE_EPS ** 2
    return finite & flat & quiet


def setpoint_stage(
    rw: RowWindows, raw_rows: Sequence[Mapping[str, Any]], context: ScoringContext,
    profile: ScoringProfile,
) -> List[_Ranked]:
    """``window_rules.setpoint_votes`` on every window, climate from each row's record."""
    del context
    if not profile.legacy_setpoint_rule_enabled or rw.empty:
        return []
    m = rw.rows.size
    nan = np.full(m, np.nan)
    temp_win = rw.windows.get("temperature")
    hum_win = rw.windows.get("humidity")
    t_gh = temp_win[:, -1] if temp_win is not None else nan
    rh = hum_win[:, -1] if hum_win is not None else nan
    climate = {k: v[rw.rows] for k, v in _climate_columns(rw.labels, raw_rows).items()}
    sp, vent_sp, t_plant = climate["t_setpoint"], climate["t_vent_setpoint"], climate["t_plant"]
    t_out, solar = climate["t_outdoor"], climate["i_solar"]
    findings: List[List[Tuple[str, Tuple[str, ...]]]] = [[] for _ in range(m)]
    with np.errstate(invalid="ignore"):
        under = np.isfinite(sp) & (sp - t_gh > SETPOINT_TEMP_DELTA_C)
        solar_driven = (np.isfinite(solar) & (solar > OVERHEAT_SOLAR_WM2)) | \
            (np.isfinite(t_out) & (t_out > OVERHEAT_OUTDOOR_TEMP_C))
        over = np.isfinite(vent_sp) & (t_gh - vent_sp > SETPOINT_TEMP_DELTA_C) & ~solar_driven
        humid = np.isfinite(rh) & (rh >= RH_CRIT_PERCENT)
        divergent = np.isfinite(t_plant) & (np.abs(t_plant - t_gh) > THERMAL_DIVERGENCE_CRIT_C)
    for i in np.flatnonzero(under):
        findings[i].append((UNDER_HEATING, ("temperature",)))
    for i in np.flatnonzero(over):
        findings[i].append((OVER_HEATING, ("temperature",)))
    for i in np.flatnonzero(humid):
        try:
            hd = float(calculate_humidity_deficit(float(t_gh[i]), float(rh[i])))
        except ValueError:
            continue
        findings[i].append((HUMIDITY_SATURATION_RISK, ("humidity",)))
        if hd <= DEHUMID_HD_CRIT_G_M3:
            findings[i].append((DEHUMIDIFICATION_FAILURE, ("humidity",)))
    for i in np.flatnonzero(divergent):
        findings[i].append((THERMAL_DIVERGENCE, ("temperature", _PLANT_SENSOR)))
    for sensor, win in (("temperature", temp_win), ("humidity", hum_win)):
        if win is None:
            continue
        for i in np.flatnonzero(_flatline(win)):
            findings[i].append((SENSOR_FLATLINE, (sensor,)))
    out: List[_Ranked] = []
    for i, row in enumerate(findings):
        if not row:
            continue
        votes: Dict[str, List[str]] = {}
        for kind, sensors in row:
            bucket = votes.setdefault(SETPOINT_TYPE_TO_VOTE[kind], [])
            bucket.extend(s for s in sensors if s not in bucket)
        pos = int(rw.rows[i])
        out.extend((pos, _RANK[SETPOINT_RULE],
                    WindowRuleHit(SETPOINT_RULE, key, rw.labels[pos], tuple(sensors)))
                   for key, sensors in votes.items())
    return out


# --- Driver -------------------------------------------------------------------------


def window_rule_stages(
    frame: Optional[pd.DataFrame],
    raw_rows: Sequence[Mapping[str, Any]],
    tail_labels: Sequence[str],
    tail_values: Mapping[str, Sequence[float]],
    tail_rows: int,
    diurnal: Optional[DiurnalState],
    context: ScoringContext,
    profile: ScoringProfile,
) -> Tuple[List[WindowRuleHit], Optional[DiurnalState]]:
    """Run the enabled window-rule stages on one portion.

    Args:
        frame: The portion's clamped scoring frame.
        raw_rows: The portion's raw records (climate extras for setpoint).
        tail_labels: ``SpikeTailState.labels`` BEFORE this portion.
        tail_values: ``SpikeTailState.values`` before this portion.
        tail_rows: ``SpikeTailState.tail_rows`` (``seq_len - 1``).
        diurnal: Diurnal carry before this portion, or ``None``.
        context: Scoring context (band config, noise calibration).
        profile: The B7 flags decide which stages run.

    Returns:
        ``(hits, diurnal_after)``. Hits are ordered by row, then by
        ``RULE_ORDER``, so concatenating portions gives the whole-file order.
    """
    if not any_window_rule_enabled(profile):
        return [], diurnal
    rw = build_row_windows(frame, tail_labels, tail_values, tail_rows)
    ranked: List[_Ranked] = []
    ranked += noise_stage(rw, context, profile)
    ranked += change_point_stage(rw, context, profile)
    diurnal_hits, diurnal_after = diurnal_stage(rw, diurnal, context, profile)
    ranked += diurnal_hits
    ranked += band_stage(rw, context, profile)
    ranked += setpoint_stage(rw, raw_rows, context, profile)
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [hit for _pos, _rank, hit in ranked], diurnal_after
