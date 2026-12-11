"""Why the heating-rest rule cleared the lost REAL-1 true pipe episodes: report only (ADR-058 D5, task HR-5).

Pure functions; no tenant file, no detector, no database:

- ``losses``: the stuck_tolerant ``true_lost`` entries of the committed
  heating-rest recheck on a heating pipe (``heating_rest_check.pipe_keys`` of
  REAL-1's inventory) lost in ``no_config``, in the file's order. Read, never
  typed;
- ``episode_now``: whether a ``no_config`` stuck_tolerant episode of the same
  binding in the committed recheck still overlaps the span (``rr.overlapping``);
- ``span_facts``: per span, which demand source decided each sample (ADR-055
  4.2: the setpoint when air and setpoint are finite, else the outdoor when
  air and outdoor are finite, else no demand data), the shares, the share the
  detector's own heating explanation covers, and the distance to the
  threshold in units of ``margin`` (dimensionless). ``margin`` itself never
  leaves the function;
- ``build_report`` and ``render_report``: the JSON and the Markdown. No level
  and no calibrated value is written (ADR-047 D5, ``rr.forbidden_keys``); no
  run time, date or host, so the same inputs give the same bytes.

Changes no rule, constant or threshold (ADR-058 D5).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

import numpy as np
import pandas as pd

from tests.research.product import heating_rest_check as hrc
from tests.research.product import real_data_recheck as rr

STUCK_ID = rr.STUCK_ID
ARM = "no_config"
DEMAND_SOURCES: tuple[str, ...] = ("air", "setpoint", "outdoor")

FACT_KEYS: tuple[str, ...] = (
    "samples",
    "air_finite_share", "setpoint_finite_share", "outdoor_finite_share",
    "share_setpoint_decided", "share_outdoor_decided", "share_no_demand_data",
    "share_not_demanded_of_known",
    "share_explained",
    "explained_at_onset",
    "first_explained_hours",
    "air_above_setpoint_median_units", "air_above_setpoint_min_units",
    "outdoor_above_air_median_units",
    "deciding_source",
)
SPAN_KEYS: tuple[str, ...] = (
    "detector", "binding_key", "onset", "end", "duration_hours", "rule", "lost_in", "reason", "onset_month",
    "demand_keys", "params_has_heating_rest", "episode_now", *FACT_KEYS,
)
REPORT_KEYS: tuple[str, ...] = ("meta", "spans")

LIMIT_UNITS = (
    "values in units are (difference) / the calibrated heating-rest threshold of the air channel, dimensionless; "
    "no level and no calibrated value is written (ADR-047 D5)"
)
LIMIT_REPORT_ONLY = "report only: no rule, constant or threshold changes (ADR-058 D5)"
LIMIT_ARM = "arm no_config; all four arms have equal stuck_tolerant episodes in the heating-rest recheck"
LIMIT_ASKED = "the four spans of 6-7 November and 31 December 2026 are those Eugene and the HR-2 review asked about"
LIMITS: tuple[str, ...] = (LIMIT_UNITS, LIMIT_REPORT_ONLY, LIMIT_ARM, LIMIT_ASKED)


# ---------------------------------------------------------------------------
# the losses
# ---------------------------------------------------------------------------


def losses(before: Mapping[str, Any], recheck: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The recheck's stuck_tolerant ``true_lost`` entries on a heating pipe, lost in ``no_config``, in file order."""
    pipes = set(hrc.pipe_keys(before))
    return [
        dict(e) for e in recheck["true_lost"]
        if e["detector"] == STUCK_ID and e["binding_key"] in pipes and ARM in (e.get("lost_in") or [])
    ]


def episode_now(entry: Mapping[str, Any], recheck: Mapping[str, Any]) -> bool:
    """Whether any ``no_config`` stuck_tolerant episode of the same binding in the recheck overlaps the span."""
    episodes = [e for e in recheck["arms"][ARM]["episodes"] if e["detector"] == STUCK_ID]
    return bool(rr.overlapping(entry, episodes))


# ---------------------------------------------------------------------------
# the facts of one span
# ---------------------------------------------------------------------------


def _utc(x: Any) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _share(n: int, d: int) -> float | None:
    return round(float(n) / float(d), 3) if d > 0 else None


def _r2(x: float) -> float:
    return round(float(x), 2)


def span_facts(
    index: Any,
    air: Any,
    setpoint: Any,
    outdoor: Any,
    explained: Any,
    margin: float,
    onset: Any,
    end: Any,
) -> dict[str, Any]:
    """The demand facts of the samples in ``[onset, end]``; arrays are aligned to the pipe's finite samples.

    ``explained`` is the detector's own heating explanation per sample
    (``stuck_tolerant._heating_explained``). Units are differences divided by
    ``margin``; ``margin`` is not returned. ``deciding_source`` is the source
    that decided the most samples ('setpoint', 'outdoor', or 'none' for no
    demand data); a tie goes to the earlier of that order.
    """
    margin = float(margin)
    if not np.isfinite(margin) or margin <= 0.0:
        raise ValueError("margin must be a positive finite number")
    idx = pd.DatetimeIndex(index)
    idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
    a = np.asarray(air, dtype="float64")
    sp = np.asarray(setpoint, dtype="float64")
    od = np.asarray(outdoor, dtype="float64")
    ex = np.asarray(explained, dtype=bool)
    if not (len(idx) == a.size == sp.size == od.size == ex.size):
        raise ValueError("index, air, setpoint, outdoor and explained must have the same length")
    t0, t1 = _utc(onset), _utc(end)
    mask = np.asarray((idx >= t0) & (idx <= t1), dtype=bool)
    ts = idx[mask]
    a, sp, od, ex = a[mask], sp[mask], od[mask], ex[mask]
    n = int(mask.sum())

    air_ok = np.isfinite(a)
    by_setpoint = air_ok & np.isfinite(sp)
    by_outdoor = air_ok & np.isfinite(od) & ~by_setpoint
    known = by_setpoint | by_outdoor
    no_data = ~known
    with np.errstate(invalid="ignore"):
        above_sp = (a - sp) / margin
        out_above = (od - a) / margin
        # the rule's own comparison (stuck_tolerant._heating_explained), not the divided form

        not_demanded = (by_setpoint & ((a - sp) > margin)) | (by_outdoor & ((od - a) > margin))

    n_sp, n_out, n_none, n_known = int(by_setpoint.sum()), int(by_outdoor.sum()), int(no_data.sum()), int(known.sum())
    counts = (("setpoint", n_sp), ("outdoor", n_out), ("none", n_none))
    deciding = max(counts, key=lambda kv: kv[1])[0] if n > 0 else "none"

    first = np.flatnonzero(ex)
    first_hours = _r2((ts[int(first[0])] - t0).total_seconds() / 3600.0) if first.size else None

    sp_units = above_sp[by_setpoint]
    out_units = out_above[by_outdoor]
    return {
        "samples": n,
        "air_finite_share": _share(int(air_ok.sum()), n),
        "setpoint_finite_share": _share(int(np.isfinite(sp).sum()), n),
        "outdoor_finite_share": _share(int(np.isfinite(od).sum()), n),
        "share_setpoint_decided": _share(n_sp, n),
        "share_outdoor_decided": _share(n_out, n),
        "share_no_demand_data": _share(n_none, n),
        "share_not_demanded_of_known": _share(int(not_demanded.sum()), n_known),
        "share_explained": _share(int(ex.sum()), n),
        "explained_at_onset": bool(ex[0]) if n > 0 else None,
        "first_explained_hours": first_hours,
        "air_above_setpoint_median_units": _r2(np.median(sp_units)) if sp_units.size else None,
        "air_above_setpoint_min_units": _r2(np.min(sp_units)) if sp_units.size else None,
        "outdoor_above_air_median_units": _r2(np.median(out_units)) if out_units.size else None,
        "deciding_source": deciding,
    }


# ---------------------------------------------------------------------------
# the report
# ---------------------------------------------------------------------------


def demand_keys(heating_rest: Mapping[str, Any] | None) -> dict[str, str | None]:
    """The channel keys of a heating_rest block (None for a missing source or block); never ``margin``."""
    block = heating_rest if isinstance(heating_rest, Mapping) else {}
    return {k: (None if block.get(k) is None else str(block.get(k))) for k in DEMAND_SOURCES}


def build_report(meta: Mapping[str, Any], entries: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """``{'meta', 'spans'}``. Each entry: ``loss`` (a ``losses`` entry), ``demand_keys``,
    ``params_has_heating_rest``, ``episode_now`` and ``facts`` (``span_facts``).

    Raises ValueError when the result would hold a key of ``rr.FORBIDDEN_KEYS``.
    """
    spans = []
    for item in entries:
        e = item["loss"]
        span = {
            "detector": e["detector"],
            "binding_key": e["binding_key"],
            "onset": e["onset"],
            "end": e["end"],
            "duration_hours": e.get("duration_hours"),
            "rule": e.get("rule"),
            "lost_in": list(e.get("lost_in") or []),
            "reason": e.get("reason"),
            "onset_month": _utc(e["onset"]).strftime("%Y-%m"),
            "demand_keys": dict(item["demand_keys"]),
            "params_has_heating_rest": bool(item["params_has_heating_rest"]),
            "episode_now": bool(item["episode_now"]),
            **dict(item["facts"]),
        }
        spans.append(span)
    report = {"meta": dict(meta), "spans": spans}
    found = rr.forbidden_keys(report)
    if found:
        raise ValueError(f"report would hold a level or calibrated value: {found[:5]}")
    return report


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def _fmt(x: Any) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, bool):
        return "yes" if x else "no"
    return str(x).replace("|", "\\|")


_TABLE: tuple[tuple[str, str], ...] = (
    ("binding", "binding_key"),
    ("onset (UTC)", "onset"),
    ("duration h", "duration_hours"),
    ("onset month", "onset_month"),
    ("deciding source", "deciding_source"),
    ("samples", "samples"),
    ("air finite", "air_finite_share"),
    ("setpoint finite", "setpoint_finite_share"),
    ("outdoor finite", "outdoor_finite_share"),
    ("setpoint decided", "share_setpoint_decided"),
    ("outdoor decided", "share_outdoor_decided"),
    ("no demand data", "share_no_demand_data"),
    ("not demanded of known", "share_not_demanded_of_known"),
    ("explained", "share_explained"),
    ("explained at onset", "explained_at_onset"),
    ("first explained h", "first_explained_hours"),
    ("air - setpoint median units", "air_above_setpoint_median_units"),
    ("air - setpoint min units", "air_above_setpoint_min_units"),
    ("outdoor - air median units", "outdoor_above_air_median_units"),
)


def _ordered(spans: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(spans, key=lambda s: (s["binding_key"], _utc(s["onset"])))


def render_report(report: Mapping[str, Any]) -> str:
    """The Markdown: (1) one row per span by binding and onset, (2) demand keys per binding, (3) the limits."""
    meta = report.get("meta") or {}
    spans = _ordered(report["spans"])
    lines = [
        "# Why the heating-rest rule cleared the lost REAL-1 true pipe episodes (HR-5, ADR-058 D5)",
        "",
        f"Recheck: `{_fmt(meta.get('recheck_path'))}`; REAL-1: `{_fmt(meta.get('before_path'))}`; "
        f"arm `{_fmt(meta.get('arm'))}`.",
        "",
        f"Readings: {_fmt(meta.get('readings_source'))}",
        "",
        "## 1. The spans",
        "",
        "| " + " | ".join(h for h, _ in _TABLE) + " |",
        "|" + "---|" * len(_TABLE),
    ]
    for s in spans:
        lines.append("| " + " | ".join(_fmt(s.get(k)) for _, k in _TABLE) + " |")
    lines += ["", "## 2. Demand keys per binding", "", "| binding | air | setpoint | outdoor | params_has_heating_rest |",
              "|---|---|---|---|---|"]
    seen: dict[str, Mapping[str, Any]] = {}
    for s in spans:
        seen.setdefault(s["binding_key"], s)
    for key, s in seen.items():
        dk = s.get("demand_keys") or {}
        lines.append(f"| {_fmt(key)} | {_fmt(dk.get('air'))} | {_fmt(dk.get('setpoint'))} | "
                     f"{_fmt(dk.get('outdoor'))} | {_fmt(s.get('params_has_heating_rest'))} |")
    lines += ["", "## 3. Limits", ""]
    lines += [f"- {x}" for x in meta.get("limits") or LIMITS]
    return "\n".join(lines) + "\n"
