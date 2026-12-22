"""From cells to links: found, replicated, strength, lag, direction, confidence, physics label (ADR-092 §5).

Pure functions over a list of ``nulls.Cell`` after ``nulls.apply_fdr``, the site's channels and
the production inventory nodes (``ChannelBinding``, only channels with an inventory row).

* A **link** is an unordered pair of channel keys (sorted). As amended (§5.1, §15): a
  significant cell makes its pair a candidate; ``pair_p`` = min over both periods and their
  candidates of ``n_periods * k_P * confirmation value`` (the counterpart's ``p_tail`` in the
  other period when sign and lag agree, else 1), capped at 1; ``pair_q`` = BH
  (``nulls.bh_qvalues``) over every pair with a tested cell; **found** = ``pair_q <= FDR_Q``.
  ``pair_decisions`` needs only cells, so it runs on the null site's cells as well.
* ``replicated``: the cell of the OTHER period with the same method, stratum and direction is
  tested, has ``p_tail < REPLICATION_P``, the same sign for a signed method and, when both give
  a lag, a lag within ``REPLICATION_LAG_TOL_MINUTES`` (§5.2). Symmetric in A and B. It
  describes cells and decides nothing; every found link has a replicated cell.
* ``strength``, ``lag``, ``direction`` (§5.3), ``grade`` (§5.4: high, medium), ``suggestive``
  pairs (bases ``unconfirmed`` and ``weak_both_periods``; listed apart, never counted as
  found), the physics label against the ADR-064 catalogue (§5.5) and the catalogue hypotheses
  that were ``missed``.

Every rule is read off ADR-092 §5, fixed before any run; every number comes from ``params``.
The physics label is decided by role and quantity through ``expand_catalogue``: a channel key
is an opaque identifier and its spelling is never read. Research code: nothing under ``src/``
imports it; no LLM or HTTP client is imported (ADR-092 D9).
"""

from __future__ import annotations

import copy
import math
from typing import Any, Iterable, Mapping, Optional, Sequence

from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_catalogue import Hypothesis, entry_by_id, expand_catalogue
from tests.research.relation_discovery import params
from tests.research.relation_discovery.nulls import TESTED, Cell, bh_qvalues
from tests.research.relation_discovery.prep import NOT_IN_INVENTORY, Channel

# §5.4: the method families.
FAMILIES: dict[str, tuple[str, ...]] = {
    "association": ("xcorr", "mi"),
    "direction": ("granger", "te"),
    "controller": ("partial_all", "controller_residual", "event_response"),
}
METHOD_FAMILY: dict[str, str] = {m: fam for fam, methods in FAMILIES.items() for m in methods}
METHODS: tuple[str, ...] = tuple(m for methods in FAMILIES.values() for m in methods)
# §5.2: the signed statistics; their sign must agree to replicate.
SIGNED: tuple[str, ...] = ("xcorr", "partial_all", "controller_residual", "event_response")
# §5.3: the methods whose significant cells give a direction.
DIRECTIONAL: tuple[str, ...] = ("granger", "te", "event_response")

PERIOD_NAMES: tuple[str, ...] = tuple(params.PERIODS)  # ("A", "B")
GRADES: tuple[str, ...] = ("high", "medium")  # §5.4 as amended (§15): no grade low
LABELS: tuple[str, ...] = ("identity", "expected", "new", "no_role")
# §5.4: the bases of a suggestive pair.
UNCONFIRMED = "unconfirmed"
WEAK_BOTH_PERIODS = "weak_both_periods"
BASES: tuple[str, ...] = (UNCONFIRMED, WEAK_BOTH_PERIODS)
UNDETERMINED = "undetermined"
BOTH = "both"
LEAD_PREFIX = "lead:"
ARROW = "->"

# §5.5: the entry named beside a link of a raw-only (rain) column with a vent.
RAIN_ENTRY_ID = "rain_closes_vent"
RAW_ONLY = "raw_only"
_ENTRY_SIGN = {"positive": 1, "negative": -1}


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def pair_of(cell: Cell) -> tuple[str, str]:
    """The unordered pair (sorted keys) of a cell."""
    return (cell.a, cell.b) if cell.a < cell.b else (cell.b, cell.a)


def _season_light(stratum: str) -> str:
    """``season|light`` of a stratum id ``period|season|light``."""
    return stratum.split("|", 1)[1]


def _light(stratum: str) -> str:
    return stratum.split("|")[2]


def primary_stratum(period: str) -> str:
    """The primary stratum of a period: season ``all``, light ``all`` (§3.2)."""
    return f"{period}|all|all"


def _other(period: str) -> str:
    if period not in PERIOD_NAMES:
        raise ValueError(f"period {period!r} not in {PERIOD_NAMES}")
    return PERIOD_NAMES[1] if period == PERIOD_NAMES[0] else PERIOD_NAMES[0]


def _num(value: Any) -> Optional[float]:
    if value is None:
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _ref(cell: Cell) -> dict[str, Any]:
    return {"method": cell.method, "a": cell.a, "b": cell.b, "period": cell.period, "stratum": cell.stratum}


def _cell_order(cell: Cell) -> tuple:
    return (cell.method, cell.a, cell.b, cell.period, cell.stratum)


def _check(cells: Sequence[Cell]) -> None:
    for c in cells:
        if c.method not in METHOD_FAMILY:
            raise ValueError(f"unknown method {c.method!r}")
        if c.period not in PERIOD_NAMES:
            raise ValueError(f"period {c.period!r} not in {PERIOD_NAMES}")
        if not c.stratum.startswith(f"{c.period}|"):
            raise ValueError(f"stratum {c.stratum!r} is not of period {c.period!r}")


class _Index:
    """The cells by pair and by (method, a, b, stratum)."""

    def __init__(self, cells: Sequence[Cell]) -> None:
        _check(cells)
        self.cells = list(cells)
        self.by_pair: dict[tuple[str, str], list[Cell]] = {}
        self.by_key: dict[tuple[str, str, str, str], Cell] = {}
        for c in self.cells:
            self.by_pair.setdefault(pair_of(c), []).append(c)
            key = (c.method, c.a, c.b, c.stratum)
            if key in self.by_key:
                raise ValueError(f"duplicate cell {key}")
            self.by_key[key] = c

    def counterpart(self, cell: Cell) -> Optional[Cell]:
        """The cell of the other period with the same method, direction (a, b) and season|light."""
        stratum = f"{_other(cell.period)}|{_season_light(cell.stratum)}"
        return self.by_key.get((cell.method, cell.a, cell.b, stratum))

    def decisions(self) -> dict[tuple[str, str], dict[str, Any]]:
        """The §5.1 decision per pair with a tested cell (computed once)."""
        if not hasattr(self, "_decisions"):
            self._decisions = {(d["a"], d["b"]): d for d in _pair_decisions(self)}
        return self._decisions

    def found_pairs(self) -> list[tuple[str, str]]:
        return sorted(p for p, d in self.decisions().items() if d["found"])


# --------------------------------------------------------------------------- #
# §5.1 (amended, §15): found
# --------------------------------------------------------------------------- #


def _lag_agrees(cell: Cell, other: Cell) -> bool:
    if cell.lag_minutes is not None and other.lag_minutes is not None:
        return abs(cell.lag_minutes - other.lag_minutes) <= params.REPLICATION_LAG_TOL_MINUTES
    return True


def _sign_agrees(cell: Cell, other: Cell) -> bool:
    if cell.method in SIGNED:
        return cell.sign is not None and other.sign is not None and cell.sign == other.sign
    return True


def confirmation_value(cell: Cell, counterpart: Cell) -> float:
    """The counterpart's p_tail when sign (SIGNED methods) and lag agree as §5.2 says; otherwise 1.0."""
    if counterpart.status != TESTED or counterpart.p_tail is None:
        return 1.0
    if not (_sign_agrees(cell, counterpart) and _lag_agrees(cell, counterpart)):
        return 1.0
    return float(counterpart.p_tail)


def _n_periods() -> int:
    n = len(PERIOD_NAMES)
    if n != 2:
        raise ValueError(f"the confirmation rule needs exactly 2 periods, got {n}: {PERIOD_NAMES}")
    return n


def _pair_decisions(index: _Index) -> list[dict[str, Any]]:
    n_periods = _n_periods()
    pairs = sorted(p for p, cs in index.by_pair.items() if any(c.status == TESTED for c in cs))
    records: list[dict[str, Any]] = []
    for pair in pairs:
        pair_cells = index.by_pair[pair]
        candidates: dict[str, int] = {}
        best: Optional[tuple[float, tuple, Cell, Cell, float]] = None
        for period in PERIOD_NAMES:
            cands = []
            for c in sorted(pair_cells, key=_cell_order):
                if c.period != period or not c.significant:
                    continue
                other = index.counterpart(c)
                if other is None or other.status != TESTED:
                    continue
                cands.append((c, other))
            k = len(cands)
            candidates[period] = k
            for c, other in cands:
                conf = confirmation_value(c, other)
                value = n_periods * k * conf
                key = (value, _cell_order(c))
                if best is None or key < best[:2]:
                    best = (value, _cell_order(c), c, other, conf)
        if best is None:
            pair_p, confirming = 1.0, None
        else:
            value, _, c, other, conf = best
            pair_p = min(1.0, value)
            confirming = {**_ref(c), "counterpart_p_tail": _num(other.p_tail), "confirmation_value": conf}
        records.append({"a": pair[0], "b": pair[1], "pair_p": float(pair_p), "candidates": candidates,
                        "confirming_cell": confirming})
    qs = bh_qvalues([r["pair_p"] for r in records])
    for r, q in zip(records, qs):
        r["pair_q"] = float(q)
        r["found"] = bool(q <= params.FDR_Q)
    return [{k: r[k] for k in ("a", "b", "pair_p", "pair_q", "found", "candidates", "confirming_cell")}
            for r in records]


def pair_decisions(cells: Sequence[Cell]) -> list[dict[str, Any]]:
    """One record per pair with at least one tested cell, sorted by pair (ADR-092 §5.1 as amended).

    The candidates of period P are the pair's significant cells in P whose counterpart (the
    other period's cell with the same method, direction and season|light) exists and is
    tested; ``k_P`` is their number. ``pair_p`` = min(1, the smallest over both periods and
    their candidates of ``n_periods * k_P * confirmation_value``); 1.0 without a candidate.
    ``pair_q`` = ``nulls.bh_qvalues`` over the ``pair_p`` of every listed pair; ``found`` =
    ``pair_q <= FDR_Q``. ``confirming_cell``: the candidate that gives ``pair_p`` (ties broken by
    method, a, b, period, stratum) with its counterpart's ``p_tail``; None without a candidate.
    Needs only cells: it applies to the null site's cells as well.
    """
    return list(_Index(cells).decisions().values())


def found_pairs(cells: Sequence[Cell]) -> list[tuple[str, str]]:
    """The pairs (sorted keys) that §5.1 (as amended) finds."""
    return _Index(cells).found_pairs()


# --------------------------------------------------------------------------- #
# §5.2: replicated (describes cells; decides nothing)
# --------------------------------------------------------------------------- #


def _replicates(cell: Cell, other: Optional[Cell]) -> bool:
    if not cell.significant or other is None or other.status != TESTED:
        return False
    if other.p_tail is None or not other.p_tail < params.REPLICATION_P:
        return False
    if cell.method in SIGNED and (cell.sign is None or other.sign != cell.sign):
        return False
    if cell.lag_minutes is not None and other.lag_minutes is not None:
        if abs(cell.lag_minutes - other.lag_minutes) > params.REPLICATION_LAG_TOL_MINUTES:
            return False
    return True


def replicated(cell: Cell, cells: Sequence[Cell]) -> bool:
    """True when the significant ``cell`` replicates in the other period (ADR-092 §5.2).

    The other period's cell with the same method, stratum (season and light) and direction
    (a, b) must exist, be tested, have ``p_tail < REPLICATION_P``, the same sign when the
    method is in ``SIGNED`` and, when both give ``lag_minutes``, a lag within
    ``REPLICATION_LAG_TOL_MINUTES``. A cell that is not significant never replicates.
    """
    return _replicates(cell, _Index(cells).counterpart(cell))


# --------------------------------------------------------------------------- #
# §5.3: strength, lag, direction
# --------------------------------------------------------------------------- #


def _primary(pair_cells: Sequence[Cell], method: str, period: str) -> Optional[Cell]:
    stratum = primary_stratum(period)
    for c in pair_cells:
        if c.method == method and c.stratum == stratum and c.status == TESTED:
            return c
    return None


def _signed_T(cell: Optional[Cell]) -> Optional[float]:
    if cell is None or cell.T is None:
        return None
    return _num(cell.T * (cell.sign if cell.sign is not None else 1))


def _stronger_period(pair_cells: Sequence[Cell]) -> Optional[str]:
    """The period whose primary xcorr cell has the larger |r| (A on a tie); None without one."""
    best: Optional[str] = None
    best_abs = -1.0
    for period in PERIOD_NAMES:
        r = _signed_T(_primary(pair_cells, "xcorr", period))
        if r is not None and abs(r) > best_abs:
            best, best_abs = period, abs(r)
    return best


def strength(pair_cells: Sequence[Cell]) -> dict[str, Any]:
    """r_A, r_B (signed xcorr T, primary strata), mi_A, mi_B and the largest |xcorr T| of any stratum."""
    out: dict[str, Any] = {}
    for period in PERIOD_NAMES:
        out[f"r_{period}"] = _signed_T(_primary(pair_cells, "xcorr", period))
    for period in PERIOD_NAMES:
        mi = _primary(pair_cells, "mi", period)
        out[f"mi_{period}"] = None if mi is None else _num(mi.T)
    xc = sorted((c for c in pair_cells if c.method == "xcorr" and c.status == TESTED and c.T is not None),
                key=lambda c: (-abs(c.T), c.stratum))
    out["r_max"] = _signed_T(xc[0]) if xc else None
    out["r_max_stratum"] = xc[0].stratum if xc else None
    return out


def lag(pair_cells: Sequence[Cell]) -> dict[str, Any]:
    """The primary xcorr lag of the stronger period (positive: the first key leads) and every significant lag."""
    period = _stronger_period(pair_cells)
    cell = None if period is None else _primary(pair_cells, "xcorr", period)
    lagged = sorted((c for c in pair_cells if c.significant and c.lag_minutes is not None), key=_cell_order)
    return {
        "minutes": None if cell is None else cell.lag_minutes,
        "period": period,
        "significant": [{**_ref(c), "lag_minutes": int(c.lag_minutes)} for c in lagged],
    }


def _direction_tuple(pair: tuple[str, str], pair_cells: Sequence[Cell]) -> tuple[str, Optional[tuple[str, str]]]:
    """(kind, (driver, response)) with kind 'directed', 'both', 'lead' or 'undetermined'."""
    a, b = pair
    ways = {(c.a, c.b) for c in pair_cells if c.method in DIRECTIONAL and c.significant}
    if ways == {(a, b)}:
        return "directed", (a, b)
    if ways == {(b, a)}:
        return "directed", (b, a)
    if ways:
        return BOTH, None
    leads = set()
    for period in PERIOD_NAMES:
        cell = _primary(pair_cells, "xcorr", period)
        if cell is None or not cell.significant:
            continue
        if cell.lag_minutes is None or abs(cell.lag_minutes) < params.LEAD_MIN_MINUTES:
            return UNDETERMINED, None
        leads.add((a, b) if cell.lag_minutes > 0 else (b, a))
    if len(leads) == 1:
        return "lead", leads.pop()
    return UNDETERMINED, None


def direction(pair: tuple[str, str], pair_cells: Sequence[Cell]) -> str:
    """'a->b', 'b->a', 'both', 'lead:a->b', 'lead:b->a' or 'undetermined', written with the keys (§5.3)."""
    kind, way = _direction_tuple(pair, pair_cells)
    if kind == "directed":
        return f"{way[0]}{ARROW}{way[1]}"
    if kind == "lead":
        return f"{LEAD_PREFIX}{way[0]}{ARROW}{way[1]}"
    return kind


# --------------------------------------------------------------------------- #
# §5.4: confidence and suggestive pairs
# --------------------------------------------------------------------------- #


def grade(families: Iterable[str], found: bool) -> Optional[str]:
    """The grade read off ADR-092 §5.4 as amended: ``high`` = found with 2 or more families,
    ``medium`` = found with 1 family; None for a pair that is not found (or has no family)."""
    n = len(set(families))
    if not found or n == 0:
        return None
    return "high" if n >= 2 else "medium"


def _suggestive_evidence(index: _Index, pair_cells: Sequence[Cell]) -> list[dict[str, Any]]:
    out = []
    for c in sorted(pair_cells, key=_cell_order):
        if c.status != TESTED or c.p_tail is None or not c.p_tail < params.SUGGESTIVE_P:
            continue
        other = index.counterpart(c)
        if other is None or other.status != TESTED or other.p_tail is None:
            continue
        # §5.4: "p_tail < 0.05 ... in the other period" (the value of REPLICATION_P).
        if not other.p_tail < params.REPLICATION_P:
            continue
        if c.method in SIGNED and (c.sign is None or other.sign != c.sign):
            continue
        out.append({**_ref(c), "p_tail": _num(c.p_tail), "other_period": other.period,
                    "other_p_tail": _num(other.p_tail)})
    return out


def _significant_summary(pair_cells: Sequence[Cell]) -> dict[str, list[str]]:
    sig = [c for c in pair_cells if c.significant]
    return {
        "families": sorted({METHOD_FAMILY[c.method] for c in sig}),
        "methods": sorted({c.method for c in sig}),
        "strata": sorted({c.stratum for c in sig}),
    }


def _suggestive(index: _Index) -> list[dict[str, Any]]:
    decisions = index.decisions()
    out = []
    for pair in sorted(decisions):
        d = decisions[pair]
        if d["found"]:
            continue
        pair_cells = index.by_pair[pair]
        evidence = _suggestive_evidence(index, pair_cells)
        basis = []
        if any(c.significant for c in pair_cells):
            basis.append(UNCONFIRMED)
        if evidence:
            basis.append(WEAK_BOTH_PERIODS)
        if not basis:
            continue
        out.append({"a": pair[0], "b": pair[1], "basis": basis, "pair_p": d["pair_p"], "pair_q": d["pair_q"],
                    "candidates": dict(d["candidates"]), **_significant_summary(pair_cells),
                    "evidence": evidence})
    return out


def suggestive(cells: Sequence[Cell]) -> list[dict[str, Any]]:
    """Pairs NOT found (§5.1) with basis ``unconfirmed`` (at least one significant cell) and/or
    ``weak_both_periods`` (a cell of p_tail < SUGGESTIVE_P in one period whose other-period cell
    of the same method, stratum and direction has p_tail < 0.05 and, for a signed method, the
    same sign).

    Listed apart; never counted as found (ADR-092 §5.4 as amended).
    """
    return _suggestive(_Index(cells))


# --------------------------------------------------------------------------- #
# §5.5: physics label
# --------------------------------------------------------------------------- #


def _hypotheses(nodes: Sequence[ChannelBinding]) -> tuple[Hypothesis, ...]:
    return expand_catalogue(list(nodes))


def _roles(channels: Sequence[Channel], nodes: Sequence[ChannelBinding]) -> dict[str, dict[str, Any]]:
    """Role, quantity and origin per key: the inventory node's role and quantity, else the channel's."""
    out: dict[str, dict[str, Any]] = {}
    for c in channels:
        out[c.key] = {"role": c.role, "quantity": c.quantity, "origin": c.origin}
    for n in nodes:
        origin = out.get(n.channel_key, {}).get("origin", "product")
        out[n.channel_key] = {"role": n.role, "quantity": n.quantity or None, "origin": origin}
    return out


def _condition_agrees(condition: str, light_strata: set[str]) -> str:
    if condition == "always":
        return "n/a"
    if condition in light_strata:
        return "yes"
    opposite = {"day": "night", "night": "day"}[condition]
    return "no" if opposite in light_strata else UNDETERMINED


def _entry_agreement(h: Hypothesis, pair: tuple[str, str], way: tuple[str, Optional[tuple[str, str]]],
                     sign: Optional[int], lag_minutes: Optional[int], light_strata: set[str]) -> dict[str, Any]:
    kind, driver_response = way
    if kind == UNDETERMINED:
        direction_agrees = UNDETERMINED
    elif kind == BOTH:
        direction_agrees = "yes"  # a feedback loop holds the entry's direction too
    else:
        direction_agrees = "yes" if driver_response == (h.driver, h.response) else "no"
    if h.sign not in _ENTRY_SIGN:
        sign_agrees = "n/a"
    elif sign is None:
        sign_agrees = UNDETERMINED
    else:
        sign_agrees = "yes" if sign == _ENTRY_SIGN[h.sign] else "no"
    if lag_minutes is None:
        lag_in_range: Optional[bool] = None
    else:
        oriented = lag_minutes if h.driver == pair[0] else -lag_minutes  # driver leads: positive
        lag_in_range = bool(h.lag_min_minutes <= oriented <= h.lag_max_minutes)
    return {
        "id": h.relation_id,
        "driver": h.driver,
        "response": h.response,
        "kind": h.kind,
        "sign": h.sign,
        "lag_min_minutes": h.lag_min_minutes,
        "lag_max_minutes": h.lag_max_minutes,
        "condition": h.condition,
        "direction_agrees": direction_agrees,
        "sign_agrees": sign_agrees,
        "lag_in_range": lag_in_range,
        "condition_agrees": _condition_agrees(h.condition, light_strata),
    }


def physics(pair: tuple[str, str], pair_cells: Sequence[Cell], hypotheses: Sequence[Hypothesis],
            roles: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The physics label of a found link (ADR-092 §5.5), by role and quantity only.

    ``identity`` when a catalogue hypothesis on the pair (either order) has kind identity;
    ``expected`` when one has the pair; ``no_role`` when a channel has role not_in_inventory
    (with ``nearest_entry`` rain_closes_vent for a raw-only column beside a vent); ``new``
    otherwise.
    """
    a, b = pair
    for key in pair:
        if key not in roles:
            raise ValueError(f"channel {key!r} has neither a channel row nor a node")
    matching = sorted((h for h in hypotheses if {h.driver, h.response} == {a, b}),
                      key=lambda h: (h.relation_id or "", h.driver))
    way = _direction_tuple(pair, pair_cells)
    period = _stronger_period(pair_cells)
    xc = None if period is None else _primary(pair_cells, "xcorr", period)
    sign = None if xc is None else xc.sign
    lag_minutes = None if xc is None else xc.lag_minutes
    light_strata = {_light(c.stratum) for c in pair_cells if c.significant}
    entries = [_entry_agreement(h, pair, way, sign, lag_minutes, light_strata) for h in matching]
    nearest: Optional[str] = None
    if any(h.kind == "identity" for h in matching):
        label = "identity"
    elif matching:
        label = "expected"
    elif any(roles[k]["role"] == NOT_IN_INVENTORY for k in pair):
        label = "no_role"
        rain = entry_by_id(RAIN_ENTRY_ID)
        for k, other in ((a, b), (b, a)):
            if (roles[k]["role"] == NOT_IN_INVENTORY and roles[k]["origin"] == RAW_ONLY
                    and roles[other]["quantity"] in rain.response.quantities):
                nearest = RAIN_ENTRY_ID
    else:
        label = "new"
    return {
        "label": label,
        "catalogue_ids": sorted({h.relation_id for h in matching if h.relation_id}),
        "entries": entries,
        "nearest_entry": nearest,
    }


def _adr064_lookup(adr064: Optional[Mapping[str, Any]]) -> Optional[dict[tuple, dict[str, Any]]]:
    if adr064 is None:
        return None
    out = {}
    for h in adr064["sources"]["catalogue"]["hypotheses"]:
        out[(h["driver"], h["response"], h["relation_id"])] = h
    return out


def _missed(index: _Index, hypotheses: Sequence[Hypothesis], suggestive_pairs: set[tuple[str, str]],
            adr064: Optional[Mapping[str, Any]]) -> list[dict[str, Any]]:
    found = set(index.found_pairs())
    lookup = _adr064_lookup(adr064)
    out = []
    for h in hypotheses:
        pair = (h.driver, h.response) if h.driver < h.response else (h.response, h.driver)
        if pair in found:
            continue
        ps = [c.p_tail for c in index.by_pair.get(pair, []) if c.status == TESTED and c.p_tail is not None]
        source = None if lookup is None else lookup.get((h.driver, h.response, h.relation_id))
        out.append({
            "driver": h.driver,
            "response": h.response,
            "relation_id": h.relation_id,
            "kind": h.kind,
            "best_p_tail": _num(min(ps)) if ps else None,
            "suggestive": pair in suggestive_pairs,
            "adr064_status": None if source is None else source.get("status"),
            "adr064_reason": None if source is None else source.get("reason"),
        })
    return out


def missed(cells: Sequence[Cell], nodes: Sequence[ChannelBinding],
           adr064: Optional[Mapping[str, Any]] = None) -> list[dict[str, Any]]:
    """Every catalogue hypothesis whose pair is not found: best p_tail, suggestive flag, ADR-064 status.

    ``adr064``: the ADR-064 report (``tests/research/results/relation_graph.json``, read by the
    runner); the status and reason of the same hypothesis in its catalogue source.
    """
    index = _Index(cells)
    sugg = {(s["a"], s["b"]) for s in _suggestive(index)}
    return _missed(index, _hypotheses(nodes), sugg, adr064)


# --------------------------------------------------------------------------- #
# §5, §6: build the links
# --------------------------------------------------------------------------- #


def _link(index: _Index, pair: tuple[str, str], hypotheses: Sequence[Hypothesis],
          roles: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    for key in pair:
        if key not in roles:
            raise ValueError(f"channel {key!r} has neither a channel row nor a node")
    decision = index.decisions()[pair]
    if not decision["found"]:
        raise ValueError(f"pair {pair} is not found; it has no link")
    pair_cells = index.by_pair[pair]
    sig = sorted((c for c in pair_cells if c.significant), key=_cell_order)
    reps = [c for c in sig if _replicates(c, index.counterpart(c))]
    if not reps:
        # §5.2 as amended: the confirming cell has p_tail <= 0.025, so it replicates.
        raise ValueError(f"found link {pair} has no replicated cell")
    summary = _significant_summary(pair_cells)
    return {
        "a": pair[0],
        "b": pair[1],
        "role_a": roles[pair[0]]["role"],
        "role_b": roles[pair[1]]["role"],
        "grade": grade(summary["families"], decision["found"]),
        "pair_p": decision["pair_p"],
        "pair_q": decision["pair_q"],
        "candidates": dict(decision["candidates"]),
        "confirming_cell": copy.deepcopy(decision["confirming_cell"]),
        "families": summary["families"],
        "methods": summary["methods"],
        "replicated": True,
        "replicated_cells": [_ref(c) for c in reps],
        "strata": summary["strata"],
        "strength": strength(pair_cells),
        "lag": lag(pair_cells),
        "direction": direction(pair, pair_cells),
        "physics": physics(pair, pair_cells, hypotheses, roles),
        "diagnostics": None,
    }


def _strength_key(link: Mapping[str, Any]) -> float:
    rs = [abs(link["strength"][f"r_{p}"]) for p in PERIOD_NAMES if link["strength"][f"r_{p}"] is not None]
    return max(rs) if rs else 0.0


def _counts(index: _Index, links: Sequence[Mapping[str, Any]],
            sugg: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    by_grade = {g: 0 for g in GRADES}
    by_label = {lab: {g: 0 for g in GRADES} for lab in LABELS}
    for link in links:
        by_grade[link["grade"]] += 1
        by_label[link["physics"]["label"]][link["grade"]] += 1
    found = {(lk["a"], lk["b"]) for lk in links}
    tests: dict[str, dict[str, int]] = {}
    untestable: dict[str, dict[str, int]] = {}
    per_stratum: dict[str, set] = {}
    for c in index.cells:
        if c.status == TESTED:
            tests.setdefault(c.method, {}).setdefault(c.period, 0)
            tests[c.method][c.period] += 1
        else:
            untestable.setdefault(c.method, {}).setdefault(c.reason, 0)
            untestable[c.method][c.reason] += 1
        if c.significant and pair_of(c) in found:
            per_stratum.setdefault(c.stratum, set()).add(pair_of(c))
    return {
        "by_grade": by_grade,
        "by_label_and_grade": by_label,
        "suggestive": len(sugg),
        "unconfirmed": sum(1 for s in sugg if UNCONFIRMED in s["basis"]),
        "pairs_tested": len(index.decisions()),
        "tests_per_method_and_period": {m: dict(sorted(v.items())) for m, v in sorted(tests.items())},
        "untestable_per_method_and_reason": {m: dict(sorted(v.items())) for m, v in sorted(untestable.items())},
        "significant_per_stratum": {s: len(v) for s, v in sorted(per_stratum.items())},
    }


def build_links(cells: Sequence[Cell], site: Any, nodes: Sequence[ChannelBinding],
                adr064: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """Links, suggestive pairs, missed catalogue hypotheses and counts (ADR-092 §5, §6).

    ``cells``: every cell after ``nulls.apply_fdr``. ``site``: read for its ``channels`` only
    (roles, origins). ``nodes``: the production inventory channels as ``ChannelBinding`` (only
    channels with an inventory row). One link per FOUND pair (§5.1 as amended), sorted by grade
    (high, medium), then by the larger of |r_A| and |r_B|, descending, then by keys. Raises
    ``ValueError`` when a found link has no replicated cell. JSON-able; ``load_links`` reads it back.
    """
    index = _Index(cells)
    hypotheses = _hypotheses(nodes)
    roles = _roles(site.channels, nodes)
    links = [_link(index, pair, hypotheses, roles) for pair in index.found_pairs()]
    links.sort(key=lambda lk: (GRADES.index(lk["grade"]), -_strength_key(lk), lk["a"], lk["b"]))
    sugg = _suggestive(index)
    return {
        "links": links,
        "suggestive": sugg,
        "missed": _missed(index, hypotheses, {(s["a"], s["b"]) for s in sugg}, adr064),
        "counts": _counts(index, links, sugg),
    }


# --------------------------------------------------------------------------- #
# Strict loader
# --------------------------------------------------------------------------- #

_TOP_KEYS = frozenset({"links", "suggestive", "missed", "counts"})
_LINK_KEYS = frozenset({"a", "b", "role_a", "role_b", "grade", "pair_p", "pair_q", "candidates",
                        "confirming_cell", "families", "methods", "replicated", "replicated_cells", "strata",
                        "strength", "lag", "direction", "physics", "diagnostics"})
_REF_KEYS = frozenset({"method", "a", "b", "period", "stratum"})
_CONFIRMING_KEYS = _REF_KEYS | {"counterpart_p_tail", "confirmation_value"}
_CANDIDATE_KEYS = frozenset(PERIOD_NAMES)
_STRENGTH_KEYS = frozenset({*(f"r_{p}" for p in PERIOD_NAMES), *(f"mi_{p}" for p in PERIOD_NAMES),
                            "r_max", "r_max_stratum"})
_LAG_KEYS = frozenset({"minutes", "period", "significant"})
_LAGGED_KEYS = _REF_KEYS | {"lag_minutes"}
_PHYSICS_KEYS = frozenset({"label", "catalogue_ids", "entries", "nearest_entry"})
_ENTRY_KEYS = frozenset({"id", "driver", "response", "kind", "sign", "lag_min_minutes", "lag_max_minutes",
                         "condition", "direction_agrees", "sign_agrees", "lag_in_range", "condition_agrees"})
_SUGGESTIVE_KEYS = frozenset({"a", "b", "basis", "pair_p", "pair_q", "candidates", "families", "methods",
                              "strata", "evidence"})
_EVIDENCE_KEYS = _REF_KEYS | {"p_tail", "other_period", "other_p_tail"}
_MISSED_KEYS = frozenset({"driver", "response", "relation_id", "kind", "best_p_tail", "suggestive",
                          "adr064_status", "adr064_reason"})
_COUNTS_KEYS = frozenset({"by_grade", "by_label_and_grade", "suggestive", "unconfirmed", "pairs_tested",
                          "tests_per_method_and_period", "untestable_per_method_and_reason",
                          "significant_per_stratum"})


def _keys(data: Any, expected: frozenset, where: str) -> None:
    if not isinstance(data, Mapping):
        raise ValueError(f"{where}: expected an object, got {type(data).__name__}")
    unknown = sorted(set(data) - expected)
    if unknown:
        raise ValueError(f"{where}: unknown keys {unknown}")
    missing = sorted(expected - set(data))
    if missing:
        raise ValueError(f"{where}: missing keys {missing}")


def _list(data: Any, where: str) -> list:
    if not isinstance(data, list):
        raise ValueError(f"{where}: expected a list, got {type(data).__name__}")
    return data


def load_links(data: Mapping[str, Any]) -> dict[str, Any]:
    """A deep copy of a ``build_links`` result read from JSON; ``ValueError`` on an unknown or missing key
    or on an unknown grade or label."""
    _keys(data, _TOP_KEYS, "links report")
    for i, link in enumerate(_list(data["links"], "links")):
        w = f"links[{i}]"
        _keys(link, _LINK_KEYS, w)
        if link["grade"] not in GRADES:
            raise ValueError(f"{w}: grade {link['grade']!r} not in {GRADES}")
        if link["replicated"] is not True:
            raise ValueError(f"{w}: a found link is replicated")
        _keys(link["candidates"], _CANDIDATE_KEYS, f"{w}.candidates")
        _keys(link["confirming_cell"], _CONFIRMING_KEYS, f"{w}.confirming_cell")
        for j, ref in enumerate(_list(link["replicated_cells"], f"{w}.replicated_cells")):
            _keys(ref, _REF_KEYS, f"{w}.replicated_cells[{j}]")
        _keys(link["strength"], _STRENGTH_KEYS, f"{w}.strength")
        _keys(link["lag"], _LAG_KEYS, f"{w}.lag")
        for j, ref in enumerate(_list(link["lag"]["significant"], f"{w}.lag.significant")):
            _keys(ref, _LAGGED_KEYS, f"{w}.lag.significant[{j}]")
        _keys(link["physics"], _PHYSICS_KEYS, f"{w}.physics")
        if link["physics"]["label"] not in LABELS:
            raise ValueError(f"{w}: label {link['physics']['label']!r} not in {LABELS}")
        for j, entry in enumerate(_list(link["physics"]["entries"], f"{w}.physics.entries")):
            _keys(entry, _ENTRY_KEYS, f"{w}.physics.entries[{j}]")
    for i, s in enumerate(_list(data["suggestive"], "suggestive")):
        _keys(s, _SUGGESTIVE_KEYS, f"suggestive[{i}]")
        basis = _list(s["basis"], f"suggestive[{i}].basis")
        if not basis or any(b not in BASES for b in basis):
            raise ValueError(f"suggestive[{i}]: basis {basis!r} must be a non-empty list of {BASES}")
        _keys(s["candidates"], _CANDIDATE_KEYS, f"suggestive[{i}].candidates")
        for j, ev in enumerate(_list(s["evidence"], f"suggestive[{i}].evidence")):
            _keys(ev, _EVIDENCE_KEYS, f"suggestive[{i}].evidence[{j}]")
    for i, m in enumerate(_list(data["missed"], "missed")):
        _keys(m, _MISSED_KEYS, f"missed[{i}]")
    _keys(data["counts"], _COUNTS_KEYS, "counts")
    if set(data["counts"]["by_grade"]) != set(GRADES):
        raise ValueError(f"counts.by_grade: keys must be {GRADES}")
    for label, per_grade in data["counts"]["by_label_and_grade"].items():
        if label not in LABELS or set(per_grade) != set(GRADES):
            raise ValueError(f"counts.by_label_and_grade[{label!r}]: label in {LABELS}, keys {GRADES}")
    return copy.deepcopy(dict(data))
