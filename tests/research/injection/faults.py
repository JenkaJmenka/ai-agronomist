"""Fault families, the event schedule and injection (ADR-029 §3.1, ADR-016 A.1).

Families (definitions of ADR-029 §3.1; channels are keys of
``corpus.channel_columns``):

=====================  ============  ===================================================
family                 channel       edit
=====================  ============  ===================================================
spike                  temperature   +6 °C on 1 sample (A.1)
temperature_stuck      temperature   hold the onset value for 8 h (A.1)
noise                  temperature   + N(0, 1 °C) for 4 h (A.1)
level_shift            temperature   +3 °C for 12 h (A.1)
rh_offset              humidity      −10 %RH for 12 h (A.1), clipped to 0–100
decouple_temp_up       temperature   linear ramp to +Δ over 3 h, then 1 h hold, onset
                                     14:00, Δ 2/3/4 °C; light untouched; clipped
                                     into ``clean_hour_band``
decouple_light_down    light         × f for 4 h from 10:00, f 0.5/0.25; temperature
                                     untouched; clipped into ``clean_hour_band``
humidity_stuck         humidity      hold the onset value 8 h or 24 h, plus jitter
                                     N(0, σ), σ 0/0.1/0.3/0.5 %RH, rounded to the
                                     channel's smallest non-zero step on the clean
                                     weeks; clipped to 0–100
humidity_offset        humidity      ±10 %RH for 12 h or 72 h, clipped to 0–100
=====================  ============  ===================================================

Humidity clipping uses ``OOB_LIMITS['humidity']`` (``src/config.py:1601-1604``).

Schedule: two events per clean week, on day 3 and day 5 of the week (day ``d``
starts at ``week_start(k) + (d - 1)`` days). The ``i``-th clean week (ascending
order of ``CLEAN_WEEKS``) starts its day-3 event at ``ONSET_HOURS[i % 6]`` —
the A.1 rotation — and its day-5 event at ``ONSET_HOURS[(i + 3) % 6]``, so the
two events of a week fall twelve hours of day apart. A family with a fixed hour
uses that hour for both.

Injection: an event covers the rows with ``onset <= timestamp < end``. Each
event's edit is computed from the input frame, so overlapping events (the 72 h
offsets of day 3 and day 5 overlap) do not stack; in an overlap the later event
of the list is written last. Rows outside every event are never changed.
Randomness comes from ``numpy.random.default_rng([seed, onset minute])``: the
same seed gives the same output, independent of the order of the event list.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field

import numpy as np
import pandas as pd

from src.config import OOB_LIMITS
from tests.research.injection.corpus import column_for, timestamps
from tests.research.injection.weeks import CLEAN_WEEKS, week_slice, week_start

SAMPLE_MINUTES = 5
ONSET_HOURS: tuple[int, ...] = (2, 6, 10, 14, 18, 22)
EVENT_DAYS: tuple[int, ...] = (3, 5)
HIT_WINDOW_AFTER_END = pd.Timedelta(minutes=60)
WEAKENED_SHARE = 0.5
BAND_QUANTILES = (0.01, 0.99)

_HOUR = pd.Timedelta(hours=1)
_STEP_DECIMALS = 9


@dataclass(frozen=True)
class FaultSpec:
    """One family variant: what is edited, how, for how long."""

    family: str
    variant: str
    channel: str
    kind: str
    duration: pd.Timedelta
    fixed_hour: int | None = None
    params: Mapping[str, float] = field(default_factory=dict)
    clip: str | None = None  # None, "band" (clean_hour_band) or "oob" (OOB_LIMITS)


def _spec(family, variant, channel, kind, duration, fixed_hour=None, clip=None, **params) -> FaultSpec:
    return FaultSpec(family, variant, channel, kind, duration, fixed_hour, dict(params), clip)


def _build_families() -> dict[str, dict[str, FaultSpec]]:
    h = _HOUR
    one_sample = pd.Timedelta(minutes=SAMPLE_MINUTES)
    fams: dict[str, dict[str, FaultSpec]] = {
        "spike": {"default": _spec("spike", "default", "temperature", "spike", one_sample, amount=6.0)},
        "temperature_stuck": {
            "default": _spec("temperature_stuck", "default", "temperature", "hold", 8 * h, sigma=0.0)
        },
        "noise": {"default": _spec("noise", "default", "temperature", "noise", 4 * h, sigma=1.0)},
        "level_shift": {"default": _spec("level_shift", "default", "temperature", "add", 12 * h, amount=3.0)},
        "rh_offset": {
            "default": _spec("rh_offset", "default", "humidity", "add", 12 * h, clip="oob", amount=-10.0)
        },
        "decouple_temp_up": {
            f"delta_{d:g}": _spec(
                "decouple_temp_up", f"delta_{d:g}", "temperature", "ramp_hold", 4 * h,
                fixed_hour=14, clip="band", delta=float(d), ramp_hours=3.0,
            )
            for d in (2, 3, 4)
        },
        "decouple_light_down": {
            f"f_{f:g}": _spec(
                "decouple_light_down", f"f_{f:g}", "light", "scale", 4 * h,
                fixed_hour=10, clip="band", factor=float(f),
            )
            for f in (0.5, 0.25)
        },
        "humidity_stuck": {
            f"{hours}h_sigma_{s:g}": _spec(
                "humidity_stuck", f"{hours}h_sigma_{s:g}", "humidity", "hold", hours * h,
                clip="oob", sigma=float(s),
            )
            for hours in (8, 24)
            for s in (0.0, 0.1, 0.3, 0.5)
        },
        "humidity_offset": {
            f"{a:+d}_{hours}h": _spec(
                "humidity_offset", f"{a:+d}_{hours}h", "humidity", "add", hours * h,
                clip="oob", amount=float(a),
            )
            for a in (10, -10)
            for hours in (12, 72)
        },
    }
    return fams


FAMILIES: dict[str, dict[str, FaultSpec]] = _build_families()
A1_FAMILIES: tuple[str, ...] = ("spike", "temperature_stuck", "noise", "level_shift", "rh_offset")
CROSS_SENSOR_FAMILIES: tuple[str, ...] = (
    "decouple_temp_up", "decouple_light_down", "humidity_stuck", "humidity_offset",
)


def fault_spec(family: str, variant: str) -> FaultSpec:
    try:
        return FAMILIES[family][variant]
    except KeyError:
        known = {f: sorted(v) for f, v in FAMILIES.items()}
        raise KeyError(f"unknown family variant {family!r}/{variant!r}; known: {known}") from None


@dataclass(frozen=True)
class FaultEvent:
    family: str
    variant: str
    week: int
    onset: pd.Timestamp
    end: pd.Timestamp
    channels: tuple[str, ...]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["onset"] = self.onset.isoformat()
        d["end"] = self.end.isoformat()
        d["channels"] = list(self.channels)
        return d


def schedule_events(family: str, variant: str) -> list[FaultEvent]:
    """Two events per clean week (day 3 and day 5), see the module docstring."""
    spec = fault_spec(family, variant)
    events: list[FaultEvent] = []
    for i, week in enumerate(CLEAN_WEEKS):
        rotation = (ONSET_HOURS[i % len(ONSET_HOURS)], ONSET_HOURS[(i + 3) % len(ONSET_HOURS)])
        for day, rotated_hour in zip(EVENT_DAYS, rotation):
            hour = spec.fixed_hour if spec.fixed_hour is not None else rotated_hour
            onset = week_start(week) + pd.Timedelta(days=day - 1, hours=hour)
            events.append(
                FaultEvent(family, variant, week, onset, onset + spec.duration, (spec.channel,))
            )
    return events


# ---------------------------------------------------------------------------
# Clean-week statistics
# ---------------------------------------------------------------------------

def _clean_rows(frame: pd.DataFrame) -> pd.DataFrame:
    parts = [week_slice(frame, k) for k in CLEAN_WEEKS]
    parts = [p for p in parts if len(p)]
    if not parts:
        raise ValueError("frame holds no rows in the 25 clean weeks")
    return pd.concat(parts)


def clean_hour_band(frame: pd.DataFrame, channel: str) -> pd.DataFrame:
    """1st and 99th percentile of ``channel`` per hour of day (UTC) over the clean weeks.

    Returns a frame indexed by hour 0..23 with columns ``p01`` and ``p99``. An
    hour without clean data is NaN; ``inject`` refuses to clip against it.
    """
    clean = _clean_rows(frame)
    values = clean[column_for(frame, channel)].astype("float64")
    hours = timestamps(clean).dt.hour.to_numpy()
    grouped = values.groupby(hours)
    band = pd.DataFrame(
        {"p01": grouped.quantile(BAND_QUANTILES[0]), "p99": grouped.quantile(BAND_QUANTILES[1])}
    )
    return band.reindex(range(24))


def channel_resolution(frame: pd.DataFrame, channel: str) -> float:
    """The smallest non-zero step between distinct values of ``channel`` on the clean weeks."""
    values = _clean_rows(frame)[column_for(frame, channel)].dropna().to_numpy(dtype="float64")
    distinct = np.unique(np.round(values, _STEP_DECIMALS))
    steps = np.round(np.diff(distinct), _STEP_DECIMALS)
    steps = steps[steps > 0]
    if steps.size == 0:
        raise ValueError(f"channel {channel!r} is constant on the clean weeks: no resolution")
    return float(steps.min())


# ---------------------------------------------------------------------------
# Injection
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class EventReport:
    event: FaultEvent
    samples: int
    clipped: int
    weakened: bool

    def to_dict(self) -> dict:
        return {"event": self.event.to_dict(), "samples": self.samples,
                "clipped": self.clipped, "weakened": self.weakened}


@dataclass(frozen=True)
class InjectionReport:
    seed: int
    events: tuple[EventReport, ...]

    @property
    def clipped(self) -> int:
        return sum(e.clipped for e in self.events)

    @property
    def weakened(self) -> int:
        return sum(e.weakened for e in self.events)

    def to_dict(self) -> dict:
        return {"seed": self.seed, "events": [e.to_dict() for e in self.events]}


def _event_rng(seed: int, event: FaultEvent) -> np.random.Generator:
    return np.random.default_rng([int(seed), int(event.onset.value // 60_000_000_000)])


def _edit(spec: FaultSpec, original: np.ndarray, elapsed: np.ndarray, rng, resolution) -> np.ndarray:
    p = spec.params
    if spec.kind == "spike":
        out = original.copy()
        out[:1] = original[:1] + p["amount"]  # one sample: the first in the window
        return out
    if spec.kind == "add":
        return original + p["amount"]
    if spec.kind == "noise":
        return original + rng.normal(0.0, p["sigma"], original.size)
    if spec.kind == "ramp_hold":
        frac = np.minimum(elapsed / (p["ramp_hours"] * 3600.0), 1.0)
        return original + p["delta"] * frac
    if spec.kind == "scale":
        return original * p["factor"]
    if spec.kind == "hold":
        finite = original[np.isfinite(original)]
        held = np.full(original.shape, finite[0] if finite.size else np.nan)
        sigma = p.get("sigma", 0.0)
        if sigma > 0:
            steps = np.round(rng.normal(0.0, sigma, original.size) / resolution)
            held = np.round(held + steps * resolution, _STEP_DECIMALS)
        return held
    raise ValueError(f"unknown fault kind {spec.kind!r}")


def inject(
    frame: pd.DataFrame, events: Iterable[FaultEvent], *, seed: int
) -> tuple[pd.DataFrame, InjectionReport]:
    """Apply ``events`` to a copy of ``frame``; return it and the per-event report."""
    events = list(events)
    out = frame.copy()
    ts = timestamps(frame)
    ts_ns = ts.to_numpy(dtype="datetime64[ns]").astype("int64")
    hours = ts.dt.hour.to_numpy()
    bands: dict[str, pd.DataFrame] = {}
    resolutions: dict[str, float] = {}
    reports: list[EventReport] = []

    for event in events:
        spec = fault_spec(event.family, event.variant)
        col = column_for(frame, spec.channel)
        onset_ns, end_ns = pd.Timestamp(event.onset).value, pd.Timestamp(event.end).value
        idx = np.flatnonzero((ts_ns >= onset_ns) & (ts_ns < end_ns))
        original = frame[col].to_numpy(dtype="float64")[idx]
        n_samples = int(np.isfinite(original).sum())
        if idx.size == 0 or n_samples == 0:
            reports.append(EventReport(event, 0, 0, False))
            continue

        resolution = None
        if spec.kind == "hold" and spec.params.get("sigma", 0.0) > 0:
            if spec.channel not in resolutions:
                resolutions[spec.channel] = channel_resolution(frame, spec.channel)
            resolution = resolutions[spec.channel]

        elapsed = (ts_ns[idx] - onset_ns) / 1e9
        edited = _edit(spec, original, elapsed, _event_rng(seed, event), resolution)

        if spec.clip == "band":
            if spec.channel not in bands:
                bands[spec.channel] = clean_hour_band(frame, spec.channel)
            band = bands[spec.channel]
            lo = band["p01"].to_numpy()[hours[idx]]
            hi = band["p99"].to_numpy()[hours[idx]]
            if np.isnan(lo).any() or np.isnan(hi).any():
                raise ValueError(f"no clean-week band for {spec.channel!r} at some hour of {event}")
            clipped_values = np.clip(edited, lo, hi)
        elif spec.clip == "oob":
            lo, hi = OOB_LIMITS[spec.channel]
            clipped_values = np.clip(edited, lo, hi)
        else:
            clipped_values = edited

        finite = np.isfinite(edited)
        n_clipped = int((np.abs(clipped_values - edited)[finite] > 1e-12).sum())
        out.loc[out.index[idx], col] = clipped_values
        reports.append(
            EventReport(event, n_samples, n_clipped, n_clipped > WEAKENED_SHARE * n_samples)
        )

    return out, InjectionReport(int(seed), tuple(reports))
