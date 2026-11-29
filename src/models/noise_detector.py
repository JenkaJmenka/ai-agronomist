"""Precision degradation / noise fault detector (SCADA spec section 5).

Two algorithm variants, selected by ``use_highpass``:

Production (``use_highpass=True``, default) — hybrid algorithm:
    1. Pass signal through 2nd-order high-pass Butterworth filter to
       reject low-frequency trends (drift, diurnal cycles, setpoint
       changes).
    2. Compute normalised second-difference variance of the filtered
       signal — ``var(diff(hp, n=2)) / gain`` — which a linear or
       quadratic ramp cannot inflate, and which estimates sigma^2 for
       white noise (same scale as all fixed baselines and thresholds).
    3. Divide by calibrated or fixed baseline variance.
    4. Flag when the ratio exceeds the configured threshold.

Spec-faithful (``use_highpass=False``) — the framework spec S5 algorithm:
    plain rolling variance of the RAW signal divided by baseline variance,
    flag when the ratio exceeds ``theta_noise``.  No filtering step.  This
    path reproduces the spec's Table 5 verification dataset exactly.

Backward-compatible: the original ``detect(series, sensor)`` API still
works (falls through to the fixed-threshold path when baseline variance
is unavailable).

Two per-process caches exist for speed only; neither can change a result:
the Butterworth coefficients (a pure function of cutoff and order), and
``calibrate_noise_baseline`` results keyed on the content of the clean
windows (see ``NOISE_CALIBRATION_CACHE_SIZE``).
"""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict
from functools import lru_cache
from typing import Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

import numpy as np
from scipy.signal import butter, filtfilt

try:
    from src.config import (
        NOISE_ALPHA,
        NOISE_BASELINE_VARIANCE,
        NOISE_BUTTER_CACHE_SIZE,
        NOISE_CALIBRATED_FLOOR_VARIANCE,
        NOISE_CALIBRATION_CACHE_SIZE,
        NOISE_HYBRID_WINDOW,
        NOISE_RATIO_THRESHOLD,
        SENSOR_NAMES,
        SENSOR_NOISE_TARGETS,
    )
except ImportError:  # pragma: no cover
    NOISE_ALPHA: float = 3.0  # type: ignore[no-redef]
    SENSOR_NOISE_TARGETS: dict[str, float] = {  # type: ignore[no-redef]
        "temperature": 0.3,
        "humidity": 1.0,
        "co2": 10.0,
        "light": 30.0,
    }
    NOISE_HYBRID_WINDOW: int = 5  # type: ignore[no-redef]
    NOISE_BASELINE_VARIANCE: dict[str, float] = {  # type: ignore[no-redef]
        "temperature": 0.01,
        "humidity": 0.5,
        "co2": 25.0,
        "light": 100.0,
    }
    NOISE_CALIBRATED_FLOOR_VARIANCE: dict[str, float] = {  # type: ignore[no-redef]
        "temperature": 0.01,
        "humidity": 0.04,
        "co2": 25.0,
        "light": 100.0,
    }
    NOISE_RATIO_THRESHOLD: float = 10.0  # type: ignore[no-redef]
    NOISE_CALIBRATION_CACHE_SIZE: int = 256  # type: ignore[no-redef]
    NOISE_BUTTER_CACHE_SIZE: int = 8  # type: ignore[no-redef]
    SENSOR_NAMES: list[str] = [  # type: ignore[no-redef]
        "temperature",
        "humidity",
        "co2",
        "light",
    ]

# Order of the high-pass Butterworth filter (spec section 5: 2nd order).
_HIGHPASS_ORDER: int = 2

# filtfilt with a 2nd-order Butterworth needs > 3 * max(len(a), len(b)) = 9
# samples, so the high-pass path requires at least this many readings.
_MIN_HIGHPASS_SAMPLES: int = 10

# Second differences need at least 3 input samples to produce 1 value;
# combined with the hp filter minimum the effective floor stays at 10.
_MIN_D2_SAMPLES: int = 3

# The second-difference filter has coefficients [1, -2, 1].  For white
# noise with variance sigma^2 the variance of the filtered output is
# sigma^2 * sum(c_i^2) = sigma^2 * (1 + 4 + 1) = 6 * sigma^2.
# Dividing var(diff(x, 2)) by this gain normalises the statistic so it
# estimates sigma^2 for white noise — every fixed baseline, noise target
# and ratio threshold stays on the same sigma^2 scale.
_D2_COEFFICIENTS: np.ndarray = np.array([1, -2, 1])
_D2_WHITE_NOISE_GAIN: float = float(np.sum(_D2_COEFFICIENTS ** 2))  # 6.0


@lru_cache(maxsize=NOISE_BUTTER_CACHE_SIZE)
def _butter_highpass(cutoff: float, order: int) -> Tuple[np.ndarray, np.ndarray]:
    """High-pass Butterworth ``(b, a)``, computed once per (cutoff, order).

    The arrays are shared by every caller, so they are made read-only: a
    caller that tries to write into them gets an error instead of silently
    changing every later filter.
    """
    b, a = butter(N=order, Wn=cutoff, btype="high")
    b.setflags(write=False)
    a.setflags(write=False)
    return b, a


def _highpass_filter(series: np.ndarray, cutoff: float) -> np.ndarray:
    """Zero-phase 2nd-order Butterworth high-pass. Shared with calibration."""
    b, a = _butter_highpass(float(cutoff), _HIGHPASS_ORDER)
    return filtfilt(b, a, np.asarray(series, dtype=float))


def _d2_var(signal: np.ndarray) -> float:
    """Normalised second-difference variance — estimates sigma^2 for white noise.

    Second differences of a linear ramp are identically zero; of a
    quadratic trend, constant with zero variance.  Genuine sensor noise
    (high-frequency jitter) produces large, variable second differences.

    The raw ``var(diff(signal, 2))`` is ``_D2_WHITE_NOISE_GAIN`` (6)
    times the input variance for white noise.  Dividing by that gain
    returns the statistic to the sigma^2 scale so all fixed baselines,
    noise targets and ratio thresholds keep their meaning.
    """
    return float(np.var(np.diff(signal, n=2))) / _D2_WHITE_NOISE_GAIN


class NoiseDetector:
    """Detect precision degradation via a rolling variance ratio.

    Args:
        hp_cutoff: High-pass Butterworth cutoff (only used when
            ``use_highpass`` is True).
        window: Rolling variance window ``w`` (spec S5: ``w = 5``).
        baseline_variance: Per-sensor calibrated baseline noise variance
            (spec S5: ``sigma_baseline^2 = 0.02``).
        ratio_threshold: Variance-ratio alarm threshold ``theta_noise``
            (spec S5: ``theta_noise = 50.0``). Either a float shared by
            every sensor, or a mapping sensor -> ratio; a sensor missing
            from the mapping uses ``default_ratio``.
        use_highpass: When True (default) apply the Butterworth high-pass
            filter before computing rolling variance (production behaviour).
            When False, compute the ratio on the RAW series — the
            spec-faithful path that reproduces Table 5.
    """

    HP_CUTOFF: float = 0.1

    def __init__(
        self,
        hp_cutoff: float | None = None,
        window: int = NOISE_HYBRID_WINDOW,
        baseline_variance: Dict[str, float] | None = None,
        ratio_threshold: float | Mapping[str, float] = NOISE_RATIO_THRESHOLD,
        use_highpass: bool = True,
        default_ratio: float = NOISE_RATIO_THRESHOLD,
    ) -> None:
        self._hp_cutoff = hp_cutoff or self.HP_CUTOFF
        self._window = window
        self._baseline_var = dict(baseline_variance or NOISE_BASELINE_VARIANCE)
        if isinstance(ratio_threshold, Mapping):
            self._ratio_by_sensor = {
                str(k): float(v) for k, v in ratio_threshold.items()
            }
            self._ratio_threshold = float(default_ratio)
        else:
            self._ratio_by_sensor = {}
            self._ratio_threshold = float(ratio_threshold)
        self._use_highpass = use_highpass

    def _ratio_for(self, sensor: str) -> float:
        return self._ratio_by_sensor.get(sensor, self._ratio_threshold)

    def detect(
        self,
        series: np.ndarray,
        sensor: str,
        *,
        target_override: float | None = None,
    ) -> bool:
        """Return True if precision degradation detected (single flag).

        Backward-compatible API.  Uses the Butterworth HP filter and
        falls back to the legacy fixed-threshold check when no baseline
        variance is configured for the sensor.

        The calibrated path uses normalised second-difference variance
        (``var(diff(hp, 2)) / gain``) so that actuation ramps leaking
        through the Butterworth filter do not inflate the statistic,
        while keeping the result on the sigma^2 scale.

        Args:
            series: 1-D float array of sensor readings (length = seq_len).
            sensor: Sensor name key.
            target_override: Optional seasonal sigma-scaled noise target
                (physical units). When set, replaces SENSOR_NOISE_TARGETS.

        Returns:
            True if precision degradation detected.
        """
        if len(series) < _MIN_HIGHPASS_SAMPLES:
            return False

        signal = self._highpass(series) if self._use_highpass else np.asarray(
            series, dtype=float
        )

        bv = self._baseline_var.get(sensor)
        if bv is not None and bv > 0:
            if len(signal) < _MIN_D2_SAMPLES:
                return False
            signal_var = _d2_var(signal)
            return signal_var / bv > self._ratio_for(sensor)

        target = target_override if target_override is not None else SENSOR_NOISE_TARGETS.get(sensor)
        if target is None:
            return False
        signal_std = float(np.std(signal))
        return signal_std > target * NOISE_ALPHA

    def detect_series(
        self,
        series: np.ndarray,
        sensor: str,
        baseline_variance: Optional[float] = None,
    ) -> List[bool]:
        """Per-timestep noise detection using rolling variance ratio.

        On the high-pass path the series must contain at least
        ``_MIN_HIGHPASS_SAMPLES`` readings (a ``filtfilt`` requirement);
        on the spec-faithful raw path only ``window`` readings are needed.
        The first ``window - 1`` entries are always ``False`` (warm-up).

        Note: this method uses plain rolling variance (not second-
        difference variance) because the rolling window (default 5
        samples) is too short for meaningful second differences.

        Args:
            series: 1-D array of sensor readings.
            sensor: Sensor name key.
            baseline_variance: Override per-sensor calibrated baseline
                variance.  If ``None``, uses the configured default.

        Returns:
            List of booleans; ``True`` = noise anomaly at that timestep.
        """
        series = np.asarray(series, dtype=float)
        n = len(series)
        w = self._window
        flags: List[bool] = [False] * n

        bv = baseline_variance or self._baseline_var.get(sensor)
        if bv is None or bv <= 0:
            return flags

        if self._use_highpass:
            if n < _MIN_HIGHPASS_SAMPLES:
                return flags
            signal = self._highpass(series)
        else:
            if n < w:
                return flags
            signal = series

        # Warm-up honours the actual window: the first evaluable index is
        # w - 1 (the earliest timestep whose window is full).
        for t in range(w - 1, n):
            window = signal[t - w + 1 : t + 1]
            var = float(np.var(window, ddof=1))
            flags[t] = var / bv > self._ratio_for(sensor)

        return flags

    def _highpass(self, series: np.ndarray) -> np.ndarray:
        """Apply zero-phase Butterworth high-pass filter."""
        return _highpass_filter(series, self._hp_cutoff)


def _iter_windows(
    windows: np.ndarray | Sequence[np.ndarray],
) -> List[np.ndarray]:
    """Normalize ``(n, seq, sensors)`` or a sequence of 2-D windows."""
    if isinstance(windows, np.ndarray):
        if windows.ndim == 3:
            return [np.asarray(windows[i], dtype=float) for i in range(len(windows))]
        if windows.ndim == 2:
            return [np.asarray(windows, dtype=float)]
        raise ValueError(
            f"windows array must be 2-D or 3-D, got {windows.ndim}D"
        )
    return [np.asarray(window, dtype=float) for window in windows]


def calibrate_noise_baseline(
    windows: np.ndarray | Sequence[np.ndarray],
    sensor_names: Sequence[str] | None = None,
    *,
    hp_cutoff: float = NoiseDetector.HP_CUTOFF,
) -> Dict[str, float]:
    """Per-sensor median normalised second-difference variance from clean windows.

    High-pass each channel (2nd-order Butterworth, same cutoff as
    :class:`NoiseDetector`), compute the normalised second-difference
    variance (``var(diff(hp, 2)) / gain``), then the median across
    windows.

    The normalisation (dividing by ``_D2_WHITE_NOISE_GAIN``) keeps the
    result on the sigma^2 scale, so calibrated baselines are directly
    comparable to the fixed ``NOISE_BASELINE_VARIANCE`` entries and the
    ``resolve_noise_baseline`` ``max(calibrated, fixed)`` merge works
    on a single scale.

    Args:
        windows: ``(n_windows, seq_len, n_sensors)`` or a sequence of
            ``(seq_len, n_sensors)`` arrays in physical units.
        sensor_names: Column names. Defaults to ``SENSOR_NAMES``.
        hp_cutoff: Butterworth cutoff. Default is the detector's.

    Returns:
        Map of sensor name to median normalised second-difference
        variance (sigma^2 scale).  A channel with no usable window
        (shorter than the filtfilt minimum, or non-finite) is omitted
        so the caller can keep the fixed ``NOISE_BASELINE_VARIANCE``
        entry for that sensor.

    The pipeline should pass the merged map into
    ``NoiseDetector(baseline_variance=..., ratio_threshold=NOISE_CALIBRATED_RATIO_TARGET)``.
    ``NOISE_RATIO_THRESHOLD`` stays the cold-start ratio for the fixed
    baselines; the calibrated target is a separate constant because
    raising the cold-start ratio does not replace calibration.

    Results are memoised per process on the windows' CONTENT (not object
    identity), the names and the cutoff: the live ring changes only when a
    clean window is admitted, while the rule stage calls this on every tick.
    Every call returns a new dict, equal to what an uncached run returns.
    """
    names = list(sensor_names or SENSOR_NAMES)
    if not names:
        raise ValueError("sensor_names must be non-empty")
    if not 0.0 < hp_cutoff < 1.0:
        raise ValueError(f"hp_cutoff must be in (0, 1), got {hp_cutoff}")

    window_list = _iter_windows(windows)
    key = _calibration_key(window_list, names, hp_cutoff)
    cached = _CALIBRATION_CACHE.get(key)
    if cached is None:
        cached = tuple(_calibrate(window_list, names, hp_cutoff).items())
        _CALIBRATION_CACHE.put(key, cached)
    # A fresh dict on every call: the cache holds an immutable tuple, so a
    # caller that mutates the returned map cannot change a later result.
    return dict(cached)


def _calibrate(
    window_list: List[np.ndarray],
    names: List[str],
    hp_cutoff: float,
) -> Dict[str, float]:
    """The uncached calibration over validated inputs (see ``calibrate_noise_baseline``)."""
    samples: Dict[str, List[float]] = {name: [] for name in names}
    for window in window_list:
        if window.ndim != 2:
            raise ValueError(
                f"each window must be 2-D (seq_len, sensors), got {window.ndim}D"
            )
        n_cols = min(window.shape[1], len(names))
        for idx in range(n_cols):
            column = window[:, idx]
            if column.size < _MIN_HIGHPASS_SAMPLES or not np.isfinite(column).all():
                continue
            filtered = _highpass_filter(column, hp_cutoff)
            samples[names[idx]].append(_d2_var(filtered))

    return {
        name: float(np.median(values))
        for name, values in samples.items()
        if values
    }


class NoiseCalibrationCacheInfo(NamedTuple):
    """Counters of the calibration cache (for tests and profiling)."""

    hits: int
    misses: int
    size: int
    maxsize: int


class _CalibrationCache:
    """Small thread-safe LRU of calibration results, per process.

    Values are tuples of ``(sensor, variance)`` pairs, so nothing a caller
    receives aliases the stored value. A lookup computes no result: on a
    miss the caller calibrates outside the lock and stores the result; two
    threads that miss together both compute the same value.
    """

    def __init__(self, maxsize: int) -> None:
        self._maxsize = max(0, int(maxsize))
        self._entries: "OrderedDict[Tuple[object, ...], Tuple[Tuple[str, float], ...]]" = OrderedDict()
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    def get(self, key: Tuple[object, ...]) -> Optional[Tuple[Tuple[str, float], ...]]:
        """The stored value for ``key`` (marked most recent), or None; counts the outcome."""
        with self._lock:
            value = self._entries.get(key)
            if value is None:
                self._misses += 1
                return None
            self._entries.move_to_end(key)
            self._hits += 1
            return value

    def put(self, key: Tuple[object, ...], value: Tuple[Tuple[str, float], ...]) -> None:
        """Store ``value``; evict the least recently used entry above ``maxsize``."""
        if self._maxsize == 0:
            return
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self._maxsize:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Drop every entry and reset the counters."""
        with self._lock:
            self._entries.clear()
            self._hits = 0
            self._misses = 0

    def info(self) -> NoiseCalibrationCacheInfo:
        """Current counters and size."""
        with self._lock:
            return NoiseCalibrationCacheInfo(
                self._hits, self._misses, len(self._entries), self._maxsize
            )


_CALIBRATION_CACHE = _CalibrationCache(NOISE_CALIBRATION_CACHE_SIZE)


def _calibration_key(
    window_list: Sequence[np.ndarray],
    names: Sequence[str],
    hp_cutoff: float,
) -> Tuple[object, ...]:
    """Content key: sensor names, cutoff, and a digest of every window.

    The digest covers each window's shape and its float64 bytes (the
    values calibration actually reads), in order, so equal bytes mean an
    identical computation. Values that compare equal but differ in bytes
    (``-0.0``/``0.0``, NaN payloads) only cost a miss. The 16-byte BLAKE2b
    digest makes an accidental collision negligible.
    """
    digest = hashlib.blake2b(digest_size=16)
    digest.update(len(window_list).to_bytes(8, "little"))
    for window in window_list:
        array = np.ascontiguousarray(window, dtype=np.float64)
        digest.update(np.asarray(array.shape, dtype=np.int64).tobytes())
        digest.update(array.tobytes())
    return (tuple(names), float(hp_cutoff), digest.digest())


def noise_calibration_cache_info() -> NoiseCalibrationCacheInfo:
    """Hits, misses and size of the per-process calibration cache."""
    return _CALIBRATION_CACHE.info()


def clear_noise_calibration_cache() -> None:
    """Empty the calibration cache and its counters (tests, profiling)."""
    _CALIBRATION_CACHE.clear()


def resolve_noise_baseline(
    calibrated: Optional[Dict[str, float]] = None,
) -> Dict[str, float]:
    """Overlay calibrated variances on the fixed cold-start map.

    A finite positive calibration is stored as ``max(calibrated, floor)``
    where the floor is ``NOISE_CALIBRATED_FLOOR_VARIANCE`` (a lower bound
    for calibrated baselines only, not the cold-start baseline), so a
    near-flat window cannot produce a tiny baseline. Missing, non-finite,
    or non-positive calibrations keep the cold-start
    ``NOISE_BASELINE_VARIANCE`` value, so an uncalibrated channel behaves
    exactly like cold start. A channel with no positive floor entry takes
    the calibrated value as is.
    """
    merged = dict(NOISE_BASELINE_VARIANCE)
    if not calibrated:
        return merged
    for name, value in calibrated.items():
        try:
            variance = float(value)
        except (TypeError, ValueError):
            continue
        if not np.isfinite(variance) or variance <= 0.0:
            continue
        key = str(name)
        floor = _positive_floor_variance(key)
        if floor is None:
            merged[key] = variance
            continue
        merged[key] = max(variance, floor)
    return merged


def _positive_floor_variance(name: str) -> float | None:
    """Positive ``NOISE_CALIBRATED_FLOOR_VARIANCE`` entry, or None when absent."""
    raw = NOISE_CALIBRATED_FLOOR_VARIANCE.get(name)
    if raw is None:
        return None
    try:
        floor = float(raw)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(floor) or floor <= 0.0:
        return None
    return floor
