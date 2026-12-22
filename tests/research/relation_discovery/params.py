"""Every fixed value of ADR-092, in one place (ADR-092 D10).

All values are typed from ADR-092 before any run on the tenant file. Later tasks
import this module and may not edit it: a change after a number was seen needs
Eugene's word and a new ADR (ADR-092 §9, ``.agents/rules/common.md`` rule 3).
"""

from __future__ import annotations

import math
from typing import Any

from src.config import DEFAULT_SEASON_MAP

# ADR-092 §3.1 item 4: the grid's sample interval; pre-registered, not tuned.
EXPECTED_INTERVAL_MINUTES = 5
# ADR-092 §3.2 (D3): the two periods, half-open [start, end), UTC; pre-registered, not tuned.
PERIODS = {
    "A": ("2026-01-01T00:00:00Z", "2026-07-02T00:00:00Z"),
    "B": ("2026-07-02T00:00:00Z", "2026-11-12T00:00:00Z"),
}
# ADR-092 §3.2: the product's month -> season map, imported and never copied; pre-registered, not tuned.
SEASON_MAP = DEFAULT_SEASON_MAP
# ADR-092 §3.2: the season strata; pre-registered, not tuned.
SEASONS = ("all", "winter", "summer")
# ADR-092 §3.2: the light strata; pre-registered, not tuned.
LIGHT_CONDITIONS = ("all", "day", "night")
# ADR-092 §3.1 item 5: plausibility range (low, high) per quantity, inclusive; pre-registered, not tuned.
PLAUSIBLE_RANGES = {
    "air_temperature": (-40.0, 80.0),
    "canopy_temperature": (-40.0, 80.0),
    "relative_humidity": (0.0, 100.0),
    "global_radiation": (0.0, 2000.0),
    "co2": (0.0, 5000.0),
    "pipe_temperature": (-10.0, 130.0),
    "heating_temperature_setpoint": (-10.0, 130.0),
    "ventilation_temperature_setpoint": (-10.0, 60.0),
    "vent_position": (0.0, 100.0),
    "screen_position": (0.0, 100.0),
    "humidity_deficit": (0.0, 60.0),
    "vapour_pressure_deficit": (0.0, 10.0),
    "wind_speed": (0.0, 60.0),
    "par": (0.0, 3000.0),
    "rain": (0.0, math.inf),
}
# ADR-092 §3.1 item 6: share of finite samples outside the range above which a unit is suspect; pre-registered, not tuned.
UNIT_SUSPECT_SHARE = 0.01
# ADR-092 §3.1 item 7: the only quantities the spike rule touches; pre-registered, not tuned.
SPIKE_QUANTITIES = (
    "air_temperature",
    "canopy_temperature",
    "relative_humidity",
    "humidity_deficit",
    "pipe_temperature",
)
# ADR-092 §3.1 item 7: spike threshold in robust SDs of first differences; pre-registered, not tuned.
SPIKE_FACTOR = 8.0
# ADR-092 §3.1 item 8: shortest fill-artefact run in samples (one hour); pre-registered, not tuned.
FILL_RUN_MIN_SAMPLES = 12
# ADR-092 §3.1 item 8: share of the checked channels that must be flat at once; pre-registered, not tuned.
FILL_SHARE = 0.5
# ADR-092 §3.2: fewest usable target samples of a cell at 5 minutes (seven days); pre-registered, not tuned.
MIN_STRATUM_SAMPLES = 2016
# ADR-092 §3.2: fewest usable target samples of a cell at 15 minutes (seven days); pre-registered, not tuned.
MIN_STRATUM_COARSE = 672
# ADR-092 §4.2: the coarse grid in minutes; pre-registered, not tuned.
COARSE_MINUTES = 15
# ADR-092 §4.2: finite samples a 15-minute block needs of its three; pre-registered, not tuned.
COARSE_MIN_FINITE = 2
# ADR-092 §4.1: largest lag scanned, minutes (6 h); pre-registered, not tuned.
LAG_MAX_MINUTES = 360
# ADR-092 §4.1: lag step of the fine scan, minutes; pre-registered, not tuned.
FINE_LAG_STEP_MINUTES = 5
# ADR-092 §4.1: quantile bins per variable for mutual information; pre-registered, not tuned.
MI_BINS = 8
# ADR-092 §4.2: quantile bins per variable for transfer entropy; pre-registered, not tuned.
TE_BINS = 4
# ADR-092 §4.2: Granger model orders in 15-minute steps; pre-registered, not tuned.
GRANGER_ORDERS = (1, 2, 4, 8, 12, 24)
# ADR-092 §4.3: roles that make a channel a controller channel; pre-registered, not tuned.
CONTROLLER_ROLES = ("setpoint", "actuator_state", "heating_circuit")
# ADR-092 §4.3: lags of the conditioning channels, minutes before t; pre-registered, not tuned.
CONDITIONING_LAGS_MINUTES = (0, 30, 60, 120)
# ADR-092 §4.3: lags of the driver in the controller-aware methods, minutes; pre-registered, not tuned.
CONDITIONAL_LAGS_MINUTES = (0, 15, 30, 60, 90, 120, 180, 240, 300, 360)
# ADR-092 §4.3: event size quantile of |15-minute change|; pre-registered, not tuned.
EVENT_QUANTILE = 0.95
# ADR-092 §4.3: event change window and response horizon step, minutes; pre-registered, not tuned.
EVENT_STEP_MINUTES = 15
# ADR-092 §4.3: shortest gap between two events, minutes; pre-registered, not tuned.
EVENT_MIN_GAP_MINUTES = 120
# ADR-092 §4.3: baseline window before an event, minutes; pre-registered, not tuned.
EVENT_PRE_MINUTES = 60
# ADR-092 §4.3: hour-of-day tolerance of a matched control time, minutes; pre-registered, not tuned.
EVENT_MATCH_MINUTES = 30
# ADR-092 §4.3: fewest events for a testable stratum; pre-registered, not tuned.
EVENT_MIN_COUNT = 10
# ADR-092 §4.5 (D5): number of day-shift surrogates; pre-registered, not tuned.
N_SURROGATES = 99
# ADR-092 §4.5 (D5): seed of the surrogate draws; pre-registered, not tuned.
SURROGATE_SEED = 20261216
# ADR-092 §4.5 (D5): Benjamini-Hochberg level per method and period; pre-registered, not tuned.
FDR_Q = 0.05
# ADR-092 §5.2 (D6): p_tail a cell needs in the other period to replicate; pre-registered, not tuned.
REPLICATION_P = 0.05
# ADR-092 §5.2 (D6): largest lag difference of a replicating cell, minutes; pre-registered, not tuned.
REPLICATION_LAG_TOL_MINUTES = 60
# ADR-092 §5.4 (D7): p_tail of a suggestive pair in one period; pre-registered, not tuned.
SUGGESTIVE_P = 0.01
# ADR-092 §5.3 (D7): smallest xcorr peak lag that reads as a lead, minutes; pre-registered, not tuned.
LEAD_MIN_MINUTES = 15
# ADR-092 §7 (D12): preflight estimate above which the person stops, hours; pre-registered, not tuned.
PREFLIGHT_MAX_HOURS = 12

# ADR-092 §5.6 (D8): the null site's shift rule, as text for the run's meta; pre-registered, not tuned.
NULL_SITE_SHIFT_RULE = "7 * (i + 1) + 3"


def null_site_shift_days(i: int) -> int:
    """Whole days the null site shifts the channel with sorted-key index ``i`` (ADR-092 §5.6); pre-registered, not tuned."""
    return 7 * (i + 1) + 3


_NAMES = (
    "EXPECTED_INTERVAL_MINUTES",
    "PERIODS",
    "SEASON_MAP",
    "SEASONS",
    "LIGHT_CONDITIONS",
    "PLAUSIBLE_RANGES",
    "UNIT_SUSPECT_SHARE",
    "SPIKE_QUANTITIES",
    "SPIKE_FACTOR",
    "FILL_RUN_MIN_SAMPLES",
    "FILL_SHARE",
    "MIN_STRATUM_SAMPLES",
    "MIN_STRATUM_COARSE",
    "COARSE_MINUTES",
    "COARSE_MIN_FINITE",
    "LAG_MAX_MINUTES",
    "FINE_LAG_STEP_MINUTES",
    "MI_BINS",
    "TE_BINS",
    "GRANGER_ORDERS",
    "CONTROLLER_ROLES",
    "CONDITIONING_LAGS_MINUTES",
    "CONDITIONAL_LAGS_MINUTES",
    "EVENT_QUANTILE",
    "EVENT_STEP_MINUTES",
    "EVENT_MIN_GAP_MINUTES",
    "EVENT_PRE_MINUTES",
    "EVENT_MATCH_MINUTES",
    "EVENT_MIN_COUNT",
    "N_SURROGATES",
    "SURROGATE_SEED",
    "FDR_Q",
    "REPLICATION_P",
    "REPLICATION_LAG_TOL_MINUTES",
    "SUGGESTIVE_P",
    "LEAD_MIN_MINUTES",
    "PREFLIGHT_MAX_HOURS",
    "NULL_SITE_SHIFT_RULE",
)


def _jsonable(value: Any) -> Any:
    """Tuples become lists; an infinite bound becomes None (strict JSON has no infinity)."""
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_jsonable(v) for v in value]
    if isinstance(value, float) and math.isinf(value):
        return None
    return value


def as_json() -> dict[str, Any]:
    """Every constant of this module as JSON-able data, for the run's meta.

    An unbounded side of a plausibility range is written as ``null``.
    """
    module = globals()
    return {name: _jsonable(module[name]) for name in _NAMES}
