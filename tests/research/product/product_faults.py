"""Product fault families: stuck on any channel the product binds (ADR-030 §9.2, §6).

A separate registry, ``PRODUCT_FAMILIES``, with the ``FaultSpec`` shape of
``tests/research/injection/faults.py``. Nothing is added to
``faults.FAMILIES``: RR-4 to RR-7 loop over that registry and their committed
reports are checked for completeness against it.

Family ``channel_stuck`` (kind ``hold``), one variant per channel and setting:

* channels: every channel bound by a ``stuck_tolerant`` row of
  ``site_detectors`` in the scratch database (``SiteRunDetector.bound_channels``),
  other than ``temperature`` and ``humidity``, which RR-1 already covers with
  ``temperature_stuck`` and ``humidity_stuck``. No typed channel list;
* hold the onset value for 8 h and for 24 h;
* jitter ``N(0, sigma)`` with ``sigma`` = 0, 0.5 and 1.0 times the channel's
  clean robust std of first differences (1.4826 * MAD of the differences of
  consecutive rows inside each of the 25 clean weeks, the statistic of the
  inventory noise floor, ADR-026 §4.2), each jittered value rounded to the
  channel's smallest non-zero step on the clean weeks
  (``faults.channel_resolution``), exactly as RR-1 rounds ``humidity_stuck``;
* no clipping: the channels have no ``OOB_LIMITS`` entry, and a held value
  plus a jitter of at most a few noise floors stays inside the clean range.

The spec stores the multiple (``sigma_factor``); ``inject_product`` turns it
into ``sigma`` from the frame it edits, which in ``evaluate`` is the clean
frame. Schedule (two events per clean week, the A.1 rotation) and the edit
itself (``faults._edit``) are RR-1's, unchanged; event randomness uses RR-1's
``_event_rng``. Variant names carry no ``:`` so ``--only family:variant`` works.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace

import numpy as np
import pandas as pd

from tests.research.injection import faults as rr1
from tests.research.injection.corpus import column_for, timestamps
from tests.research.injection.faults import EventReport, FaultEvent, FaultSpec, InjectionReport
from tests.research.injection.weeks import CLEAN_WEEKS, week_slice

CHANNEL_STUCK = "channel_stuck"
# Channels RR-1 already covers with temperature_stuck and humidity_stuck.
RR1_STUCK_CHANNELS: frozenset[str] = frozenset(
    spec.channel for fam in ("temperature_stuck", "humidity_stuck") for spec in rr1.FAMILIES[fam].values()
)
HOLD_HOURS: tuple[int, ...] = (8, 24)
SIGMA_FACTORS: tuple[float, ...] = (0.0, 0.5, 1.0)
_MAD_TO_STD = 1.4826

# The registry. ``channel_stuck`` is filled per site by ``register_channel_stuck``
# (its channels come from the scratch database); empty until then.
PRODUCT_FAMILIES: dict[str, dict[str, FaultSpec]] = {CHANNEL_STUCK: {}}


def channel_stuck_variant(channel: str, hours: int, factor: float) -> str:
    return f"{channel}_{hours}h_jitter_{factor:g}"


def channel_stuck_specs(channels: Iterable[str]) -> dict[str, FaultSpec]:
    """The ``channel_stuck`` variants for ``channels`` minus RR-1's two."""
    out: dict[str, FaultSpec] = {}
    for channel in channels:
        if channel in RR1_STUCK_CHANNELS:
            continue
        for hours in HOLD_HOURS:
            for factor in SIGMA_FACTORS:
                name = channel_stuck_variant(channel, hours, factor)
                out[name] = FaultSpec(
                    CHANNEL_STUCK, name, channel, "hold", pd.Timedelta(hours=hours),
                    None, {"sigma_factor": float(factor)}, None,
                )
    return out


def stuck_bound_channels(detector_rows: Iterable[dict]) -> list[str]:
    """Channels of the ``stuck_tolerant`` rows of ``site_detectors`` (a row's ``channels`` JSON)."""
    out: dict[str, None] = {}
    for row in detector_rows:
        if row.get("detector_id") != "stuck_tolerant":
            continue
        for c in row.get("channels") or []:
            out[str(c)] = None
    return list(out)


def register_channel_stuck(detector_rows: Iterable[dict]) -> dict[str, FaultSpec]:
    """Fill ``PRODUCT_FAMILIES['channel_stuck']`` from the scratch ``site_detectors`` rows."""
    specs = channel_stuck_specs(stuck_bound_channels(detector_rows))
    PRODUCT_FAMILIES[CHANNEL_STUCK] = specs
    return specs


def product_fault_spec(family: str, variant: str) -> FaultSpec:
    try:
        return PRODUCT_FAMILIES[family][variant]
    except KeyError:
        known = {f: sorted(v) for f, v in PRODUCT_FAMILIES.items()}
        raise KeyError(f"unknown product family variant {family!r}/{variant!r}; known: {known}") from None


def schedule_product_events(family: str, variant: str) -> list[FaultEvent]:
    """RR-1's schedule (two events per clean week, A.1 rotation) for a product variant."""
    spec = product_fault_spec(family, variant)
    events: list[FaultEvent] = []
    for i, week in enumerate(CLEAN_WEEKS):
        rotation = (rr1.ONSET_HOURS[i % len(rr1.ONSET_HOURS)], rr1.ONSET_HOURS[(i + 3) % len(rr1.ONSET_HOURS)])
        for day, rotated_hour in zip(rr1.EVENT_DAYS, rotation):
            hour = spec.fixed_hour if spec.fixed_hour is not None else rotated_hour
            onset = rr1.week_start(week) + pd.Timedelta(days=day - 1, hours=hour)
            events.append(FaultEvent(family, variant, week, onset, onset + spec.duration, (spec.channel,)))
    return events


def clean_diff_robust_std(frame: pd.DataFrame, channel: str) -> float:
    """1.4826 * MAD of the first differences of ``channel`` inside each clean week."""
    col = column_for(frame, channel)
    diffs = []
    for k in CLEAN_WEEKS:
        values = week_slice(frame, k)[col].to_numpy(dtype="float64")
        values = values[np.isfinite(values)]
        if values.size > 1:
            diffs.append(np.diff(values))
    if not diffs:
        raise ValueError(f"channel {channel!r} has no clean-week differences")
    d = np.concatenate(diffs)
    return float(_MAD_TO_STD * np.median(np.abs(d - np.median(d))))


def jitter_sigma(frame: pd.DataFrame, spec: FaultSpec) -> float:
    """``sigma_factor`` times the channel's clean robust std of first differences."""
    factor = float(spec.params.get("sigma_factor", 0.0))
    return 0.0 if factor == 0.0 else factor * clean_diff_robust_std(frame, spec.channel)


def inject_product(
    frame: pd.DataFrame, events: Iterable[FaultEvent], *, seed: int
) -> tuple[pd.DataFrame, InjectionReport]:
    """Apply product ``events`` to a copy of ``frame`` (``hold`` only; RR-1's edit and RNG)."""
    events = list(events)
    out = frame.copy()
    ts_ns = timestamps(frame).to_numpy(dtype="datetime64[ns]").astype("int64")
    sigmas: dict[str, float] = {}
    resolutions: dict[str, float] = {}
    reports: list[EventReport] = []
    for event in events:
        spec = product_fault_spec(event.family, event.variant)
        if spec.kind != "hold":
            raise ValueError(f"product families support kind 'hold' only, got {spec.kind!r}")
        col = column_for(frame, spec.channel)
        onset_ns, end_ns = pd.Timestamp(event.onset).value, pd.Timestamp(event.end).value
        idx = np.flatnonzero((ts_ns >= onset_ns) & (ts_ns < end_ns))
        original = frame[col].to_numpy(dtype="float64")[idx]
        n_samples = int(np.isfinite(original).sum())
        if idx.size == 0 or n_samples == 0:
            reports.append(EventReport(event, 0, 0, False))
            continue
        if spec.variant not in sigmas:
            sigmas[spec.variant] = jitter_sigma(frame, spec)
        sigma = sigmas[spec.variant]
        resolution = None
        if sigma > 0:
            if spec.channel not in resolutions:
                resolutions[spec.channel] = rr1.channel_resolution(frame, spec.channel)
            resolution = resolutions[spec.channel]
        concrete = replace(spec, params={"sigma": sigma})
        edited = rr1._edit(concrete, original, (ts_ns[idx] - onset_ns) / 1e9, rr1._event_rng(seed, event), resolution)
        out.loc[out.index[idx], col] = edited
        reports.append(EventReport(event, n_samples, 0, False))
    return out, InjectionReport(int(seed), tuple(reports))


def product_variants(families: Sequence) -> list[tuple[str, str]]:
    """Family names expand to all their product variants; ``(family, variant)`` pairs are checked."""
    out: list[tuple[str, str]] = []
    for item in families:
        if isinstance(item, str):
            out.extend((item, v) for v in PRODUCT_FAMILIES[item])
        else:
            family, variant = item
            product_fault_spec(family, variant)
            out.append((family, variant))
    return out
