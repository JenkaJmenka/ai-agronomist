"""Broken links of one greenhouse's relation graph: frame check, frozen model, M3, M4 and the three lines (ADR-064 §6, §7, §17; RG-7).

- ``frame_check(frame)`` (ADR-064 §17.4): the cadence, rows, missing and off-grid samples of the channel-key
  frame, the samples per window and the size of ONE dense window array. ``frame_blocked`` names why a run must
  stop. Nothing is resampled, trimmed or repaired.
- ``graph_model(frame, hypothesis_file, nodes)``: validates the FIRST answer's hypotheses as RG-6 does, fits the
  links and calibrates the one k on the CALIBRATION weeks with RG-3's ``build_graph``. The test weeks and every
  other week are only scored. The light channel (``relation_validation.light_binding_of``) and its dark level
  (``dark_level_of`` over the calibration weeks, ADR-064 §16) are part of the frozen model; the day and night
  masks of a frame that is scored are built from THAT frame's light column and the frozen level (``masks_for``).
- ``m3_block``: per link and per channel the shares of the window reasons on the calibration and the test weeks;
  k and the power block COPIED from ``relation_breaks.summary_json`` (never recomputed with another rule); per
  link ``state``, ``power_reason`` and ``gain_windows`` beside ``gain_windows_min``; the budget of the graph's
  alerts with ``tests.research.injection.metrics.budget``.
- ``m4_block``: RR-1's ``evaluate`` per family variant, next to the copied figures of the rules
  (``baseline_rules.json``) and of the selected configuration of ``relation_spike_v2.json``, with their commits.
- ``lines_of(report)``: ``humidity_link_stable``, ``separates_humidity_episodes`` and ``budget`` from the
  report's own figures (``check_report`` calls the same function).

The rule, its levels and the week lists are RG-2's and RG-3's library, ``src/config.py`` and
``tests/research/injection/weeks.py``. Nothing here is tuned after a number was seen.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.config import (
    RELATION_GRAPH_WINDOW_MINUTES,
    SITE_DETECTOR_BUDGET_MEDIAN,
    SITE_DETECTOR_BUDGET_P90,
)
from src.models.site_detection import relation_breaks as rb
from src.models.site_detection import relation_validation as rv
from src.models.site_detection.contracts import ChannelBinding
from tests.research.f2_mapping.harness import REPO_ROOT
from tests.research.injection import detector_api
from tests.research.injection.faults import FAMILIES
from tests.research.injection.metrics import Alert, budget, wilson_interval
from tests.research.injection.weeks import CLEAN_WEEKS_CALIBRATION, CLEAN_WEEKS_TEST
from tests.research.relation_graph import frame as frame_mod
from tests.research.relation_graph import hypotheses as hyp

REPORT_KIND = "relation_graph_breaks"
REPORT_KEYS: tuple[str, ...] = ("report_kind", "meta", "nodes", "catalogue", "m3", "m4", "m5", "lines")
LINE_NAMES: tuple[str, ...] = ("humidity_link_stable", "separates_humidity_episodes", "budget")
RELATIVE_HUMIDITY = "relative_humidity"
IDENTITY = rb.IDENTITY_KIND
CONFIRMED = "confirmed"

# An operational limit, not a detection level (ADR-064 §17.4): relation_breaks holds about six dense window
# arrays of (grid rows x samples per window) floats at once per link. A year at 5 minutes is about 20 MB per
# array by the architect's arithmetic, a year at 1 minute about 505 MB (blocked).
MAX_DENSE_WINDOW_ARRAY_MB = 256
BYTES_PER_SAMPLE = 8

# The reasons a link's window can carry in ``relation_breaks.score_graph`` (testability, or silent/identity).
LINK_REASONS: tuple[str, ...] = (rb.TESTABLE, rb.DRIVER_STILL, rb.COVERAGE, rb.NO_POWERED_LINK, rb.IDENTITY_EXCLUDED)
CHANNEL_STATUSES: tuple[str, ...] = (rb.BROKEN, rb.HOLDS, rb.NOT_TESTABLE)
CHANNEL_REASONS: tuple[str, ...] = rb.NOT_TESTABLE_REASONS
SPLITS: tuple[str, ...] = ("calibration", "test")

RULES_FILE = REPO_ROOT / "tests" / "research" / "results" / "baseline_rules.json"
SPIKE_FILE = REPO_ROOT / "tests" / "research" / "results" / "relation_spike_v2.json"
COPIED_SPLITS: tuple[str, ...] = ("calibration", "test", "all")
COPIED_FIELDS: tuple[str, ...] = (
    "events", "hits", "recall", "recall_wilson95", "clean_coincidence", "clean_coincidence_rate",
    "clean_coincidence_wilson95",
)


# --------------------------------------------------------------------------- #
# (8) Frame check
# --------------------------------------------------------------------------- #


def frame_check(frame: pd.DataFrame) -> dict[str, Any]:
    """Cadence and size figures of the channel-key frame (ADR-064 §17.4). Pure: reads only the index.

    ``sample_interval_minutes``: the median interval (``relation_validation.sample_interval``); ``rows``;
    ``grid_rows``: samples of the regular grid from the first to the last timestamp; ``missing_samples``: grid
    samples without a row; ``off_grid_timestamps``: rows that do not lie on that grid; ``samples_per_window``:
    ``RELATION_GRAPH_WINDOW_MINUTES`` divided by the interval; ``dense_window_array_mb``: grid rows x samples per
    window x 8 bytes, in MB (10^6 bytes).
    """
    idx = frame.index
    step = rv.sample_interval(idx)
    ns = idx.asi8
    first, last = int(ns[0]), int(ns[-1])
    off = (ns - first) % step.value != 0
    grid_rows = (last - first) // step.value + 1
    per_window = RELATION_GRAPH_WINDOW_MINUTES / (step / pd.Timedelta(minutes=1))
    samples_per_window = round(per_window)
    mb = grid_rows * samples_per_window * BYTES_PER_SAMPLE / 1e6
    return {
        "sample_interval_minutes": step / pd.Timedelta(minutes=1),
        "rows": len(idx),
        "grid_rows": int(grid_rows),
        "missing_samples": int(grid_rows - int((~off).sum())),
        "off_grid_timestamps": int(off.sum()),
        "samples_per_window": samples_per_window,
        "dense_window_array_mb": round(mb, 3),
        "max_dense_window_array_mb": MAX_DENSE_WINDOW_ARRAY_MB,
        "first_timestamp": pd.Timestamp(first, tz="UTC").isoformat(),
        "last_timestamp": pd.Timestamp(last, tz="UTC").isoformat(),
    }


def frame_blocked(check: Mapping[str, Any]) -> str | None:
    """Why the run must stop, or None. Reads ``MAX_DENSE_WINDOW_ARRAY_MB`` at call time (a test may change it)."""
    reasons = []
    if check["off_grid_timestamps"] > 0:
        reasons.append(
            f"{check['off_grid_timestamps']} timestamp(s) lie off the regular {check['sample_interval_minutes']:g}-minute "
            "grid (relation_breaks raises ValueError there); nothing is resampled or repaired"
        )
    if check["dense_window_array_mb"] > MAX_DENSE_WINDOW_ARRAY_MB:
        reasons.append(
            f"one dense window array is {check['dense_window_array_mb']:.1f} MB, above MAX_DENSE_WINDOW_ARRAY_MB "
            f"{MAX_DENSE_WINDOW_ARRAY_MB} (about six exist at once per link)"
        )
    return "; ".join(reasons) if reasons else None


def frame_line(check: Mapping[str, Any]) -> str:
    return (
        f"frame: interval {check['sample_interval_minutes']:g} min, {check['rows']} rows, "
        f"{check['missing_samples']} missing samples on the grid, {check['off_grid_timestamps']} off-grid timestamps, "
        f"{check['samples_per_window']} samples per window, one dense window array {check['dense_window_array_mb']:.1f} MB "
        f"(limit {check['max_dense_window_array_mb']} MB)"
    )


# --------------------------------------------------------------------------- #
# (1) The frozen graph model
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class GraphRun:
    """The model frozen on the calibration weeks of the clean frame, and that frame's scoring inputs."""

    levels: pd.DataFrame
    anom: pd.DataFrame
    results: tuple[rv.EdgeResult, ...]
    model: rb.GraphModel
    light: ChannelBinding | None
    dark_level: float | None
    masks: dict[str, pd.Series] | None
    hypothesis_file: hyp.HypothesisFile

    @property
    def light_key(self) -> str | None:
        return self.light.channel_key if self.light is not None else None


def week_frames(levels: pd.DataFrame, weeks: Mapping[Any, tuple[Any, Any]]) -> list[pd.DataFrame]:
    """One frame per week, samples ``start <= t < end`` (the slicing of ``relation_validation``)."""
    out = []
    for start, end in weeks.values():
        a = int(levels.index.searchsorted(pd.Timestamp(start), side="left"))
        b = int(levels.index.searchsorted(pd.Timestamp(end), side="left"))
        out.append(levels.iloc[a:b])
    return out


def masks_for(levels: pd.DataFrame, light_key: str | None, dark_level: float | None) -> dict[str, pd.Series] | None:
    """The day and night masks of THIS frame: its own light column against the FROZEN dark level.

    None without a light channel: every ``day``/``night`` link is then ``condition_unavailable`` and needs no mask.
    """
    if light_key is None:
        return None
    return {c: rv.condition_mask(levels, c, light_key, dark_level) for c in ("day", "night")}


def model_columns(nodes: Sequence[ChannelBinding], hypotheses: Iterable[Any]) -> list[str]:
    keys = {n.channel_key for n in nodes}
    for h in hypotheses:
        keys.update((h.driver, h.response))
    return sorted(keys)


def _levels_for(frame: pd.DataFrame, keys: Sequence[str]) -> pd.DataFrame:
    missing = [k for k in keys if k not in frame.columns]
    if missing:
        raise ValueError(f"channel keys not in the frame: {missing}")
    return frame[list(keys)]


def graph_model(
    frame: pd.DataFrame, hypothesis_file: str | Path | hyp.HypothesisFile, nodes: Sequence[ChannelBinding]
) -> GraphRun:
    """Validate the FIRST answer, fit the links and calibrate k on the calibration weeks (see the module docstring)."""
    doc = hypothesis_file if isinstance(hypothesis_file, hyp.HypothesisFile) else hyp.from_file(hypothesis_file)
    hyps = hyp.graph(doc)
    levels = _levels_for(frame, model_columns(nodes, hyps))
    anom = rv.anomalies(levels)
    light = rv.light_binding_of(nodes)
    light_key = light.channel_key if light is not None else None
    calibration = frame_mod.weeks("calibration")
    test = frame_mod.weeks("test")
    # One source for the frozen dark level (review N2): computed once here and handed to the validation, so the
    # validation's masks and the frozen model's masks use the same level.
    dark = rv.dark_level_of(week_frames(levels, calibration), light_key) if light_key is not None else None
    results = rv.validate_graph(anom, hyps, calibration, light_key, dark, test, frame=levels)
    masks = masks_for(levels, light_key, dark)
    model = rb.build_graph(anom, results, masks, calibration)
    return GraphRun(levels, anom, tuple(results), model, light, dark, masks, doc)


def score_frame(run: GraphRun, levels: pd.DataFrame | None = None) -> rb.GraphScore:
    """Score a frame of levels (default: the clean one) with the frozen model and THAT frame's masks."""
    if levels is None:
        return rb.score_graph(run.anom, run.model, run.masks)
    levels = _levels_for(levels, list(run.levels.columns))
    return rb.score_graph(rv.anomalies(levels), run.model, masks_for(levels, run.light_key, run.dark_level))


def alerts_of(run: GraphRun, levels: pd.DataFrame | None = None) -> list[Alert]:
    """``Alert(channel, timestamp)`` for every broken channel window of a frame (``relation_breaks.graph_alerts``)."""
    if levels is None:
        anom, masks = run.anom, run.masks
    else:
        levels = _levels_for(levels, list(run.levels.columns))
        anom, masks = rv.anomalies(levels), masks_for(levels, run.light_key, run.dark_level)
    return [Alert(channel, ts) for channel, ts in rb.graph_alerts(anom, run.model, masks)]


# --------------------------------------------------------------------------- #
# M3
# --------------------------------------------------------------------------- #


# ``metrics.budget`` calls the largest weekly episode count ``max``; ``max`` is a forbidden key of the report
# (``graph.FORBIDDEN_KEYS``, a level's name), so the count is written as ``max_per_week``. Nothing else changes.
MAX_PER_WEEK = "max_per_week"


def counts_budget(obj: Any) -> Any:
    """A ``metrics.budget`` result with every key ``max`` written as ``max_per_week``."""
    if isinstance(obj, Mapping):
        return {(MAX_PER_WEEK if k == "max" else k): counts_budget(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [counts_budget(v) for v in obj]
    return obj


def split_rows(index: pd.DatetimeIndex, split: str) -> np.ndarray:
    """Boolean rows of ``index`` inside the weeks of ``split``."""
    keep = np.zeros(len(index), dtype=bool)
    for start, end in frame_mod.weeks(split).values():
        keep |= np.asarray((index >= start) & (index < end))
    return keep


def _shares(values: np.ndarray, names: Sequence[str]) -> dict[str, Any]:
    n = int(values.size)
    out: dict[str, Any] = {"windows": n}
    for name in names:
        out[name] = (int((values == name).sum()) / n) if n else None
    return out


def link_shares(reasons: np.ndarray) -> dict[str, Any]:
    """Shares of the link's window reasons and ``not_testable`` (1 - testable); None shares without a window."""
    out = _shares(reasons, LINK_REASONS)
    out["not_testable"] = (1.0 - out[rb.TESTABLE]) if out["windows"] else None
    return out


def channel_shares(status: np.ndarray, reason: np.ndarray) -> dict[str, Any]:
    """Shares of the channel statuses and of the not-testable reasons, all as shares of every window."""
    out = _shares(status, CHANNEL_STATUSES)
    n = out["windows"]
    for name in CHANNEL_REASONS:
        out[name] = (int((reason == name).sum()) / n) if n else None
    return out


def _edge_key(driver: str, response: str, relation_id: str | None) -> tuple[str, str, str | None]:
    return (driver, response, relation_id)


def m3_block(run: GraphRun, score: rb.GraphScore, nodes: Sequence[ChannelBinding]) -> dict[str, Any]:
    """M3 on the scored clean frame; k and power copied from ``summary_json`` of the frozen model."""
    summary = rb.summary_json(run.model)
    rh = {n.channel_key for n in nodes if n.quantity == RELATIVE_HUMIDITY}
    rows = {s: split_rows(score.index, s) for s in SPLITS}
    stability = {
        _edge_key(r.driver, r.response, r.relation_id): (r.stability or {}).get("status")
        for r in run.results if r.status == CONFIRMED
    }

    links: list[dict[str, Any]] = []
    if len(summary["links"]) != len(score.links):
        raise RuntimeError("summary_json and score_graph list a different number of links")
    for entry, (gl, frame) in zip(summary["links"], score.links):
        if (entry["driver"], entry["response"]) != (gl.link.driver, gl.link.response):
            raise RuntimeError("summary_json and score_graph list the links in a different order")
        reasons = frame["reason"].to_numpy(dtype=object)
        links.append({
            "driver": entry["driver"],
            "response": entry["response"],
            "relation_id": entry["relation_id"],
            "kind": entry["kind"],
            "condition": gl.link.condition,
            "condition_unavailable": bool(gl.link.condition_unavailable),
            "lag_star_minutes": gl.link.lag_star_minutes,
            "state": entry["state"],
            "power_reason": entry["power_reason"],
            "gain_windows": entry["gain_windows"],
            "gain_windows_min": summary["gain_windows_min"],
            "gain_ratio_median": entry["gain_ratio_median"],
            "gain_ratio_spread": entry["gain_ratio_spread"],
            "calibration_lowo_windows": entry["calibration_windows"],
            "calibration_lowo_share": entry["testability_share"],
            "stability_status": stability.get(_edge_key(gl.link.driver, gl.link.response, gl.link.relation_id)),
            "touches_relative_humidity": gl.link.driver in rh or gl.link.response in rh,
            "shares": {s: link_shares(reasons[rows[s]]) for s in SPLITS},
        })

    powered_channels = set(score.status.columns) - set(summary["power"]["channels_without_powered_link"])
    channels = []
    for ch in score.status.columns:
        st = score.status[ch].to_numpy(dtype=object)
        rs = score.reason[ch].to_numpy(dtype=object)
        channels.append({
            "channel": ch,
            "relative_humidity": ch in rh,
            "has_powered_link": ch in powered_channels,
            "shares": {s: channel_shares(st[rows[s]], rs[rows[s]]) for s in SPLITS},
        })
    ends = {c for gl in run.model.links for c in (gl.link.driver, gl.link.response)}

    alerts = alerts_of(run)
    return {
        "k_and_power": {
            "k": summary["k"],
            "usable": summary["usable"],
            "reason": summary["reason"],
            "first_k_all_weeks": summary["first_k_all_weeks"],
            "first_k_forward": summary["first_k_forward"],
            "first_k_both_checks": summary["first_k_both_checks"],
            "calibration_weeks": summary["calibration_weeks"],
            "gain_windows_min": summary["gain_windows_min"],
            "power": summary["power"],
        },
        "links": links,
        "channels": channels,
        "nodes_without_confirmed_link": sorted(n.channel_key for n in nodes if n.channel_key not in ends),
        "budget": {
            "test": counts_budget(budget(alerts, CLEAN_WEEKS_TEST)),
            "calibration": counts_budget(budget(alerts, CLEAN_WEEKS_CALIBRATION)),
            "alerts": len(alerts),
        },
    }


# --------------------------------------------------------------------------- #
# M4
# --------------------------------------------------------------------------- #


class _CleanCached:
    """A Detector that returns the clean alerts once computed: ``evaluate`` is called once per variant."""

    def __init__(self, detector: detector_api.Detector, clean: pd.DataFrame) -> None:
        self.name = detector.name
        self._detector = detector
        self._clean = clean
        self._clean_alerts: list[Alert] | None = None

    def alerts(self, raw_frame: pd.DataFrame) -> list[Alert]:
        if raw_frame is self._clean:
            if self._clean_alerts is None:
                self._clean_alerts = list(self._detector.alerts(raw_frame))
            return list(self._clean_alerts)
        return list(self._detector.alerts(raw_frame))


def variants(families: Iterable[Any] | None) -> list[tuple[str, str]]:
    """Every (family, variant) of ``FAMILIES`` by default; family names expand to their variants."""
    out: list[tuple[str, str]] = []
    for item in (FAMILIES if families is None else families):
        if isinstance(item, str):
            out.extend((item, v) for v in FAMILIES[item])
        else:
            family, variant = item
            FAMILIES[family][variant]  # KeyError on an unknown pair
            out.append((family, variant))
    return out


def _copied_split(block: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if block is None:
        return None
    return {f: block.get(f) for f in COPIED_FIELDS}


def copied_figures(report: Mapping[str, Any] | None, family: str, variant: str) -> dict[str, Any] | None:
    """The fields of ``COPIED_FIELDS`` per split of one variant of an ``evaluate`` report, as they stand there."""
    if report is None:
        return None
    block = (report.get("families") or {}).get(family, {}).get(variant)
    if block is None:
        return None
    return {s: _copied_split(block.get(s)) for s in COPIED_SPLITS}


def copied_sources(rules_path: Path = RULES_FILE, spike_path: Path = SPIKE_FILE) -> dict[str, Any]:
    """The two committed result files the M4 figures are copied from, with their source commits."""
    rules = json.loads(Path(rules_path).read_text(encoding="utf-8"))
    spike = json.loads(Path(spike_path).read_text(encoding="utf-8"))
    selected = spike["selected"]
    config = spike["configurations"][selected["config_id"]]
    return {
        "rules": {
            "path": _repo(rules_path), "commit": rules["meta"]["commit"], "detector": rules["detector"],
            "report": {"families": rules["families"]},
        },
        "relation_spike_v2": {
            "path": _repo(spike_path), "commit": spike["meta"]["commit"], "config_id": selected["config_id"],
            "report": config["report"],
        },
    }


def _repo(path: str | Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(path)


def variant_line(family: str, variant: str, block: Mapping[str, Any], seconds: float) -> str:
    t = block["test"]
    lo, hi = t["recall_wilson95"]
    clo, chi = t["clean_coincidence_wilson95"]
    return (
        f"m4: {family}:{variant} test recall {t['hits']}/{t['events']} [{lo:.3f}, {hi:.3f}], clean coincidence "
        f"{t['clean_coincidence']}/{t['events']} [{clo:.3f}, {chi:.3f}] ({seconds:.1f} s)"
    )


def m4_block(
    detector: detector_api.Detector,
    raw_frame: pd.DataFrame,
    families: Iterable[Any] | None = None,
    *,
    sources: Mapping[str, Any] | None = None,
    progress: Callable[[str], None] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """RR-1's ``evaluate`` once per variant (the clean alerts computed once), next to the copied figures.

    ``seed`` is passed to ``evaluate`` explicitly and the report's ``seed`` is the one ``evaluate`` returns
    (review N3), never a literal.
    """
    t0 = time.monotonic()
    src = dict(sources) if sources is not None else copied_sources()
    cached = _CleanCached(detector, raw_frame)
    out: dict[str, dict[str, Any]] = {}
    clean_budget = None
    used_seed: int | None = None
    for family, variant in variants(families):
        t1 = time.monotonic()
        rep = detector_api.evaluate(cached, raw_frame, [(family, variant)], seed=seed)
        block = rep["families"][family][variant]
        clean_budget = counts_budget(rep["budget"])
        used_seed = rep["seed"]
        out.setdefault(family, {})[variant] = {
            "relation_graph": block,
            "rules": copied_figures(src["rules"]["report"], family, variant),
            "relation_spike_v2": copied_figures(src["relation_spike_v2"]["report"], family, variant),
        }
        if progress is not None:
            progress(variant_line(family, variant, block, time.monotonic() - t1))
    return {
        "detector": detector.name,
        "seed": used_seed if used_seed is not None else int(seed),
        "families": out,
        "clean_budget": clean_budget,
        "copied_from": {name: {k: v for k, v in s.items() if k != "report"} for name, s in src.items()},
        "seconds": round(time.monotonic() - t0, 1),
    }


# --------------------------------------------------------------------------- #
# (4) Lines
# --------------------------------------------------------------------------- #


def _word(met: bool) -> str:
    return "met" if met else "not met"


def humidity_link_stable(links: Sequence[Mapping[str, Any]], nodes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Met when at least one listed (confirmed) link is powered, not identity, touches a relative_humidity node
    BY THE INVENTORY and passes the stability block of RG-6 on the test weeks."""
    rh = {n["channel_key"] for n in nodes if n["quantity"] == RELATIVE_HUMIDITY}
    touching = [lk for lk in links if lk["driver"] in rh or lk["response"] in rh]
    non_identity = [lk for lk in touching if lk["kind"] != IDENTITY]
    powered = [lk for lk in non_identity if lk["state"] == rb.CONFIRMED_POWERED]
    stable = [lk for lk in powered if lk.get("stability_status") == CONFIRMED]
    met = bool(stable)
    why = None
    if not met:
        if not rh:
            why = "no node has the quantity relative_humidity"
        elif not touching:
            why = "no confirmed link touches a relative_humidity node"
        elif not non_identity:
            why = "every confirmed humidity link is identity"
        elif not powered:
            why = "no non-identity humidity link is powered at k"
        else:
            why = "no powered non-identity humidity link passes the stability checks on the test weeks"
    return {
        "word": _word(met),
        "met": met,
        "relative_humidity_nodes": sorted(rh),
        "confirmed_humidity_links": len(touching),
        "non_identity": len(non_identity),
        "powered": len(powered),
        "powered_and_stable": len(stable),
        "links": [[lk["driver"], lk["response"], lk["relation_id"]] for lk in stable],
        "why": why,
    }


def _side(broken: int, n: int) -> dict[str, Any]:
    lo, hi = wilson_interval(broken, n)
    return {"broken": broken, "n": n, "share": (broken / n) if n else None, "wilson95": [lo, hi]}


def separates_humidity_episodes(table: Mapping[str, Mapping[str, int]]) -> dict[str, Any]:
    """Met when the lower Wilson 95 % bound of the share broken among the TRUE episodes is above the upper bound
    among the FALSE ones. Unclear episodes are shown and not read; an empty side is not met, with the reason."""
    true = _side(table["true"][rb.BROKEN], table["true"]["total"])
    false = _side(table["false"][rb.BROKEN], table["false"]["total"])
    empty = []
    if true["n"] == 0:
        empty.append("no true episode")
    if false["n"] == 0:
        empty.append("no false episode")
    why = "; ".join(empty) if empty else None
    met = why is None and true["wilson95"][0] > false["wilson95"][1]
    unclear = table["unclear"]
    return {
        "word": _word(met),
        "met": met,
        "true": true,
        "false": false,
        "not_read": {"unclear": {"broken": unclear[rb.BROKEN], "n": unclear["total"]}},
        "why": why,
    }


def budget_line(test_total: Mapping[str, Any], k_and_power: Mapping[str, Any]) -> dict[str, Any]:
    """Met when the graph's episodes per clean TEST week have median <= SITE_DETECTOR_BUDGET_MEDIAN and
    p90 <= SITE_DETECTOR_BUDGET_P90; an unusable graph is not met. The powered counts stand beside it."""
    power = k_and_power["power"]
    median, p90 = test_total.get("median"), test_total.get("p90")
    why = None
    if not k_and_power["usable"]:
        why = f"the graph is unusable ({k_and_power['reason']})"
    elif median is None or p90 is None:
        why = "no clean test week in the frame"
    met = why is None and median <= SITE_DETECTOR_BUDGET_MEDIAN and p90 <= SITE_DETECTOR_BUDGET_P90
    return {
        "word": _word(met),
        "met": met,
        "weeks": test_total.get("weeks"),
        "median": median,
        "p90": p90,
        "max_per_week": test_total.get(MAX_PER_WEEK),
        "budget_median": SITE_DETECTOR_BUDGET_MEDIAN,
        "budget_p90": SITE_DETECTOR_BUDGET_P90,
        "k": k_and_power["k"],
        "usable": k_and_power["usable"],
        "links_powered": power["links_powered"],
        "links": power["links"],
        "channels_with_powered_link": power["channels_with_powered_link"],
        "channels": power["channels"],
        "why": why,
    }


def lines_of(report: Mapping[str, Any]) -> dict[str, Any]:
    """The three lines from the report's own figures."""
    m3 = report["m3"]
    return {
        "humidity_link_stable": humidity_link_stable(m3["links"], report["nodes"]),
        "separates_humidity_episodes": separates_humidity_episodes(report["m5"]["table"]),
        "budget": budget_line(m3["budget"]["test"]["total"], m3["k_and_power"]),
    }


def power_recount(links: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """The powered counts beside k, recounted from the listed links' states (``check_report``)."""
    channels = sorted({c for lk in links for c in (lk["driver"], lk["response"])})
    powered = [lk for lk in links if lk["state"] == rb.CONFIRMED_POWERED]
    with_power = {c for lk in powered for c in (lk["driver"], lk["response"])}
    return {
        "links": sum(1 for lk in links if lk["kind"] != IDENTITY),
        "links_powered": len(powered),
        "channels": len(channels),
        "channels_with_powered_link": len(with_power),
        "channels_without_powered_link": [c for c in channels if c not in with_power],
    }


def node_rows(nodes: Sequence[ChannelBinding]) -> list[dict[str, Any]]:
    return [
        {"channel_key": n.channel_key, "role": n.role, "quantity": n.quantity, "unit": n.unit,
         "location": n.location, "status": n.status}
        for n in sorted(nodes, key=lambda b: b.channel_key)
    ]
