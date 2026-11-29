"""Setpoint-aware SCADA anomaly rules for greenhouse climate control.

Replaces static 20–30 °C “normal band” checks with climate-computer
setpoint tracking, RH / humidity-deficit dehumidification rules,
crop–air thermal divergence, and multi-hour sensor flatline detection.

All thresholds are sourced from ``src.config`` (no magic numbers).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import numpy as np

from src.config import (
    DEHUMID_HD_CRIT_G_M3,
    FLATLINE_IDENTICAL_STEPS,
    FLATLINE_VARIANCE_EPS,
    FLATLINE_VARIANCE_WINDOW,
    MEASURED_HD_COLUMN_ALIASES,
    OUTDOOR_TEMP_COLUMN_ALIASES,
    OVERHEAT_OUTDOOR_TEMP_C,
    OVERHEAT_SOLAR_WM2,
    PLANT_TEMP_COLUMN_ALIASES,
    RH_ABSOLUTE_MAX_PERCENT,
    RH_CRIT_PERCENT,
    RH_PLAUSIBLE_RANGE_PERCENT,
    SETPOINT_COLUMN_ALIASES,
    SETPOINT_TEMP_DELTA_C,
    SOLAR_COLUMN_ALIASES,
    THERMAL_DIVERGENCE_CRIT_C,
    THERMAL_DIVERGENCE_SEVERE_C,
    VENTILATION_SETPOINT_COLUMN_ALIASES,
)
from src.models.psychrometric_validator import calculate_humidity_deficit

# Canonical anomaly_type values (operator-facing schema).
UNDER_HEATING = "UNDER_HEATING"
OVER_HEATING = "OVER_HEATING"
DEHUMIDIFICATION_FAILURE = "DEHUMIDIFICATION_FAILURE"
HUMIDITY_SATURATION_RISK = "HUMIDITY_SATURATION_RISK"
THERMAL_DIVERGENCE = "THERMAL_DIVERGENCE"
SENSOR_FLATLINE = "SENSOR_FLATLINE"


@dataclass(frozen=True)
class ScadaAnomalyRecord:
    """One setpoint-aware / microclimate / sensor-health finding."""

    timestamp: str
    anomaly_type: str
    score: float
    affected_sensors: List[str]
    observed_values: Dict[str, float]
    reasoning: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "anomaly_type": self.anomaly_type,
            "score": float(self.score),
            "affected_sensors": list(self.affected_sensors),
            "observed_values": dict(self.observed_values),
            "reasoning": self.reasoning,
        }


@dataclass
class ClimateContext:
    """Optional climate-computer / microclimate scalars for the latest step.

    ``t_setpoint`` is the heating air setpoint (under-heating reference);
    ``t_vent_setpoint`` is the ventilation air setpoint (over-heating
    reference). Air between the two is normal control.
    """

    t_setpoint: Optional[float] = None
    t_vent_setpoint: Optional[float] = None
    t_plant: Optional[float] = None
    t_outdoor: Optional[float] = None
    i_solar: Optional[float] = None
    measured_hd: Optional[float] = None
    # Optional full series for flatline on plant canopy.
    t_plant_series: Optional[np.ndarray] = field(default=None, repr=False)


def _alias_lookup(mapping: Mapping[str, Any], aliases: Sequence[str]) -> Optional[float]:
    lowered = {str(k).lower(): v for k, v in mapping.items()}
    for alias in aliases:
        if alias.lower() not in lowered:
            continue
        raw = lowered[alias.lower()]
        try:
            value = float(raw)
        except (TypeError, ValueError):
            continue
        if np.isfinite(value):
            return value
    return None


def climate_context_from_mapping(mapping: Optional[Mapping[str, Any]]) -> ClimateContext:
    """Build a :class:`ClimateContext` from a raw reading / extras dict."""
    if not mapping:
        return ClimateContext()
    return ClimateContext(
        t_setpoint=_alias_lookup(mapping, SETPOINT_COLUMN_ALIASES),
        t_vent_setpoint=_alias_lookup(mapping, VENTILATION_SETPOINT_COLUMN_ALIASES),
        t_plant=_alias_lookup(mapping, PLANT_TEMP_COLUMN_ALIASES),
        t_outdoor=_alias_lookup(mapping, OUTDOOR_TEMP_COLUMN_ALIASES),
        i_solar=_alias_lookup(mapping, SOLAR_COLUMN_ALIASES),
        measured_hd=_alias_lookup(mapping, MEASURED_HD_COLUMN_ALIASES),
    )


def humidity_reasoning_text(rh: Optional[float]) -> str:
    """Natural-language RH phrase from a *physical* relative humidity.

    Two callers share this formatter, so it guards its own input rather
    than trusting them: a value outside ``RH_PLAUSIBLE_RANGE_PERCENT`` is
    not RH in percent (normalized model input reads as 0–1.7) and must not
    be quoted to an operator. Never claims 'at maximum' below
    ``RH_ABSOLUTE_MAX_PERCENT``.
    """
    if not _is_plausible_rh(rh):
        return "Humidity reading unavailable"
    if rh >= RH_ABSOLUTE_MAX_PERCENT:
        return f"Humidity at maximum ({rh:.1f}%)"
    return f"Humidity at {rh:.1f}%"


def _is_plausible_rh(rh: Optional[float]) -> bool:
    """True when ``rh`` can be quoted as a physical relative humidity."""
    if rh is None:
        return False
    value = float(rh)
    if not np.isfinite(value):
        return False
    low, high = RH_PLAUSIBLE_RANGE_PERCENT
    return low <= value <= high


def _finite_or_none(value: Optional[float]) -> Optional[float]:
    """``value`` as a float when it is a finite number, else ``None``."""
    if value is None:
        return None
    out = float(value)
    return out if np.isfinite(out) else None


def _clamp01(x: float) -> float:
    return float(max(0.0, min(1.0, x)))


def _is_flatline(
    series: np.ndarray,
    *,
    window: int,
    identical_steps: int,
    eps: float = FLATLINE_VARIANCE_EPS,
) -> bool:
    """True when recent samples are flat within ``eps`` (frozen SCADA signal).

    Prefers ``identical_steps`` consecutive near-equals when the series is
    long enough (≈2 h at 5-min). Shorter pipeline windows (e.g. SEQ_LEN=20)
    still alarm when the *entire* available history is flat and at least
    ``window`` samples long.

    Exact ``== 0`` misses a channel that is constant in physical units but
    picks up a normalize/denormalize residual. ``eps`` (default 1e-4) treats
    that residual as flat: peak-to-peak above ``eps`` is not flat, and the
    rolling variance must sit at or below ``eps²``.
    """
    if series.size < window:
        return False
    if not np.isfinite(series).all():
        return False
    if eps < 0.0:
        raise ValueError(f"eps must be >= 0, got {eps}")
    required = identical_steps if series.size >= identical_steps else series.size
    tail = series[-required:]
    if float(np.ptp(tail)) > eps:
        return False
    var_window = series[-window:]
    return float(np.var(var_window)) <= eps * eps


class SetpointAwareScadaDetector:
    """Evaluate setpoint, RH, microclimate, and flatline rules on one sequence.

    ``sequence`` is denormalized physical units with columns
    ``[temperature, humidity, co2, light]`` (extra columns ignored).
    """

    def detect(
        self,
        sequence: np.ndarray,
        *,
        context: Optional[ClimateContext] = None,
        timestamp: Optional[datetime] = None,
    ) -> List[ScadaAnomalyRecord]:
        if sequence.ndim != 2 or sequence.shape[1] < 2:
            raise ValueError(
                f"Expected (seq_len, ≥2) denormalized array, got {sequence.shape}"
            )
        ctx = context or ClimateContext()
        ts = (timestamp or datetime.now(timezone.utc)).astimezone(timezone.utc)
        ts_iso = ts.isoformat().replace("+00:00", "Z")

        t_gh = float(sequence[-1, 0])
        rh = float(sequence[-1, 1])
        findings: List[ScadaAnomalyRecord] = []

        findings.extend(self._temperature_rules(t_gh, ctx, ts_iso))
        findings.extend(self._humidity_rules(t_gh, rh, ts_iso))
        findings.extend(self._thermal_divergence(t_gh, ctx, ts_iso))
        findings.extend(self._flatline_rules(sequence, ctx, ts_iso))
        return findings

    def _temperature_rules(
        self, t_gh: float, ctx: ClimateContext, ts_iso: str
    ) -> List[ScadaAnomalyRecord]:
        """Under-heating vs the heating setpoint, over-heating vs the ventilation setpoint.

        Each check needs its own reference. With only a heating setpoint the
        over-heating check does not run: air above the heating setpoint is
        the normal dead band (heating off, vents not yet open), so using it
        as the upper reference would flag every warm night and sunny hour.
        """
        out: List[ScadaAnomalyRecord] = []
        heat_sp = _finite_or_none(ctx.t_setpoint)
        if heat_sp is not None:
            deficit = heat_sp - t_gh
            if deficit > SETPOINT_TEMP_DELTA_C:
                out.append(
                    ScadaAnomalyRecord(
                        timestamp=ts_iso,
                        anomaly_type=UNDER_HEATING,
                        score=_clamp01(deficit / (SETPOINT_TEMP_DELTA_C * 3.0)),
                        affected_sensors=["temperature"],
                        observed_values={"T_gh": t_gh, "T_setpoint": heat_sp},
                        reasoning=(
                            f"Under-heating: greenhouse air {t_gh:.1f}°C is "
                            f"{deficit:.1f}°C below heating setpoint {heat_sp:.1f}°C "
                            f"(margin {SETPOINT_TEMP_DELTA_C:.1f}°C)."
                        ),
                    )
                )

        vent_sp = _finite_or_none(ctx.t_vent_setpoint)
        if vent_sp is None:
            return out
        excess = t_gh - vent_sp
        if excess <= SETPOINT_TEMP_DELTA_C:
            return out
        # Excess is explained when EITHER solar radiation or outdoor
        # temperature alone accounts for it. When both values are missing
        # neither condition is true and the rule can still fire.
        solar_driven = (
            (ctx.i_solar is not None and ctx.i_solar > OVERHEAT_SOLAR_WM2)
            or (ctx.t_outdoor is not None and ctx.t_outdoor > OVERHEAT_OUTDOOR_TEMP_C)
        )
        if solar_driven:
            return out
        observed: Dict[str, float] = {"T_gh": t_gh, "T_vent_setpoint": vent_sp}
        if ctx.t_outdoor is not None:
            observed["T_outdoor"] = float(ctx.t_outdoor)
        if ctx.i_solar is not None:
            observed["I_solar"] = float(ctx.i_solar)
        out.append(
            ScadaAnomalyRecord(
                timestamp=ts_iso,
                anomaly_type=OVER_HEATING,
                score=_clamp01(excess / (SETPOINT_TEMP_DELTA_C * 3.0)),
                affected_sensors=["temperature"],
                observed_values=observed,
                reasoning=(
                    f"Over-heating: greenhouse air {t_gh:.1f}°C is "
                    f"{excess:.1f}°C above ventilation setpoint {vent_sp:.1f}°C "
                    f"(margin {SETPOINT_TEMP_DELTA_C:.1f}°C) without solar or "
                    f"outdoor heat to explain it."
                ),
            )
        )
        return out

    def _humidity_rules(
        self, t_gh: float, rh: float, ts_iso: str
    ) -> List[ScadaAnomalyRecord]:
        if not np.isfinite(rh) or rh < RH_CRIT_PERCENT:
            return []
        try:
            hd = float(calculate_humidity_deficit(t_gh, rh))
        except ValueError:
            return []

        rh_phrase = humidity_reasoning_text(rh)
        observed = {"T_gh": t_gh, "RH": rh, "HD": hd}
        out: List[ScadaAnomalyRecord] = []

        # Always surface saturation risk when RH approaches dew-point.
        sat_score = _clamp01((rh - RH_CRIT_PERCENT) / (100.0 - RH_CRIT_PERCENT) + 0.4)
        out.append(
            ScadaAnomalyRecord(
                timestamp=ts_iso,
                anomaly_type=HUMIDITY_SATURATION_RISK,
                score=sat_score,
                affected_sensors=["humidity"],
                observed_values=observed,
                reasoning=(
                    f"{rh_phrase} (≥ {RH_CRIT_PERCENT:.0f}% critical) — "
                    f"moisture saturation risk near dew point."
                ),
            )
        )

        if hd <= DEHUMID_HD_CRIT_G_M3:
            fail_score = _clamp01(0.7 + (RH_CRIT_PERCENT - hd) * 0.01)
            out.append(
                ScadaAnomalyRecord(
                    timestamp=ts_iso,
                    anomaly_type=DEHUMIDIFICATION_FAILURE,
                    score=fail_score,
                    affected_sensors=["humidity"],
                    observed_values=observed,
                    reasoning=(
                        f"Dehumidification failure: {rh_phrase} with humidity "
                        f"deficit {hd:.2f} g/m³ ≤ {DEHUMID_HD_CRIT_G_M3:.1f} g/m³."
                    ),
                )
            )
        return out

    def _thermal_divergence(
        self, t_gh: float, ctx: ClimateContext, ts_iso: str
    ) -> List[ScadaAnomalyRecord]:
        if ctx.t_plant is None or not np.isfinite(ctx.t_plant):
            return []
        t_plant = float(ctx.t_plant)
        delta = abs(t_plant - t_gh)
        if delta <= THERMAL_DIVERGENCE_CRIT_C:
            return []
        severe = delta >= THERMAL_DIVERGENCE_SEVERE_C
        score = _clamp01(delta / THERMAL_DIVERGENCE_SEVERE_C)
        severity = "severe" if severe else "elevated"
        return [
            ScadaAnomalyRecord(
                timestamp=ts_iso,
                anomaly_type=THERMAL_DIVERGENCE,
                score=score,
                affected_sensors=["temperature", "plant_temp"],
                observed_values={"T_gh": t_gh, "T_plant": t_plant},
                reasoning=(
                    f"Thermal divergence ({severity}): |T_plant − T_gh| = "
                    f"{delta:.1f}°C (T_plant={t_plant:.1f}°C, T_gh={t_gh:.1f}°C); "
                    f"crit={THERMAL_DIVERGENCE_CRIT_C:.1f}°C."
                ),
            )
        ]

    def _flatline_rules(
        self,
        sequence: np.ndarray,
        ctx: ClimateContext,
        ts_iso: str,
    ) -> List[ScadaAnomalyRecord]:
        out: List[ScadaAnomalyRecord] = []
        channels = [
            ("temperature", sequence[:, 0], "T_gh"),
            ("humidity", sequence[:, 1], "RH"),
        ]
        if ctx.t_plant_series is not None and ctx.t_plant_series.size:
            channels.append(("plant_temp", np.asarray(ctx.t_plant_series, dtype=float), "T_plant"))
        elif ctx.t_plant is not None:
            # Single plant sample cannot prove flatline; skip.
            pass

        for sensor, series, value_key in channels:
            if not _is_flatline(
                series,
                window=FLATLINE_VARIANCE_WINDOW,
                identical_steps=FLATLINE_IDENTICAL_STEPS,
            ):
                continue
            last = float(series[-1])
            out.append(
                ScadaAnomalyRecord(
                    timestamp=ts_iso,
                    anomaly_type=SENSOR_FLATLINE,
                    score=1.0,
                    affected_sensors=[sensor],
                    observed_values={value_key: last},
                    reasoning=(
                        f"Sensor flatline anomaly: {sensor} constant at {last:.2f} "
                        f"for {min(series.size, FLATLINE_IDENTICAL_STEPS)} of "
                        f"{series.size} available samples "
                        f"(checked {min(series.size, FLATLINE_IDENTICAL_STEPS)}, "
                        f"threshold {FLATLINE_IDENTICAL_STEPS}); "
                        f"rolling variance over {FLATLINE_VARIANCE_WINDOW} "
                        f"≤ {FLATLINE_VARIANCE_EPS:g}²."
                    ),
                )
            )
        return out
