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

Pair-fault families (PR-13, ADR-030 §7, §9.2), kind ``add``, 12 h, two events
per clean week on RR-1's schedule:

=================  ===================  ================================
family             channel (quantity)   variants
=================  ===================  ================================
canopy_offset      canopy_temperature   ``plus_2``, ``plus_3`` (°C)
deficit_offset     humidity_deficit     ``plus_1``, ``plus_2`` (g/m³)
=================  ===================  ================================

The channel is the one the scratch inventory gives that quantity: it is found
in the ``site_channels`` rows (``SiteRunDetector.channel_rows``), never by a
column name (``channel_for_quantity``: an ``indoor_sensor`` row first, else the
first row with the quantity). A site without such a row gets no variant, and
``PAIR_FAULT_REASONS`` says why. An edited value is clipped into the channel's
clean per-hour 1st-99th percentile band (``faults.clean_hour_band`` of the frame
being edited, in ``evaluate`` the clean frame); each event reports its clipped
samples and is weakened when more than half of them were clipped (ADR-029 §3.1,
``faults.WEAKENED_SHARE``).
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

CANOPY_OFFSET = "canopy_offset"
DEFICIT_OFFSET = "deficit_offset"
PAIR_FAULT_HOURS = 12
INDOOR_ROLE = "indoor_sensor"
# family -> (inventory quantity, amounts added in the channel's unit)
PAIR_FAULTS: dict[str, tuple[str, tuple[float, ...]]] = {
    CANOPY_OFFSET: ("canopy_temperature", (2.0, 3.0)),
    DEFICIT_OFFSET: ("humidity_deficit", (1.0, 2.0)),
}
PAIR_FAMILIES: tuple[str, ...] = tuple(PAIR_FAULTS)

# The registry. ``channel_stuck`` is filled per site by ``register_channel_stuck``,
# the pair families by ``register_pair_faults`` (their channels come from the
# scratch database); empty until then.
PRODUCT_FAMILIES: dict[str, dict[str, FaultSpec]] = {CHANNEL_STUCK: {}, CANOPY_OFFSET: {}, DEFICIT_OFFSET: {}}
# Per pair family: why it has no variant at this site (None when it has).
PAIR_FAULT_REASONS: dict[str, str | None] = {}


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


def pair_variant(amount: float) -> str:
    return f"plus_{amount:g}"


def pair_variant_names(family: str) -> list[str]:
    """The variant names a pair family has when its quantity is present (fixed, site-independent)."""
    return [pair_variant(a) for a in PAIR_FAULTS[family][1]]


def channel_for_quantity(channel_rows: Iterable[dict], quantity: str) -> tuple[str | None, str | None]:
    """``(channel_key, None)`` of the inventory row with ``quantity``, or ``(None, reason)``.

    An ``indoor_sensor`` row is taken first; otherwise the first row with the
    quantity. Rows are ``site_channels`` descriptors (``channel_key``,
    ``role``, ``quantity``, ...); the key itself is never interpreted.
    """
    rows = [r for r in channel_rows if r.get("quantity") == quantity]
    if not rows:
        return None, f"missing: no site_channels row with quantity {quantity}"
    indoor = [r for r in rows if r.get("role") == INDOOR_ROLE]
    return str((indoor or rows)[0]["channel_key"]), None


def pair_fault_specs(channel_rows: Iterable[dict]) -> tuple[dict[str, dict[str, FaultSpec]], dict[str, str | None]]:
    """The pair-fault variants for a site's ``site_channels`` rows, and per family a reason when none."""
    rows = list(channel_rows)
    specs: dict[str, dict[str, FaultSpec]] = {}
    reasons: dict[str, str | None] = {}
    for family, (quantity, amounts) in PAIR_FAULTS.items():
        channel, reason = channel_for_quantity(rows, quantity)
        reasons[family] = reason
        specs[family] = {}
        if channel is None:
            continue
        for amount in amounts:
            name = pair_variant(amount)
            specs[family][name] = FaultSpec(
                family, name, channel, "add", pd.Timedelta(hours=PAIR_FAULT_HOURS),
                None, {"amount": float(amount)}, "band",
            )
    return specs, reasons


def register_pair_faults(channel_rows: Iterable[dict]) -> dict[str, dict[str, FaultSpec]]:
    """Fill ``PRODUCT_FAMILIES`` and ``PAIR_FAULT_REASONS`` for the pair families from ``site_channels`` rows."""
    specs, reasons = pair_fault_specs(channel_rows)
    PRODUCT_FAMILIES.update(specs)
    PAIR_FAULT_REASONS.clear()
    PAIR_FAULT_REASONS.update(reasons)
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
    """Apply product ``events`` to a copy of ``frame`` (``hold`` and ``add``; RR-1's edit and RNG).

    ``clip='band'`` clips the edited values into ``faults.clean_hour_band`` of
    ``frame`` and reports the clipped samples per event (weakened when more
    than ``faults.WEAKENED_SHARE`` of them were clipped).
    """
    events = list(events)
    out = frame.copy()
    ts = timestamps(frame)
    ts_ns = ts.to_numpy(dtype="datetime64[ns]").astype("int64")
    hours = ts.dt.hour.to_numpy()
    sigmas: dict[str, float] = {}
    resolutions: dict[str, float] = {}
    bands: dict[str, pd.DataFrame] = {}
    reports: list[EventReport] = []
    for event in events:
        spec = product_fault_spec(event.family, event.variant)
        if spec.kind not in ("hold", "add"):
            raise ValueError(f"product families support kinds 'hold' and 'add' only, got {spec.kind!r}")
        if spec.clip not in (None, "band"):
            raise ValueError(f"product families clip into the clean hour band or not at all, got {spec.clip!r}")
        col = column_for(frame, spec.channel)
        onset_ns, end_ns = pd.Timestamp(event.onset).value, pd.Timestamp(event.end).value
        idx = np.flatnonzero((ts_ns >= onset_ns) & (ts_ns < end_ns))
        original = frame[col].to_numpy(dtype="float64")[idx]
        n_samples = int(np.isfinite(original).sum())
        if idx.size == 0 or n_samples == 0:
            reports.append(EventReport(event, 0, 0, False))
            continue
        elapsed = (ts_ns[idx] - onset_ns) / 1e9
        if spec.kind == "hold":
            if spec.variant not in sigmas:
                sigmas[spec.variant] = jitter_sigma(frame, spec)
            sigma = sigmas[spec.variant]
            resolution = None
            if sigma > 0:
                if spec.channel not in resolutions:
                    resolutions[spec.channel] = rr1.channel_resolution(frame, spec.channel)
                resolution = resolutions[spec.channel]
            concrete = replace(spec, params={"sigma": sigma})
            edited = rr1._edit(concrete, original, elapsed, rr1._event_rng(seed, event), resolution)
        else:
            edited = rr1._edit(spec, original, elapsed, rr1._event_rng(seed, event), None)
        n_clipped = 0
        if spec.clip == "band":
            if spec.channel not in bands:
                bands[spec.channel] = rr1.clean_hour_band(frame, spec.channel)
            band = bands[spec.channel]
            lo = band["p01"].to_numpy()[hours[idx]]
            hi = band["p99"].to_numpy()[hours[idx]]
            if np.isnan(lo).any() or np.isnan(hi).any():
                raise ValueError(f"no clean-week band for {spec.channel!r} at some hour of {event}")
            clipped_values = np.clip(edited, lo, hi)
            finite = np.isfinite(edited)
            n_clipped = int((np.abs(clipped_values - edited)[finite] > 1e-12).sum())
            edited = clipped_values
        out.loc[out.index[idx], col] = edited
        reports.append(EventReport(event, n_samples, n_clipped, n_clipped > rr1.WEAKENED_SHARE * n_samples))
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
