"""Pair checks: psychrometric, air vs canopy temperature, redundant pair (ADR-030 §7).

One form for all three: a residual between two readings of the same physical
thing, run through the shared persistent-residual rule of ``residual_rule.py``
(PR-8):

    residual series -> per-hour scale from out-of-fold clean residuals
    -> ``persistent_alerts`` -> episodes.

``calibrate`` chooses, on clean data only, the window ``L`` from
``RESIDUAL_RULE_WINDOW_MINUTES`` and ``k`` from ``calibrate_k``: the shortest
window for which some ``k`` meets the alert budget. If none does, params say
``usable: False`` with the reason.

Channels are bound by inventory role and quantity (``selection.by_quantity``,
usable statuses only); no channel is chosen by its key. A missing channel is an
``Inactive`` entry with the ADR-016 §3.2 reason, never an error.

A pair check cannot say which probe is wrong: an episode lists every bound
channel and its evidence carries the verdict word ``pair``.

Physical model layer (ADR-101 section 3.5.1): the psychrometric check
(``pair_psychrometric``) is the implementation of relation PH-1, and the
air-canopy check (``pair_air_canopy``) is the implementation of relation PH-3;
both are taxonomy type ``physics_inconsistency``. The redundant-pair check is
taxonomy type ``pair_divergence``. Do not build PH-1 or PH-3 a second time
(ADR-101 sections 3.5.5 and 6 R1).

This module is the one implementation of PH-1 and does not use the fixed
tolerance of ``validate_row`` (``PSYCHROMETRIC_HD_TOLERANCE``);
``THERMAL_DIVERGENCE`` is a separate fixed rule this module does not change.
Event time only: no clock is read.

Rule MG1 (ADR-101 section 11.12): after detection, the episodes one binding's
``detect`` returns are joined into one when the next starts not later than one
day cycle (the period of the hour-of-day table) after the chain's latest end and
was found under the same band; calibration still counts the pieces. Stored
episodes are continued across runs for the same cycle (``continued_from``).
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from itertools import combinations
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from src.config import (
    DRIFT_WATCH_PHYSICS_DERIVED_SIGMA_CEIL,
    RESIDUAL_RULE_K_GRID,
    RESIDUAL_RULE_MAD_TO_SIGMA,
    RESIDUAL_RULE_SHARE,
    RESIDUAL_RULE_WINDOW_MINUTES,
    SITE_DETECTOR_MIN_CLEAN_WEEKS,
)
from src.models.psychrometric_validator import calculate_humidity_deficit
from src.models.site_detection.budget import budget_stats
from src.models.site_detection import site_context
from src.models.site_detection.contracts import Bound, ChannelBinding, Episode, Inactive, PlanEntry, SiteContext
from src.models.site_detection.residual_rule import (
    calibrate_k,
    episodes_from_alerts,
    hour_scale,
    out_of_fold_z,
    persistent_alerts,
    regime_scale,
    standardise,
)
from src.models.site_detection.selection import (
    by_quantity,
    calibrating_reason,
    missing_reason,
    status_reason,
    usable,
)

# ADR-016 §2.2 vocabulary (role and quantity values of the channel inventory).
ROLE_INDOOR = "indoor_sensor"
Q_AIR_T = "air_temperature"
Q_RH = "relative_humidity"
Q_HD = "humidity_deficit"
Q_CANOPY_T = "canopy_temperature"

# Verdict word in every pair-check episode: the check cannot say which probe
# of the pair is wrong (ADR-030 §7).
PAIR_VERDICT = "pair"

DERIVED_REASON = "derived: humidity deficit is computed from temperature and humidity"
REDUNDANT_MISSING_REASON = f"missing: second {ROLE_INDOOR} of one quantity"

_HOURS = range(24)

# Rule MG1's gap: the period of the rule's own hour-of-day standardisation, one
# hour per bucket of ``_HOURS`` (ADR-101 section 11.12.2 D43). Not a tuned value.
_DAY_CYCLE = pd.Timedelta(hours=len(_HOURS))
_ONE_HOUR = pd.Timedelta(hours=1)

# Regime words of ``pair_air_canopy`` with a day window (ADR-048 D3).
REGIME_DAY = "day"
REGIME_NIGHT = "night"

ScaleFn = Callable[[Mapping[Any, pd.Series]], pd.DataFrame]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _column(frame: pd.DataFrame, key: str) -> pd.Series:
    """Channel ``key`` of ``frame`` as float on a sorted UTC index (all NaN when absent)."""
    idx = pd.DatetimeIndex(pd.to_datetime(frame.index, utc=True))
    if key in frame.columns:
        values = pd.to_numeric(frame[key], errors="coerce").to_numpy(dtype="float64")
    else:
        values = np.full(len(frame), np.nan)
    s = pd.Series(values, index=idx).sort_index()
    return s[~s.index.duplicated(keep="first")]


def _robust_std(values: np.ndarray) -> float:
    v = values[np.isfinite(values)]
    if v.size == 0:
        return float("nan")
    return float(RESIDUAL_RULE_MAD_TO_SIGMA * np.median(np.abs(v - np.median(v))))


def _humidity_deficit_series(t_air: np.ndarray, rh: np.ndarray) -> np.ndarray:
    """``calculate_humidity_deficit`` per row; NaN where an input is NaN or the function raises."""
    out = np.full(t_air.shape, np.nan)
    ok = np.isfinite(t_air) & np.isfinite(rh)
    for i in np.flatnonzero(ok):
        try:
            out[i] = calculate_humidity_deficit(float(t_air[i]), float(rh[i]))
        except (ValueError, ArithmeticError):
            out[i] = np.nan
    return out


def _scale_to_params(scale: pd.DataFrame) -> Dict[str, Dict[str, float]]:
    return {
        "centre": {str(h): float(scale.at[h, "centre"]) for h in _HOURS},
        "scale": {str(h): float(scale.at[h, "scale"]) for h in _HOURS},
    }


def _scale_from_params(params: Mapping[str, Any]) -> pd.DataFrame:
    hs = params["hour_scale"]
    return pd.DataFrame(
        {
            "centre": [float(hs["centre"][str(h)]) for h in _HOURS],
            "scale": [float(hs["scale"][str(h)]) for h in _HOURS],
        },
        index=pd.Index(list(_HOURS), name="hour"),
    )


def _absent_reason(bindings: Sequence[ChannelBinding], role: str, quantity: str) -> str:
    """Reason for a quantity with no usable channel: status of a present channel, else missing."""
    for b in bindings:
        if b.role == role and b.quantity == quantity:
            return status_reason(b)
    return missing_reason(role, quantity)


def _plan_by_location(
    detector_id: str, bindings: Sequence[ChannelBinding], quantities: Sequence[str]
) -> List[PlanEntry]:
    """One Bound per location holding a usable indoor channel of every quantity.

    Channels are ordered as ``quantities``; within one location and quantity
    the first channel of the inventory is taken. When no location holds all
    quantities, one Inactive for the site with the reason of the first
    quantity that has no usable channel (``channel <key> is <status>`` when a
    channel exists but is not usable, else ``missing: <role>/<quantity>``).
    """
    found = {q: by_quantity(bindings, ROLE_INDOOR, q) for q in quantities}
    for q in quantities:
        if not found[q]:
            return [Inactive(detector_id, _absent_reason(bindings, ROLE_INDOOR, q))]
    locations: "OrderedDict[Any, Dict[str, str]]" = OrderedDict()
    for q in quantities:
        for b in found[q]:
            locations.setdefault(b.location, {}).setdefault(q, b.channel_key)
    plan: List[PlanEntry] = []
    for chans in locations.values():
        if all(q in chans for q in quantities):
            keys = tuple(chans[q] for q in quantities)
            plan.append(Bound("|".join(keys), keys))
    if plan:
        return plan
    # Every quantity exists, but never all in one location: report the first
    # quantity missing at the location of the first channel of the first one
    # (that location lacks at least one, or it would have given a Bound).
    first = locations[found[quantities[0]][0].location]
    lacking = next(q for q in quantities if q not in first)
    return [Inactive(detector_id, missing_reason(ROLE_INDOOR, lacking))]


# ---------------------------------------------------------------------------
# display-only view of the residual (ADR-099 D4)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ResidualView:
    """The residual of a pair check with its clean band, for display only (ADR-099 D4).

    ``frame`` is indexed by UTC timestamp with the float columns ``residual``,
    ``centre``, ``scale``, ``lower`` and ``upper`` (``centre -/+ k * scale``).
    ``k``, ``window_minutes`` and ``share`` are those of the params the view
    was drawn with. Detection and evidence never read it.
    """

    frame: pd.DataFrame
    k: float
    window_minutes: float
    share: float


# ---------------------------------------------------------------------------
# rule MG1: join the pieces of one event (ADR-101 section 11.12)
# ---------------------------------------------------------------------------

# Evidence keys of the band a piece was found under (ADR-101 section 11.12.3);
# the Episode's ``shadow_only`` completes it.
_BAND_KEYS: Tuple[str, ...] = ("k", "window_minutes", "season", "calibration")
# Evidence values a joined episode takes as the sample-weighted mean of its pieces (D49).
_WEIGHTED_KEYS: Tuple[str, ...] = ("residual_mean", "share_beyond_k")
_WEIGHTED_BAND_KEYS: Tuple[str, ...] = ("median", "scale")
_ABSENT = object()

SamePeriod = Callable[[Episode, Episode], bool]


def _band(ep: Episode) -> Tuple[Any, ...]:
    """(k, window_minutes, season, calibration, shadow_only) of ``ep``; an absent key equals an absent key only."""
    evidence = ep.evidence or {}
    return tuple(evidence.get(key, _ABSENT) for key in _BAND_KEYS) + (bool(ep.shadow_only),)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _weighted_mean(values: Sequence[Any], weights: Sequence[int]) -> Optional[float]:
    """Mean of the numeric ``values`` weighted by ``weights``; None when none is numeric or the weights sum to 0."""
    pairs = [(float(v), float(w)) for v, w in zip(values, weights) if _is_number(v)]
    total = sum(w for _, w in pairs)
    if not pairs or total <= 0:
        return None
    return float(sum(v * w for v, w in pairs) / total)


def _joined(pieces: Sequence[Episode]) -> Episode:
    """One Episode for a chain of two or more pieces (ADR-101 section 11.12.2 D49); no input is mutated."""
    first, last = pieces[0], pieces[-1]
    evs = [p.evidence or {} for p in pieces]
    counts = [int(ev.get("sample_count") or 0) for ev in evs]
    durations = [float(ev["duration_hours"]) for ev in evs if _is_number(ev.get("duration_hours"))]
    last_duration = evs[-1].get("duration_hours")

    evidence: Dict[str, Any] = dict(evs[0])
    span = (pd.Timestamp(last.onset) - pd.Timestamp(first.onset)) / _ONE_HOUR
    evidence["duration_hours"] = float(span + (float(last_duration) if _is_number(last_duration) else 0.0))
    evidence["sample_count"] = int(sum(counts))
    for key in _WEIGHTED_KEYS:
        evidence[key] = _weighted_mean([ev.get(key) for ev in evs], counts)
    first_band = evs[0].get("clean_band")
    if isinstance(first_band, Mapping):
        band = dict(first_band)
        for key in _WEIGHTED_BAND_KEYS:
            band[key] = _weighted_mean(
                [ev["clean_band"].get(key) if isinstance(ev.get("clean_band"), Mapping) else None for ev in evs],
                counts,
            )
        evidence["clean_band"] = band
    evidence["pieces"] = len(pieces)
    evidence["active_hours"] = float(sum(durations))
    return replace(
        first,
        end=None if last.ongoing else last.end,
        ongoing=bool(last.ongoing),
        evidence=evidence,
    )


def join_day_cycle(episodes: Sequence[Episode], *, same_period: Optional[SamePeriod] = None) -> List[Episode]:
    """Rule MG1 (ADR-101 section 11.12.3): the episodes of one binding with the pieces of one event joined.

    Taken in order of onset, the next episode B joins the chain when
    ``B.onset <= chain end + _DAY_CYCLE`` (the chain end is the latest end of
    its pieces; an ongoing piece is always last), B's band (``_band``) equals
    that of the chain's last piece, and ``same_period(last piece, B)`` is true
    when given. A chain of one piece is returned as the same object; a chain
    of two or more is one Episode by ``_joined``. Pure: no input is mutated.
    """
    ordered = sorted(episodes, key=lambda ep: pd.Timestamp(ep.onset))
    chains: List[List[Episode]] = []
    chain_end: Optional[pd.Timestamp] = None
    for ep in ordered:
        if chains and chain_end is not None:
            last = chains[-1][-1]
            if (
                pd.Timestamp(ep.onset) <= chain_end + _DAY_CYCLE
                and _band(ep) == _band(last)
                and (same_period is None or same_period(last, ep))
            ):
                chains[-1].append(ep)
                chain_end = None if ep.end is None else max(chain_end, pd.Timestamp(ep.end))
                continue
        chains.append([ep])
        chain_end = None if ep.end is None else pd.Timestamp(ep.end)
    return [chain[0] if len(chain) == 1 else _joined(chain) for chain in chains]


# ---------------------------------------------------------------------------
# shared detector body
# ---------------------------------------------------------------------------


class _PairCheck:
    """Residual -> hour scale -> persistent rule -> episodes (ADR-030 §7)."""

    detector_id = ""
    lookback_hours: float = float(max(RESIDUAL_RULE_WINDOW_MINUTES)) / 60.0
    # The residual in role and quantity words, never a channel key (ADR-099 D4).
    residual_formula: str = ""
    # Rule MG1 across runs (ADR-101 section 11.12.2 D46): the runner extends a
    # stored episode when the new one starts within one day cycle of it.
    continues_episodes = True
    episode_gap_hours: float = float(len(_HOURS))

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:  # pragma: no cover - abstract
        raise NotImplementedError

    def residual(self, bound: Bound, frame: pd.DataFrame) -> pd.Series:  # pragma: no cover - abstract
        raise NotImplementedError

    def _unusable_from_clean(self, clean_residuals: Mapping[Any, pd.Series]) -> Optional[Dict[str, Any]]:
        """Hook: params that declare the check unusable before the rule is calibrated."""
        return None

    # -- calibrate ---------------------------------------------------------

    def calibrate(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
        """Choose (window, k) on clean weeks only; the per-hour scale is stored in params."""
        return self._calibrate_weeks(bound, clean_frames_by_week)

    def _clean_residuals(self, bound: Bound, clean_frames_by_week: Mapping[Any, pd.DataFrame]) -> Dict[Any, pd.Series]:
        """The residual of every clean week that has a finite one, weeks sorted by str."""
        residuals: Dict[Any, pd.Series] = {}
        for week in sorted(clean_frames_by_week, key=str):
            r = self.residual(bound, clean_frames_by_week[week])
            if np.isfinite(r.to_numpy()).any():
                residuals[week] = r
        return residuals

    def _calibrate_weeks(
        self,
        bound: Bound,
        clean_frames_by_week: Mapping[Any, pd.DataFrame],
        scale_fn: ScaleFn = hour_scale,
    ) -> Dict[str, Any]:
        """Today's calibration of one set of weeks; ``scale_fn`` builds the out-of-fold and stored scale."""
        residuals = self._clean_residuals(bound, clean_frames_by_week)
        n_weeks = len(residuals)
        if n_weeks < SITE_DETECTOR_MIN_CLEAN_WEEKS:
            return {"usable": False, "reason": calibrating_reason(n_weeks, SITE_DETECTOR_MIN_CLEAN_WEEKS)}

        pooled = np.concatenate([r.to_numpy() for r in residuals.values()])
        base: Dict[str, Any] = {"weeks": n_weeks, "residual_robust_std": _robust_std(pooled)}
        early = self._unusable_from_clean(residuals)
        if early is not None:
            return {**early, **base}

        z_oof = out_of_fold_z(residuals, scale_fn=scale_fn)
        for window in sorted(RESIDUAL_RULE_WINDOW_MINUTES):
            k = calibrate_k([z_oof], window_minutes=float(window), share=RESIDUAL_RULE_SHARE)
            if k is None:
                continue
            counts = [
                len(episodes_from_alerts(persistent_alerts(z, k=k, window_minutes=float(window), share=RESIDUAL_RULE_SHARE)))
                for z in z_oof.values()
            ]
            return {
                "usable": True,
                **base,
                "window_minutes": float(window),
                "k": float(k),
                "share": float(RESIDUAL_RULE_SHARE),
                "hour_scale": _scale_to_params(scale_fn(residuals)),
                "clean_budget": budget_stats(counts),
            }
        return {
            "usable": False,
            "reason": f"no window of {list(RESIDUAL_RULE_WINDOW_MINUTES)} min meets the alert budget "
            f"on clean weeks at any k of {len(RESIDUAL_RULE_K_GRID)}",
            **base,
        }

    # -- detect ------------------------------------------------------------

    def _episode_evidence(self, params: Mapping[str, Any], times: pd.DatetimeIndex) -> Dict[str, Any]:
        """Hook: extra evidence of one episode from the timestamps of its finite samples."""
        return {}

    def detect(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        """Episodes of a persistent residual beyond k of its clean per-hour band, joined by rule MG1."""
        return join_day_cycle(self._detect_one(bound, frame, params))

    def continued_from(self, episode: Episode, onset: pd.Timestamp) -> Episode:
        """``episode`` moved onto the earlier stored ``onset`` of the episode it continues (ADR-101 section 11.12.2 D46).

        A copy whose ``evidence['duration_hours']`` grows by the hours from
        ``onset`` to the episode's own onset; every other evidence value is
        unchanged and the input episode and its evidence are not mutated. When
        ``onset`` is not earlier than the episode's onset, the episode is
        returned unchanged.
        """
        new_onset = pd.Timestamp(onset)
        if not new_onset < pd.Timestamp(episode.onset):
            return episode
        added = float((pd.Timestamp(episode.onset) - new_onset) / _ONE_HOUR)
        evidence = dict(episode.evidence or {})
        duration = evidence.get("duration_hours")
        if _is_number(duration):
            evidence["duration_hours"] = float(duration) + added
        return replace(episode, onset=new_onset, evidence=evidence)

    def _detect_one(self, bound: Bound, frame: pd.DataFrame, params: Mapping[str, Any]) -> List[Episode]:
        """Today's detection with one set of params."""
        if not params.get("usable") or frame.empty:
            return []
        k = float(params["k"])
        window = float(params["window_minutes"])
        share = float(params.get("share", RESIDUAL_RULE_SHARE))
        scale = _scale_from_params(params)

        r = self.residual(bound, frame)
        if r.empty:
            return []
        z = standardise(r, scale)
        alerts = persistent_alerts(z, k=k, window_minutes=window, share=share)
        spans = episodes_from_alerts(alerts)
        if not spans:
            return []

        idx = z.index
        hours = idx.hour.to_numpy()
        centre = scale["centre"].to_numpy()[hours]
        spread = scale["scale"].to_numpy()[hours]
        rv, zv = r.reindex(idx).to_numpy(), z.to_numpy()
        last_ts = idx[-1]
        first_ts = idx[0]
        win = pd.Timedelta(minutes=window)
        episodes: List[Episode] = []
        for start, end in spans:
            onset = max(start - win, first_ts)
            in_ep = (idx >= onset) & (idx <= end)
            fin = in_ep & np.isfinite(zv)
            n_fin = int(fin.sum())
            ongoing = bool(end == last_ts)
            evidence = {
                "verdict": PAIR_VERDICT,
                "residual_mean": float(np.mean(rv[fin])) if n_fin else None,
                "clean_band": {
                    "median": float(np.mean(centre[fin])) if n_fin else None,
                    "scale": float(np.mean(spread[fin])) if n_fin else None,
                },
                "share_beyond_k": float(np.mean(np.abs(zv[fin]) >= k)) if n_fin else None,
                "k": k,
                "window_minutes": window,
                "duration_hours": float((end - onset).total_seconds() / 3600.0),
                "sample_count": n_fin,
            }
            evidence.update(self._episode_evidence(params, idx[fin]))
            episodes.append(
                Episode(
                    channel=bound.channels[0],
                    channels=tuple(bound.channels),
                    onset=onset,
                    detected=start,
                    end=None if ongoing else end,
                    ongoing=ongoing,
                    evidence=evidence,
                )
            )
        return episodes

    # -- display-only view (ADR-099 D4) -------------------------------------

    def view_params(self, params: Mapping[str, Any], at: Any) -> Optional[Mapping[str, Any]]:
        """The params the view at ``at`` is drawn with: ``params`` when usable, else None."""
        return params if params.get("usable") else None

    def residual_view(
        self,
        bound: Bound,
        frame: pd.DataFrame,
        params: Mapping[str, Any],
        *,
        at: Any,
    ) -> Optional[ResidualView]:
        """Residual, per-hour centre and scale and the clean band at k on the residual's UTC index.

        None when no params apply at ``at``, the frame is empty or the residual
        is empty. Pure: reads only its arguments.
        """
        chosen = self.view_params(params, at)
        if chosen is None or frame.empty:
            return None
        r = self.residual(bound, frame)
        if r.empty:
            return None
        k = float(chosen["k"])
        window = float(chosen["window_minutes"])
        share = float(chosen.get("share", RESIDUAL_RULE_SHARE))
        scale = _scale_from_params(chosen)
        z = standardise(r, scale)
        idx = z.index
        hours = idx.hour.to_numpy()
        centre = scale["centre"].to_numpy()[hours]
        spread = scale["scale"].to_numpy()[hours]
        view = pd.DataFrame(
            {
                "residual": r.reindex(idx).to_numpy(dtype="float64"),
                "centre": centre.astype("float64"),
                "scale": spread.astype("float64"),
                "lower": (centre - k * spread).astype("float64"),
                "upper": (centre + k * spread).astype("float64"),
            },
            index=idx,
        )
        return ResidualView(frame=view, k=k, window_minutes=window, share=share)


# ---------------------------------------------------------------------------
# the three checks
# ---------------------------------------------------------------------------


class PsychrometricPairCheck(_PairCheck):
    """Relation PH-1 (ADR-101 section 3.5.1), an identity: measured humidity deficit vs computed.

    The measured humidity deficit is compared with the deficit computed
    (Tetens) from air temperature and relative humidity. The check is unusable
    (reason ``derived``) when the site's deficit is computed from the same
    probes: the clean residual is then too tight to carry information.
    """

    detector_id = "pair_psychrometric"
    residual_formula = "measured humidity deficit − humidity deficit computed from air temperature and relative humidity"
    _QUANTITIES: Tuple[str, ...] = (Q_AIR_T, Q_RH, Q_HD)

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        return _plan_by_location(self.detector_id, bindings, self._QUANTITIES)

    def residual(self, bound: Bound, frame: pd.DataFrame) -> pd.Series:
        """measured HD - calculate_humidity_deficit(T, RH); NaN where it would raise."""
        t_key, rh_key, hd_key = bound.channels
        t = _column(frame, t_key)
        rh = _column(frame, rh_key).reindex(t.index)
        hd = _column(frame, hd_key).reindex(t.index)
        calc = _humidity_deficit_series(t.to_numpy(), rh.to_numpy())
        return pd.Series(hd.to_numpy() - calc, index=t.index)

    def _unusable_from_clean(self, clean_residuals: Mapping[Any, pd.Series]) -> Optional[Dict[str, Any]]:
        """Derived test: a clean residual this tight means HD is computed from the same probes."""
        pooled = np.concatenate([r.to_numpy() for r in clean_residuals.values()])
        sigma = _robust_std(pooled)
        if np.isfinite(sigma) and sigma <= DRIFT_WATCH_PHYSICS_DERIVED_SIGMA_CEIL:
            return {"usable": False, "reason": DERIVED_REASON}
        return None


def _context_parts(context: Optional[SiteContext]) -> Tuple[Optional[Dict[str, int]], Optional[Dict[str, str]]]:
    """The valid ``day_window`` and ``season_map`` of ``context`` (each None when absent or malformed)."""
    if context is None:
        return None, None
    return (
        site_context._valid_day_window(context.day_window),
        site_context._valid_season_map(context.season_map),
    )


def _finite_median(values: np.ndarray) -> Optional[float]:
    v = values[np.isfinite(values)]
    return float(np.median(v)) if v.size else None


class AirCanopyPairCheck(_PairCheck):
    """Canopy temperature vs air temperature of one location.

    Relation PH-3 (ADR-101 section 3.5.1): a band on the difference canopy
    temperature minus air temperature for the hour of day. It finds a shifted
    difference; it does not test whether the two series move together
    (ADR-101 section 4).

    Site context (ADR-048 D3, D4). With a valid ``day_window`` the hourly
    centres stay and the spread is one per control regime
    (``residual_rule.regime_scale``); params gain ``regime`` and each episode's
    evidence its ``regime``. With a valid ``season_map`` the calibration runs
    per season through ``site_context.calibrate_by_season`` and detection
    through ``site_context.detect_by_season``. Without either, params and
    episodes are today's.
    """

    detector_id = "pair_air_canopy"
    residual_formula = "canopy temperature − air temperature"
    accepts_site_context = True
    # The runner selects clean weeks per season only for a kind that declares it (ADR-048 section 9.3).
    calibrates_per_season = True
    # Canopy against air assumes a crop: every episode (ADR-107 D6).
    declares_crop_assumption = True
    # The runner passes ``context=`` to detect: rule MG1's marked-period condition (ADR-101 section 11.12.2 D45).
    detects_with_context = True
    _QUANTITIES: Tuple[str, ...] = (Q_AIR_T, Q_CANOPY_T)

    def assumes_crop(self, bound: Bound, context: Optional[SiteContext], episode: Episode) -> bool:
        """True for every episode: a canopy reading needs a crop (ADR-107 D6)."""
        return True

    def context_signature(self, bound: Bound, context: Optional[SiteContext]) -> Optional[str]:
        """Digest of the context parts this check uses; None without context or without either part."""
        if context is None:
            return None
        day_window, season_map = _context_parts(context)
        return site_context.context_signature({"day_window": day_window, "season_map": season_map})

    def calibrate(
        self,
        bound: Bound,
        clean_frames_by_week: Mapping[Any, pd.DataFrame],
        context: Optional[SiteContext] = None,
    ) -> Dict[str, Any]:
        """Today's calibration; with a day window a regime spread, with a season map one per season."""
        day_window, season_map = _context_parts(context)

        def calibrate_one(weeks: Mapping[Any, pd.DataFrame]) -> Dict[str, Any]:
            return self._calibrate_with_window(bound, weeks, day_window)

        if season_map is not None:
            params = site_context.calibrate_by_season(calibrate_one, clean_frames_by_week, season_map)
        else:
            params = calibrate_one(clean_frames_by_week)
        signature = self.context_signature(bound, context)
        if signature is not None:
            params["site_context_signature"] = signature
        return params

    def _calibrate_with_window(
        self,
        bound: Bound,
        clean_frames_by_week: Mapping[Any, pd.DataFrame],
        day_window: Optional[Mapping[str, int]],
    ) -> Dict[str, Any]:
        if day_window is None:
            return self._calibrate_weeks(bound, clean_frames_by_week)

        def scale_fn(residuals: Mapping[Any, pd.Series]) -> pd.DataFrame:
            return regime_scale(residuals, day_window)

        params = self._calibrate_weeks(bound, clean_frames_by_week, scale_fn=scale_fn)
        if not params.get("usable"):
            return params
        residuals = self._clean_residuals(bound, clean_frames_by_week)
        pooled = pd.concat([r for r in residuals.values() if len(r)])
        values = pooled.to_numpy()
        # The day window is in UTC hours: convert the index explicitly (a naive index is UTC).
        idx = pd.DatetimeIndex(pooled.index)
        utc = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        sample_day = site_context.is_day(utc.hour.to_numpy(), day_window)
        hour_day = site_context.is_day(np.arange(24), day_window)
        scales = params["hour_scale"]["scale"]

        def regime(is_day_regime: bool) -> Dict[str, Any]:
            hours = [h for h in _HOURS if bool(hour_day[h]) == is_day_regime]
            return {
                "centre": _finite_median(values[sample_day == is_day_regime]),
                "scale": float(scales[str(hours[0])]) if hours else None,
            }

        params["regime"] = {
            "day_window": dict(day_window),
            REGIME_DAY: regime(True),
            REGIME_NIGHT: regime(False),
        }
        return params

    def detect(
        self,
        bound: Bound,
        frame: pd.DataFrame,
        params: Mapping[str, Any],
        context: Optional[SiteContext] = None,
    ) -> List[Episode]:
        """Detection per season of the onset when params hold ``seasonal``, then joined by rule MG1.

        The join comes after the season tagging (ADR-101 section 11.12.2 D44).
        With a context, two pieces join only when both onsets lie in the same
        marked period or in none (D45): the runner drops a crop-assuming
        episode by its onset, so a chain begun inside a period must not take
        the pieces after it.
        """

        def detect_one(f: pd.DataFrame, p: Mapping[str, Any]) -> List[Episode]:
            return self._detect_one(bound, f, p)

        pieces = site_context.detect_by_season(detect_one, frame, params)
        if context is None:
            return join_day_cycle(pieces)

        def same_period(a: Episode, b: Episode) -> bool:
            return site_context.regime_at(context, a.onset) == site_context.regime_at(context, b.onset)

        return join_day_cycle(pieces, same_period=same_period)

    def view_params(self, params: Mapping[str, Any], at: Any) -> Optional[Mapping[str, Any]]:
        """The params of the season of ``at`` (UTC month), chosen exactly as ``detect_by_season`` does.

        Without ``seasonal``: the base rule. With it: the season's own params
        when usable, else the pooled params (top level without ``seasonal``,
        ``usable`` True) when ``pooled_usable``, else None.
        """
        if "seasonal" not in params:
            return super().view_params(params, at)
        seasonal = params["seasonal"]
        smap = {str(m): str(s) for m, s in seasonal["season_map"].items()}
        name = smap.get(str(site_context._utc(at).month))
        if name is None:
            return None
        seasons: Mapping[str, Any] = seasonal.get("seasons") or {}
        own = seasons.get(name)
        if isinstance(own, Mapping) and own.get("usable"):
            return own
        if params.get("pooled_usable"):
            pooled_params = {k: v for k, v in params.items() if k != "seasonal"}
            pooled_params["usable"] = True
            return pooled_params
        return None

    def _episode_evidence(self, params: Mapping[str, Any], times: pd.DatetimeIndex) -> Dict[str, Any]:
        """``regime``: where most finite samples of the episode lie (a tie is day), when params hold one."""
        regime = params.get("regime")
        if not isinstance(regime, Mapping):
            return {}
        # The day window is in UTC hours: convert ``times`` explicitly (a naive index is UTC).
        idx = pd.DatetimeIndex(times)
        utc = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        n_day = int(site_context.is_day(utc.hour.to_numpy(), regime["day_window"]).sum())
        return {"regime": REGIME_DAY if 2 * n_day >= len(times) else REGIME_NIGHT}

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        return _plan_by_location(self.detector_id, bindings, self._QUANTITIES)

    def residual(self, bound: Bound, frame: pd.DataFrame) -> pd.Series:
        """canopy - air."""
        air_key, canopy_key = bound.channels
        air = _column(frame, air_key)
        canopy = _column(frame, canopy_key).reindex(air.index)
        return pd.Series(canopy.to_numpy() - air.to_numpy(), index=air.index)


class RedundantPairCheck(_PairCheck):
    """Two indoor channels of one quantity and one location."""

    detector_id = "pair_redundant"
    residual_formula = "first sensor − second sensor"

    def plan(self, bindings: Sequence[ChannelBinding]) -> List[PlanEntry]:
        """One Bound per unordered pair sharing quantity and location (None equals None)."""
        groups: "OrderedDict[Tuple[str, Any], List[str]]" = OrderedDict()
        for b in usable(bindings):
            if b.role == ROLE_INDOOR:
                groups.setdefault((b.quantity, b.location), []).append(b.channel_key)
        plan: List[PlanEntry] = []
        for keys in groups.values():
            for a, b in combinations(sorted(set(keys)), 2):
                plan.append(Bound(f"{a}|{b}", (a, b)))
        if not plan:
            return [Inactive(self.detector_id, REDUNDANT_MISSING_REASON)]
        return plan

    def residual(self, bound: Bound, frame: pd.DataFrame) -> pd.Series:
        """a - b."""
        a_key, b_key = bound.channels
        a = _column(frame, a_key)
        b = _column(frame, b_key).reindex(a.index)
        return pd.Series(a.to_numpy() - b.to_numpy(), index=a.index)
