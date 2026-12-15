"""M5: the stuck_tolerant humidity episodes of BACKLOG-36 read by the relation graph (ADR-064 §6.8, §7; RG-7).

From a recheck file (default ``tests/research/results/real_data_recheck_deficit_min_duration.json``, the committed
recheck of 2026-12-14, code ``e250d16``), arm ``full``: the episodes whose detector is ``stuck_tolerant`` and whose
channel is a node with quantity ``relative_humidity`` BY THE INVENTORY (never by the key's spelling). For each, the
episode status of RG-3 (``relation_breaks.episode_status``) over [onset, end]; an ongoing episode ends at the
file's last sample. A humidity channel that is no end of a confirmed link has no powered link: it reads
``not_testable`` with reason ``no_powered_link``, like a channel whose links are all unpowered (ADR-064 §17.3).

Table: verdict (``true``, ``false``, ``unclear``; REAL-1's rules, not ground truth) by status (``broken``,
``holds``, ``not_testable`` split by reason). The same table per humidity-incident voting link (the link's own
status in the episode's windows; an unpowered link is ``not_testable`` / ``no_powered_link``). Per episode:
channel, onset, end, duration, verdict, status, reason, the windows read and the testable ones among them. Times
and durations only, no level (ADR-047 D5).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from src.models.site_detection import relation_breaks as rb
from src.models.site_detection.contracts import ChannelBinding
from tests.research.f2_mapping.harness import REPO_ROOT

DEFAULT_RECHECK = REPO_ROOT / "tests" / "research" / "results" / "real_data_recheck_deficit_min_duration.json"
ARM = "full"
DETECTOR = "stuck_tolerant"
RELATIVE_HUMIDITY = "relative_humidity"
VERDICTS: tuple[str, ...] = ("true", "false", "unclear")
STATUS_KEYS: tuple[str, ...] = (
    rb.BROKEN,
    rb.HOLDS,
    f"{rb.NOT_TESTABLE}:{rb.DRIVER_STILL}",
    f"{rb.NOT_TESTABLE}:{rb.COVERAGE}",
    f"{rb.NOT_TESTABLE}:{rb.NO_POWERED_LINK}",
)
TESTABLE_STATUSES = (rb.BROKEN, rb.HOLDS)


def load_recheck(path: str | Path = DEFAULT_RECHECK) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def recheck_tenant_sha256(recheck: Mapping[str, Any]) -> str | None:
    return ((recheck.get("meta") or {}).get("tenant") or {}).get("sha256")


def tenant_mismatch(recheck: Mapping[str, Any], sha256: str) -> str | None:
    """Why the recheck file cannot be read against this tenant file, or None."""
    theirs = recheck_tenant_sha256(recheck)
    if theirs != sha256:
        return f"the recheck file's meta.tenant.sha256 {theirs} differs from the tenant file's {sha256}"
    return None


def episode_channel(episode: Mapping[str, Any]) -> str | None:
    """The channel of a single-channel episode (``stuck_tolerant`` scores one channel), else None."""
    channels = episode.get("channels") or []
    return channels[0] if len(channels) == 1 else None


def humidity_episodes(recheck: Mapping[str, Any], nodes: Sequence[ChannelBinding]) -> list[dict[str, Any]]:
    """Arm ``full``, detector ``stuck_tolerant``, channel a node whose QUANTITY is ``relative_humidity``."""
    rh = {n.channel_key for n in nodes if n.quantity == RELATIVE_HUMIDITY}
    episodes = (recheck["arms"][ARM]).get("episodes") or []
    return [e for e in episodes if e.get("detector") == DETECTOR and episode_channel(e) in rh]


def _utc(value: Any) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def episode_span(episode: Mapping[str, Any], last_sample: pd.Timestamp) -> tuple[pd.Timestamp, pd.Timestamp, bool]:
    """``(onset, end, ongoing)``; an ongoing episode (or one without an end) ends at the file's last sample."""
    ongoing = bool(episode.get("ongoing")) or episode.get("end") is None
    end = _utc(last_sample) if ongoing else _utc(episode["end"])
    return _utc(episode["onset"]), end, ongoing


def read_rows(index: pd.DatetimeIndex, window: pd.Timedelta, onset: pd.Timestamp, end: pd.Timestamp) -> np.ndarray:
    """The windows ``relation_breaks.episode_status`` reads: onset + window <= t <= end, else the one window
    ending at the last sample at or before ``end``.

    A COPY of the window selection of ``src/models/site_detection/relation_breaks.py`` ``episode_status`` (RG-3),
    needed because the library has no per-link status (review N4). ``test_episode_table_copies_match_episode_status``
    pins it to the library: change both together.
    """
    if end >= onset + window:
        return np.flatnonzero((index >= onset + window) & (index <= end))
    p = int(index.searchsorted(end, side="right")) - 1
    return np.array([p]) if p >= 0 else np.empty(0, dtype=np.int64)


def status_key(status: str, reason: str | None) -> str:
    return status if status != rb.NOT_TESTABLE else f"{rb.NOT_TESTABLE}:{reason}"


def _aggregate(statuses: Sequence[str], reasons: Sequence[str | None]) -> tuple[str, str | None]:
    """``episode_status``'s rule on per-window (status, reason) pairs (used for a single link's windows).

    A COPY of the aggregation of ``relation_breaks.episode_status`` (RG-3): broken if any, else holds if any, else
    the most frequent not-testable reason with ``argmax``'s tie order over ``NOT_TESTABLE_REASONS``; ``coverage``
    without a window (review N4). ``test_episode_table_copies_match_episode_status`` pins it to the library.
    """
    if not len(statuses):
        return rb.NOT_TESTABLE, rb.COVERAGE
    if rb.BROKEN in statuses:
        return rb.BROKEN, None
    if rb.HOLDS in statuses:
        return rb.HOLDS, None
    counts = [list(reasons).count(r) for r in rb.NOT_TESTABLE_REASONS]
    return rb.NOT_TESTABLE, rb.NOT_TESTABLE_REASONS[int(np.argmax(counts))]


def link_window_status(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Per window the link's own status: unpowered (silent) -> not_testable/no_powered_link; else testable ->
    broken or holds; else not_testable with the window's reason."""
    n = len(frame)
    powered = frame["powered"].to_numpy(dtype=bool)
    reason = frame["reason"].to_numpy(dtype=object)
    broken = frame["broken"].to_numpy(dtype=bool)
    status = np.full(n, rb.NOT_TESTABLE, dtype=object)
    why = np.where(powered, reason, rb.NO_POWERED_LINK).astype(object)
    testable = powered & (reason == rb.TESTABLE)
    status[testable & broken] = rb.BROKEN
    status[testable & ~broken] = rb.HOLDS
    why[testable] = None
    return status, why


def empty_table() -> dict[str, dict[str, int]]:
    return {v: {**{k: 0 for k in STATUS_KEYS}, "total": 0} for v in VERDICTS}


def unknown_verdicts(rows: Sequence[Mapping[str, Any]]) -> list[Any]:
    """The verdicts of listed rows that are none of ``VERDICTS`` (review N1: such a row is never dropped)."""
    return sorted({repr(r.get("verdict")) for r in rows if r.get("verdict") not in VERDICTS})


def table_of(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, int]]:
    """Verdict by status key, with a total per verdict, from listed rows (``verdict``, ``status``, ``reason``).

    Raises ValueError on a verdict other than ``true``/``false``/``unclear`` or on an unknown status key: every
    listed row is counted, so the episode list and the totals always add up (review N1).
    """
    bad = unknown_verdicts(rows)
    if bad:
        raise ValueError(f"episode verdict(s) {', '.join(bad)} are none of {list(VERDICTS)}")
    out = empty_table()
    for r in rows:
        key = status_key(r["status"], r["reason"])
        if key not in STATUS_KEYS:
            raise ValueError(f"episode status {key!r} is none of {list(STATUS_KEYS)}")
        out[r["verdict"]][key] += 1
        out[r["verdict"]]["total"] += 1
    return out


def m5_block(
    recheck: Mapping[str, Any],
    nodes: Sequence[ChannelBinding],
    score: rb.GraphScore,
    recheck_path: str | Path | None = None,
) -> dict[str, Any]:
    """M5 on a score of the WHOLE tenant frame (``breaks.score_frame``).

    Raises ValueError before anything is read when a selected episode's verdict is none of ``VERDICTS``: the
    separation line must rest on every listed episode (review N1).
    """
    selected = humidity_episodes(recheck, nodes)
    bad = unknown_verdicts(selected)
    if bad:
        raise ValueError(f"recheck episode verdict(s) {', '.join(bad)} are none of {list(VERDICTS)}")
    last = score.index[-1]
    rh = {n.channel_key for n in nodes if n.quantity == RELATIVE_HUMIDITY}
    scored_channels = set(score.status.columns)

    rows: list[dict[str, Any]] = []
    spans = []
    for e in selected:
        ch = episode_channel(e)
        onset, end, ongoing = episode_span(e, last)
        sel = read_rows(score.index, score.window, onset, end)
        if ch in scored_channels:
            status, reason = rb.episode_status(score, ch, onset, end)
            testable = int(np.isin(score.status[ch].to_numpy(dtype=object)[sel], TESTABLE_STATUSES).sum())
        else:
            status, reason, testable = rb.NOT_TESTABLE, rb.NO_POWERED_LINK, 0
        rows.append({
            "channel": ch,
            "onset": onset.isoformat(),
            "end": end.isoformat(),
            "ongoing": ongoing,
            "duration_hours": round((end - onset) / pd.Timedelta(hours=1), 6),
            "verdict": e.get("verdict"),
            "status": status,
            "reason": reason,
            "windows_read": int(sel.size),
            "testable_windows": testable,
        })
        spans.append((ch, onset, end, sel))

    link_tables = []
    for gl, frame in score.links:
        if not gl.voting or not (gl.link.driver in rh or gl.link.response in rh):
            continue
        status_w, reason_w = link_window_status(frame)
        link_rows = []
        for (ch, onset, _end, sel), row in zip(spans, rows):
            if ch not in (gl.link.driver, gl.link.response):
                continue
            st, rs = _aggregate(list(status_w[sel]), list(reason_w[sel]))
            link_rows.append({"onset": row["onset"], "channel": ch, "verdict": row["verdict"], "status": st,
                              "reason": rs})
        link_tables.append({
            "driver": gl.link.driver,
            "response": gl.link.response,
            "relation_id": gl.link.relation_id,
            "powered": bool(frame["powered"].any()),  # the score's own column: powered at the graph's k
            "episodes": link_rows,
            "table": table_of(link_rows),
        })

    return {
        "source": {
            "path": _repo(recheck_path) if recheck_path is not None else None,
            "commit": (recheck.get("meta") or {}).get("commit"),
            "tenant_sha256": recheck_tenant_sha256(recheck),
            "arm": ARM,
            "detector": DETECTOR,
        },
        "relative_humidity_nodes": sorted(rh),
        "status_keys": list(STATUS_KEYS),
        "episodes": rows,
        "table": table_of(rows),
        "links": link_tables,
    }


def _repo(path: str | Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(REPO_ROOT.resolve()))
    except ValueError:
        return str(path)
