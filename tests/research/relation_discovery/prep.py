"""Data preparation for relation discovery (ADR-092 §3).

The file goes through the product's own parse (``parse_raw_rows``, chunk by chunk as
``cold_run_upload._read_chunks`` reads it), so channel keys are the stored keys and the
light column is in canonical W/m² by the product's conversion. Rain, which the parse skips
only for its name, is added from the raw reader with origin ``raw_only``. Roles, quantities
and units come from the production inventory (``relation_graph.inventory.site_rows``).

Then: a regular 5-minute grid (or ``Blocked``), the unit check (or ``Blocked``), the three
cleaning rules in their fixed order (range, spike, fill artefact), the anomalies, the
15-minute series, the period x season x light masks and the surrogate blocks.

Every fixed value comes from ``params``. The summary holds counts, shares, units and keys,
never a level. Research code: nothing under ``src/`` imports it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional, Sequence

import numpy as np
import pandas as pd
from scipy.stats import norm, rankdata

from src.models.site_detection.contracts import ChannelBinding
from src.models.site_detection.relation_validation import (
    anomalies as _anomalies,
    condition_mask,
    dark_level_of,
    light_key_of,
)
from src.vendors.channel_vocabulary import QUANTITY_UNITS
from src.vendors.csv_adapter import (
    _NON_DATA_PATTERNS,
    _detect_csv_properties,
    pandas_csv_reader_kwargs,
    parse_raw_rows,
)
from tests.research.injection.corpus import channel_columns, read_raw_csv, timestamp_column
from tests.research.relation_discovery import params
from tests.research.relation_graph import inventory

# Rows per chunk: the default ``chunk_size`` of ``run_cold_run_upload`` (cold_run_upload.py).
CHUNK_ROWS = 5000

# The one entry of ``_NON_DATA_PATTERNS`` that may skip a measured column (ADR-092 §3.1 item 2).
RAW_ONLY_PATTERN = "rain"
NOT_IN_INVENTORY = "not_in_inventory"
NO_RANGE = "no_range"
NO_LIGHT_CHANNEL = "no_light_channel"
NO_LIGHT_SAMPLE = "no_light_sample_in_first_period"

# Unit-suspect reasons (ADR-092 §3.1 item 6).
UNIT_NOT_ALLOWED = "unit_not_allowed"
SHARE_OUTSIDE_RANGE = "share_outside_range"

# Timestamp keywords of ``parse_raw_rows`` (csv_adapter.py, "Detect timestamp columns").
_TS_KEYWORDS = ("timestamp", "datetime", "date", "time")
_MAD_TO_SD = 1.4826


class Blocked(Exception):
    """A block rule stopped the run (ADR-092 §3.1 items 4 and 6); SRD-7's runner exits 3."""


@dataclass(frozen=True)
class Channel:
    """One analysed channel: its stored key and what the inventory says it is."""

    key: str
    role: str
    quantity: Optional[str]
    unit: Optional[str]
    origin: str  # 'product' or 'raw_only'
    in_inventory: bool


@dataclass(frozen=True, eq=False)
class Block:
    """The grid positions of one (period, season), in time order (ADR-092 §4.5)."""

    period: str
    season: str
    positions: np.ndarray
    block_days: int
    contiguous: bool


@dataclass
class Site:
    """The prepared site every method reads (ADR-092 §3, §4)."""

    levels: pd.DataFrame
    anomalies: pd.DataFrame
    coarse: pd.DataFrame
    channels: tuple[Channel, ...]
    light_key: Optional[str]
    dark_level: Optional[float]
    masks: dict[str, np.ndarray]
    blocks: dict[tuple[str, str], Block]
    summary: dict[str, Any]
    periods: dict[str, tuple[pd.Timestamp, pd.Timestamp]] = field(default_factory=dict)
    untestable: dict[str, str] = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Loading (§3.1 items 1-2)
# --------------------------------------------------------------------------- #


def _ts_candidates(columns: Iterable[str]) -> list[str]:
    """The columns ``parse_raw_rows`` treats as timestamp candidates (same rule)."""
    return [
        c
        for c in columns
        if any(kw in c.lower() for kw in _TS_KEYWORDS) and "update" not in c.lower() and "created" not in c.lower()
    ]


def _skipped_only_for_rain(column: str, ts_candidates: Sequence[str]) -> bool:
    """True when ``parse_raw_rows`` skips ``column`` for the ``rain`` pattern and nothing else."""
    col_l = column.lower()
    if RAW_ONLY_PATTERN not in col_l:
        return False
    others = tuple(p for p in _NON_DATA_PATTERNS if p != RAW_ONLY_PATTERN) + tuple(c.lower() for c in ts_candidates)
    return not any(p in col_l for p in others)


def drop_duplicate_timestamps(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Keep the first row of every timestamp (as ``ON CONFLICT DO NOTHING`` does); the count dropped."""
    dup = frame.index.duplicated(keep="first")
    return frame.loc[~dup], int(dup.sum())


def load_levels(path: str | Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The file's channels by the product's parse, plus the raw-only rain columns (ADR-092 §3.1 items 1-2).

    Returns (frame, info): a frame indexed by UTC timestamp (duplicates dropped, first kept,
    sorted), one float column per channel key, light in W/m²; ``info`` holds counts, the
    product and raw-only keys and the light source unit (``None`` without a light column).
    """
    path = str(path)
    props = _detect_csv_properties(path)
    parts: list[pd.DataFrame] = []
    rows_read = 0
    light_unit: Optional[str] = None
    for chunk in pd.read_csv(path, chunksize=CHUNK_ROWS, **pandas_csv_reader_kwargs(props)):
        if chunk.empty:
            continue
        rows_read += len(chunk)
        parsed, _ = parse_raw_rows(chunk)
        if parsed.empty:
            continue
        if light_unit is None and "light" in parsed.columns:
            light_unit = parsed.attrs["light_source_unit"].value
        parts.append(parsed.drop(columns=["source"]))
    if not parts:
        raise Blocked(f"frame: no row with a parseable timestamp in {Path(path).name}")
    product = pd.concat(parts, ignore_index=True)
    rows_parsed = len(product)
    index = pd.DatetimeIndex(pd.to_datetime(product.pop("timestamp"), utc=True), name="timestamp")
    product = product.apply(pd.to_numeric, errors="coerce").astype("float64")
    product.index = index
    product_keys = sorted(product.columns)

    # Raw-only channels: skipped by the parse only because the header holds "rain".
    raw = read_raw_csv(path)
    ts_cands = _ts_candidates(str(c) for c in raw.columns)
    raw_index = pd.DatetimeIndex(raw[timestamp_column(raw)], name="timestamp")
    raw_only: list[str] = []
    for key, col in channel_columns(raw).items():
        if key in product.columns or len(key) < 2:
            continue
        if not _skipped_only_for_rain(str(col), ts_cands):
            continue
        values = pd.Series(raw[col].to_numpy(dtype="float64"), index=raw_index)
        if not np.isfinite(values.to_numpy()).any():
            continue
        values = values.loc[~values.index.duplicated(keep="first")]
        # Source deduplicated (first kept), so a target with duplicates still aligns row by row.
        product[key] = values.reindex(product.index).to_numpy()
        raw_only.append(key)

    product, duplicates = drop_duplicate_timestamps(product)
    product = product.sort_index(kind="stable")
    product = product[sorted(product.columns)]
    info = {
        "rows_read": rows_read,
        "rows_without_timestamp": rows_read - rows_parsed,
        "duplicates": duplicates,
        "light_source_unit": light_unit,
        "product_keys": product_keys,
        "raw_only": sorted(raw_only),
    }
    return product, info


# --------------------------------------------------------------------------- #
# Inventory (§3.1 item 3)
# --------------------------------------------------------------------------- #


def channels_from_inventory(
    keys: Iterable[str], rows: Iterable[Any], *, raw_only: Iterable[str] = ()
) -> tuple[Channel, ...]:
    """One ``Channel`` per key, sorted by key; role, quantity and unit from its inventory row.

    Every row counts, whatever its role or status (ADR-092 §3.1 item 3). A key without a row
    gets role ``not_in_inventory`` and no quantity or unit. ``raw_only`` keys get that origin.
    """
    by_key = {r.channel_key: r for r in rows}
    raw = set(raw_only)
    out = []
    for key in sorted(keys):
        origin = "raw_only" if key in raw else "product"
        row = by_key.get(key)
        if row is None:
            out.append(Channel(key, NOT_IN_INVENTORY, None, None, origin, False))
        else:
            out.append(Channel(key, row.role or "", row.quantity, row.unit, origin, True))
    return tuple(out)


def _bindings(channels: Sequence[Channel]) -> list[ChannelBinding]:
    """The channels as graph nodes, for ``light_key_of`` on a given frame (synthetic site)."""
    return [
        ChannelBinding(
            channel_key=c.key, role=c.role, quantity=c.quantity or "", unit=c.unit or "", location="", status="measured"
        )
        for c in channels
        if c.in_inventory
    ]


# --------------------------------------------------------------------------- #
# Grid (§3.1 item 4)
# --------------------------------------------------------------------------- #


def _interval() -> pd.Timedelta:
    return pd.Timedelta(minutes=params.EXPECTED_INTERVAL_MINUTES)


def regular_grid(frame: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """The frame on its full 5-minute grid, and the number of grid samples that were missing.

    ``Blocked`` when the median interval is not ``EXPECTED_INTERVAL_MINUTES`` or any timestamp
    lies off the grid (multiples of the interval in UTC). Nothing is resampled or filled.
    """
    idx = frame.index
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        raise ValueError("frame index must be a tz-aware DatetimeIndex")
    if not idx.is_unique:
        raise ValueError("frame index has duplicate timestamps; drop them first")
    frame = frame.sort_index(kind="stable")
    idx = frame.index.tz_convert("UTC")
    if len(idx) < 2:
        raise Blocked(f"frame: {len(idx)} samples, a grid needs two")
    step_ns = _interval().value
    median_ns = float(np.median(np.diff(idx.asi8)))
    if median_ns != step_ns:
        raise Blocked(
            f"frame: median interval {median_ns / 60e9:g} min, expected {params.EXPECTED_INTERVAL_MINUTES} min"
        )
    off = int((idx.asi8 % step_ns != 0).sum())
    if off:
        raise Blocked(f"frame: {off} timestamps off the {params.EXPECTED_INTERVAL_MINUTES}-minute grid")
    full = pd.date_range(idx[0], idx[-1], freq=_interval(), name="timestamp")
    out = frame.set_axis(idx).reindex(full)
    return out, int(len(full) - len(idx))


# --------------------------------------------------------------------------- #
# Units and ranges (§3.1 items 5-6)
# --------------------------------------------------------------------------- #


def range_quantity(channel: Channel) -> Optional[str]:
    """The quantity whose plausibility range applies to the channel, or None (``no_range``).

    A raw-only channel has no inventory quantity; it is raw-only only because its header
    holds ``rain`` (§3.1 item 2), so the ``rain`` range applies to it.
    """
    if channel.quantity is not None:
        return channel.quantity if channel.quantity in params.PLAUSIBLE_RANGES else None
    if channel.origin == "raw_only":
        return RAW_ONLY_PATTERN
    return None


def _outside(values: np.ndarray, quantity: str) -> np.ndarray:
    low, high = params.PLAUSIBLE_RANGES[quantity]
    finite = np.isfinite(values)
    return finite & ((values < low) | (values > high))


def unit_table(
    channels: Sequence[Channel], frame: pd.DataFrame, info: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """One row per channel: key, quantity, unit, light source unit, share of finite samples outside range.

    ``frame`` must be the frame BEFORE the range rule (ADR-092 §3.1 item 6): the share counts
    the samples that rule is about to remove.
    """
    table = []
    for ch in channels:
        rq = range_quantity(ch)
        values = frame[ch.key].to_numpy(dtype=float)
        finite = int(np.isfinite(values).sum())
        if rq is None:
            outside = None
            share = None
        else:
            outside = int(_outside(values, rq).sum())
            share = (outside / finite) if finite else 0.0
        if ch.unit is None or ch.quantity is None or ch.quantity not in QUANTITY_UNITS:
            unit_allowed = None  # nothing to check against
        else:
            unit_allowed = ch.unit in QUANTITY_UNITS[ch.quantity]
        table.append(
            {
                "key": ch.key,
                "role": ch.role,
                "origin": ch.origin,
                "quantity": ch.quantity,
                "unit": ch.unit,
                "light_source_unit": info.get("light_source_unit") if ch.key == "light" else None,
                "range_quantity": rq if rq is not None else NO_RANGE,
                "finite_samples": finite,
                "outside_range": outside,
                "share_outside_range": share,
                "unit_allowed": unit_allowed,
            }
        )
    return table


def unit_suspects(table: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The ``unit_suspect`` channels of a unit table, each with its reason and share (ADR-092 §3.1 item 6)."""
    out = []
    for row in table:
        if row["unit_allowed"] is False:
            out.append({"key": row["key"], "reason": UNIT_NOT_ALLOWED, "unit": row["unit"],
                        "share": row["share_outside_range"]})
        share = row["share_outside_range"]
        if share is not None and share > params.UNIT_SUSPECT_SHARE:
            out.append({"key": row["key"], "reason": SHARE_OUTSIDE_RANGE, "unit": row["unit"], "share": share})
    return out


def _blocked_message(suspects: Sequence[Mapping[str, Any]]) -> str:
    lines = []
    for s in suspects:
        share = "n/a" if s["share"] is None else f"{s['share']:.4f}"
        lines.append(f"unit_suspect: {s['key']} reason={s['reason']} unit={s['unit']} share={share}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Cleaning (§3.1 items 5, 7, 8)
# --------------------------------------------------------------------------- #


def _spike_positions(values: np.ndarray) -> np.ndarray:
    """Positions of single-sample spikes (ADR-092 §3.1 item 7) in one series."""
    out = np.zeros(values.size, dtype=bool)
    if values.size < 3:
        return out
    diff = np.diff(values)
    finite_diff = diff[np.isfinite(diff)]
    if finite_diff.size == 0:
        return out
    sd = _MAD_TO_SD * float(np.median(np.abs(finite_diff - np.median(finite_diff))))
    threshold = params.SPIKE_FACTOR * sd
    up = values[1:-1] - values[:-2]  # jump into the sample
    down = values[2:] - values[1:-1]  # jump out of it
    with np.errstate(invalid="ignore"):
        hit = (np.abs(up) > threshold) & (np.abs(down) > threshold) & (np.sign(up) * np.sign(down) < 0)
    out[1:-1] = hit & np.isfinite(up) & np.isfinite(down)
    return out


def fill_check_keys(channels: Sequence[Channel]) -> list[str]:
    """Channels the fill-artefact rule reads: the spike quantities plus weather air temperature."""
    return sorted(
        c.key
        for c in channels
        if c.quantity in params.SPIKE_QUANTITIES or (c.role == "exogenous_weather" and c.quantity == "air_temperature")
    )


def _fill_runs(frame: pd.DataFrame, keys: Sequence[str]) -> list[tuple[int, int]]:
    """Runs [start, end) of samples where at least ``FILL_SHARE`` of ``keys`` have a zero second difference."""
    n = len(frame)
    if not keys or n < 3:
        return []
    x = frame[list(keys)].to_numpy(dtype=float)
    flat = np.zeros_like(x, dtype=bool)
    with np.errstate(invalid="ignore"):
        flat[1:-1] = (x[:-2] - 2.0 * x[1:-1] + x[2:]) == 0.0
    flag = flat.sum(axis=1) >= params.FILL_SHARE * len(keys)
    runs = []
    i = 0
    while i < n:
        if not flag[i]:
            i += 1
            continue
        j = i
        while j < n and flag[j]:
            j += 1
        if j - i >= params.FILL_RUN_MIN_SAMPLES:
            runs.append((i, j))
        i = j
    return runs


def clean(frame: pd.DataFrame, channels: Sequence[Channel]) -> tuple[pd.DataFrame, dict[str, Any]]:
    """The three cleaning rules in their fixed order: range, spike, fill artefact (ADR-092 §3.1).

    Returns the cleaned copy and the counts per rule and channel (never a level).
    """
    out = frame.copy()
    counts: dict[str, Any] = {"range": {}, "spike": {}, "fill": {}, "fill_runs": 0, "fill_samples": 0}
    # Item 5: the range rule.
    for ch in channels:
        rq = range_quantity(ch)
        if rq is None:
            counts["range"][ch.key] = NO_RANGE
            continue
        values = out[ch.key].to_numpy(dtype=float).copy()
        bad = _outside(values, rq)
        values[bad] = np.nan
        out[ch.key] = values
        counts["range"][ch.key] = int(bad.sum())
    # Item 7: the spike rule, on the spike quantities only.
    for ch in channels:
        if ch.quantity not in params.SPIKE_QUANTITIES:
            continue
        values = out[ch.key].to_numpy(dtype=float).copy()
        hit = _spike_positions(values)
        values[hit] = np.nan
        out[ch.key] = values
        counts["spike"][ch.key] = int(hit.sum())
    # Item 8: fill artefacts blank every channel.
    runs = _fill_runs(out, fill_check_keys(channels))
    blank = np.zeros(len(out), dtype=bool)
    for start, end in runs:
        blank[start:end] = True
    for ch in channels:
        values = out[ch.key].to_numpy(dtype=float).copy()
        counts["fill"][ch.key] = int((blank & np.isfinite(values)).sum())
        values[blank] = np.nan
        out[ch.key] = values
    counts["fill_runs"] = len(runs)
    counts["fill_samples"] = int(blank.sum())
    return out, counts


# --------------------------------------------------------------------------- #
# Periods, seasons, day and night (§3.2)
# --------------------------------------------------------------------------- #


def _periods(periods: Optional[Mapping[str, tuple[Any, Any]]]) -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    source = params.PERIODS if periods is None else periods
    out = {}
    for name, (start, end) in source.items():
        s, e = pd.Timestamp(start), pd.Timestamp(end)
        s = s.tz_localize("UTC") if s.tz is None else s.tz_convert("UTC")
        e = e.tz_localize("UTC") if e.tz is None else e.tz_convert("UTC")
        out[name] = (s, e)
    return out


def stratum_id(period: str, season: str, light: str) -> str:
    return f"{period}|{season}|{light}"


def stratum_ids(periods: Optional[Mapping[str, Any]] = None) -> list[str]:
    """Every period x season x light id, in a fixed order (periods as given, then SEASONS, LIGHT_CONDITIONS)."""
    names = list((params.PERIODS if periods is None else periods).keys())
    return [stratum_id(p, s, li) for p in names for s in params.SEASONS for li in params.LIGHT_CONDITIONS]


def season_of(index: pd.DatetimeIndex) -> np.ndarray:
    """The season of every sample: ``SEASON_MAP[str(UTC month)]``."""
    months = index.tz_convert("UTC").month
    return np.array([params.SEASON_MAP[str(m)] for m in months], dtype=object)


def _period_mask(index: pd.DatetimeIndex, start: pd.Timestamp, end: pd.Timestamp) -> np.ndarray:
    return np.asarray((index >= start) & (index < end))


def _first_period_weeks(levels: pd.DataFrame, periods: Mapping[str, tuple[pd.Timestamp, pd.Timestamp]],
                        light_key: str) -> list[pd.DataFrame]:
    """One frame per week of the first period; weeks start at its start plus 7k days."""
    start, end = next(iter(periods.values()))
    frames = []
    week_start = start
    while week_start < end:
        week_end = min(week_start + pd.Timedelta(days=7), end)
        sel = _period_mask(levels.index, week_start, week_end)
        frames.append(levels.loc[sel, [light_key]])
        week_start = week_start + pd.Timedelta(days=7)
    return frames


def _masks(
    levels: pd.DataFrame,
    periods: Mapping[str, tuple[pd.Timestamp, pd.Timestamp]],
    light_key: Optional[str],
    dark_level: Optional[float],
    light_reason: Optional[str],
) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    seasons = season_of(levels.index)
    light_masks: dict[str, np.ndarray] = {"all": np.ones(len(levels), dtype=bool)}
    if light_reason is None:
        for cond in ("day", "night"):
            light_masks[cond] = condition_mask(levels, cond, light_key, dark_level).to_numpy(dtype=bool)
    masks: dict[str, np.ndarray] = {}
    untestable: dict[str, str] = {}
    for p, (start, end) in periods.items():
        pm = _period_mask(levels.index, start, end)
        for s in params.SEASONS:
            sm = pm if s == "all" else pm & (seasons == s)
            for li in params.LIGHT_CONDITIONS:
                sid = stratum_id(p, s, li)
                if li not in light_masks:
                    untestable[sid] = light_reason or NO_LIGHT_CHANNEL
                    continue
                masks[sid] = sm & light_masks[li]
    return masks, untestable


def _blocks(index: pd.DatetimeIndex, periods: Mapping[str, tuple[pd.Timestamp, pd.Timestamp]]) -> dict:
    per_day = int(pd.Timedelta(days=1) / _interval())
    seasons = season_of(index)
    out: dict[tuple[str, str], Block] = {}
    for p, (start, end) in periods.items():
        pm = _period_mask(index, start, end)
        for s in params.SEASONS:
            sel = pm if s == "all" else pm & (seasons == s)
            pos = np.flatnonzero(sel)
            contiguous = bool(pos.size == 0 or np.all(np.diff(pos) == 1))
            out[(p, s)] = Block(p, s, pos, int(pos.size // per_day), contiguous)
    return out


def blocks(site: Site) -> dict[tuple[str, str], Block]:
    """Per (period, season): the grid positions in time order (season ``all`` = the whole period)."""
    return _blocks(site.levels.index, site.periods)


# --------------------------------------------------------------------------- #
# Transforms (§4)
# --------------------------------------------------------------------------- #


def normal_scores(values: Any, mask: Any) -> np.ndarray:
    """Normal scores of the finite values where ``mask`` is True: Phi^-1(rank / (n + 1)); NaN elsewhere."""
    x = np.asarray(values, dtype=float)
    m = np.asarray(mask, dtype=bool)
    sel = m & np.isfinite(x)
    out = np.full(x.shape, np.nan)
    n = int(sel.sum())
    if n:
        out[sel] = norm.ppf(rankdata(x[sel]) / (n + 1))
    return out


def coarse(frame: pd.DataFrame) -> pd.DataFrame:
    """15-minute block means aligned to the grid; NaN unless ``COARSE_MIN_FINITE`` samples are finite."""
    keys = frame.index.floor(f"{params.COARSE_MINUTES}min")
    grouped = frame.groupby(keys)
    means = grouped.mean()
    counts = grouped.count()
    out = means.where(counts >= params.COARSE_MIN_FINITE)
    out.index.name = frame.index.name
    return out


# --------------------------------------------------------------------------- #
# The site
# --------------------------------------------------------------------------- #


def build_site(
    path: str | Path | None = None,
    *,
    frame: Optional[pd.DataFrame] = None,
    channels: Optional[Sequence[Channel]] = None,
    periods: Optional[Mapping[str, tuple[Any, Any]]] = None,
    inventory_rows: Any = None,
) -> Site:
    """The prepared site, from a file (production parse and inventory) or from a frame and channels.

    With a path, ``inventory_rows`` are the rows of ``inventory.site_rows`` for that file when the
    caller has fetched them already (ADR-092 §16.5); without them ``inventory.site_rows`` is called
    here. With a frame there is no inventory: passing ``inventory_rows`` raises ``ValueError``.
    """
    if (path is None) == (frame is None):
        raise ValueError("give either a path or a frame")
    if frame is not None and inventory_rows is not None:
        raise ValueError("inventory_rows apply to a path only, not to a frame")
    if path is not None:
        levels, info = load_levels(path)
        rows = inventory.site_rows([str(path)]) if inventory_rows is None else inventory_rows
        chans = channels_from_inventory(levels.columns, rows, raw_only=info["raw_only"])
        nodes = inventory.nodes(rows)
    else:
        if channels is None:
            raise ValueError("a frame needs its channels")
        chans = tuple(sorted(channels, key=lambda c: c.key))
        if sorted(frame.columns) != [c.key for c in chans]:
            raise ValueError("frame columns and channel keys differ")
        levels, duplicates = drop_duplicate_timestamps(frame.astype("float64"))
        info = {
            "rows_read": int(len(frame)),
            "rows_without_timestamp": 0,
            "duplicates": duplicates,
            "light_source_unit": None,
            "product_keys": [c.key for c in chans if c.origin == "product"],
            "raw_only": [c.key for c in chans if c.origin == "raw_only"],
        }
        nodes = _bindings(chans)
    period_map = _periods(periods)

    levels = levels[sorted(levels.columns)]
    gridded, missing = regular_grid(levels)
    table = unit_table(chans, gridded, info)  # before the range rule (§3.1 item 6)
    suspects = unit_suspects(table)
    if suspects:
        raise Blocked(_blocked_message(suspects))
    cleaned, counts = clean(gridded, chans)

    light_key = light_key_of(nodes)
    if light_key is not None and light_key not in cleaned.columns:
        light_key = None
    dark: Optional[float] = None
    light_reason: Optional[str] = None
    if light_key is None:
        light_reason = NO_LIGHT_CHANNEL
    else:
        try:
            dark = float(dark_level_of(_first_period_weeks(cleaned, period_map, light_key), light_key))
        except ValueError:
            light_reason = NO_LIGHT_SAMPLE
    masks, untestable = _masks(cleaned, period_map, light_key if light_reason is None else None, dark, light_reason)

    anom = _anomalies(cleaned)
    site = Site(
        levels=cleaned,
        anomalies=anom,
        coarse=coarse(anom),
        channels=chans,
        light_key=light_key,
        dark_level=dark,
        masks=masks,
        blocks={},
        summary={},
        periods=period_map,
        untestable=untestable,
    )
    site.blocks = blocks(site)
    per_week = int(pd.Timedelta(days=7) / _interval())
    site.summary = {
        "rows": info["rows_read"],
        "rows_without_timestamp": info["rows_without_timestamp"],
        "duplicates": info["duplicates"],
        "grid_samples": int(len(cleaned)),
        "missing": missing,
        "light_source_unit": info["light_source_unit"],
        "light_key": light_key,
        "light_untestable_reason": light_reason,
        "channels": [
            {"key": c.key, "role": c.role, "quantity": c.quantity, "unit": c.unit, "origin": c.origin,
             "in_inventory": c.in_inventory}
            for c in chans
        ],
        "cleaning": counts,
        "unit_table": table,
        "strata": {
            sid: {"samples": int(m.sum()), "weeks": round(int(m.sum()) / per_week, 3)} for sid, m in masks.items()
        },
        "untestable_strata": dict(untestable),
        "blocks": {
            f"{p}|{s}": {"samples": int(b.positions.size), "block_days": b.block_days, "contiguous": b.contiguous}
            for (p, s), b in site.blocks.items()
        },
    }
    return site
